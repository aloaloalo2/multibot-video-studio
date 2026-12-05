"""The Mac app for someone who works in the browser (user, 5 December 2026: «якщо людина захоче встановити цю
програму… якусь кнопку… якщо в неї не встановлена ця програма»).

`state()` says whether VideoKey Studio.app is on this Mac (the bundle id through Spotlight, then the two Applications
folders). `install()` builds the app from the studio's own desktop/ folder (`npm install` once, then `npm run dist`,
the same build as by hand), copies the .app into /Applications (~/Applications when that is closed) and opens it.
A build made before is reused. The installed app holds only bootstrap.js and reads the rest from the studio folder,
so it never goes stale with the studio's updates. Nothing is downloaded but the npm packages of desktop/package.json."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from studio_errors import StudioError

APP_ROOT = Path(__file__).resolve().parents[1]
DESKTOP = APP_ROOT / "desktop"
BUNDLE_ID = "com.videokey.studio"
NAME = "VideoKey Studio.app"
BUILT = DESKTOP / "dist.noindex" / "mac-arm64" / NAME

_LOCK = threading.Lock()
JOB: dict = {"status": "idle"}


def supported() -> bool:
    return sys.platform == "darwin" and platform.machine() == "arm64"


def installed_path() -> Path | None:
    for folder in (Path("/Applications"), Path.home() / "Applications"):
        if (folder / NAME).is_dir():
            return folder / NAME
    try:
        found = subprocess.run(["mdfind", f"kMDItemCFBundleIdentifier == '{BUNDLE_ID}'"], capture_output=True, text=True,
                               timeout=5).stdout.split("\n")
    except (OSError, subprocess.SubprocessError):
        return None
    for line in found:
        path = Path(line.strip())
        if line.strip().endswith(".app") and path.is_dir() and ".noindex" not in line and "/.Trash/" not in line:
            return path
    return None


def state() -> dict:
    if not supported():
        return {"supported": False, "installed": False, "job": dict(JOB)}
    path = installed_path()
    return {"supported": True, "installed": bool(path), "path": str(path) if path else None, "job": dict(JOB)}


def _run(args: list[str], step: str) -> None:
    JOB.update(step=step)
    done = subprocess.run(args, cwd=DESKTOP, capture_output=True, text=True, timeout=1800)
    if done.returncode:
        tail = (done.stderr or done.stdout).strip().splitlines()[-3:]
        raise RuntimeError(f"{step}: " + " ".join(tail)[-400:])


def _install() -> None:
    try:
        npm = shutil.which("npm")
        if not npm:
            raise RuntimeError("Не знайдено Node.js (npm). Запустіть «Встановити студію.command», він поставить Node.js.")
        if not (DESKTOP / "node_modules" / "electron").is_dir():
            _run([npm, "install"], "Завантажуємо Electron")
        if not BUILT.is_dir():
            _run([npm, "run", "dist"], "Збираємо програму")
        target = Path("/Applications") / NAME
        if not os.access("/Applications", os.W_OK):
            target = Path.home() / "Applications" / NAME
            target.parent.mkdir(exist_ok=True)
        JOB.update(step="Копіюємо в «Програми»")
        staged = target.with_name(f".{NAME}.part")
        shutil.rmtree(staged, ignore_errors=True)
        subprocess.run(["ditto", str(BUILT), str(staged)], check=True, capture_output=True, timeout=300)
        if target.exists():
            shutil.rmtree(target)
        staged.rename(target)
        JOB.update(step="Відкриваємо програму")
        subprocess.run(["open", str(target)], capture_output=True, timeout=30)
        JOB.update(status="done", path=str(target), finished_at=time.time())
    except Exception as error:  # noqa: BLE001 - the page says what stopped the install
        JOB.update(status="failed", error=str(error) or error.__class__.__name__, finished_at=time.time())


def install() -> dict:
    if not supported():
        raise StudioError("Програма для Mac працює лише на Mac з Apple Silicon.")
    with _LOCK:
        if JOB.get("status") == "running":
            return state()
        if installed_path():
            raise StudioError("Програму VideoKey Studio вже встановлено.")
        JOB.clear()
        JOB.update(status="running", step="Починаємо", started_at=time.time())
        threading.Thread(target=_install, name="desktop-app-install", daemon=True).start()
    return state()


def open_app() -> dict:
    path = installed_path()
    if not path:
        raise StudioError("Програму VideoKey Studio ще не встановлено.")
    subprocess.run(["open", str(path)], capture_output=True, timeout=30)
    return state()
