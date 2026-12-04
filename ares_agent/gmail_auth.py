"""Desktop Gmail consent through Google's fixed OAuth endpoints."""

import asyncio
import base64
import json
import secrets
import webbrowser
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from .security import register_secret

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"


def desktop_client(path):
    try:
        with Path(path).expanduser().open("rb") as source:
            raw = source.read(16_001)
        data = json.loads(raw) if len(raw) <= 16_000 else {}
        fields = data["installed"]
        client = {key: fields[key] for key in ("client_id", "client_secret")}
    except (OSError, KeyError, TypeError, ValueError):
        raise ValueError("Choose a Google OAuth Desktop app client JSON file.") from None
    if not all(isinstance(field, str) and field for field in client.values()):
        raise ValueError("Google OAuth Desktop credentials are incomplete.")
    register_secret(client["client_secret"])
    return client


async def exchange(client, fields):
    try:
        response = await client.post(TOKEN_URL, data=fields)
        response.raise_for_status()
        tokens = response.json()
        token = tokens["access_token"]
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise ValueError(
            "Google authorization failed. Check the Desktop client or reconnect Gmail."
        ) from None
    if not isinstance(token, str) or not token:
        raise ValueError("Google did not issue a Gmail access token.")
    register_secret(token)
    return tokens


async def authorize(client, credentials, *, open_browser=None):
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")
    callback = asyncio.get_running_loop().create_future()

    async def receive(reader, writer):
        body = b"Invalid request. Return to Ares to continue."
        code = None
        denied = False
        try:
            async with asyncio.timeout(5):
                request = await reader.readuntil(b"\r\n\r\n")
            method, target, _ = request.split(b"\r\n", 1)[0].decode("ascii").split()
            url = urlsplit(target)
            fields = parse_qs(url.query, max_num_fields=20)
            if (
                method == "GET"
                and url.path == "/oauth/gmail"
                and not url.netloc
                and secrets.compare_digest(fields.get("state", [""])[0].encode(), state.encode())
            ):
                code = fields.get("code", [None])[0]
                denied = "error" in fields
                body = b"Gmail sign-in finished. Return to Ares."
        except (
            TimeoutError,
            OSError,
            ValueError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ):
            pass
        try:
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\n"
                b"Cache-Control: no-store\r\nConnection: close\r\n\r\n" + body
            )
            await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()
            if not callback.done() and (code or denied):
                callback.set_result(code)

    server = await asyncio.start_server(receive, "127.0.0.1", 0, limit=8192)
    async with server:
        redirect = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/oauth/gmail"
        url = (
            AUTH_URL
            + "?"
            + urlencode(
                {
                    "client_id": credentials["client_id"],
                    "redirect_uri": redirect,
                    "response_type": "code",
                    "scope": SCOPE,
                    "state": state,
                    "access_type": "offline",
                    "prompt": "consent",
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                }
            )
        )
        if not await asyncio.to_thread(open_browser or webbrowser.open, url):
            raise ValueError("Ares could not open your browser for Gmail sign-in.")
        try:
            code = await asyncio.wait_for(callback, 180)
        except TimeoutError:
            raise ValueError("Gmail sign-in timed out. Run /apps connect gmail again.") from None
    if not code:
        raise ValueError("Gmail consent was declined.")
    register_secret(code)
    tokens = await exchange(
        client,
        {
            **credentials,
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect,
            "grant_type": "authorization_code",
        },
    )
    refresh = tokens.get("refresh_token")
    if not isinstance(refresh, str) or not refresh:
        raise ValueError(
            "Google did not issue a refresh token. Reconnect Gmail to grant offline access."
        )
    register_secret(refresh)
    return tokens["access_token"], {**credentials, "refresh_token": refresh}
