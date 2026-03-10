"""CLI entry point for Flow — launches the Textual TUI or the bridge."""

import argparse
import sys

from flow.config import Config


def cli() -> None:
    """Command-line entry point for Flow."""
    parser = argparse.ArgumentParser(
        description="Flow: Voice interface for Claude Code"
    )
    sub = parser.add_subparsers(dest="command")

    # -- flow bridge -------------------------------------------------------
    bridge_parser = sub.add_parser(
        "bridge",
        help="Start Claude Code inside a PTY bridge (Terminal A)",
    )
    bridge_parser.add_argument("--socket", help="Custom Unix socket path")

    # -- flow (default: TUI) -----------------------------------------------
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
        default=None,
        metavar="SOCKET_PATH",
        help="Attach to a running bridge by socket path",
    )

    # Parse — anything after "bridge" is forwarded to claude
    args, remaining = parser.parse_known_args()

    if args.command == "bridge":
        from flow.bridge import FlowBridge
        import asyncio

        bridge = FlowBridge(socket_path=args.socket, claude_args=remaining)
        try:
            code = asyncio.run(bridge.run())
        except KeyboardInterrupt:
            code = 0
        sys.exit(code)

    # -- TUI mode ----------------------------------------------------------
    from flow.ui.app import FlowApp

    config = Config.from_env()
    if args.language:
        config.language_code = args.language
    if args.speaker:
        config.tts_speaker = args.speaker

    # Auto-discover bridge if --attach not given
    bridge_socket = args.attach
    if not bridge_socket:
        # Check for running bridges
        from flow.discovery import discover_bridges

        bridges = discover_bridges()
        if bridges:
            # If exactly one bridge and no SDK flags, auto-attach
            if (
                len(bridges) == 1
                and not args.resume
                and not args.continue_session
                and not args.new
            ):
                bridge_socket = bridges[0].socket

    # Determine session mode
    show_session_picker = (
        not args.resume
        and not args.continue_session
        and not args.new
        and not bridge_socket
    )

    app = FlowApp(
        config=config,
        resume_session=args.resume,
        continue_session=args.continue_session,
        show_session_picker=show_session_picker,
        bridge_socket=bridge_socket,
    )
    app.run()
