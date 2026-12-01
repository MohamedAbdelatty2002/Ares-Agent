"""Small keyboard-first inspectors; every screen closes with Escape."""

from __future__ import annotations

from rich.syntax import Syntax
from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Checkbox,
    Input,
    Label,
    Markdown,
    OptionList,
    Select,
    Static,
    TextArea,
)
from textual.widgets.option_list import Option

from .changes import pending
from .commands import fuzzy
from .domain import MODELS, ROLES
from .events import Decision
from .security import clean


class DecisionScreen(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Dismiss", priority=True)]
    AUTO_FOCUS = "#decision-answer, #decision-later"

    def __init__(self, decision: Decision):
        super().__init__()
        self.decision = decision

    def compose(self) -> ComposeResult:
        with Vertical(id="modal", classes="decision-modal"):
            yield Label(Text(self.decision.title), classes="modal-title")
            with VerticalScroll(id="decision-details"):
                yield Static(Text(clean(self.decision.text)))
            if self.decision.freeform:
                if self.decision.choices:
                    yield OptionList(
                        *(
                            Option(Text(choice), id=str(i))
                            for i, choice in enumerate(self.decision.choices)
                        ),
                        id="decision-choices",
                        markup=False,
                    )
                yield Input(
                    placeholder="Type an answer and press Enter",
                    id="decision-answer",
                    max_length=4000,
                )
                yield Button("Pause mission", id="decision-later")
            else:
                with Horizontal(classes="modal-actions"):
                    yield Button(self.decision.choices[0], variant="primary", id="decision-yes")
                    yield Button(self.decision.choices[1], id="decision-later")

    @on(Input.Submitted, "#decision-answer")
    def answer(self, event: Input.Submitted) -> None:
        if event.value.strip():
            self.dismiss(event.value.strip())

    @on(OptionList.OptionSelected, "#decision-choices")
    def pick_answer(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.decision.choices[event.option_index])

    @on(Button.Pressed, "#decision-yes")
    def accept(self) -> None:
        self.dismiss(self.decision.choices[0])

    @on(Button.Pressed, "#decision-later")
    def action_cancel(self) -> None:
        self.dismiss(None)


class Inspector(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss", "Close", priority=True)]

    def __init__(self, title: str, body: str = "", syntax: str = "", live: bool = False):
        super().__init__()
        self.heading, self.body, self.syntax, self.live = title, body, syntax, live

    def compose(self) -> ComposeResult:
        with Vertical(id="modal", classes="inspector"):
            yield Label(Text(self.heading), classes="modal-title")
            with VerticalScroll(id="inspector-scroll"):
                if self.syntax:
                    yield Static(
                        Syntax(self.body, self.syntax, theme="monokai", word_wrap=True),
                        id="inspector-body",
                    )
                else:
                    yield Markdown(self.body, id="inspector-body")
            yield Button("Close  /  Esc", id="close-modal")

    def on_mount(self) -> None:
        if self.live:
            self.set_interval(0.5, self.refresh_live)

    def refresh_live(self) -> None:
        body = getattr(self.app, "inspector_text")(self.heading)
        self.query_one("#inspector-body", Markdown).update(body)

    @on(Button.Pressed, "#close-modal")
    def close(self) -> None:
        self.dismiss()


class Picker(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Close", priority=True)]

    def __init__(self, title: str, items: list[tuple[str, str]], initial: str = ""):
        super().__init__()
        self.heading, self.items = title, items
        self.initial = initial

    def compose(self) -> ComposeResult:
        with Vertical(id="modal", classes="picker"):
            yield Label(self.heading, classes="modal-title")
            yield Input(
                value=self.initial,
                placeholder="Type to filter / Down to select",
                id="picker-search",
            )
            yield OptionList(id="picker-options", markup=False)
            yield Static("Enter select   /   Esc close", classes="muted")

    def on_mount(self) -> None:
        self.refilter(self.initial)
        self.query_one(Input).focus()

    def refilter(self, query: str) -> None:
        options = self.query_one(OptionList)
        matches = sorted(
            (item for item in self.items if fuzzy(query, item[1])),
            key=lambda item: fuzzy(query, item[1]),
            reverse=True,
        )
        options.clear_options()
        options.add_options(Option(label, id=key) for key, label in matches[:60])
        if options.option_count:
            options.highlighted = 0

    @on(Input.Changed)
    def filter_changed(self, event: Input.Changed) -> None:
        self.refilter(event.value)

    @on(Input.Submitted)
    def choose_first(self) -> None:
        options = self.query_one(OptionList)
        if options.highlighted is not None:
            self.dismiss(options.get_option_at_index(options.highlighted).id)

    @on(OptionList.OptionSelected)
    def chosen(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(event.option.id)

    def on_key(self, event) -> None:
        if event.key in ("up", "down") and self.query_one(Input).has_focus:
            self.query_one(OptionList).focus()
            event.prevent_default()
            event.stop()

    def action_cancel(self) -> None:
        self.dismiss(None)


class MissionFiles(ModalScreen[str | None]):
    """Inspect the current proposal; applying a selection opens the usual approval."""

    BINDINGS = [Binding("escape", "cancel", "Close", priority=True)]
    AUTO_FOCUS = "#mission-files-list"

    def __init__(self, controller):
        super().__init__()
        self.control = controller
        self.pid = controller.pid
        self.snapshot = None
        self.busy = False
        self.paths = []
        self.show_source = False
        self.page = 0
        self.page_count = 1
        self.current_file = None
        self.last_preview = None

    def compose(self) -> ComposeResult:
        with Vertical(id="modal", classes="mission-files"):
            yield Label("Mission files", classes="modal-title")
            yield Static(id="file-totals", markup=False)
            yield OptionList(id="mission-files-list", markup=False)
            yield Static(id="file-heading", markup=False)
            with VerticalScroll(id="file-scroll"):
                yield Static(id="file-preview", markup=False)
            with Horizontal(classes="modal-actions"):
                yield Button("‹", id="previous-page")
                yield Button("›", id="next-page")
                yield Button("Contents", id="toggle-contents")
                yield Button("Review file", id="review-file")
                yield Button("Close", id="dismiss-files")

    def on_mount(self):
        self.sync_files()
        self.set_interval(0.4, self.sync_files)

    def sync_files(self):
        state = self.control.state
        if self.control.pid != self.pid or not state:
            self.dismiss(None)
            return
        reviewing = bool(
            self.control.active()
            or (self.control.approval_task and not self.control.approval_task.done())
        )
        if state is self.snapshot and reviewing == self.busy:
            return
        self.snapshot = state
        self.busy = reviewing
        staged = pending(state)
        applied = state["applied"]
        rows = [(name, "Staged") for name in sorted(staged)]
        rows += [(name, "Applied") for name in sorted(applied.keys() - staged.keys())]
        self.query_one("#file-totals", Static).update(
            f"Workspace  {self.control.root}\n{len(staged)} staged  ·  {len(applied)} applied"
        )
        widget = self.query_one("#mission-files-list", OptionList)
        if rows != self.paths:
            selected = self.selected_path()
            self.paths = rows
            widget.clear_options()
            widget.add_options(Option(Text(f"{label:7}  {name}")) for name, label in rows)
            names = [name for name, _ in rows]
            widget.highlighted = names.index(selected) if selected in names else 0 if rows else None
        self.show_file()

    def selected_path(self):
        index = self.query_one("#mission-files-list", OptionList).highlighted
        return self.paths[index][0] if index is not None and 0 <= index < len(self.paths) else None

    @on(OptionList.OptionHighlighted, "#mission-files-list")
    def show_file(self):
        state = self.snapshot
        if not state:
            return
        name = self.selected_path()
        change = state["changes"].get(name) or state["applied"].get(name)
        stage = "Applied" if state["applied"].get(name) == change else "Staged"
        review = self.query_one("#review-file", Button)
        review.display = bool(
            change
            and stage == "Staged"
            and state["phase"] == "complete"
            and not state["journal"]
            and not self.busy
        )
        toggle = self.query_one("#toggle-contents", Button)
        toggle.display = bool(change)
        identity = (name, change and change["hash"], change and change["base"], self.show_source)
        if identity != self.current_file:
            self.current_file = identity
            self.page = 0
        key = (identity, stage, self.page)
        if key == self.last_preview:
            return
        self.last_preview = key
        heading = self.query_one("#file-heading", Static)
        preview = self.query_one("#file-preview", Static)
        previous = self.query_one("#previous-page", Button)
        following = self.query_one("#next-page", Button)
        previous.display = following.display = False
        if not change:
            heading.update("")
            preview.update("File proposals appear here when a builder submits changes.")
            return
        operation = (
            "Delete"
            if change["after"] is None
            else "Create"
            if change["before"] is None
            else "Update"
        )
        text = change["before"] if change["after"] is None else change["after"]
        title = "Previous contents" if change["after"] is None else "Resulting contents"
        lexer = Syntax.guess_lexer(name, (text or "")[:2000]) if self.show_source else "diff"
        toggle.label = "Diff" if self.show_source else "Contents"
        body = (text or "") if self.show_source else change["diff"]
        lines = body.splitlines(keepends=True)
        pages = []
        for start in range(0, len(lines), 100):
            section = "".join(lines[start : start + 100])
            pages.extend(section[i : i + 8000] for i in range(0, len(section), 8000))
        self.page_count = max(1, len(pages))
        previous.display = following.display = self.page_count > 1
        previous.disabled = self.page == 0
        following.disabled = self.page >= self.page_count - 1
        page = f"  ·  page {self.page + 1}/{self.page_count}" if self.page_count > 1 else ""
        heading.update(
            f"{stage}  ·  {operation}  ·  {name}  ·  {title if self.show_source else 'Diff'}{page}"
        )
        chunk = pages[self.page] if pages else ""
        preview.update(
            Syntax(chunk, lexer or "text", theme="monokai", word_wrap=True)
            if chunk
            else Text("(empty file)")
        )
        self.query_one("#file-scroll").scroll_home(animate=False)

    @on(Button.Pressed, "#previous-page")
    @on(Button.Pressed, "#next-page")
    def turn_page(self, event):
        self.page += -1 if event.button.id == "previous-page" else 1
        self.show_file()

    @on(Button.Pressed, "#toggle-contents")
    def toggle_file(self):
        self.show_source = not self.show_source
        self.show_file()

    @on(Button.Pressed, "#review-file")
    def review_file(self):
        self.dismiss(self.selected_path())

    @on(Button.Pressed, "#dismiss-files")
    def action_cancel(self):
        self.dismiss(None)


class ModelScreen(ModalScreen[dict[str, str] | None]):
    BINDINGS = [Binding("escape", "cancel", "Close", priority=True)]

    def __init__(self, routes: dict[str, str]):
        super().__init__()
        self.routes = routes.copy()

    def compose(self) -> ComposeResult:
        with Vertical(id="modal"):
            yield Label("MODEL PIPELINE", classes="modal-title")
            yield Static("Demo aliases, not live model availability. Changes apply at the next agent start.", classes="muted")
            for role in ROLES:
                with Horizontal(classes="model-row"):
                    yield Label(role, classes="role-label")
                    yield Select([(f"{m} / {p.split(' ')[0]}", m) for m, p in MODELS.items()],
                                 value=self.routes[role], allow_blank=False, id=f"model-{role.lower()}")
            with Horizontal(classes="modal-actions"):
                yield Button("Apply pipeline", variant="primary", id="apply-models")
                yield Button("Cancel", id="cancel-models")

    @on(Button.Pressed, "#apply-models")
    def apply(self) -> None:
        self.dismiss({role: str(self.query_one(f"#model-{role.lower()}", Select).value) for role in ROLES})

    @on(Button.Pressed, "#cancel-models")
    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfigScreen(ModalScreen[dict | None]):
    BINDINGS = [Binding("escape", "cancel", "Close", priority=True)]

    def compose(self) -> ComposeResult:
        settings = getattr(self.app, "settings")
        with Vertical(id="modal"):
            yield Label("INTERFACE SETTINGS", classes="modal-title")
            yield Checkbox("Reduced motion", settings.reduced_motion, id="motion")
            yield Checkbox("ASCII symbols", settings.ascii_only, id="ascii")
            yield Checkbox("Remember preferred execution mode locally", settings.learning, id="learning")
            yield Label("Simulated session budget (USD)", classes="muted")
            yield Input(str(settings.budget), type="number", id="budget-setting")
            yield Static("Settings are stored in .ares/config.json. No credentials are read.", classes="muted")
            with Horizontal(classes="modal-actions"):
                yield Button("Save settings", id="save-settings", variant="primary")
                yield Button("Cancel", id="cancel-settings")

    @on(Button.Pressed, "#save-settings")
    def save(self) -> None:
        import math
        try:
            budget = float(self.query_one("#budget-setting", Input).value)
            if not math.isfinite(budget) or budget <= 0:
                raise ValueError
        except ValueError:
            self.app.notify("Budget must be a positive finite number.", severity="warning")
            return
        self.dismiss({"reduced_motion": self.query_one("#motion", Checkbox).value,
                      "ascii_only": self.query_one("#ascii", Checkbox).value,
                      "learning": self.query_one("#learning", Checkbox).value, "budget": budget})

    @on(Button.Pressed, "#cancel-settings")
    def action_cancel(self) -> None:
        self.dismiss(None)


class ComposeScreen(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Close", priority=True),
                Binding("ctrl+enter", "accept", "Use prompt", priority=True)]

    def __init__(self, text: str):
        super().__init__()
        self.text = text

    def compose(self) -> ComposeResult:
        with Vertical(id="modal", classes="compose-modal"):
            yield Label("COMPOSE MISSION", classes="modal-title")
            yield TextArea(self.text, language="markdown", theme="monokai", id="expanded-editor")
            with Horizontal(classes="modal-actions"):
                yield Button("Use prompt / Ctrl+Enter", variant="primary", id="accept-compose")
                yield Button("Cancel", id="cancel-compose")

    def on_mount(self) -> None:
        self.query_one(TextArea).focus()

    @on(Button.Pressed, "#accept-compose")
    def action_accept(self) -> None:
        self.dismiss(self.query_one(TextArea).text)

    @on(Button.Pressed, "#cancel-compose")
    def action_cancel(self) -> None:
        self.dismiss(None)
