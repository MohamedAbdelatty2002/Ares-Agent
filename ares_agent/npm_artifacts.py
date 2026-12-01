"""Generate npm's own lockfile from a snapshot of the approved package manifests."""

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from .changes import current
from .context import inventory
from .security import NPM_LOCK_LIMIT, clean, digest, path_for
from .verification import process


class NpmArtifactError(ValueError):
    pass


DEPENDENCIES = ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies")
PACKAGE = r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*"
REGISTRY = "https://registry.npmjs.org/"


@dataclass(frozen=True)
class LockRequest:
    lock_path: str
    manifests: tuple[tuple[str, str], ...]
    existing: str | None
    base_hash: str | None
    fingerprint: str
    decision_text: str
    cache: Path | None = None


def _object(text, filename):
    try:
        obj = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        raise NpmArtifactError(f"{filename} must contain valid JSON") from None
    if not isinstance(obj, dict):
        raise NpmArtifactError(f"{filename} must contain a JSON object")
    return obj


def _registry_spec(spec):
    if not isinstance(spec, str):
        return False
    if spec.startswith("npm:"):
        alias = re.fullmatch(rf"npm:({PACKAGE})(?:@([^@]*))?", spec)
        return bool(alias and _registry_spec(alias[2] or "*"))
    return not spec.startswith((".", "/", "\\")) and bool(
        re.fullmatch(r"[a-zA-Z0-9_.*+^~<>=| -]*", spec)
    )


def _validate_manifest(data, path):
    for section in DEPENDENCIES:
        entries = data.get(section, {})
        if not isinstance(entries, dict):
            raise NpmArtifactError(f"{path}: {section} must map package names to versions")
        for name, spec in entries.items():
            if not re.fullmatch(PACKAGE, name) or not _registry_spec(spec):
                raise NpmArtifactError(f"{path}: {name} needs a public npm registry version or tag")
    overrides = [data.get("overrides", {})]
    while overrides:
        entry = overrides.pop()
        if isinstance(entry, dict):
            overrides.extend(entry.values())
        elif not _registry_spec(entry) and not (
            isinstance(entry, str) and re.fullmatch(rf"\${PACKAGE}", entry)
        ):
            raise NpmArtifactError(
                f"{path}: npm overrides must use registry versions or package references"
            )


@lru_cache(maxsize=4096)
def _matches(parts, pattern):
    if not pattern:
        return not parts
    if pattern[0] == "**":
        return _matches(parts, pattern[1:]) or bool(parts and _matches(parts[1:], pattern))
    return bool(parts and fnmatchcase(parts[0], pattern[0]) and _matches(parts[1:], pattern[1:]))


def _workspace_members(root, changes, parent, config):
    if isinstance(config, dict):
        config = config.get("packages")
    if not isinstance(config, list) or not all(
        isinstance(p, str)
        and len(p) <= 200
        and re.fullmatch(r"[\w@.*?/-]+", p)
        and not any(part in {"", ".", ".."} for part in p.split("/"))
        for p in config
    ):
        raise NpmArtifactError("Use relative npm workspace paths or globs such as packages/*")
    if not config:
        return []
    # npm resolves workspace globs in the temporary snapshot. Preserve the
    # matching directory structure, including manifest-only staged subprojects.
    names = inventory(root)
    if len(names) >= 3000:
        raise NpmArtifactError(
            "Workspace inventory is incomplete; resolve this monorepo lockfile with npm"
        )
    members = []
    for name in sorted(set(names) | set(changes)):
        path = PurePosixPath(name)
        if path.name != "package.json" or path.parent == parent or not path.is_relative_to(parent):
            continue
        relative = path.parent.relative_to(parent).parts
        if any(_matches(relative, tuple(pattern.split("/"))) for pattern in config):
            members.append(name)
    return members


def _validate_lock(body, members):
    data = _object(body, "package-lock.json")
    packages = data.get("packages")
    if (
        data.get("lockfileVersion") not in (2, 3)
        or not isinstance(packages, dict)
        or "" not in packages
    ):
        raise NpmArtifactError("npm lockfile version 2 or 3 with a root package is required")
    for path, entry in packages.items():
        if (
            not isinstance(entry, dict)
            or path
            and any(p in {"", ".", ".."} or "\\" in p or ":" in p for p in path.split("/"))
        ):
            raise NpmArtifactError("Invalid npm lockfile package path")
        resolved = entry.get("resolved")
        if entry.get("link"):
            if not isinstance(resolved, str) or resolved not in members:
                raise NpmArtifactError("The npm lockfile links outside the selected workspaces")
        elif resolved is not None:
            if not isinstance(resolved, str):
                raise NpmArtifactError("Invalid npm lockfile package location")
            address = urlsplit(resolved)
            if (
                address.scheme != "https"
                or address.netloc != "registry.npmjs.org"
                or address.query
                or address.fragment
            ):
                raise NpmArtifactError(
                    "The lockfile contains a dependency outside the public npm registry"
                )
        _validate_manifest(entry, f"lock entry {path or '(root)'}")
    return data


def lock_request(root, changes, lock_path="package-lock.json"):
    target = PurePosixPath(lock_path)
    if target.name != "package-lock.json":
        raise NpmArtifactError("Expected an npm package-lock.json path")
    path_for(root, lock_path)
    parent = target.parent
    root_manifest = (parent / "package.json").as_posix()

    def source(name):
        path_for(root, name)
        if name in changes:
            return changes[name]["after"]
        return current(root, name)[0]

    text = source(root_manifest)
    if text is None:
        raise NpmArtifactError(f"Stage {root_manifest} before generating {lock_path}")
    data = _object(text, root_manifest)
    members = _workspace_members(root, changes, parent, data.get("workspaces", []))
    manifests = []
    dependencies = set()
    for name in [root_manifest, *members]:
        body = text if name == root_manifest else source(name)
        if body is None:
            continue
        manifest = _object(body, name)
        _validate_manifest(manifest, name)
        dependencies.update(pkg for section in DEPENDENCIES for pkg in manifest.get(section, {}))
        manifests.append((PurePosixPath(name).relative_to(parent).as_posix(), body))
    existing, base_hash = current(root, lock_path)
    if existing is not None:
        seed = _object(existing, lock_path)
        if seed.get("lockfileVersion") in (2, 3) and seed.get("packages") == {}:
            # npm creates this placeholder when initialized before a manifest
            # exists. Keep its disk hash for the separate overwrite decision.
            existing = None
        else:
            _validate_lock(existing, {str(PurePosixPath(name).parent) for name, _ in manifests[1:]})
    fingerprint = digest(json.dumps([lock_path, manifests, base_hash], ensure_ascii=False).encode())
    packages = ", ".join(sorted(dependencies)) or "(none)"
    details = (
        f"Generate {lock_path} from {root_manifest} with npm. Resolve dependencies against "
        f"{REGISTRY} and verify a clean install (npm ci) in a temporary directory with "
        f"install scripts disabled. Stage the resulting lockfile for the normal file review.\n\n"
        f"Direct dependencies: {packages}"
    )
    return LockRequest(lock_path, tuple(manifests), existing, base_hash, fingerprint, details)


def _npm():
    node = shutil.which("node")
    launcher = shutil.which("npm")
    if not node or not launcher:
        raise NpmArtifactError("Install Node.js and npm to generate the lockfile")
    cli = Path(launcher).resolve()
    if cli.name != "npm-cli.js":
        cli = Path(node).resolve().parent / "node_modules/npm/bin/npm-cli.js"
    if not cli.is_file():
        raise NpmArtifactError("The npm CLI could not be located beside Node.js")
    return [node, str(cli)]


async def generate_lock(request):
    npm = _npm()
    with tempfile.TemporaryDirectory(prefix="ares-npm-") as scratch:
        base = Path(scratch)
        project = base / "project"
        cache = request.cache or base / "cache"
        for name, body in request.manifests:
            path = project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body.encode())
        lock = project / "package-lock.json"
        if request.existing is not None:
            lock.write_bytes(request.existing.encode())
        env = {k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "LANG"}}
        for name in ("user.npmrc", "global.npmrc"):
            (base / name).write_text("", encoding="utf-8")
        env.update(
            PATH=str(Path(npm[0]).resolve().parent),
            HOME=str(base),
            USERPROFILE=str(base),
            TMPDIR=str(base),
            TEMP=str(base),
            TMP=str(base),
            NPM_CONFIG_USERCONFIG=str(base / "user.npmrc"),
            NPM_CONFIG_GLOBALCONFIG=str(base / "global.npmrc"),
            NPM_CONFIG_CACHE=str(cache),
            NPM_CONFIG_UPDATE_NOTIFIER="false",
            NPM_CONFIG_REGISTRY=REGISTRY,
        )

        async def run(args):
            try:
                timeout = 15 if args[0] == "config" else 300
                code, out = await process(
                    [*npm, *args], project, timeout=timeout, env=env, limit=5000
                )
            except (TimeoutError, OSError) as exc:
                detail = str(exc) or "timed out while resolving or downloading packages"
                raise NpmArtifactError(f"npm {args[0]} could not finish: {detail}") from None
            if code:
                raise NpmArtifactError(f"npm {args[0]} exited {code}: {clean(out).strip()[-1800:]}")
            return out.strip()

        # Older npm releases silently accept unknown flags, so probe the actual
        # installed options before allowing network resolution.
        if await run(["config", "get", "allow-git"]) not in {"all", "root", "none"}:
            raise NpmArtifactError(
                "Update npm to a version supporting allow-git, allow-remote, allow-directory and allow-file"
            )
        flags = [
            "--ignore-scripts",
            "--no-audit",
            "--no-fund",
            "--prefer-offline",
            "--fetch-retries=1",
            "--fetch-timeout=20000",
            "--allow-git=none",
            "--allow-directory=root" if len(request.manifests) > 1 else "--allow-directory=none",
            "--allow-file=none",
            "--allow-remote=none",
        ]
        await run(["install", "--package-lock-only", "--package-lock=true", *flags])
        if not lock.is_file() or lock.stat().st_size > NPM_LOCK_LIMIT:
            raise NpmArtifactError("npm did not produce a bounded package-lock.json")
        body = lock.read_text(encoding="utf-8")
        _validate_lock(body, {str(PurePosixPath(name).parent) for name, _ in request.manifests[1:]})
        await run(["ci", *flags])
        return body
