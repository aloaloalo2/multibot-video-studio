"""The headless Chromium that renders motion code and Razgon frames (Playwright). It lives in the user's cache
(~/Library/Caches/ms-playwright), apart from the Studio, so it can vanish: on 2 December 2026 its folder was empty and every
motion-code frame failed, which the page read as «ліміт підписки» (user: «Playwright треба в студію… щоб інформація хоча
б там була»). The Studio now installs it itself: once at start, in the background, and again when a render says the
browser is missing. `playwright install` is a no-op when the browser is already there."""
from __future__ import annotations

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


def ensure(timeout: int = 900) -> bool:
    """Install the headless shell if it is absent; True when it is there afterwards. One install at a time."""
    with _LOCK:
        STATE.update(status="installing", error=None)
        try:
            result = subprocess.run(["npx", "--yes", "playwright", "install", "chromium-headless-shell"], cwd=home(),
                                    capture_output=True, text=True, timeout=timeout)
            ok = result.returncode == 0
            STATE.update(status="ready" if ok else "failed", error=None if ok else (result.stderr or result.stdout)[-400:])
            return ok
        except (OSError, subprocess.SubprocessError) as error:
            STATE.update(status="failed", error=str(error))
            return False


def at_start() -> None:
    threading.Thread(target=ensure, daemon=True, name="playwright-browser").start()
