"""QuestionScreen — modal for question/option selection."""

from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Label


class QuestionScreen(ModalScreen[str]):
    """Modal screen for question/option selection."""

    DEFAULT_CSS = """
    QuestionScreen {
        align: center middle;
    }

    #question-dialog {
        width: 60;
        height: auto;
        max-height: 24;
        border: thick $accent;
        background: $surface;
        padding: 1 2;
    }

    #question-text {
        text-style: bold;
        margin-bottom: 1;
    }

    .option-btn {
        width: 100%;
        margin-bottom: 1;
    }
    """

    def __init__(
        self,
        question: str,
        options: list[dict] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.question_text = question
        self.options = options or []

    def compose(self) -> ComposeResult:
        with Vertical(id="question-dialog"):
            yield Label(self.question_text, id="question-text")
            for i, opt in enumerate(self.options):
                label = opt.get("label", str(opt)) if isinstance(opt, dict) else str(opt)
                yield Button(
                    f"{i + 1}. {label}",
                    id=f"option-{i}",
                    classes="option-btn",
                )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        btn_id = event.button.id or ""
        if btn_id.startswith("option-"):
            idx = int(btn_id.split("-")[1])
            if 0 <= idx < len(self.options):
                opt = self.options[idx]
                label = opt.get("label", str(opt)) if isinstance(opt, dict) else str(opt)
                self.dismiss(label)
