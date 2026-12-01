"""One command registry drives autocomplete and help."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    name: str
    description: str
    usage: str = ""


COMMANDS = [
    Command(*args)
    for args in [
        ("/status", "Project phase, blockers and usage"),
        ("/project", "Create and enter a new workspace folder", "<name>"),
        ("/models", "Choose a model or refresh a provider", "[refresh provider]"),
        ("/plugins", "Browse or manage installed prompt plugins", "[list | install | show | enable | disable | source] [name]"),
        (
            "/concise",
            "Set response style for current and future projects",
            "[normal | concise | terse | ultra]",
        ),
        ("/caveman", "Use terse responses with technical details intact", "[status | off | ultra]"),
        ("/ultracave", "Use short bullets with technical details intact", "[status | off]"),
        ("/usage", "Efficiency, context, cache, retries and timings by role"),
        ("/time", "Worker and model request timings"),
        (
            "/model",
            "Configure team or single-model routing",
            "[auto | provider/model [only] | ROLE provider/model]",
        ),
        ("/access", "Choose workspace publishing permissions", "[review | full]"),
        ("/museum", "Search past failures and fixes", "[search]"),
        ("/blocks", "Review repeated sandbox commands", "[approve id]"),
        ("/rules", "Inspect quarterly prompt-rule observations", "[YYYY-QN]"),
        ("//model", "Model routing alias"),
        ("/new", "Start a new session"),
        ("/reset", "Detach session and clear the terminal with confirmation"),
        ("/clear", "Clear visible output"),
        ("/history", "Search saved projects", "[text]"),
        ("/save", "Save a recoverable checkpoint"),
        ("/title", "Inspect or rename the project", "[title]"),
        ("/retry", "Resume blocked work or rerun a task", "[role]"),
        ("/prompt", "Inspect or append an instruction revision", "[instruction]"),
        ("/undo", "Reverse Ares workspace changes", "[file]"),
        ("/compose", "Set a role sequence for new projects", "[roles | auto]"),
        ("/worktree", "List worktrees or create an isolated checkout", "[name]"),
        ("/snap", "Save or restore project state", "[restore id]"),
        ("/stop", "Pause execution or hold an unfinished task", "[role]"),
        ("/bg", "Continue in a detached local worker"),
        ("/btw", "Ask a side question about the current project", "<question>"),
        ("/memory", "Inspect or search project memory and workspace notes", "[search]"),
        ("/remember", "Save a workspace decision or preference", "<note>"),
        ("/agents", "Inspect agent assignments"),
        ("/tasks", "Show dependency board"),
        ("/learning", "Manage local reusable lessons", "[add | approve | edit | disable | remove]"),
        (
            "/budget",
            "Show remaining work or set a spending limit",
            "[tokens auto | tokens N | seconds N | USD]",
        ),
        ("/resume", "Open and continue a saved project", "[id]"),
        ("/diff", "Inspect proposed changes in a scrollable diff", "[file]"),
        ("/files", "Search and preview workspace files", "[filter]"),
        ("/copy", "Copy the latest agent response"),
        ("/recall", "Inspect original compacted tool output", "<handle>"),
        ("/logs", "Read project event history"),
        (
            "/config",
            "Provider setup and preferences",
            "[setup | codex | provider <name|auto> | auto-apply <on|off>]",
        ),
        ("/help", "Search the command registry", "[text]"),
        ("/launch", "Accept the proposed project title", "[title]"),
        ("/apply", "Apply reviewed changes after confirmation", "[file]"),
        ("/approve", "Confirm the pending operation"),
        ("/cancel", "Dismiss a pending operation or project proposal"),
        ("/tool", "Inspect or run a registered tool", "[name JSON]"),
    ]
]


def fuzzy(query: str, candidate: str) -> int:
    """Subsequence match, with prefix and contiguous matches ranked first."""
    query, candidate = query.lower(), candidate.lower()
    if not query:
        return 1
    if candidate.startswith(query):
        return 1000 - len(candidate)
    if query in candidate:
        return 500 - candidate.index(query)
    position, score = 0, 0
    for char in query:
        index = candidate.find(char, position)
        if index < 0:
            return 0
        score += 10 - min(9, index - position)
        position = index + 1
    return score


def suggest(query: str) -> list[Command]:
    return sorted(
        (c for c in COMMANDS if fuzzy(query, c.name)),
        key=lambda c: fuzzy(query, c.name),
        reverse=True,
    )[:8]
