"""Offline replay of fixed Ares context packages."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from math import ceil
from pathlib import Path

from .context import ContextBroker
from .efficiency import CacheEconomics, bounded_preview, focused_tool_result
from .security import digest
from .token_config import TokenPolicy

_O200K_URL = "https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
_PROMPT = "Build a station monitor.\nKeep cooling threshold 19.50 °C.\nPreserve exit code 2 on sensor failure."
_FAILURE = "ERROR pressure sensor q17 failed with exit code 2\n"
_BODY = "def station_pressure(values):\n    return values.get('sensor')\n"


def _measure():
    cache = os.environ.get("TIKTOKEN_CACHE_DIR", os.environ.get("DATA_GYM_CACHE_DIR"))
    path = Path(cache) if cache else Path(tempfile.gettempdir()) / "data-gym-cache"
    hashes = hashlib.sha1(_O200K_URL.encode(), usedforsecurity=False).hexdigest()
    encoding_file = path / hashes
    # Request the real tokenizer only when the exact asset is already present.
    # tiktoken would otherwise fetch it on the first call.
    if cache != "":
        try:
            expected = "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"
            if hashlib.sha256(encoding_file.read_bytes()).hexdigest() == expected:
                import tiktoken

                encoding = tiktoken.get_encoding("o200k_base")
                return "o200k_base", lambda value: len(encoding.encode_ordinary(value))
        except (ImportError, ValueError, OSError):
            pass
    return "estimate: UTF-8 bytes ÷ 4", lambda value: ceil(len(value.encode()) / 4)


def _fixture():
    def handoff(name):
        return f"{name} checkpoint.\n" + "".join(
            f"Component {i:02d} refreshes diagnostic inventory without changing exposed contracts.\n"
            for i in range(64)
        )

    return {
        "category": "development",
        "requirements": [
            {"id": f"REQ-{i}", "text": line} for i, line in enumerate(_PROMPT.splitlines(), 1)
        ],
        "revisions": [],
        "evidence": ["Verify threshold 19.50 °C and sensor failure exit code 2."],
        "changes": {
            "station.py": {
                "after": _BODY,
                "hash": digest(_BODY.encode()),
                "diff": "--- /dev/null\n+++ b/station.py\n@@ -0,0 +1,2 @@\n"
                + "".join("+" + line for line in _BODY.splitlines(keepends=True)),
            }
        },
        "tasks": {
            "ARCHITECT": {"state": "complete", "output": handoff("Plan"), "deps": []},
            "SPECIALIST": {"state": "complete", "output": handoff("Diagnostics"), "deps": []},
            "BUILDER": {
                "state": "complete",
                "output": handoff("Implementation"),
                "deps": ["ARCHITECT"],
            },
            "REVIEWER": {
                "state": "complete",
                "output": handoff("Review"),
                "deps": ["BUILDER", "SPECIALIST"],
            },
            "REPAIR-1": {
                "state": "pending",
                "output": "",
                "deps": ["BUILDER", "REVIEWER", "SPECIALIST"],
                "repair_findings": _FAILURE.strip(),
            },
        },
    }


def _replay(root, measure, policy, cache=None):
    archive = {}
    role_sizes = {}
    checks = []
    state = _fixture()

    def retain(text):
        checksum = digest(text.encode())
        archive[checksum] = text
        return checksum

    # Unique noisy progress emits an exact failure deep in each tool response.
    raw_logs = [
        "Recording device telemetry\n"
        + "".join(
            (
                _FAILURE
                if i == 42
                else f"Refresh inventory node {n:02d} sample {i:03d} category background for the collected connection metrics.\n"
            )
            for i in range(100)
        )
        for n in range(4)
    ]
    results = [
        {
            "tool": "tests.run",
            "result": (
                bounded_preview(body, tool="tests.run")
                if policy is None
                else focused_tool_result(
                    body, _PROMPT, tool="tests.run", policy=policy, cache=cache
                )
            ),
            "recovery_handle": retain(body),
        }
        for body in raw_logs
    ]
    for role, tools in (("BUILDER", ()), ("REVIEWER", results[:2]), ("REPAIR-1", results)):
        packed, _ = ContextBroker().package(
            state,
            root,
            _PROMPT,
            role,
            64_000,
            tool_results=tools,
            policy=policy,
            retain=retain,
            cache=cache,
        )
        data = json.loads(packed)
        checks.append(data["original_request"] == _PROMPT and len(data["requirements"]) == 3)
        for row in data.get("tool_results", ()):
            # Deduplicated rows can reference an earlier result. Each original
            # still has its own content-addressed recovery pointer.
            checks.append(_FAILURE.rstrip() in archive[row["recovery_handle"]])
            if "result" in row:
                checks.append(_FAILURE.rstrip() in row["result"])
        if role != "BUILDER":
            checks.append(_BODY.splitlines()[0] in data["proposed_changes"]["station.py"])
        role_sizes[role] = {"tokens": measure(packed), "bytes": len(packed.encode())}
    return role_sizes, all(checks)


def run_trial():
    """Compare synthetic replay payloads without model requests or workspace edits."""
    tokenizer, measure = _measure()
    policy = TokenPolicy()
    with tempfile.TemporaryDirectory(prefix="ares-trial-") as temp:
        root = Path(temp)
        baseline, base_ok = _replay(root, measure, None)
        optimized, new_ok = _replay(root, measure, policy)
    before = sum(row["tokens"] for row in baseline.values())
    after = sum(row["tokens"] for row in optimized.values())
    short = "Exit 0\nPressure sensor passed.\n"
    noisy = (
        "Device inventory load\n" + ("Background inventory refresh complete.\n" * 150) + _FAILURE
    )
    cold = focused_tool_result(noisy, _PROMPT, tool="tests.run", policy=policy)
    known_warm = CacheEconomics(0.1, 1.25, True, 8_000)
    warm = focused_tool_result(noisy, _PROMPT, tool="tests.run", policy=policy, cache=known_warm)
    return {
        "tokenizer": tokenizer,
        "scope": "Serialized model-bound context only. No provider or model requests.",
        "cycle": {
            "baseline": baseline,
            "optimized": optimized,
            "baseline_tokens": before,
            "optimized_tokens": after,
            "savings_percent": round(100 * (before - after) / before, 2),
            "required_content_preserved": base_ok and new_ok,
        },
        "no_savings_cases": {
            "short_result": [
                measure(short),
                measure(focused_tool_result(short, _PROMPT, policy=policy)),
            ],
            "warm_cache": {
                "original": measure(noisy),
                "cold_fold": measure(cold),
                "warm_gate": measure(warm),
                "estimated_cost_if_warm_and_unchanged": round((2000 + measure(noisy)) * 0.1, 2),
                "estimated_cost_if_fold_forced": round((2000 + measure(cold)) * 1.25, 2),
                "decision": "Estimated warm-prefix rewrite cost exceeds the retained-input savings.",
            },
        },
    }
