"""Flow TUI application — main orchestrator.

Wires together the voice pipeline (mic, STT, TTS, speaker), Claude Code
client, state machine, and all TUI widgets/screens into a single Textual
application.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual import work
from textual.widgets import Footer, Header

from flow.audio import MicCapture, Speaker
from flow.bridge_client import BridgeClient
from flow.claude_client import FlowClaudeClient, FlowMessage, FlowMessageType
from flow.config import Config
from flow.providers.sarvam import SarvamSTTProvider, SarvamTTSProvider
from flow.state_machine import FlowState, StateMachine
from flow.stt import STTEvent, STTEventType
from flow.hook_server import HookServer, HookEvent
from flow.session_summary import generate_summary, generate_response_summary
from flow.summarizer import summarize
from flow.ui.widgets.response_panel import ResponsePanel
from flow.ui.widgets.transcript_bar import TranscriptBar
from flow.ui.widgets.input_bar import InputBar
from flow.ui.widgets.status_bar import FlowStatusBar
from flow.ui.widgets.audio_meter import AudioMeter
from flow.ui.widgets.voice_indicator import VoiceIndicator
from flow.ui.screens.permission import PermissionScreen
from flow.ui.screens.question import QuestionScreen
from flow.ui.screens.session_picker import SessionPicker
from flow.voice_intent import parse_yes_no, parse_option_choice

from claude_agent_sdk.types import (
    PermissionResult,
    PermissionResultAllow,
    PermissionResultDeny,
    ToolPermissionContext,
)

logger = logging.getLogger(__name__)

# Debug logger for tracking bridge issues — writes to ~/.flow-debug.log
import os as _os
_debug_handler = logging.FileHandler(_os.path.expanduser("~/.flow-debug.log"), mode="a")
_debug_handler.setFormatter(logging.Formatter("%(asctime)s.%(msecs)03d [%(name)s] %(message)s", datefmt="%H:%M:%S"))
_dbg = logging.getLogger("flow.debug")
_dbg.setLevel(logging.DEBUG)
_dbg.addHandler(_debug_handler)
_dbg.propagate = False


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
        Binding("m", "toggle_mute", "Mute", priority=True),
        Binding("s", "show_sessions", "Sessions"),
        Binding("e", "expand_response", "Expand"),
    ]

    def __init__(
        self,
        config: Config | None = None,
        resume_session: str | None = None,
        continue_session: bool = False,
        show_session_picker: bool = False,
        bridge_socket: str | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._config = config or Config()
        self._resume_session = resume_session
        self._continue_session = continue_session
        self._show_session_picker = show_session_picker
        self._bridge_socket = bridge_socket

        # Core components (initialized in _start_session)
        self._sm = StateMachine(on_transition=self._on_state_transition)
        self._claude: FlowClaudeClient | None = None
        self._mic: MicCapture | None = None
        self._speaker: Speaker | None = None
        self._stt: SarvamSTTProvider | None = None
        self._tts: SarvamTTSProvider | None = None

        # Bridge mode
        self._bridge_client: BridgeClient | None = None
        self._bridge_response_buffer: str = ""
        self._bridge_response_handle: asyncio.TimerHandle | None = None
        self._BRIDGE_RESPONSE_SECS: float = 2.0
        self._bridge_awaiting_response: bool = False

        # Response accumulator
        self._response_buffer: str = ""
        self._transcript_buffer: str = ""
        self._muted: bool = False

        # Speech-end debounce — waits before flushing so brief pauses
        # don't split one thought into multiple messages.
        self._speech_debounce_handle: asyncio.TimerHandle | None = None
        self._SPEECH_DEBOUNCE_SECS: float = 1.5

        # Permission flow — bridges async SDK callback with PermissionScreen
        self._permission_future: asyncio.Future[bool] | None = None

        # Question/option flow — bridges voice option selection with QuestionScreen
        self._question_future: asyncio.Future[str] | None = None
        self._question_options: list[dict] | None = None

        # Hook server for real-time tool narration
        self._hook_server: HookServer | None = None

        # TTS barge-in support
        self._tts_playing: bool = False
        self._bargein_handle: asyncio.TimerHandle | None = None
        self._BARGEIN_DEBOUNCE_SECS: float = 0.3

        # Session event collection for post-completion summary
        self._session_events: list[str] = []
        self._last_assistant_text: str = ""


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
        session_id, continue_flag, bridge_socket = result
        if bridge_socket:
            self._bridge_socket = bridge_socket
        elif session_id:
            self._resume_session = session_id
        elif continue_flag:
            self._continue_session = True
        self.call_later(self._start_session)

    async def _start_session(self) -> None:
        """Initialize audio, providers, and Claude client.

        Failures in audio or provider initialization are logged as warnings
        rather than propagated, so the TUI remains usable (e.g. in test
        environments without audio hardware).
        """
        _dbg.debug("_start_session() called")
        # Clean up any existing session resources (I6)
        await self._cleanup_session()

        config = self._config

        # Audio devices — may fail without hardware
        try:
            self._mic = MicCapture(sample_rate=config.sample_rate)
            self._speaker = Speaker(sample_rate=config.sample_rate)
            self._mic.start()
            self._speaker.start()
            _dbg.debug("Audio devices initialized OK")
        except Exception as e:
            logger.warning("Audio devices unavailable — voice features disabled")
            _dbg.debug("Audio init failed: %s", e)
            self._mic = None
            self._speaker = None

        # Providers — require audio + API key
        _dbg.debug("Config check: sarvam_api_key=%s, mic=%s, speaker=%s",
                    bool(config.sarvam_api_key), bool(self._mic), bool(self._speaker))
        if self._mic and config.sarvam_api_key:
            try:
                self._stt = SarvamSTTProvider(config, self._mic)
                _dbg.debug("STT provider initialized")
            except Exception as e:
                logger.warning("STT provider init failed")
                _dbg.debug("STT init failed: %s", e)
                self._stt = None
        if self._speaker and config.sarvam_api_key:
            try:
                self._tts = SarvamTTSProvider(config, self._speaker)
                _dbg.debug("TTS provider initialized")
            except Exception as e:
                logger.warning("TTS provider init failed")
                _dbg.debug("TTS init failed: %s", e)
                self._tts = None

        # Start hook server for real-time tool narration
        try:
            self._hook_server = HookServer(on_event=self._on_hook_event)
            await self._hook_server.start()
            _dbg.debug("Hook server started")
        except Exception as e:
            _dbg.debug("Hook server start failed: %s", e)
            self._hook_server = None

        # Claude connection — bridge mode or SDK mode
        if self._bridge_socket:
            _dbg.debug("Bridge mode: connecting to %s", self._bridge_socket)
            try:
                self._bridge_client = BridgeClient(
                    socket_path=self._bridge_socket,
                    on_output=self._on_bridge_output,
                    on_exit=self._on_bridge_exit,
                )
                await self._bridge_client.connect()
                _dbg.debug("Bridge client connected OK")
            except Exception as e:
                logger.warning("Bridge connection failed")
                _dbg.debug("Bridge connect failed: %s", e)
                self._bridge_client = None
        else:
            _dbg.debug("SDK mode: creating Claude client")
            try:
                self._claude = FlowClaudeClient(
                    resume_session=self._resume_session,
                    continue_session=self._continue_session,
                    model=config.claude_model,
                    permission_mode=config.claude_permission_mode,
                    can_use_tool=self._handle_tool_permission,
                )
                await self._claude.connect()
                _dbg.debug("Claude client connected OK")
            except Exception as e:
                logger.warning("Claude client connection failed")
                _dbg.debug("Claude connect failed: %s", e)
                self._claude = None

        # Start background workers (only if subsystems are available)
        if self._stt:
            self._run_stt()
            _dbg.debug("STT worker started")
        if self._claude:
            self._run_claude_reader()
            _dbg.debug("Claude reader worker started")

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
        """Process STT event on the main thread.

        Uses a debounce timer on SPEECH_END so that brief pauses in
        speech don't split a single thought into multiple messages.
        When SPEECH_END fires, a timer starts.  If SPEECH_START fires
        within the window the timer is cancelled and accumulation
        continues.  Only when the timer expires is the transcript
        flushed and sent.
        """
        if event.event_type == STTEventType.SPEECH_START:
            # Barge-in: if TTS is playing, start debounce timer to cut it
            if self._tts_playing:
                if self._bargein_handle:
                    self._bargein_handle.cancel()
                loop = asyncio.get_event_loop()
                self._bargein_handle = loop.call_later(
                    self._BARGEIN_DEBOUNCE_SECS,
                    lambda: asyncio.create_task(self._execute_bargein()),
                )
                return

            # If debounce timer is running, speech is continuing after
            # a brief pause — cancel the timer and keep accumulating.
            if self._speech_debounce_handle is not None:
                self._speech_debounce_handle.cancel()
                self._speech_debounce_handle = None
                # Already in LISTENING — don't reset the transcript buffer
                return

            try:
                self._sm.on_speech_start()
            except ValueError as e:
                _dbg.debug("speech_start REJECTED: %s (state=%s)", e, self._sm.state)
                return
            self._transcript_buffer = ""
            self.query_one("#voice-indicator", VoiceIndicator).set_state("listening")

        elif event.event_type == STTEventType.TRANSCRIPT:
            self._transcript_buffer += event.text
            self.query_one("#transcript-bar", TranscriptBar).update_transcript(
                self._transcript_buffer
            )

            # Route voice input to permission dialog if in PERMISSION state
            if self._sm.state == FlowState.PERMISSION and self._permission_future:
                decision = parse_yes_no(self._transcript_buffer)
                if decision is not None:
                    self._transcript_buffer = ""
                    self.query_one("#transcript-bar", TranscriptBar).clear_transcript()
                    if not self._permission_future.done():
                        self._permission_future.set_result(decision)
                    try:
                        self.pop_screen()
                    except Exception:
                        pass
                    return

            # Route voice input to question dialog if in QUESTION state
            if (
                self._sm.state == FlowState.QUESTION
                and self._question_future
                and self._question_options
            ):
                choice = parse_option_choice(self._transcript_buffer, self._question_options)
                if choice is not None:
                    self._transcript_buffer = ""
                    self.query_one("#transcript-bar", TranscriptBar).clear_transcript()
                    if not self._question_future.done():
                        self._question_future.set_result(choice)
                    try:
                        self.pop_screen()
                    except Exception:
                        pass
                    return

            # Sarvam may send transcript after debounce fired (state
            # already SENDING) — flush the late arrival immediately.
            if self._sm.state == FlowState.SENDING:
                self._flush_transcript()

        elif event.event_type == STTEventType.SPEECH_END:
            # Cancel any pending barge-in
            if self._bargein_handle:
                self._bargein_handle.cancel()
                self._bargein_handle = None
            # Don't transition immediately — start debounce timer.
            # This lets brief pauses accumulate into one message.
            if self._speech_debounce_handle is not None:
                self._speech_debounce_handle.cancel()
            loop = asyncio.get_event_loop()
            self._speech_debounce_handle = loop.call_later(
                self._SPEECH_DEBOUNCE_SECS,
                self._debounce_speech_end_fired,
            )

    def _debounce_speech_end_fired(self) -> None:
        """Called when the debounce timer expires — finalize speech end."""
        self._speech_debounce_handle = None
        try:
            self._sm.on_speech_end()
        except ValueError as e:
            _dbg.debug("speech_end REJECTED: %s (state=%s)", e, self._sm.state)
            return
        if self._transcript_buffer.strip():
            self._flush_transcript()

    def _flush_transcript(self) -> None:
        """Send accumulated transcript to Claude."""
        text = self._transcript_buffer.strip()
        self._transcript_buffer = ""
        has_client = self._claude or (self._bridge_client and self._bridge_client.connected)
        _dbg.debug("_flush_transcript: text=%r has_client=%s bridge=%s sdk=%s",
                    text[:50] if text else "", has_client,
                    bool(self._bridge_client and self._bridge_client.connected),
                    bool(self._claude))
        if text and has_client:
            self.query_one("#transcript-bar", TranscriptBar).clear_transcript()
            self.query_one("#voice-indicator", VoiceIndicator).set_state("processing")
            self._send_task = asyncio.create_task(self._send_to_claude(text))

    async def _send_to_claude(self, text: str) -> None:
        """Send text to Claude and transition state."""
        _dbg.debug("_send_to_claude: text=%r bridge=%s sdk=%s state=%s",
                    text[:50], bool(self._bridge_client and self._bridge_client.connected),
                    bool(self._claude), self._sm.state)
        if self._bridge_client and self._bridge_client.connected:
            # Bridge mode — inject text into Claude Code's PTY
            try:
                await self._bridge_client.send_input(text)
                self._bridge_awaiting_response = True
                self._bridge_response_buffer = ""
            except Exception as e:
                _dbg.exception("Bridge send FAILED: %s", e)
                return
            self.query_one("#response-panel", ResponsePanel).add_response(
                "Working...", full_text=f"Sent: {text}",
            )
            try:
                self._sm.on_sent_to_claude()
            except ValueError as e:
                _dbg.debug("sent_to_claude REJECTED: %s (state=%s)", e, self._sm.state)
        elif self._claude:
            # SDK mode
            try:
                await self._claude.send(text)
            except Exception as e:
                _dbg.exception("Claude SDK send FAILED: %s", e)
                return
            self.query_one("#response-panel", ResponsePanel).add_response(
                "Working...", full_text=f"Sent: {text}",
            )
            try:
                self._sm.on_sent_to_claude()
            except ValueError as e:
                _dbg.debug("sent_to_claude REJECTED: %s (state=%s)", e, self._sm.state)
        else:
            _dbg.debug("No client available — cannot send (state=%s)", self._sm.state)
            self.query_one("#response-panel", ResponsePanel).add_response(
                "Not connected", full_text="No Claude client or bridge connected.",
            )

    # -- Claude message handling -----------------------------------------------

    async def _handle_claude_message(self, msg: FlowMessage) -> None:
        """Route incoming Claude messages to the appropriate handlers.

        Collects events silently for post-completion summary instead of
        displaying real-time output. Shows "Working..." indicator.
        """
        if msg.msg_type == FlowMessageType.TEXT_DELTA:
            self._response_buffer += msg.text or ""

        elif msg.msg_type == FlowMessageType.ASSISTANT_MESSAGE:
            response_text = self._response_buffer.strip()
            self._response_buffer = ""
            if response_text:
                self._last_assistant_text = response_text
                # Store raw text for better LLM summaries (no heuristic pre-filtering)
                self._session_events.append(response_text[:2000])

        elif msg.msg_type == FlowMessageType.TOOL_USE:
            # Collect tool usage — don't display
            self._session_events.append(f"Used {msg.tool_name}")
            # Show "Working..." if not already shown
            self.query_one("#voice-indicator", VoiceIndicator).set_state("working")

        elif msg.msg_type == FlowMessageType.RESULT:
            # Drain remaining buffer
            response_text = self._response_buffer.strip()
            self._response_buffer = ""
            if response_text:
                self._session_events.append(response_text[:2000])
                self._last_assistant_text = response_text

            # Generate and display post-completion summary
            if self._session_events or self._last_assistant_text:
                await self._show_session_summary()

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

    async def _show_session_summary(self) -> None:
        """Generate and display a post-completion session summary."""
        fallback = summarize(self._last_assistant_text) if self._last_assistant_text else None
        # Tier 2: LLM summary of the most recent response for natural TTS
        summary = await generate_response_summary(
            self._last_assistant_text,
            fallback=fallback or "Done.",
        )

        panel = self.query_one("#response-panel", ResponsePanel)
        panel.add_response(summary, full_text="\n".join(self._session_events) or summary)

        # Speak the summary
        try:
            self._sm.on_response_ready()
        except ValueError:
            pass
        await self._speak(summary)

        # Reset for next request
        self._session_events = []
        self._last_assistant_text = ""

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

        # Announce permission request via TTS
        asyncio.create_task(
            self._speak_without_state_change(f"Claude wants to use {tool_name}. Say yes or no.")
        )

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
        """Speak text via TTS with barge-in support (mic stays open)."""
        if self._tts is None or self._muted:
            # No TTS available or muted — skip speaking, but still transition
            if self._sm.state == FlowState.SPEAKING:
                self._sm.on_speaking_done()
            return

        self.query_one("#voice-indicator", VoiceIndicator).set_state("speaking")
        self._tts_playing = True
        try:
            await self._tts.speak(text)
        except Exception as e:
            _dbg.debug("TTS failed: %s", e)
        finally:
            self._tts_playing = False

        if self._sm.state == FlowState.SPEAKING:
            self._sm.on_speaking_done()
        self.query_one("#voice-indicator", VoiceIndicator).set_state("idle")

    async def _speak_without_state_change(self, text: str) -> None:
        """Speak text without changing state machine (for announcements during dialogs)."""
        if not self._tts or self._muted:
            return
        self._tts_playing = True
        try:
            await self._tts.speak(text)
        except Exception as e:
            _dbg.debug("TTS announcement failed: %s", e)
        finally:
            self._tts_playing = False

    async def _execute_bargein(self) -> None:
        """Cut TTS playback when user interrupts."""
        _dbg.debug("Barge-in: cutting TTS playback")
        self._bargein_handle = None
        if self._tts:
            await self._tts.stop()
        self._tts_playing = False

    # -- Hook event handling ---------------------------------------------------

    def _on_hook_event(self, event: HookEvent) -> None:
        """Handle incoming hook events for TTS narration (Tier 1 instant feedback)."""
        if event.event == "pre_tool_use":
            tool = event.tool
            filename = _os.path.basename(event.file) if event.file else None
            if tool in ("Edit", "Write") and filename:
                self.call_later(self._speak_tool_action, f"Editing {filename}")
            elif tool == "Read" and filename:
                self.call_later(self._speak_tool_action, f"Reading {filename}")
            elif tool == "Bash":
                self.call_later(self._speak_tool_action, "Running command")

            # In bridge mode, hooks are the signal for permission state.
            # Pause response accumulation during tool use.
            if self._bridge_client and self._bridge_awaiting_response:
                if self._bridge_response_handle:
                    self._bridge_response_handle.cancel()
                    self._bridge_response_handle = None

        elif event.event == "post_tool_use":
            tool = event.tool
            filename = _os.path.basename(event.file) if event.file else None
            if tool in ("Edit", "Write") and filename:
                self._session_events.append(f"Edited {filename}")

            # In bridge mode, restart the response timer after tool completes
            if self._bridge_client and self._bridge_awaiting_response:
                loop = asyncio.get_event_loop()
                self._bridge_response_handle = loop.call_later(
                    self._BRIDGE_RESPONSE_SECS,
                    lambda: asyncio.create_task(self._bridge_response_complete()),
                )

    def _speak_tool_action(self, text: str) -> None:
        """Speak a short tool action (Tier 1 instant feedback)."""
        if self._sm.state in (FlowState.PROCESSING, FlowState.IDLE):
            asyncio.create_task(self._speak_without_state_change(text))

    # -- Bridge output handling ------------------------------------------------

    def _on_bridge_output(self, raw: str) -> None:
        """Handle raw PTY output from bridge (called from BridgeClient reader)."""
        _dbg.debug("_on_bridge_output: len=%d awaiting=%s", len(raw), self._bridge_awaiting_response)
        if not self._bridge_awaiting_response:
            return
        clean = BridgeClient.strip_ansi(raw)
        if not clean.strip():
            return
        self._bridge_response_buffer += clean

        # Show processing indicator
        self.call_later(
            lambda: self.query_one("#voice-indicator", VoiceIndicator).set_state("working")
        )

        # Reset completion timer — fires when output is quiet for N seconds
        if self._bridge_response_handle:
            self._bridge_response_handle.cancel()
        loop = asyncio.get_event_loop()
        self._bridge_response_handle = loop.call_later(
            self._BRIDGE_RESPONSE_SECS,
            lambda: asyncio.create_task(self._bridge_response_complete()),
        )

    async def _bridge_response_complete(self) -> None:
        """Called when bridge output has been quiet — response is done."""
        self._bridge_response_handle = None
        self._bridge_awaiting_response = False
        text = self._bridge_response_buffer.strip()
        self._bridge_response_buffer = ""
        if not text:
            return

        self._last_assistant_text = text
        self._session_events.append(text[:2000])
        await self._show_session_summary()

    def _on_bridge_exit(self, code: int) -> None:
        """Handle Claude Code process exit from bridge."""
        _dbg.debug("Bridge exit: code=%d", code)
        self.call_later(
            lambda: self.query_one("#status-bar", FlowStatusBar).update_state("DISCONNECTED")
        )

    # -- Keyboard input --------------------------------------------------------

    async def on_input_bar_submitted(self, event: InputBar.Submitted) -> None:
        """Handle keyboard input submission from InputBar."""
        state = self._sm.state
        _dbg.debug("InputBar submitted: text=%r state=%s", event.text[:50], state)

        if state == FlowState.IDLE:
            try:
                self._sm.on_keyboard_focus()
                self._sm.on_keyboard_submit()
            except ValueError as e:
                _dbg.debug("Keyboard transition REJECTED: %s", e)
                return
            await self._send_to_claude(event.text)

        elif state == FlowState.PERMISSION:
            # In bridge mode, send y/n directly to Claude Code's PTY
            if self._bridge_client and self._bridge_client.connected:
                text_lower = event.text.lower().strip()
                if text_lower in ("y", "yes", "allow"):
                    asyncio.create_task(self._bridge_client.send_key("y"))
                elif text_lower in ("n", "no", "deny"):
                    asyncio.create_task(self._bridge_client.send_key("n"))
                return

            # SDK mode: resolve the permission future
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
        indicator.set_state("muted" if self._muted else "idle")
        self.query_one("#status-bar", FlowStatusBar).update_state(
            "MUTED" if self._muted else self._sm.state.value.upper()
        )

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
        # Reset state machine to IDLE so new session starts clean
        self._sm.reset()
        # Reset session event buffers
        self._session_events = []
        self._last_assistant_text = ""
        self._bridge_awaiting_response = False
        self._bridge_response_buffer = ""
        # Stop hook server
        if self._hook_server:
            await self._hook_server.stop()
            self._hook_server = None
        # Cancel pending barge-in timer
        if self._bargein_handle is not None:
            self._bargein_handle.cancel()
            self._bargein_handle = None
        # Cancel pending speech debounce timer
        if self._speech_debounce_handle is not None:
            self._speech_debounce_handle.cancel()
            self._speech_debounce_handle = None
        # Cancel pending bridge response timer
        if self._bridge_response_handle is not None:
            self._bridge_response_handle.cancel()
            self._bridge_response_handle = None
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
        if self._bridge_client:
            await self._bridge_client.disconnect()
            self._bridge_client = None
        if self._claude:
            try:
                await self._claude.disconnect()
            except Exception:
                pass
            self._claude = None

    async def on_unmount(self) -> None:
        """Clean up resources on exit."""
        await self._cleanup_session()
