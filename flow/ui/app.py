"""Flow TUI application — main orchestrator.

Wires together the voice pipeline (mic, STT, TTS, speaker), Claude Code
client, state machine, and all TUI widgets/screens into a single Textual
application.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual import work
from textual.widgets import Footer, Header

from flow.audio import MicCapture, Speaker
from flow.claude_client import FlowClaudeClient, FlowMessage, FlowMessageType
from flow.config import Config
from flow.providers.sarvam import SarvamSTTProvider, SarvamTTSProvider
from flow.state_machine import FlowState, StateMachine
from flow.stt import STTEvent, STTEventType
from flow.summarizer import summarize
from flow.ui.widgets.response_panel import ResponsePanel
from flow.ui.widgets.transcript_bar import TranscriptBar
from flow.ui.widgets.input_bar import InputBar
from flow.ui.widgets.status_bar import FlowStatusBar
from flow.ui.widgets.audio_meter import AudioMeter
from flow.ui.widgets.voice_indicator import VoiceIndicator
from flow.ui.screens.permission import PermissionScreen
from flow.ui.screens.session_picker import SessionPicker

from claude_agent_sdk.types import (
    PermissionResult,
    PermissionResultAllow,
    PermissionResultDeny,
    ToolPermissionContext,
)

logger = logging.getLogger(__name__)


class FlowApp(App):
    """Flow voice interface for Claude Code — main TUI orchestrator.

    Composes all widgets, initializes audio/provider/Claude subsystems on
    mount, and routes events between the STT pipeline, Claude client, TTS
    pipeline, and the TUI widgets via the state machine.
    """

    TITLE = "Flow"
    SUB_TITLE = "Voice Interface for Claude Code"
    CSS_PATH = "styles.tcss"

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("m", "toggle_mute", "Mute"),
        Binding("s", "show_sessions", "Sessions"),
        Binding("e", "expand_response", "Expand"),
    ]

    def __init__(
        self,
        config: Config | None = None,
        resume_session: str | None = None,
        continue_session: bool = False,
        show_session_picker: bool = False,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._config = config or Config()
        self._resume_session = resume_session
        self._continue_session = continue_session
        self._show_session_picker = show_session_picker

        # Core components (initialized in _start_session)
        self._sm = StateMachine(on_transition=self._on_state_transition)
        self._claude: FlowClaudeClient | None = None
        self._mic: MicCapture | None = None
        self._speaker: Speaker | None = None
        self._stt: SarvamSTTProvider | None = None
        self._tts: SarvamTTSProvider | None = None

        # Response accumulator
        self._response_buffer: str = ""
        self._transcript_buffer: str = ""
        self._muted: bool = False

        # Permission flow — bridges async SDK callback with PermissionScreen
        self._permission_future: asyncio.Future[bool] | None = None

    # -- Compose ---------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header(id="flow-header")
        yield ResponsePanel(id="response-panel")
        yield TranscriptBar(id="transcript-bar")
        yield AudioMeter(id="audio-meter")
        yield VoiceIndicator(id="voice-indicator")
        yield InputBar(id="input-bar")
        yield FlowStatusBar(id="status-bar")
        yield Footer()

    # -- Lifecycle -------------------------------------------------------------

    async def on_mount(self) -> None:
        """Initialize all components after the app is mounted."""
        if self._show_session_picker:
            self.push_screen(
                SessionPicker(),
                callback=self._on_session_selected,
            )
        else:
            await self._start_session()

    def _on_session_selected(self, result: tuple) -> None:
        """Handle session picker result."""
        session_id, continue_flag = result
        if session_id:
            self._resume_session = session_id
        elif continue_flag:
            self._continue_session = True
        # Schedule the async startup
        self.call_later(self._start_session)

    async def _start_session(self) -> None:
        """Initialize audio, providers, and Claude client.

        Failures in audio or provider initialization are logged as warnings
        rather than propagated, so the TUI remains usable (e.g. in test
        environments without audio hardware).
        """
        # Clean up any existing session resources (I6)
        await self._cleanup_session()

        config = self._config

        # Audio devices — may fail without hardware
        try:
            self._mic = MicCapture(sample_rate=config.sample_rate)
            self._speaker = Speaker(sample_rate=config.sample_rate)
            self._mic.start()
            self._speaker.start()
        except Exception:
            logger.warning("Audio devices unavailable — voice features disabled")
            self._mic = None
            self._speaker = None

        # Providers — require audio + API key
        if self._mic and config.sarvam_api_key:
            try:
                self._stt = SarvamSTTProvider(config, self._mic)
            except Exception:
                logger.warning("STT provider init failed")
                self._stt = None
        if self._speaker and config.sarvam_api_key:
            try:
                self._tts = SarvamTTSProvider(config, self._speaker)
            except Exception:
                logger.warning("TTS provider init failed")
                self._tts = None

        # Claude client — wire permission callback via can_use_tool
        try:
            self._claude = FlowClaudeClient(
                resume_session=self._resume_session,
                continue_session=self._continue_session,
                model=config.claude_model,
                permission_mode=config.claude_permission_mode,
                can_use_tool=self._handle_tool_permission,
            )
            await self._claude.connect()
        except Exception:
            logger.warning("Claude client connection failed")
            self._claude = None

        # Start background workers (only if subsystems are available)
        if self._stt:
            self._run_stt()
        if self._claude:
            self._run_claude_reader()

    # -- Background workers ----------------------------------------------------

    @work(thread=False, exclusive=True, group="stt")
    async def _run_stt(self) -> None:
        """Run STT provider in background, dispatching events."""
        if self._stt is None:
            return
        try:
            await self._stt.start(on_event=self._handle_stt_event)
        except Exception:
            logger.exception("STT worker error")

    @work(thread=False, exclusive=True, group="claude")
    async def _run_claude_reader(self) -> None:
        """Read Claude messages in background."""
        if self._claude is None:
            return
        try:
            async for msg in self._claude.read_messages():
                await self._handle_claude_message(msg)
        except Exception:
            logger.exception("Claude reader error")

    # -- STT event handling ----------------------------------------------------

    def _handle_stt_event(self, event: STTEvent) -> None:
        """Handle STT events from the async STT worker.

        Since ``_run_stt`` uses ``@work(thread=False)`` the callback runs
        on the Textual event-loop thread — ``call_later`` schedules
        processing on the next tick (avoids re-entrancy).
        """
        self.call_later(self._process_stt_event, event)

    def _process_stt_event(self, event: STTEvent) -> None:
        """Process STT event on the main thread."""
        if event.event_type == STTEventType.SPEECH_START:
            try:
                self._sm.on_speech_start()
            except ValueError:
                return
            self._transcript_buffer = ""
            self.query_one("#voice-indicator", VoiceIndicator).set_state("listening")

        elif event.event_type == STTEventType.TRANSCRIPT:
            self._transcript_buffer += event.text
            self.query_one("#transcript-bar", TranscriptBar).update_transcript(
                self._transcript_buffer
            )
            # Sarvam may send transcript after speech_end, so flush if
            # we're already in SENDING state.
            if self._sm.state == FlowState.SENDING:
                self._flush_transcript()

        elif event.event_type == STTEventType.SPEECH_END:
            try:
                self._sm.on_speech_end()
            except ValueError:
                return
            if self._transcript_buffer.strip():
                self._flush_transcript()

    def _flush_transcript(self) -> None:
        """Send accumulated transcript to Claude."""
        text = self._transcript_buffer.strip()
        self._transcript_buffer = ""
        if text and self._claude:
            self.query_one("#transcript-bar", TranscriptBar).clear_transcript()
            self.query_one("#voice-indicator", VoiceIndicator).set_state("processing")
            self._send_task = asyncio.create_task(self._send_to_claude(text))

    async def _send_to_claude(self, text: str) -> None:
        """Send text to Claude and transition state."""
        if self._claude is None:
            return
        await self._claude.send(text)
        try:
            self._sm.on_sent_to_claude()
        except ValueError:
            pass

    # -- Claude message handling -----------------------------------------------

    async def _handle_claude_message(self, msg: FlowMessage) -> None:
        """Route incoming Claude messages to the appropriate handlers."""
        if msg.msg_type == FlowMessageType.TEXT_DELTA:
            self._response_buffer += msg.text or ""

        elif msg.msg_type == FlowMessageType.ASSISTANT_MESSAGE:
            response_text = self._response_buffer.strip()
            self._response_buffer = ""
            if response_text:
                summary = summarize(response_text)
                panel = self.query_one("#response-panel", ResponsePanel)
                panel.add_response(summary or response_text, full_text=response_text)
                if summary:
                    try:
                        self._sm.on_response_ready()
                    except ValueError:
                        pass
                    await self._speak(summary)

        elif msg.msg_type == FlowMessageType.TOOL_USE:
            self.query_one("#response-panel", ResponsePanel).add_response(
                f"Using tool: {msg.tool_name}",
                full_text=f"Tool: {msg.tool_name}\nInput: {msg.tool_input}",
            )

        elif msg.msg_type == FlowMessageType.RESULT:
            # Drain any remaining buffer (I4: only drain here, not in
            # ASSISTANT_MESSAGE which already handles its own buffer)
            response_text = self._response_buffer.strip()
            self._response_buffer = ""
            if response_text:
                summary = summarize(response_text)
                panel = self.query_one("#response-panel", ResponsePanel)
                panel.add_response(summary or response_text, full_text=response_text)
            if msg.session_id:
                self.query_one("#status-bar", FlowStatusBar).update_session(
                    msg.session_id,
                    tokens=0,
                    cost=msg.cost_usd or 0.0,
                )

        elif msg.msg_type == FlowMessageType.SYSTEM:
            if msg.session_id:
                self.query_one("#status-bar", FlowStatusBar).update_session(
                    msg.session_id,
                )

    # -- SDK permission callback (C2) -----------------------------------------

    async def _handle_tool_permission(
        self,
        tool_name: str,
        tool_input: dict[str, Any],
        context: ToolPermissionContext,
    ) -> PermissionResult:
        """SDK ``can_use_tool`` callback — pushes PermissionScreen and waits.

        The SDK invokes this async callback when Claude wants to use a tool.
        We push the PermissionScreen modal and bridge the user's response
        back to the SDK via an asyncio.Future.
        """
        try:
            self._sm.on_permission_request()
        except ValueError:
            return PermissionResultDeny(message="Invalid state for permission")

        future: asyncio.Future[bool] = asyncio.get_event_loop().create_future()
        self._permission_future = future

        def _on_screen_dismissed(approved: bool) -> None:
            if not future.done():
                future.set_result(approved)

        self.push_screen(
            PermissionScreen(tool_name=tool_name, tool_input=tool_input),
            callback=_on_screen_dismissed,
        )

        approved = await future
        self._permission_future = None

        try:
            self._sm.on_user_answered()
        except ValueError:
            pass

        if approved:
            return PermissionResultAllow()
        return PermissionResultDeny(message="User denied permission")

    # -- TTS -------------------------------------------------------------------

    async def _speak(self, text: str) -> None:
        """Speak text via TTS, pausing mic to prevent feedback."""
        if self._tts is None or self._muted:
            # No TTS available or muted — skip speaking, but still transition
            if self._sm.state == FlowState.SPEAKING:
                self._sm.on_speaking_done()
            return

        self.query_one("#voice-indicator", VoiceIndicator).set_state("speaking")
        if self._mic:
            self._mic.pause()
        try:
            await self._tts.speak(text)
        finally:
            await asyncio.sleep(self._config.feedback_delay_ms / 1000.0)
            if self._mic:
                self._mic.resume()

        if self._sm.state == FlowState.SPEAKING:
            self._sm.on_speaking_done()
        self.query_one("#voice-indicator", VoiceIndicator).set_state("idle")

    # -- Keyboard input --------------------------------------------------------

    async def on_input_bar_submitted(self, event: InputBar.Submitted) -> None:
        """Handle keyboard input submission from InputBar."""
        state = self._sm.state

        if state == FlowState.IDLE:
            try:
                self._sm.on_keyboard_focus()
                self._sm.on_keyboard_submit()
            except ValueError:
                return
            await self._send_to_claude(event.text)

        elif state == FlowState.PERMISSION:
            # Interpret typed text as yes/no and resolve the permission future
            text_lower = event.text.lower().strip()
            if text_lower in ("y", "yes", "allow"):
                if self._permission_future and not self._permission_future.done():
                    self._permission_future.set_result(True)
                    self.pop_screen()
            elif text_lower in ("n", "no", "deny"):
                if self._permission_future and not self._permission_future.done():
                    self._permission_future.set_result(False)
                    self.pop_screen()

    # -- Actions ---------------------------------------------------------------

    def action_toggle_mute(self) -> None:
        """Toggle microphone mute."""
        self._muted = not self._muted
        if self._mic:
            if self._muted:
                self._mic.pause()
            else:
                self._mic.resume()
        indicator = self.query_one("#voice-indicator", VoiceIndicator)
        indicator.set_state("idle")

    def action_show_sessions(self) -> None:
        """Show session picker modal."""
        self.push_screen(
            SessionPicker(),
            callback=self._on_session_selected,
        )

    def action_expand_response(self) -> None:
        """Toggle expand/collapse on the last response."""
        self.query_one("#response-panel", ResponsePanel).toggle_expand()

    # -- State machine callback ------------------------------------------------

    def _on_state_transition(self, old: FlowState, new: FlowState) -> None:
        """Update UI widgets when the state machine transitions."""
        try:
            self.query_one("#status-bar", FlowStatusBar).update_state(
                new.value.upper()
            )
            self.query_one("#voice-indicator", VoiceIndicator).set_state(
                new.value
            )
        except Exception:
            pass  # Widget may not be mounted yet

    # -- Shutdown --------------------------------------------------------------

    async def _cleanup_session(self) -> None:
        """Release all session resources (safe to call multiple times)."""
        if self._stt:
            self._stt.stop()
            self._stt = None
        if self._tts:
            await self._tts.stop()
            self._tts = None
        if self._mic:
            self._mic.stop()
            self._mic = None
        if self._speaker:
            self._speaker.stop()
            self._speaker = None
        if self._claude:
            await self._claude.disconnect()
            self._claude = None

    async def on_unmount(self) -> None:
        """Clean up resources on exit."""
        await self._cleanup_session()
