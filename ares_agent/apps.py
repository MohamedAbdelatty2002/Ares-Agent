"""Read-only app catalog, account links and bounded data adapters."""

import asyncio
import base64
import binascii
import json
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import httpx

from . import gmail_auth
from .security import clean, register_secret
from .setup import native_ring

SCHEMA = """
CREATE TABLE IF NOT EXISTS app_links(
    name TEXT PRIMARY KEY, account TEXT NOT NULL, auth TEXT NOT NULL, secret_ref TEXT NOT NULL
);
"""
GITHUB = "https://api.github.com"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
KEYRING = "ares-agent-apps"


@dataclass(frozen=True)
class App:
    label: str
    token_env: str
    profile_url: str
    profile_key: str
    operations: dict[str, str]
    reader: Callable


def app_spec(name):
    if name not in CATALOG:
        raise ValueError(f"Choose an app from {', '.join(CATALOG)}.")
    return CATALOG[name]


def describe(name):
    spec = app_spec(name)
    return "\n".join(
        f"/apps {name} {action}" + (f" <{target}>" if target else "")
        for action, target in spec.operations.items()
    )


def mentions(prompt):
    pattern = r"(?<![\w@/])@(" + "|".join(map(re.escape, CATALOG)) + r")(?![\w./-])"
    return tuple(dict.fromkeys(re.findall(pattern, prompt.casefold())))


def linked(store):
    with store.connect() as db:
        return {row["name"]: dict(row) for row in db.execute("SELECT * FROM app_links")}


def validate(name, action, target):
    spec = app_spec(name)
    if action not in spec.operations:
        raise ValueError(f"Choose a {spec.label} operation.\n{describe(name)}")
    if bool(target) != bool(spec.operations[action]):
        raise ValueError(f"Use /apps {name} {action} " + spec.operations[action])
    if name == "github" and target:
        pattern = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}"
        repo, _, _ = target.partition("#")
        if action == "issue":
            pattern += r"#[1-9][0-9]{0,8}"
        if not re.fullmatch(pattern, target) or repo.rsplit("/", 1)[-1] in {".", ".."}:
            raise ValueError(f"Provide a GitHub {spec.operations[action]}.")
    if name == "gmail" and (
        (action == "read" and not re.fullmatch(r"[A-Za-z0-9_-]{1,96}", target))
        or (action == "search" and len(target) > 360)
    ):
        raise ValueError(f"Provide a Gmail {spec.operations[action]} within 360 characters.")


def session():
    return httpx.AsyncClient(timeout=12, trust_env=False, follow_redirects=False)


async def get(client, url, token, *, params=None):
    headers = {"Authorization": "Bearer " + token}
    if url.startswith(GITHUB + "/"):
        headers["Accept"] = "application/vnd.github+json"
    content = bytearray()
    try:
        async with client.stream("GET", url, params=params, headers=headers) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                if len(content) + len(chunk) > 1_000_000:
                    raise ValueError("The app response is too large. Use a narrower read.")
                content.extend(chunk)
        return json.loads(content)
    except httpx.HTTPStatusError as exc:
        raise ValueError(
            f"App request failed (HTTP {exc.response.status_code}). Check access or reconnect."
        ) from None
    except httpx.HTTPError:
        raise ValueError("App request failed. Check your connection and try again.") from None


def text(value, limit=240):
    return clean(str(value or ""))[:limit]


async def github_token(directory, account=""):
    cli = shutil.which("gh")
    if not cli:
        raise ValueError("Install GitHub CLI and run gh auth login, or set ARES_GITHUB_TOKEN.")
    argv = [str(Path(cli).resolve()), "auth", "token", "--hostname", "github.com"]
    if account:
        argv.extend(["--user", account])
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        not in {
            "GH_TOKEN",
            "GITHUB_TOKEN",
            "GH_ENTERPRISE_TOKEN",
            "GITHUB_ENTERPRISE_TOKEN",
        }
    }
    env["GH_PROMPT_DISABLED"] = "1"
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=directory,
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(10):
            output, _ = await proc.communicate()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    token = output.decode(errors="replace").strip()
    if proc.returncode or not re.fullmatch(r"[A-Za-z0-9_-]{12,512}", token):
        raise ValueError("Sign in with gh auth login --hostname github.com, then reconnect GitHub.")
    return register_secret(token)


class Apps:
    def __init__(self, store):
        self.store = store

    async def account(self, client, name, token):
        spec = app_spec(name)
        result = await get(client, spec.profile_url, token)
        account = result.get(spec.profile_key) if isinstance(result, dict) else None
        if not isinstance(account, str) or not account or len(account) > 254:
            raise ValueError("The app did not identify the signed-in account.")
        return account

    async def connect(self, name, client_path=""):
        spec = app_spec(name)
        env_token = os.getenv(spec.token_env, "").strip()
        credentials = None
        async with session() as client:
            if env_token and not client_path:
                auth, token = "env", register_secret(env_token)
            elif name == "github":
                if client_path:
                    raise ValueError("Use /apps connect github after signing in with gh.")
                auth, token = "gh", await github_token(self.store.home)
            elif name == "gmail":
                path = client_path or os.getenv("ARES_GMAIL_CLIENT_FILE")
                if not path:
                    raise ValueError("Use /apps connect gmail <Desktop OAuth client JSON file>.")
                ring = native_ring()
                desktop = await asyncio.to_thread(gmail_auth.desktop_client, path)
                auth = "oauth"
                token, credentials = await gmail_auth.authorize(client, desktop)
            else:
                raise ValueError(f"Set {spec.token_env} before connecting {spec.label}.")
            account = await self.account(client, name, token)
        ref = uuid4().hex if credentials else ""
        if credentials:
            try:
                await asyncio.to_thread(ring.set_password, KEYRING, ref, json.dumps(credentials))
            except Exception:
                raise ValueError(
                    "Gmail credentials could not be saved in the OS keyring."
                ) from None
        try:
            with self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                old = db.execute(
                    "SELECT secret_ref FROM app_links WHERE name=?", (name,)
                ).fetchone()
                db.execute(
                    "INSERT OR REPLACE INTO app_links VALUES(?, ?, ?, ?)",
                    (name, account, auth, ref),
                )
        except Exception:
            if ref:
                await self.erase(ref)
            raise
        if old and old[0]:
            await self.erase(old[0])
        return text(account)

    async def erase(self, ref):
        try:
            await asyncio.to_thread(native_ring().delete_password, KEYRING, ref)
        except Exception:
            return False
        return True

    async def disconnect(self, name):
        app_spec(name)
        with self.store.connect() as db:
            row = db.execute(
                "DELETE FROM app_links WHERE name=? RETURNING secret_ref", (name,)
            ).fetchone()
        return not row or not row[0] or await self.erase(row[0])

    async def credential(self, client, name, link):
        if link["auth"] == "env":
            token = os.getenv(app_spec(name).token_env, "").strip()
            if not token:
                raise ValueError("The app access token is missing. Reconnect the app.")
            return register_secret(token)
        if link["auth"] == "gh":
            return await github_token(self.store.home, link["account"])
        try:
            secret = await asyncio.to_thread(
                native_ring().get_password, KEYRING, link["secret_ref"]
            )
            fields = json.loads(secret)
            for key in ("refresh_token", "client_secret"):
                register_secret(fields[key])
        except Exception:
            raise ValueError("Gmail credentials are unavailable. Reconnect Gmail.") from None
        return (await gmail_auth.exchange(client, {**fields, "grant_type": "refresh_token"}))[
            "access_token"
        ]

    async def run(self, name, action, target):
        validate(name, action, target)
        link = linked(self.store).get(name)
        if not link:
            raise ValueError(f"Connect the app first with /apps connect {name}.")
        async with session() as client:
            token = await self.credential(client, name, link)
            if await self.account(client, name, token) != link["account"]:
                raise ValueError(
                    "The authenticated account changed. Reconnect this app to continue."
                )
            return await app_spec(name).reader(client, token, action, target)


async def read_github(client, token, action, target):
    if action == "repos":
        rows = await get(
            client, GITHUB + "/user/repos", token, params={"per_page": 10, "sort": "updated"}
        )
    else:
        repo, _, number = target.partition("#")
        url = GITHUB + "/repos/" + quote(repo, safe="/")
        if action in {"repo", "issue"}:
            item = await get(client, url + (f"/issues/{number}" if number else ""), token)
            return "\n".join(
                text(item.get(k), 3200 if k == "body" else 240)
                for k in (
                    "full_name",
                    "title",
                    "state",
                    "description",
                    "html_url",
                    "body",
                )
                if item.get(k)
            )
        rows = await get(
            client, url + "/" + action, token, params={"per_page": 10, "state": "open"}
        )
    lines = [
        " · ".join(
            part
            for part in (
                text(row.get("full_name") or f"#{row.get('number')} {row.get('title', '')}"),
                text(row.get("description")),
                text(row.get("html_url")),
            )
            if part
        )
        for row in rows[:10]
        if action != "issues" or "pull_request" not in row
    ]
    return "\n".join(lines) or "No matching GitHub results in the first page."


async def gmail_message(client, token, message, *, full=False):
    url = GMAIL + "/messages/" + quote(message, safe="")
    params = {"format": "full" if full else "metadata"}
    if not full:
        params["metadataHeaders"] = ["From", "Subject", "Date"]
    data = await get(client, url, token, params=params)
    payload = data.get("payload", {})
    fields = {row["name"].casefold(): text(row["value"]) for row in payload.get("headers", [])}
    line = f"{message} · {fields.get('from', '')} · {fields.get('subject', '(no subject)')} · {fields.get('date', '')}"
    if not full:
        return line
    parts = [payload]
    while parts:
        part = parts.pop()
        if part.get("mimeType") == "text/plain" and (body := part.get("body", {}).get("data")):
            try:
                decoded = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode(
                    errors="replace"
                )
                return line + "\n\n" + text(decoded, 3600)
            except (ValueError, binascii.Error):
                break
        parts.extend(reversed(part.get("parts", [])))
    return line + "\n\n" + text(data.get("snippet"), 800)


async def read_gmail(client, token, action, target):
    if action == "read":
        return await gmail_message(client, token, target, full=True)
    result = await get(client, GMAIL + "/messages", token, params={"q": target, "maxResults": 5})
    lines = await asyncio.gather(
        *(gmail_message(client, token, item["id"]) for item in result.get("messages", [])[:5])
    )
    return "\n".join(lines) or "No matching Gmail messages."


CATALOG = {
    "github": App(
        "GitHub",
        "ARES_GITHUB_TOKEN",
        GITHUB + "/user",
        "login",
        {
            "repos": "",
            "repo": "owner/repo",
            "issues": "owner/repo",
            "pulls": "owner/repo",
            "issue": "owner/repo#number",
        },
        read_github,
    ),
    "gmail": App(
        "Gmail",
        "ARES_GMAIL_ACCESS_TOKEN",
        GMAIL + "/profile",
        "emailAddress",
        {"search": "search query", "read": "message ID"},
        read_gmail,
    ),
}
