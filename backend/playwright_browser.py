"""The headless Chromium that renders motion code and Razgon frames (Playwright). It lives in the user's cache
(~/Library/Caches/ms-playwright), apart from the Studio, so it can vanish: on 2 December 2026 its folder was empty and every
motion-code frame failed, which the page read as «ліміт підписки» (user: «Playwright треба в студію… щоб інформація хоча
б там була»). The Studio now installs it itself: once at start, in the background, and again when a render says the
browser is missing. `playwright install` is a no-op when the browser is already there."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import store

MISSING = ("Executable doesn't exist", "playwright install", "Please run the following command to download new browsers")
NOTE = ("Браузер Playwright для моушн-коду не встановлено. Студія встановлює його сама (близько 90 МБ); "
        "через кілька хвилин натисніть «Продовжити».")
_LOCK = threading.Lock()
STATE = {"status": "unknown", "error": None}


def home() -> Path:
    if str(store.APP_ROOT / "tools") not in sys.path:
        sys.path.append(str(store.APP_ROOT / "tools"))
    try:
        import razgon_sync
        return Path(razgon_sync.home())
    except Exception:
        return store.APP_ROOT / "razgon-2d-studio"


def missing(text: str) -> bool:
    return any(marker in str(text or "") for marker in MISSING)


def revision() -> str | None:
    try:
        browsers = json.loads((home() / "node_modules/playwright-core/browsers.json").read_text())["browsers"]
        return next(b["revision"] for b in browsers if b["name"] == "chromium-headless-shell")
    except (OSError, ValueError, KeyError, StopIteration):
        return None


def executable(rev: str) -> Path:
    """Where Playwright puts the headless shell on this system (its own cache folders, per platform)."""
    folder = f"chromium_headless_shell-{rev}"
    if sys.platform == "darwin":
        return Path.home() / "Library/Caches/ms-playwright" / folder / "chrome-mac/headless_shell"
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "ms-playwright" / folder / "chrome-win" / "headless_shell.exe"
    return Path.home() / ".cache/ms-playwright" / folder / "chrome-linux/headless_shell"


def ensure(timeout: int = 300) -> bool:
    """Install the headless shell if it is absent; True when it is there afterwards. One install at a time. The
    installer of Playwright hung on this Mac (node 26) while the archive came down in 8 s, so the archive is fetched
    directly when the installer gives up (2 December 2026). On a Mac the direct archive comes first since 5 December
    2026: a new client's installer waited the whole timeout (15 minutes in the doctor) on that hanging installer."""
    with _LOCK:
        rev = revision()
        if rev and executable(rev).is_file():
            STATE.update(status="ready", error=None)
            return True
        STATE.update(status="installing", error=None)
        if rev and sys.platform == "darwin":
            _download(rev)
        if not (rev and executable(rev).is_file()):
            try:
                subprocess.run(["node", "node_modules/playwright/cli.js", "install", "chromium-headless-shell"], cwd=home(),
                               capture_output=True, text=True, timeout=timeout)
            except (OSError, subprocess.SubprocessError):
                pass
        if rev and not executable(rev).is_file() and sys.platform != "darwin":
            _download(rev)
        ok = bool(rev) and executable(rev).is_file()
        STATE.update(status="ready" if ok else "failed", error=None if ok else NOTE)
        return ok


def _download(rev: str) -> None:
    import platform, shutil, tempfile, urllib.request, zipfile
    arch = "mac-arm64" if platform.machine() == "arm64" else "mac"
    url = f"https://playwright.download.prss.microsoft.com/dbazure/download/playwright/builds/chromium/{rev}/chromium-headless-shell-{arch}.zip"
    folder = executable(rev).parents[1]
    try:
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "shell.zip"
            with urllib.request.urlopen(url, timeout=300) as response, open(archive, "wb") as out:
                shutil.copyfileobj(response, out)
            shutil.rmtree(folder, ignore_errors=True)
            (folder.parent / "__dirlock").exists() and shutil.rmtree(folder.parent / "__dirlock", ignore_errors=True)
            folder.mkdir(parents=True)
            # unzip keeps the executable bits that zipfile drops
            subprocess.run(["unzip", "-q", str(archive), "-d", str(folder)], check=True, timeout=300)
            for marker in ("INSTALLATION_COMPLETE", "DEPENDENCIES_VALIDATED"):
                (folder / marker).touch()
    except (OSError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        STATE.update(error=str(error))


def at_start() -> None:
    threading.Thread(target=ensure, daemon=True, name="playwright-browser").start()
