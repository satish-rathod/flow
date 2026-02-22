"""CLI entry point for Flow — launches the Textual TUI."""

import argparse

from flow.config import Config
from flow.discovery import RunningBridge, discover_bridges
from flow.ui.app import FlowApp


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
        help="Start a new session without the session picker",
    )
    parser.add_argument(
        "--attach",
        type=str,
        nargs="?",
        const="auto",
        default=None,
        metavar="WS_URL",
        help="Attach to a running bridge (auto-discover or specify ws://host:port)",
    )
    parser.add_argument(
        "--bridge",
        type=str,
        nargs=argparse.REMAINDER,
        default=None,
        help="Start a bridge wrapping the given command and attach to it",
    )
    args = parser.parse_args()

    config = Config.from_env()

    if args.language:
        config.language_code = args.language
    if args.speaker:
        config.tts_speaker = args.speaker

    # Determine session mode
    show_session_picker = not args.resume and not args.continue_session and not args.new

    bridge = None
    if args.attach:
        if args.attach == "auto":
            # Auto-discover running bridges
            bridges = discover_bridges()
            print(f"[flow] Discovered {len(bridges)} bridge(s)")
            for b in bridges:
                print(f"  - {b.ws_url} (pid={b.pid}, cmd={b.command[:40]})")
            if len(bridges) >= 1:
                # Connect to the first discovered bridge
                bridge = bridges[0]
                show_session_picker = False
                print(f"[flow] Auto-attaching to bridge at {bridge.ws_url}")
            else:
                # No bridges found — tell user and fall back to picker
                print("[flow] No running bridges found. Start one with: flow-bridge claude")
                print("[flow] Falling back to session picker...")
                show_session_picker = True
        else:
            # Direct URL specified
            bridge = RunningBridge(
                pid=0,
                port=0,
                command="",
                started_at=None,
                ws_url=args.attach,
            )
            show_session_picker = False

    app = FlowApp(
        config=config,
        resume_session=args.resume,
        continue_session=args.continue_session,
        show_session_picker=show_session_picker,
        bridge=bridge,
    )
    app.run()
