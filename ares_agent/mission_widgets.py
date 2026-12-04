"""Read-only mission navigation and the idle project constellation."""

from random import Random
from time import monotonic

from rich.text import Text
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Static


class RewindBar(Static, can_focus=True):
    BINDINGS = [
        Binding("home", "first", "First turn", show=False),
        Binding("end", "live", "Return to live", show=False),
    ]

    def __init__(self):
        super().__init__(id="rewind-bar", markup=False)
        self.position = None
        self.count = 0
        self.dragging = False
        self.tooltip = "Drag to inspect earlier turns. End or Esc returns to live."

    def render(self):
        width = max(4, self.size.width - 32)
        position = self.position if self.position is not None else self.count
        marker = round((width - 1) * position / max(1, self.count))
        label = "LIVE" if self.position is None else f"{position + 1}/{self.count}"
        return Text.assemble(
            (" F5 REWIND  ", "#8391a4"),
            ("─" * marker, "#ac6a55"),
            ("◆", "#ffc176"),
            ("─" * (width - marker - 1), "#484451"),
            (f"  {label}", "#ffc176"),
        )

    def pick(self, x):
        width = max(4, self.size.width - 32)
        fraction = max(0, min(1, (x - 12) / (width - 1)))
        self.app.preview_turn(round(self.count * fraction))

    def on_mouse_down(self, event):
        if event.button == 1:
            self.focus()
            self.app.load_turns()
            self.capture_mouse()
            self.dragging = True
            self.pick(event.x)
            event.stop()

    def on_mouse_move(self, event):
        if self.dragging:
            self.pick(event.x)

    def on_mouse_up(self, event):
        if self.dragging:
            self.dragging = False
            self.release_mouse()
            self.pick(event.x)

    def on_key(self, event):
        if event.key in {"left", "right"}:
            self.app.load_turns()
            index = self.position if self.position is not None else self.count
            self.app.preview_turn(index + (-1 if event.key == "left" else 1))
            event.stop()
            event.prevent_default()

    def action_first(self):
        self.app.load_turns()
        self.app.preview_turn(0)

    def action_live(self):
        self.app.preview_turn(self.count)


class Constellation(ModalScreen):
    def __init__(self, names):
        super().__init__(id="constellation")
        self.names = names
        self.started = monotonic()

    def compose(self):
        yield Static(id="starfield", markup=False)

    def on_mount(self):
        self.set_interval(0.5, self.paint)
        self.paint()

    def paint(self):
        width, height = max(12, self.size.width - 4), max(6, self.size.height - 5)
        frame = int((monotonic() - self.started) * 1.5)
        rng = Random(404)
        rows = [[" "] * width for _ in range(height)]
        for _ in range(min(130, width * height // 17)):
            rows[rng.randrange(height)][(rng.randrange(width) - frame) % width] = rng.choice(".·✧")
        text = Text(" ARES  ·  PROJECT CONSTELLATION\n\n", style="bold #ffc176", no_wrap=True)
        for y, row in enumerate(rows):
            if y % 3 == 1 and y // 3 < len(self.names):
                label = ("✦ " + self.names[y // 3])[: width - 5]
                x = (y * 13 - frame) % max(1, width - len(label))
                text.append("".join(row[:x]), style="#586883")
                text.append(label, style="#ffc176")
                text.append("".join(row[x + len(label) :]), style="#586883")
            else:
                text.append("".join(row), style="#586883")
            text.append("\n")
        text.append(" Press any key to return", style="#8391a4")
        self.query_one(Static).update(text)

    def wake(self, event):
        event.stop()
        event.prevent_default()
        self.dismiss()

    on_key = wake
    on_mouse_down = wake
