"""Main conversation loop orchestrating voice dialog with Claude Code."""

import argparse
import asyncio
import json
import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path

from flow.audio import MicCapture, Speaker
from flow.claude_bridge import (
    ClaudeBridge,
    ClaudeMessage,
    ClaudeMessageType,
    build_option_selection,
    build_tool_approval,
    build_user_message,
)
from flow.config import Config
from flow.state_machine import FlowState, StateMachine
from flow.stt import STTEvent, STTEventType, STTStream
from flow.summarizer import summarize
from flow.tts import TTSStream
from flow.voice_intent import parse_option_choice, parse_yes_no

logger = logging.getLogger(__name__)


class Flow:
    """Orchestrates the voice conversation loop between user and Claude Code.

    Ties together microphone capture, speech-to-text, the Claude Code bridge,
    text-to-speech, and a state machine that governs valid transitions.
    """

    def __init__(
        self,
        config: Config,
        resume_session: str | None = None,
        continue_session: bool = False,
    ) -> None:
        self._config = config

        # State machine
        self._sm = StateMachine(on_transition=self._on_transition)

        # Audio I/O
        self._mic = MicCapture(sample_rate=config.sample_rate)
        self._speaker = Speaker(sample_rate=config.sample_rate)

        # STT / TTS
        self._stt = STTStream(config, self._mic)
        self._tts = TTSStream(config, self._speaker)

        # Claude Code bridge
        self._bridge = ClaudeBridge(
            resume_session=resume_session,
            continue_session=continue_session,
        )

        # Accumulated transcript from current utterance
        self._transcript_buffer: str = ""

        # Accumulated response text from Claude (text deltas)
        self._response_buffer: str = ""

        # Permission / question context for routing answers
        self._pending_tool_use_id: str | None = None
        self._pending_question_id: str | None = None
        self._pending_options: list[dict] | None = None

        # Queue for decoupling sync STT callbacks from async handling
        self._stt_queue: asyncio.Queue[str] = asyncio.Queue()

        # Lock to serialize state-mutating operations
        self._state_lock = asyncio.Lock()

    # -- State machine callback -----------------------------------------------

    def _on_transition(self, old: FlowState, new: FlowState) -> None:
        print(f"  [state] {old.name} -> {new.name}")
        logger.debug("State: %s -> %s", old.name, new.name)

    # -- Public entry point ---------------------------------------------------

    async def run(self) -> None:
        """Start all components and run the conversation loop."""
        # Start audio devices
        self._mic.start()
        self._speaker.start()

        # Start Claude Code subprocess
        await self._bridge.start()

        print("Flow: Listening. Speak to begin.")

        # Launch STT loop, STT queue processor, and Claude reader as concurrent tasks
        stt_task = asyncio.create_task(self._run_stt())
        stt_queue_task = asyncio.create_task(self._process_stt_queue())
        claude_task = asyncio.create_task(self._process_claude_output())

        try:
            await asyncio.gather(stt_task, stt_queue_task, claude_task)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            await self._shutdown()

    # -- STT event loop -------------------------------------------------------

    async def _run_stt(self) -> None:
        """Start the STT stream and dispatch events."""
        await self._stt.start(on_event=self._handle_stt_event)

    def _handle_stt_event(self, event: STTEvent) -> None:
        """Handle a single STT event from the Sarvam stream."""
        if event.event_type != STTEventType.UNKNOWN:
            print(f"  [stt] {event.event_type.value}: {event.text!r}")
        if event.event_type == STTEventType.SPEECH_START:
            try:
                self._sm.on_speech_start()
                self._transcript_buffer = ""
            except ValueError:
                logger.debug(
                    "Ignoring speech_start in state %s", self._sm.state.name
                )

        elif event.event_type == STTEventType.TRANSCRIPT:
            self._transcript_buffer += event.text

            # Sarvam sends transcript AFTER speech_end, so if we're
            # already in SENDING state, flush the buffer now.
            if self._sm.state == FlowState.SENDING:
                self._flush_transcript()

        elif event.event_type == STTEventType.SPEECH_END:
            try:
                self._sm.on_speech_end()
            except ValueError:
                logger.debug(
                    "Ignoring speech_end in state %s", self._sm.state.name
                )
                return

            # If transcript already arrived before speech_end, flush now.
            # Otherwise transcript handler above will flush when it arrives.
            if self._transcript_buffer.strip():
                self._flush_transcript()

    def _flush_transcript(self) -> None:
        """Send accumulated transcript to the processing queue."""
        text = self._transcript_buffer.strip()
        self._transcript_buffer = ""
        if text:
            print(f"You: {text}")
            self._stt_queue.put_nowait(text)

    async def _process_stt_queue(self) -> None:
        """Process transcripts from the STT event queue."""
        while True:
            text = await self._stt_queue.get()
            try:
                await self._handle_transcript(text)
            except Exception:
                logger.exception("Error handling transcript: %s", text)

    # -- Transcript routing ---------------------------------------------------

    async def _handle_transcript(self, text: str) -> None:
        """Route a transcript to the appropriate handler based on state."""
        async with self._state_lock:
            state = self._sm.state

            if state == FlowState.SENDING:
                # Normal user message to Claude
                await self._bridge.send(build_user_message(text))
                try:
                    self._sm.on_sent_to_claude()
                except ValueError:
                    logger.debug(
                        "Ignoring sent_to_claude in state %s",
                        self._sm.state.name,
                    )

            elif state == FlowState.PERMISSION:
                # User answering a permission request
                approved = parse_yes_no(text)
                if approved is None:
                    await self._speak("Sorry, I didn't catch that. Yes or no?")
                    return
                tool_use_id = self._pending_tool_use_id or ""
                await self._bridge.send(
                    build_tool_approval(tool_use_id, approved)
                )
                try:
                    self._sm.on_user_answered()
                except ValueError:
                    logger.debug(
                        "Ignoring user_answered in state %s",
                        self._sm.state.name,
                    )

            elif state == FlowState.QUESTION:
                # User answering a question / selecting an option
                options = self._pending_options or []
                choice = parse_option_choice(text, options)
                if choice is None:
                    await self._speak(
                        "Sorry, I didn't understand your selection. "
                        "Please try again."
                    )
                    return
                question_id = self._pending_question_id or ""
                await self._bridge.send(
                    build_option_selection(question_id, [choice])
                )
                try:
                    self._sm.on_user_answered()
                except ValueError:
                    logger.debug(
                        "Ignoring user_answered in state %s",
                        self._sm.state.name,
                    )

            else:
                logger.debug(
                    "Transcript received in unexpected state %s, ignoring",
                    state.name,
                )

    # -- Claude output reader -------------------------------------------------

    async def _process_claude_output(self) -> None:
        """Read messages from Claude Code and handle each type."""
        async for msg in self._bridge.read_messages():
            if msg.msg_type != ClaudeMessageType.UNKNOWN:
                print(f"  [claude] {msg.msg_type.value}: {(msg.text or '')[:80]!r}")
            async with self._state_lock:
                if msg.msg_type == ClaudeMessageType.TEXT_DELTA:
                    self._response_buffer += msg.text or ""

                elif msg.msg_type == ClaudeMessageType.PERMISSION_REQUEST:
                    try:
                        self._sm.on_permission_request()
                    except ValueError:
                        logger.debug(
                            "Ignoring permission_request in state %s",
                            self._sm.state.name,
                        )
                        continue

                    self._pending_tool_use_id = msg.tool_use_id
                    tool_name = msg.tool_name or "a tool"
                    prompt = (
                        f"Claude wants to use {tool_name}. Allow? Yes or no."
                    )
                    await self._speak(prompt)

                elif msg.msg_type == ClaudeMessageType.QUESTION:
                    try:
                        self._sm.on_question()
                    except ValueError:
                        logger.debug(
                            "Ignoring question in state %s",
                            self._sm.state.name,
                        )
                        continue

                    self._pending_question_id = msg.question_id
                    # Build options list for voice_intent parsing
                    options_raw = msg.options or []
                    self._pending_options = [
                        {"label": opt} if isinstance(opt, str) else opt
                        for opt in options_raw
                    ]

                    question_text = (
                        msg.question_text or "Claude has a question."
                    )
                    # Build spoken prompt with numbered options
                    parts = [question_text]
                    for i, opt in enumerate(self._pending_options, 1):
                        label = (
                            opt.get("label", opt)
                            if isinstance(opt, dict)
                            else str(opt)
                        )
                        parts.append(f"Option {i}: {label}.")
                    await self._speak(" ".join(parts))

                elif msg.msg_type in (
                    ClaudeMessageType.ASSISTANT_MESSAGE,
                    ClaudeMessageType.RESULT,
                ):
                    # Summarize accumulated response and speak it
                    response_text = self._response_buffer.strip()
                    self._response_buffer = ""

                    if response_text:
                        spoken = summarize(response_text)
                        if spoken:
                            try:
                                self._sm.on_response_ready()
                            except ValueError:
                                logger.debug(
                                    "Ignoring response_ready in state %s",
                                    self._sm.state.name,
                                )
                            await self._speak(spoken)

    # -- TTS with mic management ----------------------------------------------

    async def _speak(self, text: str) -> None:
        """Speak text via TTS, pausing the mic to prevent feedback."""
        print(f"  [tts] Speaking: {text[:100]!r}")
        print(f"Flow: {text}")

        self._mic.pause()
        try:
            await self._tts.speak(text)
        finally:
            # Wait before resuming mic to avoid picking up tail-end audio
            await asyncio.sleep(self._config.feedback_delay_ms / 1000.0)
            self._mic.resume()

        # Transition back to IDLE only if we were in SPEAKING state
        if self._sm.state == FlowState.SPEAKING:
            self._sm.on_speaking_done()

    # -- Shutdown -------------------------------------------------------------

    async def _shutdown(self) -> None:
        """Stop all components gracefully."""
        self._stt.stop()
        self._mic.stop()
        self._speaker.stop()
        await self._bridge.stop()


def _find_sessions() -> list[dict]:
    """Find recent Claude Code sessions for the current directory."""
    cwd = os.getcwd().replace("/", "-")
    # Claude stores sessions under ~/.claude/projects/<encoded-path>/
    sessions_dir = Path.home() / ".claude" / "projects" / cwd
    if not sessions_dir.exists():
        return []

    sessions = []
    for f in sorted(sessions_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True):
        session_id = f.stem
        mtime = datetime.fromtimestamp(f.stat().st_mtime)
        age_mins = int((datetime.now() - mtime).total_seconds() / 60)

        # Read first user message as summary
        summary = ""
        try:
            with open(f) as fh:
                for line in fh:
                    try:
                        entry = json.loads(line)
                        if entry.get("type") == "human":
                            msg = entry.get("message", {})
                            if isinstance(msg, dict):
                                content = msg.get("content", "")
                                if isinstance(content, list):
                                    for block in content:
                                        if isinstance(block, dict) and block.get("type") == "text":
                                            summary = block.get("text", "")[:60]
                                            break
                                elif isinstance(content, str):
                                    summary = content[:60]
                            if summary:
                                break
                    except json.JSONDecodeError:
                        continue
        except OSError:
            pass

        sessions.append({
            "id": session_id,
            "summary": summary or "(no summary)",
            "age_mins": age_mins,
            "mtime": mtime,
        })

    return sessions[:10]  # Last 10 sessions


def _select_session() -> tuple[str | None, bool]:
    """Interactive session picker. Returns (session_id, continue_flag)."""
    sessions = _find_sessions()

    print("\nClaude Code Sessions:")
    print(f"  1. [New session]")
    if sessions:
        print(f"  2. [Continue most recent]")
        for i, s in enumerate(sessions, 3):
            age = f"{s['age_mins']}m ago" if s['age_mins'] < 60 else f"{s['age_mins'] // 60}h ago"
            print(f"  {i}. {s['id'][:8]}.. — {s['summary']} ({age})")

    choice = input("\nSelect session: ").strip()

    if not choice or choice == "1":
        return None, False
    if choice == "2" and sessions:
        return None, True  # --continue
    try:
        idx = int(choice) - 3
        if 0 <= idx < len(sessions):
            return sessions[idx]["id"], False
    except ValueError:
        pass

    print("Invalid choice, starting new session.")
    return None, False


def cli() -> None:
    """Command-line entry point for Flow."""
    parser = argparse.ArgumentParser(
        description="Flow: Voice interface for Claude Code"
    )
    parser.add_argument(
        "--language",
        type=str,
        default=None,
        help="Language code for STT/TTS (e.g. en-IN, hi-IN)",
    )
    parser.add_argument(
        "--speaker",
        type=str,
        default=None,
        help="TTS speaker voice name (e.g. shubh, meera)",
    )
    parser.add_argument(
        "--resume",
        type=str,
        default=None,
        metavar="SESSION_ID",
        help="Resume a specific Claude Code session by ID",
    )
    parser.add_argument(
        "--continue",
        dest="continue_session",
        action="store_true",
        help="Continue the most recent Claude Code session",
    )
    parser.add_argument(
        "--new",
        action="store_true",
        help="Start a new session without prompting",
    )
    args = parser.parse_args()

    config = Config.from_env()

    if args.language:
        config.language_code = args.language
    if args.speaker:
        config.tts_speaker = args.speaker

    # Determine session mode
    resume_session = args.resume
    continue_session = args.continue_session

    if not resume_session and not continue_session and not args.new:
        # Interactive session picker
        resume_session, continue_session = _select_session()

    if resume_session:
        print(f"Resuming session: {resume_session[:8]}...")
    elif continue_session:
        print("Continuing most recent session...")
    else:
        print("Starting new Claude Code session...")

    flow = Flow(
        config,
        resume_session=resume_session,
        continue_session=continue_session,
    )
    asyncio.run(flow.run())
