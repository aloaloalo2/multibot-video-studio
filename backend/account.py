"""The studio's VideoKey account: sign-in against the account server, the subscription it reports, and the token the
closed update repository needs (user, 5 December 2026: «логінитись… код для оновлень… щоб код закритий був»).

The token lives in the system's password store (credentials.vault(): Keychain on a Mac, Credential Manager on
Windows); `account.json` in the data folder keeps only what the page shows. The subscription is asked again at most
every CHECK_EVERY seconds and stays valid OFFLINE_GRACE seconds without an answer, so a dropped network does not
stop someone mid-film.
"""

from __future__ import annotations

import json
import os
import platform
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

import credentials
import store

SERVER = os.environ.get("VIDEOKEY_ACCOUNT_SERVER", "https://162.35.104.46").rstrip("/")
SERVICE = "videokey-account"
CHECK_EVERY = 6 * 3600
OFFLINE_GRACE = 7 * 86400
_lock = threading.Lock()
_checking = threading.Event()


def _path():
    return store.DATA_ROOT / "account.json"


def _load() -> dict:
    return store.read_json(_path(), {}) or {}


def _save(state: dict) -> None:
    store.atomic_json(_path(), state)


def _token() -> str:
    try:
        return credentials.vault().read(SERVICE, interactive=False) or ""
    except Exception:   # no key yet, or the store refuses silently
        return ""


def _request(path: str, body: dict | None = None, token: str = "", timeout: int = 15) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(SERVER + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        try:
            message = json.loads(error.read() or b"{}").get("error")
        except ValueError:
            message = None
        raise store.StudioError(message or f"Сервер VideoKey відповів {error.code}", error.code) from error
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise store.StudioError("Сервер VideoKey зараз недоступний. Перевірте інтернет і спробуйте ще раз.", 503) from error


def required() -> bool:
    """A new install needs an account; `"required": false` in account.json or MULTIBOT_NO_ACCOUNT=1 lifts it (the
    author's own studio until he signs in, and tests)."""
    return os.environ.get("MULTIBOT_NO_ACCOUNT") != "1" and _load().get("required", True) is not False


def _valid(state: dict) -> bool:
    if not state.get("email") or not state.get("active"):
        return False
    if not state.get("lifetime") and (state.get("until") or "") <= datetime.now(timezone.utc).isoformat():
        return False
    return time.time() - float(state.get("checked", 0)) < OFFLINE_GRACE


def refresh() -> dict:
    """Ask the server again; an unreachable server keeps the last answer, a refused token signs out."""
    token = _token()
    with _lock:
        state = _load()
    if not token or not state.get("email"):
        return state
    try:
        answer = _request("/api/license", token=token)
    except store.StudioError as error:
        if error.status == 401:
            with _lock:
                state = {k: v for k, v in _load().items() if k == "required"}
                _save(state)
        return state
    with _lock:
        state = {**_load(), "email": answer["email"], "active": bool(answer.get("active")),
                 "lifetime": bool(answer.get("lifetime")), "until": answer.get("until"), "checked": time.time()}
        _save(state)
    return state


def _refresh_later() -> None:
    if _checking.is_set():
        return
    _checking.set()

    def run():
        try:
            refresh()
        finally:
            _checking.clear()
    threading.Thread(target=run, name="account-check", daemon=True).start()


def status() -> dict:
    """What the page needs: signed in, the subscription, whether the studio may be used. Never waits on the network."""
    state = _load()
    if state.get("email") and time.time() - float(state.get("checked", 0)) > CHECK_EVERY:
        _refresh_later()
    return {"server": SERVER, "required": required(), "email": state.get("email"), "active": bool(state.get("active")),
            "lifetime": bool(state.get("lifetime")), "until": state.get("until"),
            "allowed": not required() or _valid(state), "register_url": SERVER + "/register"}


def login(email: str, password: str) -> dict:
    email = str(email or "").strip()
    if not email or not password:
        raise store.StudioError("Введіть пошту і пароль.", 400)
    answer = _request("/api/login", {"email": email, "password": password, "kind": "studio",
                                     "device": platform.node()[:120]})
    credentials.vault().save(SERVICE, answer["token"])
    with _lock:
        _save({**{k: v for k, v in _load().items() if k == "required"}, "email": answer["email"],
               "active": bool(answer.get("active")), "lifetime": bool(answer.get("lifetime")),
               "until": answer.get("until"), "checked": time.time()})
    return status()


def logout() -> dict:
    token = _token()
    if token:
        try:
            _request("/api/logout", {}, token=token, timeout=8)
        except store.StudioError:
            pass   # signed out here either way
        credentials.vault().save(SERVICE, "")
    with _lock:
        _save({k: v for k, v in _load().items() if k == "required"})
    return status()


def git_env(origin: str) -> dict:
    """Environment for git talking to the closed repository: the token as an extra header through GIT_CONFIG_*,
    which other users' `ps` does not show. Empty for any other origin (GitHub of an older install)."""
    if not origin.startswith(SERVER + "/"):
        return {}
    token = _token()
    if not token:
        return {}
    return {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "http.extraHeader",
            "GIT_CONFIG_VALUE_0": "Authorization: Bearer " + token,
            # the server's certificate is Let's Encrypt's; Git on a Mac checks it with the system's store
            "GIT_CONFIG_KEY_1": "credential.helper", "GIT_CONFIG_VALUE_1": ""}
