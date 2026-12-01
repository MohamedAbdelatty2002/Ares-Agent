"""A small fitted text model for project size. Runs entirely in the local process."""

import re
from collections import Counter
from math import log
from statistics import median

from .efficiency import words

EXAMPLES = {
    "small": (
        "add a greeting function",
        "rename one variable in this file",
        "fix the error message",
        "change the button color",
        "correct the typo in the README",
        "write a unit test for one function",
        "return the date in ISO format",
        "update the version number",
        "add a simple health endpoint",
        "explain a list comprehension",
        "correct the spelling in a menu label",
        "rename a parameter without changing behavior",
        "add one assertion to an existing test",
        "update one default value",
        "fix a typo in the command help",
        "format a single timestamp",
    ),
    "medium": (
        "build a service with tests and a health endpoint",
        "add pagination to an API with validation and tests",
        "implement an upload form and preview",
        "refactor a module and preserve its interface",
        "build a typed API service",
        "design a dashboard with search",
        "create a CLI with config and tests",
        "add a database query and integration tests",
        "implement concurrent independent modules",
        "review this repository",
        "build a terminal application to browse records and filter results",
        "add an interactive file selector with search and keyboard navigation",
        "implement a paginated endpoint and validate input",
        "create a command line parser with tests for invalid arguments",
        "add CSV import and export to the existing application",
        "build a calculator with history and unit tests",
    ),
    "large": (
        "design a multi-tenant platform with authentication, migrations, billing and audit logs",
        "build a distributed event-driven pipeline spanning services and queues",
        "migrate a monorepo with independent applications and infrastructure",
        "implement a complete system with multiple providers, orchestration and checkpoints",
        "redesign authorization and role boundaries across the stack",
        "integrate several subsystems with forward and backward compatibility",
        "build a production dashboard with roles, live updates, API and persistence",
        "refactor the architecture and introduce a new deployment model",
        "build a modular interactive simulator with several visualizations, data sources and comparison modes",
        "implement a multi-service workflow engine with retries recovery and observability",
        "migrate clients and workers across multiple databases with zero downtime",
        "create a collaborative application with real time synchronization version history and access control",
        "design a multi-package plugin ecosystem spanning runtime storage and user interface",
        "build several independent modules and integrate their public contracts",
    ),
}


def features(text):
    unigrams = words(text)
    ordered = [w for w in re.findall(r"[a-z0-9]+", text.casefold()) if w in unigrams]
    return unigrams | {f"{left} {right}" for left, right in zip(ordered, ordered[1:])}


def fit() -> tuple[dict[str, Counter[str]], dict[str, int], set[str]]:
    counts = {
        tier: Counter(term for sample in samples for term in features(sample))
        for tier, samples in EXAMPLES.items()
    }
    return (
        counts,
        {tier: sum(terms.values()) for tier, terms in counts.items()},
        set().union(*counts.values()),
    )


_COUNTS, _TOTALS, _VOCABULARY = fit()


def project_size(prompt: str) -> str:
    prose = re.sub(r"```[\s\S]*?(?:```|$)", " ", prompt)
    prose = "\n".join(dict.fromkeys(prose.splitlines()))
    observed = features(prose) & _VOCABULARY
    terms = len(prose.split())
    if terms >= 125 and len(words(prose)) >= 55:
        return "large"
    if not observed:
        return "medium" if terms >= 24 else "small"
    # Laplace smoothing keeps a previously unseen feature from vetoing a class.
    scores = {
        tier: sum(
            log((counts[word] + 1) / (_TOTALS[tier] + len(_VOCABULARY)))
            for word in sorted(observed)
        )
        for tier, counts in _COUNTS.items()
    }
    result = max(scores, key=lambda tier: scores[tier])
    if result == "small" and terms >= 30:
        return "medium"
    return result


def family(role):
    prefix = role.split("-", 1)[0]
    return {"BUILD": "BUILDER", "CHECK": "REVIEWER"}.get(prefix, prefix)


class LocalUsageModel:
    """Empirical role/model estimates fitted from reported, successful local turns."""

    def __init__(self, samples=()):
        self.samples = tuple(
            row for row in samples if row.get("reported") and row.get("status") == "ok"
        )

    def predict(self, role, model, size, recent=()):
        role = family(role)
        # Cold-start priors disappear as measured observations accumulate.
        prior_out = {
            "ASSISTANT": 400,
            "SPECIALIST": 600,
            "ARCHITECT": 1100,
            "BUILDER": 1800,
            "REPAIR": 1900,
            "REVIEWER": 700,
        }.get(role, 800)
        scale = {"small": 0.75, "medium": 1.0, "large": 1.6}[size]
        prior_in = int((2400 if role in {"REVIEWER", "REPAIR"} else 1600) * scale)
        prior_out = int(prior_out * scale)
        rows = [
            r
            for r in (*self.samples, *recent)
            if family(r["role"]) == role and r.get("reported") and r.get("status") == "ok"
        ]
        matched = [r for r in rows if r["model"] == model]
        rows = (matched or rows)[-32:]
        inputs = [prior_in, *(r["input"] for r in rows)]
        outputs = sorted([prior_out, *(r["output"] for r in rows)])
        return int(median(inputs)), outputs[(3 * len(outputs) - 1) // 4]

    def output_allowance(self, role, model, size, recent, expanded):
        _, predicted = self.predict(role, model.ref, size, recent)
        if expanded or (family(role) in {"BUILDER", "REPAIR"} and size != "small"):
            return model.output
        floor = 2048 if family(role) in {"BUILDER", "REPAIR"} else 768
        return min(model.output, max(floor, predicted * 2 + 256))

    def remaining(self, state, size):
        estimate = 0
        for role, task in state["tasks"].items():
            if role == "VERIFIER" or task["state"] == "complete" or task.get("aggregate"):
                continue
            inputs, output = self.predict(role, task.get("model"), size, state["usage"])
            estimate += inputs + output
        return estimate
