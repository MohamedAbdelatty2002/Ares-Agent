"""Runtime-independent state and typed, bounded event contract."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, AsyncIterator, Protocol
from uuid import uuid4

from .config import atomic_json


class Mode(StrEnum):
    AUTO = "AUTO"
    ECO = "ECO"
    FAST = "FAST"
    PRECISION = "PRECISION"
    MAX = "MAX"
    MANUAL = "MANUAL"


MODE_DETAILS = {
    Mode.AUTO: "Adaptive routing / architecture, parallel build + review, verification",
    Mode.ECO: "Small models / sequential execution / lower simulated token usage",
    Mode.FAST: "Fast models / parallel build + review / shorter simulated latency",
    Mode.PRECISION: "Reasoning models / sequential build, review and verification",
    Mode.MAX: "Largest demo models / full review / expanded simulated token allowance",
    Mode.MANUAL: "Your model pipeline / sequential execution / editable per-role routing",
}
ROLES = ("ORCHESTRATOR", "ARCHITECT", "BUILDER", "REVIEWER", "VERIFIER")
MODELS = {
    "reasoner-demo": "OpenAI (simulated)",
    "coder-demo": "Anthropic (simulated)",
    "swift-demo": "OpenAI (simulated)",
    "local-demo": "Local (simulated)",
}


def routing(mode: Mode) -> dict[str, str]:
    if mode == Mode.ECO:
        return dict.fromkeys(ROLES, "local-demo")
    if mode == Mode.FAST:
        return dict.fromkeys(ROLES, "swift-demo")
    if mode in (Mode.MAX, Mode.PRECISION):
        return dict.fromkeys(ROLES, "reasoner-demo")
    return dict(zip(ROLES, ("swift-demo", "reasoner-demo", "coder-demo", "reasoner-demo", "local-demo")))


@dataclass
class Agent:
    role: str
    model: str
    task: str = "Awaiting mission"
    state: str = "standby"
    progress: int = 0
    tokens: int = 0
    elapsed: float = 0
    activity: str = "No tool activity"
    started: float | None = None
    tools: list[str] = field(default_factory=list)


@dataclass
class RuntimeEvent:
    kind: str
    role: str = "ORCHESTRATOR"
    data: dict[str, Any] = field(default_factory=dict)


class AgentRuntime(Protocol):
    """Adapters must emit observable events, never hidden reasoning.

    All tools/files/spend are demo fixtures in SimulatedRuntime. A production
    adapter will own permissions, real accounting, tool execution and cancellation.
    """

    def events(self, prompt: str, mode: Mode) -> AsyncIterator[RuntimeEvent]: ...
    async def check_provider(self, provider: str) -> str: ...
    def set_model(self, role: str, model: str) -> None: ...


@dataclass
class Session:
    id: str = field(default_factory=lambda: uuid4().hex[:8])
    title: str = "Untitled mission"
    prompt: str = ""
    mode: str = "AUTO"
    created: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    status: str = "ready"
    tokens: int = 0
    cost: float = 0.0
    elapsed: float = 0.0
    messages: list[dict[str, str]] = field(default_factory=list)
    routes: dict[str, str] = field(default_factory=lambda: routing(Mode.AUTO))
    diff: str = ""
    logs: list[str] = field(default_factory=list)

    def record(self, label: str, body: str) -> None:
        self.messages.append({"label": label, "body": body[:24000]})
        del self.messages[:-60]


class SessionStore:
    """Atomic local persistence, bounded to 30 sessions and 60 messages/session."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.warning = ""

    def list(self) -> list[Session]:
        try:
            raw = json.loads((self.directory / "sessions.json").read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("Expected session list")
            sessions = []
            for value in raw[:30]:
                item = Session(**{k: v for k, v in value.items() if k in Session.__dataclass_fields__})
                if (item.mode not in Mode._value2member_map_ or not isinstance(item.messages, list)
                        or not all(isinstance(m, dict) and isinstance(m.get("body"), str)
                                   and isinstance(m.get("label"), str) for m in item.messages)):
                    raise ValueError("Invalid session data")
                sessions.append(item)
            return sessions
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            self.warning = f"Session data could not be read: {exc}"
            return []

    def save(self, session: Session) -> None:
        others = [s for s in self.list() if s.id != session.id]
        if self.warning:
            raise OSError(self.warning + "; existing file preserved")
        atomic_json(self.directory / "sessions.json", [asdict(s) for s in [session, *others][:30]])

    def snapshot(self, session: Session) -> None:
        atomic_json(self.directory / "checkpoint.json", asdict(session))

    def checkpoint(self) -> Session | None:
        try:
            return Session(**json.loads((self.directory / "checkpoint.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return None
