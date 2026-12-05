"""The studio's browser extension on this Mac, VideoKey Extension (called Multi Bot until 5 December 2026), kept up to
date from the studio's settings (user, 1 November 2026: «через студію… нажав, і воно саме знайшло мою папку»).

It is loaded unpacked, so Chrome remembers its folder: `find` reads it from the Chrome-based browsers' profile
Preferences (the extension named «VideoKey Extension», or «Multi Bot» before it was renamed). `state` says where it is,
its version, whether GitHub has a newer one and whether the folder holds changes of its own. `update` takes the newer
version as a fast-forward of the folder's own Git branch (never over local changes, never a merge). Chrome itself
reloads the extension only by hand, at chrome://extensions. The studio no longer puts a «VideoKey Studio» button into
it: the studio is a Mac program now (user, 5 December 2026: «удали там кнопку відкрити студію… бо є типу програма»).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import store

SUPPORT = Path.home() / "Library" / "Application Support"
BROWSERS = ["Google/Chrome", "Google/Chrome Beta", "Chromium", "Arc/User Data", "BraveSoftware/Brave-Browser",
            "Microsoft Edge", "Yandex/YandexBrowser"]
NAMES = {"VideoKey Extension", "Multi Bot"}


def find() -> Path | None:
    """The folder the extension is loaded from, from any browser profile that has it."""
    for browser in BROWSERS:
        base = SUPPORT / browser
        for prefs in [*base.glob("*/Preferences"), *base.glob("*/Secure Preferences")]:
            try:
                settings = json.loads(prefs.read_text(encoding="utf-8")).get("extensions", {}).get("settings", {})
            except (OSError, ValueError):
                continue
            for entry in settings.values():
                entry = entry or {}
                path = Path(str(entry.get("path") or ""))
                if (entry.get("manifest") or {}).get("name") in NAMES and path.is_absolute() and (path / "manifest.json").is_file():
                    return path
    # where it lives, should no profile say so: ~/VideoKey Extension since 5 December 2026, ~/flow-bot/heygen-grabber before
    for manifest in [Path.home() / "VideoKey Extension" / "manifest.json", *(Path.home() / "flow-bot").glob("manifest.json"),
                     *(Path.home() / "flow-bot").glob("*/manifest.json")]:
        try:
            if json.loads(manifest.read_text(encoding="utf-8")).get("name") in NAMES:
                return manifest.parent
        except (OSError, ValueError):
            continue
    return None


def git(folder: Path, *args: str, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=timeout)


def version(folder: Path) -> str | None:
    try:
        return json.loads((folder / "manifest.json").read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError):
        return None


def state(fetch: bool = True) -> dict:
    folder = find()
    if not folder:
        return {"found": False}
    result = {"found": True, "path": str(folder), "version": version(folder), "git": (folder / ".git").exists()}
    if not result["git"]:
        return result
    try:
        if fetch:
            git(folder, "fetch", "--quiet", timeout=60)
        dirty = [line[3:] for line in git(folder, "status", "--porcelain").stdout.splitlines() if line.strip()]
        behind = git(folder, "rev-list", "--count", "HEAD..@{upstream}")
        ahead = git(folder, "rev-list", "--count", "@{upstream}..HEAD")
        if behind.returncode or ahead.returncode:
            # a folder whose branch follows nothing on GitHub cannot say it is the latest (5 December 2026: it read
            # «Це остання версія» while its branch had no upstream)
            result.update(dirty=dirty[:8], error="Папка розширення не прив’язана до гілки на GitHub, тож студія не бачить оновлень")
            return result
        result.update(dirty=dirty[:8], behind=int(behind.stdout.strip() or 0), ahead=int(ahead.stdout.strip() or 0))
    except (OSError, subprocess.SubprocessError, ValueError):
        result["error"] = "Не вдалося перевірити оновлення розширення"
    return result


def update() -> dict:
    """Bring the folder up to its GitHub branch; refuses over the folder's own changes or commits."""
    current = state()
    if not current["found"]:
        raise store.StudioError("Не знайшов VideoKey Extension у Chrome. Додайте його на сторінці chrome://extensions", 404)
    if not current.get("git"):
        raise store.StudioError("Папка розширення не зв’язана з GitHub, оновлювати нема звідки", 409)
    if current.get("dirty"):
        raise store.StudioError("У папці розширення є незбережені зміни: студія їх не затиратиме. Попросіть агента зберегти їх у Git", 409)
    if current.get("ahead"):
        raise store.StudioError("У папці розширення є коміти, яких немає на GitHub. Попросіть агента їх залити", 409)
    if current.get("behind"):
        pulled = git(Path(current["path"]), "merge", "--ff-only", "@{upstream}")
        if pulled.returncode:
            raise store.StudioError("Не вдалося оновити розширення: " + (pulled.stderr or pulled.stdout).strip()[-300:], 409)
    return state(fetch=False)


# Installing it on a Mac without it (user, 5 December 2026: «якщо не встановлене розширення то буде кнопка встановити…
# в настройках»): the public version is cloned into ~/VideoKey Extension, then Chrome's extensions page opens and
# Finder shows the folder. Chrome adds an unpacked extension only by the author's own hand («Завантажити розпаковане»);
# nothing can load it silently, so the settings say the three clicks.
PUBLIC_REPO = "https://github.com/aloaloalo2/multibot-extension-public.git"
FOLDER = Path.home() / "VideoKey Extension"


def install() -> dict:
    if find():
        return {**state(fetch=False), "installed": True}
    if not (FOLDER / "manifest.json").is_file():
        if FOLDER.exists() and any(FOLDER.iterdir()):
            raise store.StudioError(f"Папка {FOLDER} уже є й не порожня, а розширення в ній немає. Перейменуйте її й спробуйте ще раз", 409)
        cloned = subprocess.run(["git", "clone", "--quiet", PUBLIC_REPO, str(FOLDER)], capture_output=True, text=True, timeout=300)
        if cloned.returncode:
            raise store.StudioError("Не вдалося завантажити розширення з GitHub: " + (cloned.stderr or cloned.stdout).strip()[-300:], 502)
    for args in (["open", "-a", "Google Chrome", "chrome://extensions"], ["open", "-R", str(FOLDER / "manifest.json")]):
        try:
            subprocess.run(args, capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass
    return {"found": False, "downloaded": True, "path": str(FOLDER)}
