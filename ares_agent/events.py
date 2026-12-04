from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import StrEnum


class Kind(StrEnum):
    PROJECT = "project.created"
    START = "task.started"
    DONE = "task.completed"
    FAILED = "task.failed"
    SPAWN = "agent.spawned"
    STREAM = "agent.streaming"
    HANDOFF = "agent.handoff"
    MODEL = "model.selected"
    ESCALATE = "model.escalated"
    TOOL = "tool.started"
    RESULT = "tool.completed"
    CONTEXT = "context.updated"
    CHECKPOINT = "checkpoint.saved"
    BUDGET = "budget.updated"
    REVIEW = "review.completed"
    PLUGIN = "plugin.active"
    CHECK_FAILED = "check.failed"


@dataclass(frozen=True)
class Event:
    kind: Kind
    role: str
    text: str


@dataclass(frozen=True)
class Decision:
    title: str
    text: str
    choices: tuple[str, ...] = ()
    freeform: bool = False
    choose_any: bool = False


class Bus:
    def __init__(self) -> None:
        self.queue: asyncio.Queue[Event] = asyncio.Queue(maxsize=128)

    async def send(self, kind: Kind, role: str, text: str):
        await self.queue.put(Event(kind, role, text))
