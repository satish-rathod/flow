"""CLI entry point for Flow — launches the Textual TUI."""

import argparse

from flow.config import Config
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
    args = parser.parse_args()

    config = Config.from_env()

    if args.language:
        config.language_code = args.language
    if args.speaker:
        config.tts_speaker = args.speaker

    # Determine session mode
    show_session_picker = not args.resume and not args.continue_session and not args.new

    app = FlowApp(
        config=config,
        resume_session=args.resume,
        continue_session=args.continue_session,
        show_session_picker=show_session_picker,
    )
    app.run()
