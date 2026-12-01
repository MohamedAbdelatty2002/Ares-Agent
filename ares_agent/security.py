"""Shared ingress, egress and workspace policy."""

import hashlib
import json
import os
import re
import stat
from pathlib import Path

ASSIGN = re.compile(
    r"(?im)(\b(?:[\w-]*(?:api[_-]?key|password|passwd|token|secret|credential|authorization)[\w-]*)\b[\"']?\s*[:=]\s*[\"']?)(?!\[redacted\])[^\s\"',;}{]{4,}"
)
TOKENS = re.compile(
    r"(?i)(?:\bBearer\s+\S+|\b(?:sk-|gh[pousr]_|github_pat_|AIza|AKIA)[A-Za-z0-9_.-]{10,}|-----BEGIN [^\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^\n]*PRIVATE KEY-----|\Z))"
)
_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
SKIP = {
    ".git",
    ".hg",
    ".svn",
    ".ares",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    ".ssh",
    ".aws",
    ".github",
    ".vscode",
    ".idea",
    ".gitmodules",
    ".gitattributes",
    "sitecustomize.py",
    "usercustomize.py",
    "conftest.py",
}
SUFFIXES = {
    ".py",
    ".md",
    ".txt",
    ".toml",
    ".json",
    ".yaml",
    ".yml",
    ".js",
    ".ts",
    ".tsx",
    ".jsx",
    ".css",
    ".html",
    ".sql",
    ".rs",
    ".go",
    ".java",
    ".c",
    ".h",
    ".cpp",
    ".csv",
    ".xml",
    ".tcss",
    ".mjs",
    ".cjs",
    ".mts",
    ".cts",
    ".scss",
    ".sass",
    ".less",
    ".svg",
    ".webmanifest",
    ".vue",
    ".svelte",
    ".astro",
    ".mdx",
    ".glsl",
    ".vert",
    ".frag",
    ".wgsl",
    ".graphql",
    ".gql",
    ".hbs",
    ".njk",
    ".ejs",
    ".pug",
    ".liquid",
}
PROJECT_NAMES = {
    ".gitignore",
    ".editorconfig",
    ".prettierignore",
    ".prettierrc",
    ".prettierrc.json",
    ".dockerignore",
    ".browserslistrc",
    ".nvmrc",
    "license",
    "dockerfile",
    ".env.example",
}
SENSITIVE_NAME = re.compile(r"secret|credential|password|private[_-]?key|\.env\b", re.I)


def review_new_path(name):
    leaf = Path(name)
    return leaf.name.lower() in {
        ".env.example",
        "dockerfile",
    }


def supported_name(leaf):
    return leaf.name.lower() in PROJECT_NAMES or (
        not leaf.name.startswith(".") and leaf.suffix.lower() in SUFFIXES
    )


def sensitive_filename(name):
    parent, _, leaf = name.rpartition("/")
    return SENSITIVE_NAME.search(parent if leaf.lower() == ".env.example" else name)


class WorkspaceIssue(ValueError):
    """A proposed workspace operation can be revised by the agent and user."""

    def __init__(self, name, reason):
        self.summary = ""
        self.name = clean(str(name)).replace("\n", " ")[:400]
        super().__init__(f"{self.name}: {reason}")


def check_text(name, body):
    inspected = body.replace("\r\n", "\n")
    if Path(name).name.lower() == ".env.example":
        for line in body.splitlines():
            if (
                line.strip()
                and not line.lstrip().startswith("#")
                and not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*\s*=\s*", line.strip())
            ):
                raise WorkspaceIssue(
                    name,
                    "Use empty NAME= entries in the environment template and document sample values separately",
                )
        # Mark empty values in the inspection copy so the redactor cannot
        # mistake the next declaration for a multiline credential.
        inspected = re.sub(r"(?m)^([ \t]*[A-Za-z_][A-Za-z_0-9]*[ \t]*=)[ \t]*$", r'\1""', inspected)
    if clean(inspected) == inspected:
        return
    filename = Path(name).name
    if filename in {"package.json", "package-lock.json"} and safe_npm_metadata(
        inspected, include_tree=filename == "package-lock.json"
    ):
        return
    raise WorkspaceIssue(name, "File contains protected data or non-text characters")


def safe_npm_metadata(body, *, include_tree):
    # A package named js-tokens or jsonwebtoken is indexed by name in npm's
    # dependency maps. Ignore only registry version syntax at those locations.
    secrets = (*env_secrets(), *_CONFIGURED_SECRETS.copy())
    if TOKENS.search(body) or _CONTROLS.search(body) or any(secret in body for secret in secrets):
        return False

    def unique(pairs):
        result = dict(pairs)
        if len(pairs) != len(result):
            raise ValueError("Duplicate package metadata key")
        return result

    try:
        manifest = json.loads(body, object_pairs_hook=unique)
        if not isinstance(manifest, dict):
            return False
        packages = manifest.get("packages", {}) if include_tree else {}
        entries = [manifest, *packages.values()] if isinstance(packages, dict) else [manifest]
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for section in (
                "dependencies",
                "devDependencies",
                "peerDependencies",
                "optionalDependencies",
            ):
                versions = entry.get(section)
                if isinstance(versions, dict):
                    for name, version in versions.items():
                        if (
                            isinstance(version, str)
                            and not any(secret in version for secret in secrets)
                            and re.fullmatch(
                                r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*", name
                            )
                            and re.fullmatch(
                                r"(?:latest|next|beta|alpha|\*|[0-9vxX*.<>=^~|+ -]*\d\.[0-9A-Za-zvxX*.<>=^~|+ -]*)",
                                version,
                                re.I,
                            )
                        ):
                            versions[name] = ""
        serialized = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))
        return clean(serialized) == serialized
    except (ValueError, RecursionError):
        return False


PRIVATE_DIRECTORIES: set[Path] = set()
_CONFIGURED_SECRETS: set[str] = set()


def register_secret(value: str) -> str:
    if len(value) >= 4:
        _CONFIGURED_SECRETS.add(value)
    return value


def private_path(path):
    return any(path.is_relative_to(directory) for directory in PRIVATE_DIRECTORIES)


def redact(value: str, secrets=()) -> str:
    for secret in secrets:
        if secret:
            value = value.replace(secret, "[redacted]")
    value = ASSIGN.sub(r"\1[redacted]", TOKENS.sub("[redacted]", value))
    return _CONTROLS.sub("", value.replace("\r\n", "\n"))


def env_secrets():
    return tuple(
        v
        for k, v in os.environ.items()
        if len(v) >= 4 and re.search(r"key|secret|passw|token|credential", k, re.I)
    )


def clean(value: str) -> str:
    return redact(value, (*env_secrets(), *_CONFIGURED_SECRETS.copy()))


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


NPM_LOCK_LIMIT = 4 * 1024 * 1024


def path_for(root: Path, name: str) -> Path:
    if (
        not isinstance(name, str)
        or not name
        or clean(name) != name
        or "\\" in name
        or ":" in name
        or name.startswith("/")
        or len(name) > 400
    ):
        raise WorkspaceIssue(name, "Expected a workspace-relative POSIX path")
    parts = name.split("/")
    if any(
        p in {".", "..", ""}
        or (p.startswith(".") and not (i == len(parts) - 1 and p.lower() in PROJECT_NAMES))
        or p.casefold() in SKIP
        or p.endswith((" ", "."))
        or re.search(r'[<>|*?"\x00-\x1f]', p)
        or re.fullmatch(r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", p)
        for i, p in enumerate(parts)
    ):
        raise WorkspaceIssue(name, "Protected or invalid workspace path")
    path = root.resolve()
    for i, p in enumerate(parts):
        path /= p
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise WorkspaceIssue(name, "Linked paths are protected")
        if i < len(parts) - 1 and path.is_file():
            raise WorkspaceIssue(name, "A parent component is an existing file")
    if (
        private_path(path.resolve())
        or not path.resolve().is_relative_to(root.resolve())
        or sensitive_filename(name)
    ):
        raise WorkspaceIssue(name, "Protected location or credential filename")
    if not supported_name(path):
        raise WorkspaceIssue(
            name,
            "Unsupported file type. Use a project text format such as SVG for artwork, or document an external asset",
        )
    if path.exists() and (
        not stat.S_ISREG(path.stat().st_mode)
        or path.stat().st_nlink != 1
        or path.stat().st_size > (NPM_LOCK_LIMIT if path.name == "package-lock.json" else 256_000)
    ):
        raise WorkspaceIssue(name, "File is not a bounded regular text file")
    return path


def read_text(root, name):
    path = path_for(root, name)
    raw = path.read_bytes()
    try:
        body = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise WorkspaceIssue(name, "Only UTF-8 source files can be read") from None
    check_text(name, body)
    return body, digest(raw)
