"""Small character-cell graphics for the terminal dashboard."""

from hashlib import blake2s
from math import atan2, pi, tau
from random import Random

from rich.text import Text

from .token_metrics import estimate_tokens

STEEL = "#8391a4"
AMBER = "#ffc176"


def forge(elapsed):
    stage = min(3, int(elapsed / 0.34))
    spark = elapsed % 0.34 < 0.13 and stage < 3
    line = "  *  +" if spark else "      "
    hammer = "╲" if spark else "⌐"
    return Text.assemble(
        (f"   {hammer} Hammer{line}  ", AMBER if spark else STEEL),
        ("◆" + "═" * (3 + 2 * stage) + "▷", "bold #ff674b" if spark else AMBER),
        (
            f"   {('Terminal', 'Workspace', 'Catalog', 'Ready')[stage]}\n      ▔▔▔▔▔╲___╱▔▔▔▔▔",
            STEEL,
        ),
    )


def embers(width, frame, *, victory=False):
    rng = Random(frame // 4 ^ 941)
    rows = [[" "] * max(1, width) for _ in range(2)]
    for _ in range(min(12, max(2, width // (8 if victory else 29)))):
        x = rng.randrange(len(rows[0]))
        age = (frame + rng.randrange(4)) % 4
        rows[1 - age // 2][x] = ".·✦ "[age]
    return Text.assemble(
        ("".join(rows[0]) + "\n", "#8c5240"),
        ("".join(rows[1]), AMBER if victory else "#915033"),
        no_wrap=True,
    )


def radar(paths, recent, repairs, sweep, blink):
    center_x, center_y = 8, 2
    grid = [[(" ", STEEL)] * 17 for _ in range(5)]
    for y, row in enumerate(grid):
        for x in range(len(row)):
            dx, dy = x - center_x, (y - center_y) * 3
            distance = dx * dx + dy * dy
            if 32 <= distance <= 57:
                row[x] = ("·", "#455966")
            angle = atan2(dy, dx) % tau
            if distance <= 58 and abs((angle - sweep + pi) % tau - pi) < 0.30:
                row[x] = ("·", "#497a70")
    grid[center_y][center_x] = ("⊕", "#8db6ad")
    for path in paths[:28]:
        first, second = blake2s(path.encode(), digest_size=2).digest()
        y, x = second % 5, 2 + first % 13
        color = "#ff5668" if repairs[path] else AMBER if path in recent else "#88bdb0"
        grid[y][x] = ("◌" if repairs[path] and blink else "●", color)
    result = Text(f"RADAR  ·  {len(paths)} tracked\n", style=f"bold {STEEL}")
    for row in grid:
        for char, color in row:
            result.append(char, style=color)
        result.append("\n")
    if paths:
        result.append("  ".join(path.rsplit("/", 1)[-1] for path in paths[:2])[:27], style=STEEL)
    return result


def charge(row):
    if row.get("reported"):
        return row.get("input", 0) + row.get("output", 0)
    return estimate_tokens(
        sum(row.get(k, 0) for k in ("fixed_bytes", "task_bytes", "history_bytes"))
    )


def waterfall(usage):
    rows = usage[-12:]
    if not rows:
        return Text()
    values = [charge(row) for row in rows]
    scale = max(1, *values)
    result = Text("TOKEN WATERFALL\n", style=f"bold {STEEL}")
    for level in (2, 1, 0):
        for row, value in zip(rows, values):
            height = round(24 * value / scale) - level * 8
            color = AMBER if value == scale else "#64bece" if row.get("reported") else STEEL
            result.append(" ▁▂▃▄▅▆▇█"[max(0, min(8, height))] + " ", style=color)
        result.append("\n")
    peak = values.index(scale) if scale in values else 0
    row = rows[peak]
    tags = {"history_bytes": "history", "task_bytes": "task context", "fixed_bytes": "instructions"}
    context = row.get("context_label") or tags[max(tags, key=lambda key: row.get(key, 0))]
    value = f"{values[peak] / 1000:.1f}k" if values[peak] >= 1000 else str(values[peak])
    result.append(f"{'+' if row.get('reported') else '~'}{value} · {context}", style=AMBER)
    return result


def budget_arc(state):
    spent = state.get("usage", ())
    limits = []
    if state.get("tokens") is not None:
        limits.append(sum(row.get("charged_tokens", 0) for row in spent) / max(1, state["tokens"]))
    if state.get("budget") is not None and all(row.get("cost") is not None for row in spent):
        cost = sum(row["cost"] for row in spent)
        limits.append(cost / state["budget"] if state["budget"] else float(bool(cost)))
    if not limits:
        return None, Text()
    remaining = max(0, 1 - max(limits))
    outline = ("○", "◴", "◑", "◕", "●")[round(4 * remaining)]
    return remaining, Text(
        f"{outline} {remaining:.0%}", style="#ff6374" if remaining <= 0.15 else AMBER
    )


def victory(state):
    finished = [row for row in state["usage"] if row.get("status") != "reserved"]
    count = sum(charge(row) for row in finished if row.get("reported"))
    result = f"⛨  MISSION COMPLETE · {count:,} reported tok"
    if finished and all(row.get("cost") is not None for row in finished):
        result += f" · ${sum(row['cost'] for row in finished):.2f}"
    return result
