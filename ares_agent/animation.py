"""Deterministic, finite startup frames. No idle animation loop."""
from random import Random

from rich.text import Text

from .config import PALETTE

HELMET = [
    "       .:||||:.       ",
    "     .||||||||||.     ",
    "    /==/====\\==\\    ",
    "   /  / .--. \\  \\   ",
    "   | /_/ /\\ \\_\\ |   ",
    "   | |__|  |__| |   ",
    "    \\  |  |  /    ",
    "     \\_|  |_/     ",
]
WORDMARK = [
    "    AAAAA    RRRRRR   EEEEEEE   SSSSS ",
    "   AA   AA   RR   RR  EE       SS     ",
    "   AAAAAAA   RRRRRR   EEEEE     SSSSS ",
    "   AA   AA   RR  RR   EE            SS",
    "   AA   AA   RR   RR  EEEEEEE   SSSSSS ",
]


class Formation:
    def __init__(self, reduced: bool = False):
        self.reduced = reduced
        self.frame = 999 if reduced else 0

    def skip(self) -> None:
        self.frame = 999

    def render(self, compact: bool = False) -> Text:
        text = Text()
        if compact:
            text.append(" A R E S  /  A G E N T", style=f"bold {PALETTE['crimson']}")
            text.append("\n One prompt. Multiple minds. One execution.", style=PALETTE["muted"])
            return text
        rng = Random(17)
        threshold = min(1, self.frame / 20)
        for row in range(8):
            logo = HELMET[row].ljust(23)
            word = WORDMARK[row - 1] if 1 <= row <= 5 else ""
            if row == 6:
                word = "    A G E N T    /    COMMAND YOUR NEXT"
            if row == 7:
                word = "    One prompt. Multiple minds. One execution."
            line = logo + "  " + word
            for column, char in enumerate(line):
                if char != " " and rng.random() > threshold:
                    char = rng.choice(". : + ")
                ratio = min(1, column / 67)
                color = f"#{255:02x}{int(51 + 52 * ratio):02x}{int(79 - 23 * ratio):02x}"
                if row == 7:
                    color = PALETTE["muted"]
                elif row == 6:
                    color = PALETTE["ember"]
                text.append(char, style=("bold " if row < 6 else "") + color)
            if row < 7:
                text.append("\n")
        # Offset industrial shadow; a darker grounding line, not a second logo.
        text.append("\n" + " " * 28 + "_" * 36, style="#45202A")
        return text
