"""Deterministic demonstration adapter. No network, shell, or file tools."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from .domain import Mode, RuntimeEvent, routing

DEMO_DIFF = """diff --git a/demo/service.py b/demo/service.py
new file mode 100644
--- /dev/null
+++ b/demo/service.py
@@ -0,0 +1,5 @@
+from dataclasses import dataclass
+
+@dataclass(frozen=True)
+class Mission:
+    title: str
diff --git a/demo/test_service.py b/demo/test_service.py
new file mode 100644
--- /dev/null
+++ b/demo/test_service.py
@@ -0,0 +1,2 @@
+def test_mission():
+    assert Mission("Ares").title == "Ares"
"""


class SimulatedRuntime:
    def __init__(self, speed: float = 1.0, inject_error: bool = False):
        self.speed = speed
        self.inject_error = inject_error
        self.overrides: dict[str, str] = {}
        self.cancelled = False

    def set_model(self, role: str, model: str) -> None:
        self.overrides[role] = model

    async def check_provider(self, provider: str) -> str:
        await asyncio.sleep({"OpenAI": .35, "Anthropic": .65, "Local": .95}[provider] * self.speed)
        return "demo ready"

    async def events(self, prompt: str, mode: Mode) -> AsyncIterator[RuntimeEvent]:
        """Bound the producer's own parallel queue as well as the UI queue."""
        self.cancelled = False
        queue: asyncio.Queue[RuntimeEvent | None] = asyncio.Queue(maxsize=32)
        defaults = routing(mode)
        delay = self.speed * (.22 if mode == Mode.FAST else .45)
        factor = .45 if mode == Mode.ECO else 1.5 if mode == Mode.MAX else 1

        async def emit(kind: str, role: str = "ORCHESTRATOR", **data: object) -> None:
            await queue.put(RuntimeEvent(kind, role, data))

        async def phase(role: str, task: str, tool: str, output: str) -> None:
            model = self.overrides.get(role, defaults[role])
            await emit("agent", role, state="active", task=task, model=model, progress=5)
            await emit("tool", role, name=tool, detail=output)
            for step in range(1, 5):
                await asyncio.sleep(delay)
                if self.inject_error and role == "BUILDER" and step == 2:
                    await emit("recovery", role, message="Simulated provider timeout. Retrying once with the same task context.")
                    await asyncio.sleep(delay)
                await emit("usage", role, tokens=int((130 + step * 19) * factor), cost=round(.0018 * factor, 6))
                await emit("agent", role, state="active", progress=step * 23)
            await emit("agent", role, state="complete", progress=100)
            await emit("handoff", role, message=f"{role.title()} complete. Shared mission context passed to the next stage.")

        async def produce() -> None:
            try:
                await phase("ORCHESTRATOR", "Route the mission and allocate a team", "route.select", f"{mode.value} strategy / simulated model catalog")
                await emit("text", text="### Mission brief\n\n")
                await emit("text", text="This is a **scripted interface demonstration** for your prompt. ")
                await emit("text", text="The team will illustrate planning, tool activity, review, and verification.\n\n")
                await phase("ARCHITECT", "Define boundaries and acceptance criteria", "workspace.inspect", "Fixture workspace / 12 example files / no filesystem read")
                await emit("text", text="**Plan**  Establish a small service boundary, build a typed interface, then verify its contract.\n\n")
                if mode in (Mode.AUTO, Mode.FAST, Mode.MAX):
                    async with asyncio.TaskGroup() as group:
                        group.create_task(phase("BUILDER", "Build the service contract", "files.patch", "Simulated: + demo/service.py / 5 lines"))
                        group.create_task(phase("REVIEWER", "Review the proposed contract in parallel", "review.contract", "Simulated static contract review / feedback shared with builder"))
                else:
                    await phase("BUILDER", "Build the service contract", "files.patch", "Simulated: + demo/service.py / 5 lines")
                    await phase("REVIEWER", "Review the completed contract", "review.contract", "Simulated sequential review / public interface checked")
                await emit("diff", diff=DEMO_DIFF)
                await emit("text", text="```python\nfrom dataclasses import dataclass\n\n@dataclass(frozen=True)\nclass Mission:\n    title: str\n```\n\n")
                await phase("VERIFIER", "Verify the sample acceptance criteria", "tests.run", "Simulated result: 4 fixture checks passed. No tests were executed.")
                for chunk in ["### Demonstration complete\n\n", "The shared handoff stayed in this conversation. ", "Two file changes and four passing checks were **simulated**, ", "with no project files modified or API calls made.\n\n", "Use `/diff` to inspect the fixture, `/logs` for observable events, or `/model` to change the next pipeline."]:
                    await emit("text", text=chunk)
                    await asyncio.sleep(delay / 2)
                await emit("done")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await emit("error", message=f"Demo runtime failed: {exc}")
            finally:
                # Cancellation must never wait on a full queue after its reader exits.
                task = asyncio.current_task()
                if task is not None and not task.cancelling():
                    await queue.put(None)

        producer = asyncio.create_task(produce())
        try:
            while (event := await queue.get()) is not None:
                yield event
        finally:
            producer.cancel()
            await asyncio.gather(producer, return_exceptions=True)
