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
from flow.ws_client import FlowBridgeClient
from flow.discovery import RunningBridge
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
from flow.voice_intent import parse_yes_no, _ORDINALS, _ORDINAL_RE, _NUMBER_RE

from claude_agent_sdk.types import (
    PermissionResult,
    PermissionResultAllow,
    PermissionResultDeny,
    ToolPermissionContext,
)

logger = logging.getLogger(__name__)

# Debug logger for tracking bridge issues — writes to ~/.flow-debug.log
import os as _os
_debug_handler = logging.FileHandler(_os.path.expanduser("~/.flow-debug.log"), mode="w")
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
        bridge: RunningBridge | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._config = config or Config()
        self._resume_session = resume_session
        self._continue_session = continue_session
        self._show_session_picker = show_session_picker
        self._bridge: RunningBridge | None = bridge
        self._bridge_client: FlowBridgeClient | None = None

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

        # Speech-end debounce — waits before flushing so brief pauses
        # don't split one thought into multiple messages.
        self._speech_debounce_handle: asyncio.TimerHandle | None = None
        self._SPEECH_DEBOUNCE_SECS: float = 1.5

        # Permission flow — bridges async SDK callback with PermissionScreen
        self._permission_future: asyncio.Future[bool] | None = None

        # Bridge output debounce — coalesces small fragments into larger chunks
        self._bridge_flush_handle: asyncio.TimerHandle | None = None
        self._BRIDGE_FLUSH_SECS: float = 0.5
        self._last_response_text: str = ""

        # Bridge prompt detection state
        self._bridge_prompt_type: str | None = None  # "permission", "question", or None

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
        session_id, continue_flag, bridge_info = result
        if bridge_info == "new_bridge":
            # User wants to start a new bridge — for now treat as new session
            pass
        elif isinstance(bridge_info, RunningBridge):
            self._bridge = bridge_info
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
        _dbg.debug("_start_session() called, bridge=%s", self._bridge)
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

        # Client — either bridge mode or SDK mode
        if self._bridge:
            _dbg.debug("Bridge mode: connecting to %s", self._bridge.ws_url)
            try:
                self._bridge_client = FlowBridgeClient(self._bridge.ws_url)
                await self._bridge_client.connect()
                _dbg.debug("Bridge client connected OK")
                try:
                    self._sm.on_attach_session()
                    _dbg.debug("State machine: attach_session -> %s", self._sm.state)
                except ValueError as e:
                    _dbg.debug("attach_session failed: %s (state=%s)", e, self._sm.state)
            except Exception as e:
                logger.warning("Bridge client connection failed")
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
        if self._bridge_client:
            self._run_bridge_reader()
            _dbg.debug("Bridge reader worker started")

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
        _dbg.debug("Claude reader loop started")
        try:
            msg_count = 0
            async for msg in self._claude.read_messages():
                msg_count += 1
                _dbg.debug(
                    "Claude msg #%d: type=%s text=%r tool=%s",
                    msg_count,
                    msg.msg_type,
                    (msg.text or "")[:60],
                    msg.tool_name,
                )
                await self._handle_claude_message(msg)
            _dbg.debug("Claude reader loop ended normally after %d messages", msg_count)
        except Exception:
            logger.exception("Claude reader error")
            _dbg.exception("Claude reader error")

    @work(thread=False, exclusive=True, group="bridge")
    async def _run_bridge_reader(self) -> None:
        """Read bridge messages in background.

        Bridge mode receives raw terminal output (ANSI escape sequences),
        not structured SDK messages. We strip ANSI codes and display
        meaningful text chunks in the response panel.
        """
        if self._bridge_client is None:
            return
        _dbg.debug("Bridge reader loop started")
        try:
            msg_count = 0
            async for msg in self._bridge_client.read_messages():
                msg_count += 1
                # Only log non-TEXT_DELTA or every 50th TEXT_DELTA to reduce noise
                if msg.msg_type != FlowMessageType.TEXT_DELTA or msg_count % 50 == 0:
                    _dbg.debug(
                        "Bridge msg #%d: type=%s text=%r",
                        msg_count,
                        msg.msg_type,
                        (msg.text or "")[:60],
                    )
                await self._handle_bridge_message(msg)
        except Exception:
            logger.exception("Bridge reader error")
            _dbg.exception("Bridge reader error")

    # Comprehensive ANSI escape sequence pattern
    _ANSI_RE = __import__("re").compile(
        r"\x1b"
        r"(?:"
        r"\[[^@-~]*[@-~]"        # CSI: ESC [ (params) final_byte
        r"|\][^\x07]*\x07"       # OSC: ESC ] ... BEL
        r"|\][^\x1b]*\x1b\\"     # OSC: ESC ] ... ST
        r"|[()][0-9A-Za-z]"      # Charset: ESC ( or ) designator
        r"|[a-zA-Z]"             # Two-char: ESC letter
        r"|[=>]"                 # Keypad modes
        r")"
    )

    # TUI noise patterns to filter out
    _NOISE_RE = __import__("re").compile(
        r"^[\s─━│┌┐└┘├┤┬┴┼╭╮╰╯═║✻✳✶✢✦✧·•◆◇▶▷△▽○●\|]*$"  # box/spinner chars only
    )

    # Bridge prompt detection patterns (applied to ANSI-stripped text)
    _BRIDGE_PERMISSION_RE = __import__("re").compile(
        r"\u276f\s*(Yes|Allow)", __import__("re").IGNORECASE,
    )
    _BRIDGE_OPTION_RE = __import__("re").compile(
        r"\u276f\s*\S+",  # ❯ followed by option text
    )

    async def _handle_bridge_message(self, msg: FlowMessage) -> None:
        """Handle messages from bridge mode (raw terminal output).

        Strips ANSI escape sequences and filters out TUI chrome (spinners,
        dividers, cursor positioning, status bar) to show only meaningful
        Claude responses.
        """
        if msg.msg_type == FlowMessageType.TEXT_DELTA:
            raw = msg.text or ""
            if not raw.strip():
                return

            # Strip ALL ANSI escape sequences
            clean = self._ANSI_RE.sub("", raw)
            clean = clean.replace("\r", "")

            # Extract meaningful lines, filtering out TUI noise
            lines = clean.split("\n")
            meaningful = []
            for line in lines:
                s = line.strip()
                if not s:
                    continue
                # Strip leading box-drawing characters
                s = s.lstrip("\u2502\u251c\u2524\u250c\u2510\u2514\u2518\u2500\u2501\u2550\u2551|")
                s = s.strip()
                # Skip TUI chrome
                if self._NOISE_RE.match(s):
                    continue
                if len(s) <= 2:
                    continue  # Single chars (cursor artifacts)
                # Skip known status/UI text
                if any(noise in s for noise in (
                    "ctrl+g to edit",
                    "esc to interrupt",
                    "? for shortcuts",
                    "MCP server needs auth",
                    "for shortcuts",
                    "Tempering",
                    "Thinking",
                    "Running",
                    "Writing",
                    "Reading",
                    "Searching",
                    "Compiling",
                    "Installing",
                )):
                    continue
                meaningful.append(s)

            if not meaningful:
                return

            text = "\n".join(meaningful)
            _dbg.debug("Bridge meaningful: %r", text[:100])

            # Detect interactive prompts and show styled indicators
            if self._BRIDGE_PERMISSION_RE.search(text):
                if self._bridge_prompt_type != "permission":
                    self._bridge_prompt_type = "permission"
                    panel = self.query_one("#response-panel", ResponsePanel)
                    panel.add_response(
                        "Permission requested \u2014 say 'yes' or 'no'",
                        full_text=text,
                    )
                return  # Suppress raw prompt text

            if self._BRIDGE_OPTION_RE.search(text) and any(
                c.isdigit() for c in text
            ):
                if self._bridge_prompt_type != "question":
                    self._bridge_prompt_type = "question"
                    # Extract option lines for display
                    option_lines = [
                        l for l in meaningful if any(c.isdigit() for c in l)
                    ]
                    display = "Choose an option \u2014 say 'first', 'second', or a number"
                    if option_lines:
                        display += "\n" + "\n".join(
                            f"  {l.replace(chr(0x276f), '>').strip()}"
                            for l in option_lines[:10]
                        )
                    panel = self.query_one("#response-panel", ResponsePanel)
                    panel.add_response(display, full_text=text)
                return  # Suppress raw prompt text

            # Clear prompt state when normal text arrives
            if self._bridge_prompt_type is not None:
                self._bridge_prompt_type = None

            # Accumulate into buffer — flush via debounce timer
            self._response_buffer += text + "\n"
            if len(self._response_buffer) > 1000:
                # Large buffer — flush immediately
                self._flush_bridge_buffer()
            else:
                # Reset debounce timer
                if self._bridge_flush_handle is not None:
                    self._bridge_flush_handle.cancel()
                loop = asyncio.get_event_loop()
                self._bridge_flush_handle = loop.call_later(
                    self._BRIDGE_FLUSH_SECS,
                    self._flush_bridge_buffer,
                )

        elif msg.msg_type == FlowMessageType.SYSTEM:
            if msg.session_id:
                self.query_one("#status-bar", FlowStatusBar).update_session(
                    msg.session_id,
                )
            # Session successor — notify user
            if msg.text == "session_successor":
                panel = self.query_one("#response-panel", ResponsePanel)
                panel.add_response("Session continued", full_text="Session continued")

        elif msg.msg_type == FlowMessageType.RESULT:
            # Session ended — flush buffer
            text = self._response_buffer.strip()
            self._response_buffer = ""
            if text:
                panel = self.query_one("#response-panel", ResponsePanel)
                panel.add_response(
                    text[:200] + ("..." if len(text) > 200 else ""),
                    full_text=text,
                )

    def _flush_bridge_buffer(self) -> None:
        """Flush accumulated bridge output to the ResponsePanel."""
        self._bridge_flush_handle = None
        buffered = self._response_buffer.strip()
        self._response_buffer = ""
        if not buffered:
            return
        # Deduplicate — skip if identical to last entry
        if buffered == self._last_response_text:
            return
        self._last_response_text = buffered
        panel = self.query_one("#response-panel", ResponsePanel)
        panel.add_response(
            buffered[:200] + ("..." if len(buffered) > 200 else ""),
            full_text=buffered,
        )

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
        _dbg.debug(
            "STT event: %s text=%r state=%s debounce=%s",
            event.event_type, (event.text or "")[:50], self._sm.state,
            self._speech_debounce_handle is not None,
        )
        if event.event_type == STTEventType.SPEECH_START:
            # If debounce timer is running, speech is continuing after
            # a brief pause — cancel the timer and keep accumulating.
            if self._speech_debounce_handle is not None:
                self._speech_debounce_handle.cancel()
                self._speech_debounce_handle = None
                _dbg.debug(
                    "Debounce cancelled — speech continued, buffer=%r",
                    self._transcript_buffer[:80],
                )
                # Already in LISTENING — don't reset the transcript buffer
                return

            try:
                self._sm.on_speech_start()
                _dbg.debug("speech_start OK -> %s", self._sm.state)
            except ValueError as e:
                _dbg.debug("speech_start REJECTED: %s (state=%s)", e, self._sm.state)
                return
            self._transcript_buffer = ""
            self.query_one("#voice-indicator", VoiceIndicator).set_state("listening")

        elif event.event_type == STTEventType.TRANSCRIPT:
            self._transcript_buffer += event.text
            _dbg.debug("Transcript buffer: %r", self._transcript_buffer[:80])
            self.query_one("#transcript-bar", TranscriptBar).update_transcript(
                self._transcript_buffer
            )
            # Sarvam may send transcript after debounce fired (state
            # already SENDING) — flush the late arrival immediately.
            if self._sm.state == FlowState.SENDING:
                _dbg.debug("Late transcript in SENDING state — flushing")
                self._flush_transcript()

        elif event.event_type == STTEventType.SPEECH_END:
            # Don't transition immediately — start debounce timer.
            # This lets brief pauses accumulate into one message.
            if self._speech_debounce_handle is not None:
                self._speech_debounce_handle.cancel()
            loop = asyncio.get_event_loop()
            self._speech_debounce_handle = loop.call_later(
                self._SPEECH_DEBOUNCE_SECS,
                self._debounce_speech_end_fired,
            )
            _dbg.debug(
                "Debounce started (%.1fs) buffer=%r",
                self._SPEECH_DEBOUNCE_SECS, self._transcript_buffer[:80],
            )

    def _debounce_speech_end_fired(self) -> None:
        """Called when the debounce timer expires — finalize speech end."""
        self._speech_debounce_handle = None
        _dbg.debug(
            "Debounce expired — finalizing speech_end, buffer=%r state=%s",
            self._transcript_buffer[:80], self._sm.state,
        )
        try:
            self._sm.on_speech_end()
            _dbg.debug("speech_end OK -> %s", self._sm.state)
        except ValueError as e:
            _dbg.debug("speech_end REJECTED: %s (state=%s)", e, self._sm.state)
            return
        if self._transcript_buffer.strip():
            self._flush_transcript()
        else:
            _dbg.debug("speech_end with empty transcript — skipping flush")

    def _flush_transcript(self) -> None:
        """Send accumulated transcript to Claude."""
        text = self._transcript_buffer.strip()
        self._transcript_buffer = ""
        _dbg.debug(
            "_flush_transcript: text=%r bridge=%s claude=%s state=%s",
            text[:50] if text else "", bool(self._bridge_client), bool(self._claude), self._sm.state,
        )
        if text and (self._claude or self._bridge_client):
            self.query_one("#transcript-bar", TranscriptBar).clear_transcript()
            self.query_one("#voice-indicator", VoiceIndicator).set_state("processing")
            self._send_task = asyncio.create_task(self._send_to_claude(text))
            _dbg.debug("Created send task for: %r", text[:50])

    def _parse_bridge_command(self, text: str) -> Optional[str]:
        """Parse voice input as a bridge interactive command.

        Short phrases (<=3 words) matching yes/no or ordinal/number
        patterns are converted to pty keystrokes.  Longer text is
        sent as normal input.

        Returns keystroke string to send, or None for normal input.
        """
        words = text.split()
        if len(words) > 3:
            return None  # Too long for a command

        # Yes/No → "y" or "n" (permission prompts)
        intent = parse_yes_no(text)
        if intent is not None:
            return "y" if intent else "n"

        # Ordinals → arrow key navigation + Enter (option selection)
        text_lower = text.lower()
        ordinal_match = _ORDINAL_RE.search(text_lower)
        if ordinal_match:
            index = _ORDINALS[ordinal_match.group(0).lower()]
            # index is 1-based; need (index-1) Down arrows + Enter
            return "\x1b[B" * (index - 1) + "\r"

        # Bare numbers → same as ordinals
        number_match = _NUMBER_RE.search(text)
        if number_match:
            index = int(number_match.group(1))
            if 1 <= index <= 10:
                return "\x1b[B" * (index - 1) + "\r"

        return None

    async def _send_to_claude(self, text: str) -> None:
        """Send text to Claude and transition state."""
        _dbg.debug(
            "_send_to_claude: text=%r bridge=%s claude=%s state=%s",
            text[:50], bool(self._bridge_client), bool(self._claude), self._sm.state,
        )
        if self._bridge_client:
            # Bridge mode: check for short interactive commands first
            command = self._parse_bridge_command(text)
            if command:
                try:
                    await self._bridge_client.send_keys(command)
                    _dbg.debug("Bridge send_keys completed OK for command=%r", text)
                except Exception as e:
                    _dbg.exception("Bridge send_keys FAILED: %s", e)
                    return
                self.query_one("#response-panel", ResponsePanel).add_response(
                    f"\u2192 {text}", full_text=f"Voice command: {text}",
                )
            else:
                try:
                    await self._bridge_client.send(text)
                    _dbg.debug("Bridge send completed OK")
                except Exception as e:
                    _dbg.exception("Bridge send FAILED: %s", e)
                    return
                self.query_one("#response-panel", ResponsePanel).add_response(
                    f"> {text}", full_text=f"Sent: {text}",
                )
            try:
                self._sm.on_bridge_sent()
                _dbg.debug("bridge_sent OK -> %s", self._sm.state)
            except ValueError as e:
                _dbg.debug("bridge_sent REJECTED: %s (state=%s)", e, self._sm.state)
        elif self._claude:
            try:
                await self._claude.send(text)
                _dbg.debug("Claude SDK send completed OK")
            except Exception as e:
                _dbg.exception("Claude SDK send FAILED: %s", e)
                return
            try:
                self._sm.on_sent_to_claude()
                _dbg.debug("sent_to_claude OK -> %s", self._sm.state)
            except ValueError as e:
                _dbg.debug("sent_to_claude REJECTED: %s (state=%s)", e, self._sm.state)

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
        _dbg.debug("InputBar submitted: text=%r state=%s", event.text[:50], state)

        if state in (FlowState.IDLE, FlowState.OBSERVING):
            try:
                self._sm.on_keyboard_focus()
                self._sm.on_keyboard_submit()
                _dbg.debug("Keyboard transitions OK -> %s", self._sm.state)
            except ValueError as e:
                _dbg.debug("Keyboard transition REJECTED: %s", e)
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
        _dbg.debug("STATE TRANSITION: %s -> %s", old.name, new.name)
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
        """Release all session resources (safe to call multiple times).

        Note: Does NOT clear self._bridge (the bridge config/target),
        only self._bridge_client (the active connection). The bridge
        config is needed for reconnection in _start_session.
        """
        # Cancel pending speech debounce timer
        if self._speech_debounce_handle is not None:
            self._speech_debounce_handle.cancel()
            self._speech_debounce_handle = None
        if self._bridge_flush_handle is not None:
            self._bridge_flush_handle.cancel()
            self._bridge_flush_handle = None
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
            try:
                await self._bridge_client.disconnect()
            except Exception:
                pass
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
