"""Character-cell dashboard shared by the live and demonstration controllers."""

import asyncio
from collections import deque
from copy import copy
from pathlib import Path
from time import monotonic

from rich import box
from rich.console import Group
from rich.markdown import Markdown
from rich.padding import Padding
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text
from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, OptionList, RichLog, Static, TextArea
from textual.widgets.option_list import Option

from .changes import pending
from .commands import suggest
from .components import ROLE_COLORS, ProjectProposal, PromptEditor
from .screens import Inspector, MissionFiles, Picker
from .security import clean, read_text

FONT = {
    "A": [" ### ", "## ##", "#####", "## ##", "## ##"],
    "R": ["#### ", "## ##", "#### ", "## ##", "##  #"],
    "E": ["#####", "##   ", "#### ", "##   ", "#####"],
    "S": [" ####", "##   ", " ### ", "   ##", "#### "],
    "-": ["   ", "   ", "###", "   ", "   "],
    "G": [" ####", "##   ", "## ##", "##  #", " ####"],
    "N": ["##  #", "### #", "## ##", "##  #", "##  #"],
    "T": ["#####", "  #  ", "  #  ", "  #  ", "  #  "],
}
HELMET = Path(__file__).with_name("helmet.txt").read_text(encoding="utf-8").splitlines()
INPUT_HINT = "Enter send    Ctrl+J newline    /models select    @ files    Ctrl+Q quit"
PULSES = {
    "BUILDER": ("▱▱▰", "▱▰▱", "▰▱▱", "▱▰▱"),
    "REVIEWER": ("[·  ]", "[ · ]", "[  ·]", "[ · ]"),
    "VERIFIER": ("◴", "◷", "◶", "◵"),
    "REPAIR": ("✦", "✧", "⋆", "✧"),
}


class Emblem(Static):
    def render(self):
        w = self.size.width
        if w < 77 or self.app.size.height < 29:
            return Text("ARES AGENT", style="bold #ffc857")
        rows = Text(no_wrap=True)
        for i, helmet in enumerate(HELMET):
            row = helmet.ljust(27)
            if 4 <= i < 9:
                glyphs = " ".join(FONT[c][i - 4] for c in "ARES-AGENT")
                width = min(90, max(len(glyphs), w - 34))
                word = "".join(glyphs[j * len(glyphs) // width] for j in range(width))
                row += " " * (2 - (i - 4) // 2) + word
            color = f"#ff{int(194 - 87 * i / 13):02x}{int(60 + 26 * i / 13):02x}"
            rows.append(row[:27], style=color)
            rows.append(row[27:], style=f"bold {color}")
            if i < 13:
                rows.append("\n")
        return rows


class Terminal(App):
    CSS_PATH = "console.tcss"
    TITLE = "ARES AGENT"
    BINDINGS = [
        ("ctrl+q", "quit", "Quit"),
        ("ctrl+k", "commands", "Commands"),
        ("f2", "sessions", "Saved sessions"),
        ("f3", "mission_files", "Mission files"),
        ("f4", "mission_agents", "Agents"),
        Binding("escape", "escape_picker", "Close picker", priority=True),
    ]

    def __init__(self, controller):
        super().__init__()
        self.control = controller
        self.options = []
        self.sent = []
        self.pos = 0
        self.last_display = None
        self.model_options = []
        self.reveals = deque()
        self.reveal_start = 0.0
        self.last_mission = None
        self.mission_totals = None
        self.mission_command = ""
        self.decision_request = None
        self.decision_reply = None
        self.model_only = False

    def compose(self) -> ComposeResult:
        with Horizontal(id="head"):
            yield Static("ARES AGENT", id="brandname")
            yield Static(id="product", markup=False)
            yield Button("F2 Sessions", id="session-picker")
            yield Static(self.control.badge, id="badge")
        with Horizontal(id="mission-strip"):
            yield Static(id="mission-progress", markup=False)
            yield Button("F3 Files", id="mission-files")
            yield Button("F4 Agents", id="mission-agents")
            yield Button("Review access", id="mission-access")
            yield Button("", id="mission-action")
        with Horizontal(id="main"):
            with Vertical(id="left"):
                with VerticalScroll(id="welcome"):
                    yield Emblem(id="emblem")
                    yield Static(id="dash")
                    yield Static(id="resume-row", markup=False)
                yield RichLog(
                    id="feed", wrap=True, markup=False, max_lines=2500, highlight=False, min_width=1
                )
                yield Static(id="partial", markup=False)
            with VerticalScroll(id="rail"):
                yield Static(id="team", markup=False)
        with Vertical(id="input-area"):
            with Vertical(id="models-menu"):
                with Horizontal(id="models-header"):
                    yield Static("MODELS", id="models-heading")
                    yield Button("Team", id="model-scope")
                yield Input(placeholder="Filter by model or tier", id="models-search")
                yield OptionList(id="models-options", markup=False)
            with Vertical(id="decision-menu"):
                with Horizontal(id="decision-header"):
                    yield Static("", id="decision-title", markup=False)
                    yield Button("Details", id="decision-toggle")
                yield Static("", id="decision-preview", markup=False)
                with VerticalScroll(id="decision-scroll"):
                    yield Static("", id="decision-details-inline", markup=False)
                yield OptionList(id="decision-options", markup=False)
                yield Input(placeholder="Type a reply and press Enter", id="decision-answer")
            yield OptionList(id="choices", markup=False)
            yield Static(id="activity", markup=False)
            yield PromptEditor()
            yield Static(id="paste-hint", markup=False)
            yield Static(INPUT_HINT, id="hints")
        yield Static(id="foot", markup=False)

    def on_mount(self):
        self.query_one("#feed").display = False
        self.query_one("#rail").display = False
        self.query_one("#partial").display = False
        self.query_one("#activity").display = False
        self.query_one("#paste-hint").display = False
        self.query_one("#models-menu").display = False
        self.query_one("#decision-menu").display = False
        self.query_one("#session-picker").display = hasattr(self.control, "store")
        self.query_one("#prompt", PromptEditor).placeholder = "What are we building?"
        self.query_one("#prompt").focus()
        self.control.attach(self)
        self.set_interval(0.05, self.refresh_display)
        self.refresh_display()

    def dashboard(self, rows, providers, meta, previous):
        table = Table.grid(expand=True)
        for ratio in (1, 4, 3):
            table.add_column(ratio=ratio, overflow="ellipsis")
        for i, (label, value) in enumerate(rows):
            provider = providers[i] if i < len(providers) else ""
            table.add_row(
                Text(label, style="#92929a"),
                Text(str(value)),
                Text(provider, style="#88c8a0" if i else "#92929a"),
            )
        self.query_one("#dash", Static).update(
            Panel(
                table,
                title=meta,
                title_align="left",
                border_style="#8f673b",
                box=box.ROUNDED,
                padding=(0, 1),
            )
        )
        self.query_one("#resume-row", Static).update(previous)

    def write(self, text, role="ARES", *, markdown=False):
        if not self.query("#feed"):
            return
        self.query_one("#welcome").display = False
        feed = self.query_one("#feed", RichLog)
        feed.display = True
        family = role.split("-")[0]
        color = ROLE_COLORS.get(
            {"BUILD": "BUILDER", "CHECK": "REVIEWER"}.get(family, family),
            "#ebebed" if role == "YOU" else "#ff685d",
        )
        body = str(text)
        if role == "YOU" and (len(body) > 650 or body.count("\n") > 8):
            count = body.count("\n") + 1
            body = body[:240].rstrip() + f"\n… {count:,} lines · /prompt opens the saved text"
        if role == "/diff" and body.startswith("--- "):
            rendered = Syntax(
                body, "diff", theme="monokai", word_wrap=True, background_color="#17171b"
            )
        else:
            rendered = Markdown(body, code_theme="monokai") if markdown else Text(body)
        if role in {"YOU", "ASSISTANT"}:
            feed.write(
                Panel(
                    rendered,
                    title="You" if role == "YOU" else "Ares",
                    title_align="left",
                    border_style="#9d713a" if role == "YOU" else "#727079",
                    box=box.ROUNDED,
                    padding=(0, 1),
                )
            )
        else:
            feed.write(
                Group(Text("▸ " + role, style="bold " + color), Padding(rendered, (0, 0, 1, 2)))
            )

    def reveal(self, text, role):
        cfg = getattr(self.control, "cfg", None)
        if getattr(cfg, "reduced_motion", False) or len(text) < 12 or len(self.reveals) >= 6:
            self.write(text, role, markdown=role != "VERIFIER")
            return
        self.reveals.append((text, role))
        if not self.reveal_start:
            self.reveal_start = monotonic()

    def reveal_preview(self):
        if not self.reveals:
            return ""
        text, role = self.reveals[0]
        duration = min(0.85, max(0.16, len(text) / 420))
        progress = (monotonic() - self.reveal_start) / duration
        if progress >= 1:
            self.reveals.popleft()
            self.write(text, role, markdown=role != "VERIFIER")
            self.reveal_start = monotonic() if self.reveals else 0.0
            return ""
        return text[: max(1, int(len(text) * progress))][-460:] + " ▌"

    def present_changes(self, changes):
        if not self.query("#feed"):
            return
        rows = Text()
        for name, change in sorted(changes.items())[:6]:
            marker, color = (
                ("- ", "#ff6578")
                if change["after"] is None
                else ("+ ", "#39e58c")
                if change["before"] is None
                else ("~ ", "#ffc857")
            )
            rows.append(
                marker + name + "\n",
                style=color,
            )
        if len(changes) > 6:
            rows.append(f"and {len(changes) - 6} more\n", style="#a1a1aa")
        self.query_one("#feed", RichLog).write(
            Panel(
                rows,
                title="STAGED FOR VERIFICATION",
                subtitle="F3 inspect files",
                title_align="left",
                subtitle_align="right",
                border_style="#49535b",
                box=box.ROUNDED,
                padding=(0, 1),
            )
        )

    async def decide(self, decision):
        reply = asyncio.get_running_loop().create_future()
        self.action_escape_picker()
        self.decision_request, self.decision_reply = decision, reply
        menu = self.query_one("#decision-menu")
        details = clean(decision.text)
        first = " ".join(details.strip().splitlines()[:2])
        self.query_one("#decision-title", Static).update(decision.title)
        self.query_one("#decision-preview", Static).update(
            first[:177] + ("…" if len(first) > 177 else "")
        )
        self.query_one("#decision-details-inline", Static).update(details)
        self.query_one("#decision-scroll").display = False
        self.query_one("#decision-toggle", Button).label = "Details"
        answer = self.query_one("#decision-answer", Input)
        answer.value = ""
        answer.display = decision.freeform
        choices = list(decision.choices) + (
            ["Defer"] if decision.freeform or not decision.choices else []
        )
        picker = self.query_one("#decision-options", OptionList)
        picker.clear_options()
        picker.add_options(Option(Text(choice), id=str(i)) for i, choice in enumerate(choices))
        picker.highlighted = len(choices) - 1
        menu.display = True
        self.query_one("#hints", Static).update(
            "↓ choices    Enter choose    Esc defer    Details shows full request"
        )
        if not getattr(self.control.cfg, "reduced_motion", False):
            menu.styles.opacity = 0.7
            menu.styles.animate("opacity", 1.0, duration=0.16)
        (answer if decision.freeform else picker).focus()
        try:
            return await reply
        finally:
            self.decision_request = self.decision_reply = None
            menu.display = False
            self.query_one("#hints", Static).update(INPUT_HINT)
            self.query_one(PromptEditor).focus()

    def settle_decision(self, value=None):
        if self.decision_reply and not self.decision_reply.done():
            self.decision_reply.set_result(value)

    @on(OptionList.OptionSelected, "#decision-options")
    def select_decision(self, event):
        decision = self.decision_request
        if decision:
            i = event.option_index
            value = decision.choices[i] if i < len(decision.choices) else None
            self.settle_decision(value if decision.freeform or decision.choose_any or i == 0 else None)

    @on(Input.Submitted, "#decision-answer")
    def type_decision(self, event):
        if self.decision_request and self.decision_request.freeform and event.value.strip():
            self.settle_decision(event.value.strip())

    @on(Button.Pressed, "#decision-toggle")
    def toggle_decision_details(self, event):
        details = self.query_one("#decision-scroll")
        details.display = not details.display
        event.button.label = "Hide" if details.display else "Details"

    def inspect_text(self, title, text, lexer):
        self.push_screen(Inspector(title, text, lexer))

    def open_files(self, root, names, query):
        async def open_selected(path):
            if path is None:
                return
            try:
                content, _ = await asyncio.to_thread(read_text, root, path)
            except (OSError, ValueError) as exc:
                self.write(clean(str(exc)), "FILES")
                return
            self.inspect_text(path, clean(content), Syntax.guess_lexer(path, content))

        self.push_screen(Picker("Workspace files", [(n, n) for n in names], query), open_selected)

    def refresh_display(self):
        if not self.is_mounted or not self.query("#foot"):
            return
        status, team, partial = self.control.display()
        revealed = self.reveal_preview()
        preview = partial or revealed
        role = getattr(self.control, "activity", lambda: "")()
        reduce = getattr(getattr(self.control, "cfg", None), "reduced_motion", False)
        self.update_mission_strip(reduce)
        family = {"BUILD": "BUILDER", "CHECK": "REVIEWER"}.get(
            role.split("-")[0], role.split("-")[0]
        )
        frames = PULSES.get(family, ("·", "•", "●", "•"))
        spinner = frames[0 if reduce else int(monotonic() * 5) % len(frames)]
        action = {
            "ASSISTANT": "(•‿•)  thinking",
            "ARCHITECT": "(•̀ᴗ•́)  sketching the plan",
            "BUILDER": "(●'◡'●)  building",
            "REVIEWER": "(^_~)  locking in",
            "VERIFIER": "(⌐■_■)  running checks",
            "REPAIR": "(•̀ᴗ•́)  making repairs",
        }.get(
            {"BUILD": "BUILDER", "CHECK": "REVIEWER"}.get(role.split("-")[0], role.split("-")[0]),
            "(•_•)  routing",
        )
        activity = f" {spinner}  {action}…   {role}   ·   /stop pause" if role else ""
        title = self.session_title()
        display_state = (
            status,
            team,
            preview,
            activity,
            title,
            self.size,
            self.query_one("#feed").display,
        )
        if display_state == self.last_display:
            return
        self.last_display = display_state
        self.query_one("#foot", Static).update(status)
        self.query_one("#product", Static).update(Text(title, no_wrap=True, overflow="ellipsis"))
        rail = self.query_one("#rail")
        rail.display = bool(team) and self.size.width >= 95 and self.query_one("#feed").display
        self.query_one("#team", Static).update(team)
        live = self.query_one("#partial", Static)
        live.display = bool(preview)
        live.update(preview[-1400:])
        status_line = self.query_one("#activity", Static)
        status_line.display = bool(activity)
        status_line.update(activity)

    def session_title(self):
        state = getattr(self.control, "state", None)
        root = getattr(self.control, "root", None)
        if state and root:
            return f"{root.name}  /  {state['title']}"
        return str(root) if root else "AUTONOMOUS DEVELOPMENT ENVIRONMENT"

    @on(Button.Pressed, "#session-picker")
    def action_sessions(self):
        if len(self.screen_stack) != 1:
            return
        store = getattr(self.control, "store", None)
        root = getattr(self.control, "root", None)
        if not store or not root:
            return
        rows = store.history(root)
        if not rows:
            self.notify("No saved sessions in this workspace")
            return
        current = self.control.pid
        options = [
            (pid, f"{'●' if pid == current else '○'}  {label}  ·  {phase}  ·  {pid}")
            for pid, label, phase in rows
        ]

        async def resume(pid):
            if pid is not None and pid != self.control.pid:
                await self.run_control_command("/resume " + pid)

        self.push_screen(Picker("Saved sessions", options), resume)

    def update_mission_strip(self, reduced):
        state = getattr(self.control, "state", None)
        strip = self.query_one("#mission-strip")
        if not state or state["category"] == "conversation":
            strip.display = False
            self.last_mission = None
            self.mission_totals = None
            return
        strip.display = True
        phase = state["phase"]
        # Pulse the current step while work runs. Filled cells reflect completed tasks.
        pulse = int(monotonic() * 4) % 4 if phase == "running" and not reduced else 0
        width = self.size.width
        active = bool(self.control.active())
        if (
            self.last_mission
            and self.last_mission[0] is state
            and self.last_mission[1:] == (pulse, width, active)
        ):
            return
        self.last_mission = (state, pulse, width, active)
        tasks = state["tasks"]
        done = sum(t["state"] == "complete" for t in tasks.values())
        waiting = any(
            t.get(key)
            for t in tasks.values()
            for key in ("pending_question", "pending_repair", "pending_workspace", "pending_npm")
        )
        staged = len(pending(state))
        applied = len(state["applied"])
        totals = (state["id"], done, staged, applied, phase)
        if self.mission_totals and totals != self.mission_totals and not reduced:
            strip.styles.background = "#20423a" if applied > self.mission_totals[3] else "#46313b"
            strip.styles.animate("background", "#141419", duration=0.5)
        self.mission_totals = totals
        title, command = phase.capitalize(), ""
        if phase == "running":
            command = "/stop"
        elif phase in {"ready", "blocked", "paused"} and not active:
            command = "/retry"
        elif phase == "complete" and (staged or state["journal"]):
            title = "Ready for review"
            if not active:
                command = "/apply"
        if waiting and phase in {"paused", "running"}:
            title = "Needs input"
        self.mission_command = command
        access = self.query_one("#mission-access", Button)
        access.display = width >= 105
        access.label = "Full access" if state.get("access_mode") == "full" else "Review access"
        access.disabled = phase == "running"
        action = self.query_one("#mission-action", Button)
        action.display = bool(command)
        action.label = {"/stop": "Pause", "/retry": "Resume", "/apply": "Review"}.get(command, "")
        cells = 8 if width >= 85 else 4
        filled = cells * done // max(1, len(tasks))
        summary = Text(no_wrap=True, overflow="ellipsis")
        if width >= 72:
            summary.append("━" * filled, style="#39e58c")
            if filled < cells and phase == "running":
                summary.append(("╸", "━", "╺", "─")[pulse], style="#ffc857")
                filled += 1
            summary.append("─" * (cells - filled) + "  ", style="#666672")
        summary.append(title, style="bold #ffc857" if waiting else "bold #f4f4f5")
        if width >= 82:
            summary.append(f"  {done}/{len(tasks)} steps", style="#a1a1aa")
        summary.append(f"  {staged} staged  ·  {applied} applied", style="#9ee1d1")
        if width >= 122 and staged:
            summary.append("  ◇ autosaved", style="#b89ac2")
        self.query_one("#mission-progress", Static).update(summary)

    @on(Button.Pressed, "#mission-action")
    async def run_mission_action(self):
        if self.mission_command:
            await self.run_control_command(self.mission_command)

    async def run_control_command(self, command):
        try:
            await self.control.submit(command)
        except (ValueError, OSError) as exc:
            self.write(clean(str(exc)), "ATTENTION")

    @on(Button.Pressed, "#mission-files")
    def action_mission_files(self):
        if len(self.screen_stack) != 1 or not getattr(self.control, "state", None):
            return
        pid = self.control.pid

        async def review(name):
            if name is not None and self.control.pid == pid:
                await self.run_control_command("/apply " + name)

        self.push_screen(MissionFiles(self.control), review)

    @on(Button.Pressed, "#mission-agents")
    def action_mission_agents(self):
        state = getattr(self.control, "state", None)
        if len(self.screen_stack) != 1 or not state:
            return
        items = [(r, f"{r:<13}  {t['state']}") for r, t in state["tasks"].items()]

        def inspect(role):
            if role is None or self.control.pid != state["id"]:
                return
            task = self.control.state["tasks"].get(role)
            if task is None:
                return
            lines = [f"State  {task['state']}", f"Model  {task['model'] or 'unassigned'}"]
            if task["deps"]:
                lines.append("Depends on  " + ", ".join(task["deps"]))
            if task.get("paths"):
                lines.extend(["", "Assigned files", *task["paths"]])
            question = task.get("pending_question") or {}
            workspace = task.get("pending_workspace") or {}
            detail = (
                (f"Generate and verify {task['pending_npm']}" if task.get("pending_npm") else "")
                or question.get("prompt")
                or workspace.get("reason")
                or "\n".join(task.get("pending_repair", []))
                or task.get("assignment")
            )
            lines.extend(["", detail or "", "", task.get("output", "")])
            self.inspect_text(role, "\n".join(lines).strip(), "text")

        self.push_screen(Picker("Mission agents", items), inspect)

    @on(Button.Pressed, "#mission-access")
    async def choose_access(self):
        await self.run_control_command("/access")

    def open_models(self):
        if self.decision_request:
            return
        cfg = self.control.cfg
        self.model_only = bool(cfg.only_model)
        self.query_one("#model-scope", Button).label = "One model" if self.model_only else "Team"
        self.model_options = [("auto", "AUTO  ·  restore team routing")] + [
            (m.ref, f"{m.ref}   ·   {m.tier}") for m in cfg.selectable_models()
        ]
        self.hide_suggestions()
        self.query_one("#models-menu").display = True
        search = self.query_one("#models-search", Input)
        search.value = ""
        self.filter_models("")
        search.focus()

    def filter_models(self, query):
        widget = self.query_one("#models-options", OptionList)
        widget.clear_options()
        widget.add_options(
            Option(label, id=ref)
            for ref, label in self.model_options
            if query.casefold() in label.casefold()
        )
        widget.highlighted = (
            next(
                (
                    i
                    for i, option in enumerate(widget.options)
                    if option.id == (self.control.cfg.base_model or "auto")
                ),
                0,
            )
            if widget.option_count
            else None
        )

    @on(Input.Changed, "#models-search")
    def change_model_search(self, event):
        self.filter_models(event.value)

    @on(Input.Submitted, "#models-search")
    def submit_model_search(self):
        picker = self.query_one("#models-options", OptionList)
        if picker.highlighted_option:
            self.choose_model(picker.highlighted_option.id)

    @on(OptionList.OptionSelected, "#models-options")
    def model_selected(self, event):
        self.choose_model(event.option.id)

    def choose_model(self, ref):
        self.write(self.control.select_base_model(ref, only=self.model_only), "/models")
        self.action_escape_picker()

    @on(Button.Pressed, "#model-scope")
    def toggle_model_scope(self, event):
        self.model_only = not self.model_only
        event.button.label = "One model" if self.model_only else "Team"
        self.query_one("#models-search").focus()

    def action_escape_picker(self):
        if self.decision_request:
            self.settle_decision()
            return
        self.query_one("#models-menu").display = False
        self.hide_suggestions()
        self.query_one(PromptEditor).focus()

    def check_action(self, action, parameters):
        if action == "escape_picker" and len(self.screen_stack) > 1:
            return False
        return super().check_action(action, parameters)

    def on_key(self, event: events.Key):
        if event.key != "down" or len(self.screen_stack) > 1:
            return
        if self.query_one("#models-search").has_focus:
            self.query_one("#models-options").focus()
            event.prevent_default()
            event.stop()
        if self.query_one("#decision-answer").has_focus:
            self.query_one("#decision-options").focus()
            event.prevent_default()
            event.stop()

    def action_commands(self):
        editor = self.query_one(PromptEditor)
        editor.load_text("/")
        editor.focus()

    def strategy(self, mode):
        from .routing import assess, ranked
        from .strategy import choose

        prompt = self.control.pending[0] if self.control.pending else ""
        config = copy(self.control.cfg)
        config.mode = mode.value
        assessment = assess(prompt)
        stats = self.control.store.stats()
        graph, _ = choose(config, assessment, prompt, stats)
        path = " → ".join(role for role, _ in graph)
        try:
            first = ranked(
                config,
                graph[0][0],
                mode.value,
                len(prompt.encode()) + 600,
                stats,
                config.budget,
                project=assessment.size,
            )[0]
        except ValueError:
            return f"{assessment.size.capitalize()} project · {path}"
        return f"{assessment.size.capitalize()} project · {path}\nStarts with {first.ref}"

    async def sync_proposal(self):
        pending = getattr(self.control, "pending", None)
        widgets = list(self.query(ProjectProposal))
        left = self.query_one("#left")
        left.set_class(bool(pending), "proposing")
        if not pending:
            for widget in widgets:
                await widget.remove()
        elif not widgets:
            from .domain import Mode

            await left.mount(ProjectProposal(pending[1], Mode(self.control.cfg.mode), live=True))

    @on(ProjectProposal.Launch)
    async def launch_proposal(self, event):
        previous = self.control.cfg.mode
        try:
            self.control.cfg.mode = event.mode.value
            await self.control.submit("/launch " + event.title)
        except (ValueError, OSError) as exc:
            self.notify(str(exc), severity="error")
        finally:
            self.control.cfg.mode = previous
        await self.sync_proposal()
        self.query_one(PromptEditor).focus()

    @on(ProjectProposal.Cancel)
    async def cancel_proposal(self):
        await self.control.submit("/cancel")
        await self.sync_proposal()

    @on(TextArea.Changed, "#prompt")
    def changed(self, event):
        value = event.text_area.text
        pasted = sum(value.count(label) for label in event.text_area.pastes)
        hint = self.query_one("#paste-hint", Static)
        hint.display = bool(pasted)
        hint.update(f" {pasted} folded paste{'s' if pasted != 1 else ''} · Ctrl+E expand")
        self.options = (
            suggest(value) if value.startswith("/") and " " not in value and len(value) < 40 else []
        )
        widget = self.query_one("#choices", OptionList)
        widget.clear_options()
        widget.add_options([f"{c.name:12} {c.description}" for c in self.options])
        widget.display = bool(self.options)
        if self.options:
            widget.highlighted = 0

    def move_suggestion(self, delta):
        if not self.options:
            return False
        w = self.query_one("#choices", OptionList)
        w.highlighted = ((w.highlighted or 0) + delta) % len(self.options)
        return True

    def accept_suggestion(self):
        if not self.options:
            return False
        self.query_one(PromptEditor).load_text(
            self.options[self.query_one("#choices", OptionList).highlighted or 0].name + " "
        )
        return True

    @on(OptionList.OptionSelected, "#choices")
    def select_choice(self):
        self.accept_suggestion()

    def hide_suggestions(self):
        self.options = []
        self.query_one("#choices").display = False

    def action_skip_intro(self):
        self.query_one(PromptEditor).focus()

    def cycle_history(self, delta):
        if self.sent:
            self.pos = (self.pos + delta) % len(self.sent)
            self.query_one(PromptEditor).load_text(self.sent[self.pos])

    async def submit_editor(self):
        editor = self.query_one(PromptEditor)
        value = editor.expanded_text()
        if not value.strip():
            return
        if len(value) > 150_000:
            self.notify(
                "The prompt exceeds 150,000 characters. Split it into smaller parts.",
                severity="warning",
            )
            return
        editor.load_text("")
        editor.pastes.clear()
        self.sent = (self.sent + [clean(value)])[-50:]
        self.pos = len(self.sent)
        try:
            await self.control.submit(value)
            await self.sync_proposal()
        except Exception as exc:
            self.write(clean(str(exc)), "ATTENTION")

    async def on_unmount(self):
        await self.control.close()
