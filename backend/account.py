"""The studio's VideoKey account: sign-in against the account server, the subscription it reports, and the token the
closed update repository needs (user, 5 December 2026: «логінитись… код для оновлень… щоб код закритий був»).

The token lives in its own file in the studio's data folder that only this computer's user may read (`account-token`,
mode 600), not in the Keychain: people are wary of a program that asks for the Keychain (user, 5 December 2026: «не
юзай зв'язку ключів мак, бо бояться люди довіряти»). `account.json` beside it keeps only what the page shows. The subscription is asked again at most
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

import store

SERVER = os.environ.get("VIDEOKEY_ACCOUNT_SERVER", "https://162.35.104.46").rstrip("/")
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


def _token_path():
    return store.DATA_ROOT / "account-token"


def _token() -> str:
    try:
        return _token_path().read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _keep_token(token: str) -> None:
    """Written beside, readable by this user only from its first byte, then moved in at once."""
    path = _token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".new")
    temporary.unlink(missing_ok=True)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as file:
        file.write(token)
    os.replace(temporary, path)


def _drop_token() -> None:
    _token_path().unlink(missing_ok=True)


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


def _signed_in(state: dict) -> bool:
    """Opening the studio needs only a signed-in account (user, 5 December 2026: «студію можна запустити… просто на
    балансі не буде бабок»); a sign-in not confirmed by the server for OFFLINE_GRACE seconds asks again."""
    return bool(state.get("email")) and time.time() - float(state.get("checked", 0)) < OFFLINE_GRACE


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
            _drop_token()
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
    """What the page needs: signed in, the subscription, whether the studio opens (`allowed`) and whether it may make
    videos (`paid`). Never waits on the network."""
    state = _load()
    if state.get("email") and time.time() - float(state.get("checked", 0)) > CHECK_EVERY:
        _refresh_later()
    return {"server": SERVER, "required": required(), "email": state.get("email"), "active": bool(state.get("active")),
            "lifetime": bool(state.get("lifetime")), "until": state.get("until"),
            "allowed": not required() or _signed_in(state), "paid": not required() or _valid(state),
            "register_url": SERVER + "/register", "account_url": SERVER + "/account"}


PAID_ONLY = "Створення відео відкривається з активною підпискою. Поповніть баланс у кабінеті VideoKey і натисніть «Перевірити» в налаштуваннях студії."


def require_paid() -> None:
    """The director, the frames and the export need a subscription; the rest of the studio works without one (user,
    5 December 2026: what is closed with an empty balance is «Створення відео»)."""
    if required() and not _valid(_load()):
        raise store.StudioError(PAID_ONLY, 402)


def login(email: str, password: str) -> dict:
    email = str(email or "").strip()
    if not email or not password:
        raise store.StudioError("Введіть пошту і пароль.", 400)
    answer = _request("/api/login", {"email": email, "password": password, "kind": "studio",
                                     "device": platform.node()[:120]})
    _keep_token(answer["token"])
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
        _drop_token()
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
