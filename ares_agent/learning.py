"""Workspace-scoped failure recall, approved Blocks, and prompt-rule observations."""

import json
import re
from datetime import datetime, timezone

from .efficiency import compact_json, words
from .security import clean, digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS failure_cases(
 id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, pid TEXT NOT NULL, role TEXT NOT NULL,
 symptom TEXT NOT NULL, cause TEXT NOT NULL, remedy TEXT NOT NULL DEFAULT '', verified INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS failure_scope ON failure_cases(workspace,id);
CREATE TABLE IF NOT EXISTS learned_blocks(
 workspace TEXT NOT NULL, id TEXT NOT NULL, argv TEXT NOT NULL, hits INTEGER NOT NULL,
 approved INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(workspace,id)
);
CREATE TABLE IF NOT EXISTS prompt_rules(
 workspace TEXT NOT NULL, quarter TEXT NOT NULL, rule TEXT NOT NULL,
 opportunities INTEGER NOT NULL, misses INTEGER NOT NULL, PRIMARY KEY(workspace,quarter,rule)
);
"""
RULES = {
    "structured reply": "Return one valid structured JSON response.",
    "assigned file scope": "If owned_paths is present, restrict changes to those paths.",
    "read before overwrite": "Use read for existing source files.",
}


def brief(value, limit):
    return " ".join(clean(value).split())[:limit]


class Learning:
    def __init__(self, store):
        self.store = store

    def failure(self, root, pid, role, symptom, cause=""):
        symptom = brief(symptom, 260)
        if not symptom:
            return
        with self.store.connect() as db:
            db.execute(
                """INSERT INTO failure_cases(workspace,pid,role,symptom,cause)
                   SELECT ?,?,?,?,? WHERE NOT EXISTS (
                   SELECT 1 FROM failure_cases WHERE pid=? AND role=? AND symptom=? AND remedy=''
                   )""",
                (
                    str(root),
                    pid,
                    role,
                    symptom,
                    brief(cause, 150) or "Cause unconfirmed",
                    pid,
                    role,
                    symptom,
                ),
            )

    def cases(self, root, query="", *, exclude=None, limit=12):
        terms = words(query) - {"project", "update", "build", "write", "work", "create", "files"}
        with self.store.connect() as db:
            rows = db.execute(
                """SELECT pid,role,symptom,cause,remedy,verified FROM failure_cases
                   WHERE workspace=? ORDER BY id DESC LIMIT 160""",
                (str(root),),
            ).fetchall()
        scored = []
        seen = set()
        for pid, role, symptom, cause, remedy, verified in rows:
            if (role, symptom) in seen or pid == exclude or exclude and not verified:
                continue
            overlap = len(terms & words(f"{symptom} {cause} {remedy}"))
            if query and not overlap:
                continue
            seen.add((role, symptom))
            scored.append((overlap, f"{role} · {symptom} → {cause} → {remedy or 'Fix pending'}"))
        return [line for _, line in sorted(scored, key=lambda pair: -pair[0])[:limit]]

    def observe(self, root, argv):
        encoded = compact_json(argv)
        if len(encoded) > 6000 or clean(encoded) != encoded:
            return
        command = argv[2] if len(argv) > 2 and argv[1] == "-m" else argv[0]
        label = re.sub(r"[^a-z0-9]+", "-", command.rsplit("/", 1)[-1].lower()).strip("-")
        key = (label[:20] or "block") + "-" + digest(encoded.encode())[:12]
        with self.store.connect() as db:
            hits = db.execute(
                """INSERT INTO learned_blocks VALUES(?,?,?,1,0)
                   ON CONFLICT(workspace,id) DO UPDATE SET hits=hits+1 RETURNING hits""",
                (str(root), key, encoded),
            ).fetchone()[0]
        return key if hits == 3 else None

    def blocks(self, root):
        with self.store.connect() as db:
            return db.execute(
                "SELECT id,argv,hits,approved FROM learned_blocks WHERE workspace=? AND hits>=3 ORDER BY approved DESC,hits DESC LIMIT 24",
                (str(root),),
            ).fetchall()

    def block(self, root, key, *, require_approved=True):
        with self.store.connect() as db:
            row = db.execute(
                "SELECT argv,approved FROM learned_blocks WHERE workspace=? AND id=? AND hits>=3",
                (str(root), key),
            ).fetchone()
        if row is None or require_approved and not row[1]:
            raise ValueError("Choose an available workspace Block")
        return json.loads(row[0])

    def approve(self, root, key, argv):
        with self.store.connect() as db:
            if not db.execute(
                "UPDATE learned_blocks SET approved=1 WHERE workspace=? AND id=? AND hits>=3 AND argv=?",
                (str(root), key, compact_json(argv)),
            ).rowcount:
                raise ValueError("Block changed after review")

    def rule(self, root, key, complied):
        now = datetime.now(timezone.utc)
        quarter = f"{now.year}-Q{(now.month - 1) // 3 + 1}"
        with self.store.connect() as db:
            db.execute(
                """INSERT INTO prompt_rules VALUES(?,?,?,1,?)
                   ON CONFLICT(workspace,quarter,rule) DO UPDATE SET
                   opportunities=opportunities+1,misses=misses+excluded.misses""",
                (str(root), quarter, key, int(not complied)),
            )

    def rules(self, root):
        with self.store.connect() as db:
            return db.execute(
                "SELECT quarter,rule,opportunities,misses FROM prompt_rules WHERE workspace=? ORDER BY quarter DESC, misses DESC",
                (str(root),),
            ).fetchall()
