"""VideoKey account server: the website, sign-up and sign-in, the subscription check for the studio, the closed code
for updates and the installers (free to download; the studio asks for the account) (user, 5 December 2026: «логінитись… код для оновлень… щоб код закритий був… сайт…
щоб скачати можна було інсталятор»).

Standard library only, one SQLite file. It listens on 127.0.0.1 behind nginx, which serves TLS, guards the Git
repository through `auth_request` to /auth/git and hands out installers through X-Accel-Redirect.

    python3 videokey_server.py serve                 # the service (systemd)
    python3 videokey_server.py grant EMAIL --days 30 # give or extend a subscription by hand (no payment provider yet)
    python3 videokey_server.py grant EMAIL --lifetime
    python3 videokey_server.py revoke EMAIL
    python3 videokey_server.py list
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
SITE = HERE / "site"
DATA = Path(os.environ.get("VIDEOKEY_DATA", "/opt/videokey/data"))
DOWNLOADS = Path(os.environ.get("VIDEOKEY_DOWNLOADS", "/opt/videokey/downloads"))
CODE_ARCHIVE = "studio.tar.gz"
HOST, PORT = "127.0.0.1", int(os.environ.get("VIDEOKEY_PORT", "6090"))
COOKIE = "vk_session"
WEB_DAYS, STUDIO_DAYS = 30, 365
FAILS_ALLOWED, FAILS_WINDOW = 10, 15 * 60
# what the download buttons hand out: the newest file in the downloads folder matching each pattern
PLATFORMS = {"mac": ("*.dmg",), "windows": ("*.exe", "*.msi")}
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")

_local = threading.local()
_fails: dict[str, list[float]] = {}
_fails_lock = threading.Lock()


def now() -> datetime:
    return datetime.now(timezone.utc)


def db() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        DATA.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DATA / "accounts.db", timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL,
                created TEXT NOT NULL, active_until TEXT, lifetime INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS sessions(
                token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, device TEXT,
                created TEXT NOT NULL, expires TEXT NOT NULL, last_seen TEXT);
            CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
        """)
        _local.conn = conn
    return conn


# --- passwords and tokens ---------------------------------------------------------------------------------------


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=2 ** 14, r=8, p=1, dklen=32)
        return hmac.compare_digest(got, base64.b64decode(digest))
    except (ValueError, TypeError):
        return False


def token_key(token: str) -> str:
    """Sessions are kept by their hash: a copy of the database opens no account."""
    return hashlib.sha256(token.encode()).hexdigest()


def new_session(user_id: int, kind: str, device: str = "") -> str:
    token = secrets.token_urlsafe(32)
    days = STUDIO_DAYS if kind == "studio" else WEB_DAYS
    with db() as conn:
        conn.execute("INSERT INTO sessions VALUES(?,?,?,?,?,?,?)",
                     (token_key(token), user_id, kind, device[:120], now().isoformat(),
                      (now() + timedelta(days=days)).isoformat(), now().isoformat()))
    return token


def session_user(token: str | None):
    if not token:
        return None
    row = db().execute("SELECT u.*, s.token AS skey, s.expires FROM sessions s JOIN users u ON u.id = s.user_id "
                       "WHERE s.token = ?", (token_key(token),)).fetchone()
    if not row or row["expires"] < now().isoformat():
        return None
    with db() as conn:
        conn.execute("UPDATE sessions SET last_seen = ? WHERE token = ?", (now().isoformat(), row["skey"]))
    return row


def active(user) -> bool:
    return bool(user) and (bool(user["lifetime"]) or bool(user["active_until"] and user["active_until"] > now().isoformat()))


def public(user) -> dict:
    return {"email": user["email"], "active": active(user), "lifetime": bool(user["lifetime"]),
            "until": user["active_until"]}


# --- sign-in throttling -----------------------------------------------------------------------------------------


def too_many(address: str) -> bool:
    with _fails_lock:
        recent = [t for t in _fails.get(address, []) if t > time.time() - FAILS_WINDOW]
        _fails[address] = recent
        return len(recent) >= FAILS_ALLOWED


def failed(address: str) -> None:
    with _fails_lock:
        _fails.setdefault(address, []).append(time.time())


# --- downloads --------------------------------------------------------------------------------------------------


def installer(platform: str) -> Path | None:
    files = [p for pattern in PLATFORMS.get(platform, ()) for p in DOWNLOADS.glob(pattern) if p.is_file()]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


# --- HTTP ---------------------------------------------------------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = "VideoKey"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):   # no addresses or tokens in the journal beyond the request line
        sys.stderr.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    @property
    def address(self) -> str:
        return self.headers.get("X-Real-IP") or self.client_address[0]

    def send(self, status, body=b"", kind="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def error(self, status, message):
        self.send(status, {"error": message})

    def body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 64 * 1024:
            raise ValueError("Завеликий запит.")
        if length and "json" not in (self.headers.get("Content-Type") or ""):
            raise ValueError("Очікується JSON.")   # a plain form from another site cannot post here
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError as error:
            raise ValueError("Некоректний JSON.") from error
        if not isinstance(data, dict):
            raise ValueError("Некоректний JSON.")
        return data

    def token(self) -> str | None:
        """The studio sends «Authorization: Bearer»; Git sends Basic with the token as the password; the site a cookie."""
        header = self.headers.get("Authorization") or ""
        if header.startswith("Bearer "):
            return header[7:].strip()
        if header.startswith("Basic "):
            try:
                return base64.b64decode(header[6:]).decode().split(":", 1)[1]
            except (ValueError, IndexError):
                return None
        cookie = SimpleCookie(self.headers.get("Cookie") or "")
        return cookie[COOKIE].value if COOKIE in cookie else None

    def cookie(self, token: str | None) -> dict:
        value = (f"{COOKIE}={token}; Max-Age={WEB_DAYS * 86400}" if token else f"{COOKIE}=; Max-Age=0")
        return {"Set-Cookie": value + "; Path=/; HttpOnly; Secure; SameSite=Lax"}

    # GET ---------------------------------------------------------------------------------------------------------

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/auth/git":
            user = session_user(self.token())
            if not user:
                return self.send(401, b"", headers={"WWW-Authenticate": 'Basic realm="VideoKey"'})
            # updates reach every signed-in studio; the subscription opens creating videos in the studio itself (user,
            # 5 December 2026: «студію можна запустити… просто на балансі не буде бабок»)
            return self.send(204, b"")
        if path == "/api/me" or path == "/api/license":
            user = session_user(self.token())
            if not user:
                return self.error(401, "Увійдіть у свій акаунт VideoKey.")
            answer = public(user)
            answer["downloads"] = {name: bool(installer(name)) for name in PLATFORMS}
            answer["checked_at"] = now().isoformat()
            return self.send(200, answer)
        if path == "/api/downloads":
            return self.send(200, {name: bool(installer(name)) for name in PLATFORMS})
        if path == "/download/studio":
            # the studio's code for the installer's first start (user, 5 December 2026: «без входу воно має
            # встановитись»): a shallow copy of main, rebuilt by the repository's post-receive hook (server/post-receive)
            if not (DOWNLOADS / CODE_ARCHIVE).is_file():
                return self.error(404, "Код студії ще готується.")
            return self.send(200, b"", headers={"X-Accel-Redirect": "/_videokey_downloads/" + CODE_ARCHIVE},
                             kind="application/gzip")
        match = re.fullmatch(r"/download/(mac|windows)", path)
        if match:
            # anyone may download (user, 5 December 2026: «скачати можна людям і без реєстрації»): the studio itself
            # asks to sign in
            found = installer(match.group(1))
            if not found:
                return self.error(404, "Інсталятор для цієї системи ще готується.")
            return self.send(200, b"", headers={"X-Accel-Redirect": "/_videokey_downloads/" + found.name,
                                                "Content-Disposition": f'attachment; filename="{found.name}"'},
                             kind=mimetypes.guess_type(found.name)[0] or "application/octet-stream")
        page = {"/": "index.html", "/login": "login.html", "/register": "register.html", "/account": "account.html"}.get(path)
        if page is None and path.startswith("/static/"):
            page = path[len("/static/"):]
        if page:
            file = (SITE / page).resolve()
            if SITE.resolve() in file.parents and file.is_file():
                kind = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                if kind.startswith("text/") or kind.endswith(("javascript", "json", "svg+xml")):
                    kind += "; charset=utf-8"
                return self.send(200, file.read_bytes(), kind=kind)
        self.error(404, "Сторінку не знайдено.")

    # POST --------------------------------------------------------------------------------------------------------

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            data = self.body()
        except ValueError as error:
            return self.error(400, str(error))
        if path == "/api/register":
            email = str(data.get("email", "")).strip().lower()
            password = str(data.get("password", ""))
            if not EMAIL.match(email):
                return self.error(400, "Перевірте адресу пошти.")
            if len(password) < 8:
                return self.error(400, "Пароль має бути щонайменше з 8 символів.")
            if too_many(self.address):
                return self.error(429, "Забагато спроб. Спробуйте за 15 хвилин.")
            try:
                with db() as conn:
                    cursor = conn.execute("INSERT INTO users(email, password, created) VALUES(?,?,?)",
                                          (email, hash_password(password), now().isoformat()))
            except sqlite3.IntegrityError:
                failed(self.address)
                return self.error(409, "Акаунт з цією поштою вже є. Увійдіть.")
            token = new_session(cursor.lastrowid, "web")
            return self.send(200, {"ok": True}, headers=self.cookie(token))
        if path == "/api/login":
            if too_many(self.address):
                return self.error(429, "Забагато спроб. Спробуйте за 15 хвилин.")
            email = str(data.get("email", "")).strip().lower()
            user = db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            if not user or not check_password(str(data.get("password", "")), user["password"]):
                failed(self.address)
                return self.error(401, "Неправильна пошта або пароль.")
            if data.get("kind") == "studio":
                token = new_session(user["id"], "studio", str(data.get("device", "")))
                return self.send(200, {"token": token, **public(user)})
            return self.send(200, {"ok": True}, headers=self.cookie(new_session(user["id"], "web")))
        if path == "/api/logout":
            token = self.token()
            if token:
                with db() as conn:
                    conn.execute("DELETE FROM sessions WHERE token = ?", (token_key(token),))
            return self.send(200, {"ok": True}, headers=self.cookie(None))
        self.error(404, "Сторінку не знайдено.")


# --- administration ---------------------------------------------------------------------------------------------


def grant(email: str, days: int | None, lifetime: bool) -> str:
    user = db().execute("SELECT * FROM users WHERE email = ?", (email.lower(),)).fetchone()
    if not user:
        raise SystemExit(f"Немає акаунта {email}: спершу зареєструйтесь на сайті.")
    with db() as conn:
        if lifetime:
            conn.execute("UPDATE users SET lifetime = 1 WHERE id = ?", (user["id"],))
            return f"{email}: безстрокова підписка"
        start = max(now(), datetime.fromisoformat(user["active_until"])) if user["active_until"] else now()
        until = (start + timedelta(days=days or 30)).isoformat()
        conn.execute("UPDATE users SET active_until = ? WHERE id = ?", (until, user["id"]))
        return f"{email}: підписка до {until[:10]}"


def revoke(email: str) -> str:
    with db() as conn:
        conn.execute("UPDATE users SET active_until = NULL, lifetime = 0 WHERE email = ?", (email.lower(),))
    return f"{email}: підписку знято"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve")
    g = sub.add_parser("grant")
    g.add_argument("email")
    g.add_argument("--days", type=int)
    g.add_argument("--lifetime", action="store_true")
    r = sub.add_parser("revoke")
    r.add_argument("email")
    sub.add_parser("list")
    args = parser.parse_args(argv)
    if args.command == "serve":
        db()
        ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
    elif args.command == "grant":
        print(grant(args.email, args.days, args.lifetime))
    elif args.command == "revoke":
        print(revoke(args.email))
    else:
        for user in db().execute("SELECT * FROM users ORDER BY id"):
            print(user["email"], "безстроково" if user["lifetime"] else (user["active_until"] or "без підписки")[:10])
    return 0


if __name__ == "__main__":
    sys.exit(main())
