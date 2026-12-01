"""Install and run declarative Ares plugins from the first-party catalog."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files

import httpx

SCHEMA = """
CREATE TABLE IF NOT EXISTS prompt_plugins(
    name TEXT PRIMARY KEY, version INTEGER NOT NULL,
    enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)), sources TEXT NOT NULL
);
"""
PACK_LIMIT = 16_000
ROLES = {"ARCHITECT", "SPECIALIST", "BUILDER", "REPAIR", "REVIEWER", "ASSISTANT"}


@dataclass(frozen=True)
class CatalogEntry:
    name: str
    title: str
    version: int
    description: str
    revision: str = ""
    checksum: str = ""

    @property
    def filename(self):
        return f"{self.name}-v{self.version}.json"

    @property
    def source(self):
        path = f"ares_agent/plugin_packs/{self.filename}"
        if self.revision:
            return f"https://raw.githubusercontent.com/Trevohack/Ares-Agent/{self.revision}/{path}"
        return f"Bundled · {path}"


DESIGN = CatalogEntry(
    "design-studio", "Design Studio", 2, "Frontend art direction, responsive UI and HTML checks"
)
CATALOG = {DESIGN.name: DESIGN}


def _terms(text, values):
    return any(re.search(rf"(?<!\w){re.escape(value)}(?!\w)", text, re.I) for value in values)


@dataclass(frozen=True)
class PluginPack:
    entry: CatalogEntry
    categories: tuple[str, ...]
    signals: tuple[str, ...]
    conflicts: tuple[str, ...]
    overrides: tuple[str, ...]
    suffixes: tuple[str, ...]
    directories: tuple[str, ...]
    filenames: tuple[str, ...]
    context_files: tuple[str, ...]
    role_notes: dict[str, str]
    variants: tuple[tuple[tuple[str, ...], str], ...]
    checks: tuple[str, ...]

    def matches(self, category, brief):
        return (
            category in self.categories
            and _terms(brief, self.signals)
            and (not _terms(brief, self.conflicts) or _terms(brief, self.overrides))
        )

    def guidance(self, task, role, brief):
        note = self.role_notes.get(role)
        if not note:
            return ""
        paths = task.get("paths", ())
        if paths and (self.suffixes or self.directories or self.filenames):
            if not any(self.owns(path) for path in paths):
                return ""
        if role in {"ARCHITECT", "BUILDER"}:
            for triggers, addition in self.variants:
                if _terms(brief, triggers):
                    note += " " + addition
                    break
        return f" {self.entry.title} (guidance within user scope): {note}"

    def owns(self, path):
        parts = path.casefold().split("/")
        return (
            path.casefold().endswith(self.suffixes)
            or parts[-1] in self.filenames
            or any(part in self.directories for part in parts[:-1])
        )


def _words(value, limit=64):
    if (
        not isinstance(value, list)
        or len(value) > limit
        or any(not isinstance(word, str) or not word.strip() or len(word) > 80 for word in value)
    ):
        raise ValueError("Invalid plugin selector list")
    return tuple(word.casefold() for word in value)


def _note(value):
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > 750:
        raise ValueError("Invalid plugin guidance")
    return value.strip()


def decode(entry, raw):
    """Accept only the native schema and known verifier identifiers."""
    from .verification import PLUGIN_CHECKS

    if len(raw) > PACK_LIMIT:
        raise ValueError("Plugin pack exceeds the size limit")
    data = json.loads(raw)
    fields = {
        "format",
        "name",
        "version",
        "categories",
        "signals",
        "conflicts",
        "overrides",
        "suffixes",
        "directories",
        "filenames",
        "context_files",
        "role_notes",
        "variants",
        "checks",
    }
    if (
        not isinstance(data, dict)
        or set(data) != fields
        or type(data["format"]) is not int
        or data["format"] != 1
        or data["name"] != entry.name
        or type(data["version"]) is not int
        or data["version"] != entry.version
    ):
        raise ValueError("Unsupported plugin format, name or version")
    categories = _words(data["categories"], 3)
    checks = _words(data["checks"], 8)
    roles = data["role_notes"]
    variants = data["variants"]
    if (
        set(categories) - {"development", "review", "conversation"}
        or set(checks) - PLUGIN_CHECKS.keys()
        or not isinstance(roles, dict)
        or roles.keys() - ROLES
        or not isinstance(variants, list)
        or len(variants) > 8
        or any(not isinstance(item, list) or len(item) != 2 for item in variants)
    ):
        raise ValueError("Unsupported plugin role, check or variant")
    return PluginPack(
        entry,
        categories,
        _words(data["signals"]),
        _words(data["conflicts"]),
        _words(data["overrides"]),
        _words(data["suffixes"]),
        _words(data["directories"]),
        _words(data["filenames"]),
        _words(data["context_files"], 6),
        {role: _note(note) for role, note in roles.items()},
        tuple((_words(terms), _note(note)) for terms, note in variants),
        checks,
    )


def _bundled(entry):
    return files("ares_agent").joinpath("plugin_packs", entry.filename).read_bytes()


def lookup(name):
    entry = CATALOG.get(name.casefold())
    if entry is None:
        raise ValueError(f"Unknown plugin. Available: {', '.join(CATALOG)}")
    return entry


def status(store, entry):
    with store.connect() as db:
        row = db.execute(
            "SELECT version, enabled FROM prompt_plugins WHERE name=?", (entry.name,)
        ).fetchone()
    if row is None:
        return "available"
    if row["version"] != entry.version:
        return "reinstall required"
    return "enabled" if row["enabled"] else "disabled"


def set_enabled(store, entry, enabled):
    with store.connect() as db:
        cursor = db.execute(
            "UPDATE prompt_plugins SET enabled=? WHERE name=? AND version=?",
            (enabled, entry.name, entry.version),
        )
        if cursor.rowcount != 1:
            raise ValueError(f"Run /plugins install {entry.name} first.")


def installed_source(store, entry):
    with store.connect() as db:
        row = db.execute(
            "SELECT sources FROM prompt_plugins WHERE name=? AND version=?",
            (entry.name, entry.version),
        ).fetchone()
    if row is None:
        raise ValueError(f"Run /plugins install {entry.name} first.")
    return row["sources"]


def migrate(db):
    """Replace the old reference cache with the native design pack, preserving its toggle."""
    if db.execute(
        "SELECT 1 FROM prompt_plugins WHERE name=? AND version=1", (DESIGN.name,)
    ).fetchone():
        raw = _bundled(DESIGN)
        decode(DESIGN, raw)
        db.execute(
            "UPDATE prompt_plugins SET version=?, sources=? WHERE name=? AND version=1",
            (DESIGN.version, raw.decode("utf-8"), DESIGN.name),
        )


async def _download(entry, client):
    if not re.fullmatch(r"[0-9a-f]{40}", entry.revision) or not re.fullmatch(
        r"[0-9a-f]{64}", entry.checksum
    ):
        raise ValueError("Remote plugin catalog entries require a revision and checksum")
    data = bytearray()
    try:
        async with asyncio.timeout(25), client.stream("GET", entry.source) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > PACK_LIMIT:
                    raise ValueError("Plugin pack exceeds the size limit")
                data.extend(chunk)
    except (httpx.HTTPError, TimeoutError) as exc:
        raise ValueError(f"Ares plugin download failed ({type(exc).__name__}).") from None
    if sha256(data).hexdigest() != entry.checksum:
        raise ValueError("Ares plugin checksum did not match")
    return bytes(data)


async def install(store, entry, client=None):
    if entry.revision:
        if client is None:
            async with httpx.AsyncClient(
                follow_redirects=False, timeout=12, trust_env=False
            ) as http:
                raw = await _download(entry, http)
        else:
            raw = await _download(entry, client)
    else:
        raw = await asyncio.to_thread(_bundled, entry)
    decode(entry, raw)

    def save():
        with store.connect() as db:
            db.execute(
                """INSERT INTO prompt_plugins VALUES(?, ?, 1, ?)
                ON CONFLICT(name) DO UPDATE SET
                version=excluded.version, enabled=1, sources=excluded.sources""",
                (entry.name, entry.version, raw.decode("utf-8")),
            )

    await asyncio.to_thread(save)


def active_for(store, category, brief):
    with store.connect() as db:
        rows = db.execute(
            "SELECT name, version, sources FROM prompt_plugins WHERE enabled=1 ORDER BY name"
        ).fetchall()
    active = []
    for name, version, source in rows:
        entry = CATALOG.get(name)
        if entry is None or entry.version != version:
            continue
        pack = decode(entry, source.encode("utf-8"))
        if pack.matches(category, brief):
            active.append(pack)
    return tuple(active)
