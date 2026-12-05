"""Where the studio keeps its data and the author's channel folders, shared by the server, the engine and the tools.

The studio is a Mac program like any other (user, 5 December 2026: «як звичайна програма… щоб не конфліктувало з
безпекою Мака»): its own data (projects, caches, plans, voices, settings) lives in the system's place for a program's
data, ~/Library/Application Support/VideoKey Studio/Data, and the author's channels and episodes in a folder the author
chooses (`youtube_root` in the settings). A studio installed before keeps backend/data beside its code until
tools/move_data.py moves it at the next start; the old place then holds only a link to the new one.

Depends on nothing of the studio: the engine and the tools load this file by its path."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


APP_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_YOUTUBE_ROOT = APP_ROOT.parent
LEGACY_DATA = APP_ROOT / 'backend' / 'data'


def support_folder() -> Path:
    """The system's folder for this program's own files (also the browser helper's and the Mac app's)."""
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'VideoKey Studio'
    # Windows: %LOCALAPPDATA%, not the roaming %APPDATA%, which a domain copies between computers (gigabytes of cache)
    base = os.environ.get('LOCALAPPDATA') if sys.platform == 'win32' else os.environ.get('XDG_DATA_HOME')
    return Path(base).expanduser() / 'VideoKey Studio' if base else Path.home() / '.local' / 'share' / 'VideoKey Studio'


def log_folder() -> Path:
    """The server's logs: ~/Library/Logs/VideoKey Studio on a Mac, a Logs folder beside the data elsewhere."""
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Logs' / 'VideoKey Studio'
    return support_folder() / 'Logs'


def new_data() -> Path:
    return support_folder() / 'Data'


def data_root() -> Path:
    """MULTIBOT_STUDIO_DATA when set; else the system's data folder, unless backend/data beside the code is still a
    real folder of data (a studio installed before, not moved yet)."""
    override = os.environ.get('MULTIBOT_STUDIO_DATA')
    if override:
        return Path(override).expanduser().resolve()
    target = new_data()
    if target.is_dir():
        return target.resolve()
    if LEGACY_DATA.is_dir() and not LEGACY_DATA.is_symlink():
        return LEGACY_DATA.resolve()
    return target


_REAL_ROOTS: dict[str, str] = {}


def stable(path, root: Path | None = None) -> str:
    """A file's path for a cache key that does not change when the data folder moves: a file inside the data folder is
    named from it ("@data/projects/…"), any other by its real path. Keys of the full path made every leveled voice,
    held tail and measure new after the data moved to Application Support, and the voice played nothing until its copy
    was made again (user, 5 December 2026: «плей нажимаю і ні звуку нема»)."""
    real = os.path.realpath(path)
    base = str(root if root is not None else data_root())
    top = _REAL_ROOTS.get(base)
    if top is None:
        top = _REAL_ROOTS[base] = os.path.realpath(base)
    if real.startswith(top + os.sep):
        return "@data/" + Path(real[len(top) + 1:]).as_posix()
    return real


def _settings() -> dict:
    try:
        settings = json.loads((data_root() / 'settings.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}


def chosen_youtube_root() -> Path | None:
    """The channel folder the author chose, or None before the first choice."""
    value = _settings().get('youtube_root')
    if isinstance(value, str) and value.strip() and '\x00' not in value:
        folder = Path(value).expanduser()
        if folder.is_absolute():
            # Keep an unplugged drive selected. Falling back could save new files in another workspace.
            return folder.resolve()
    return None


def youtube_root() -> Path:
    return chosen_youtube_root() or DEFAULT_YOUTUBE_ROOT


def app_relative_to(root: Path) -> str:
    return Path(os.path.relpath(APP_ROOT, root)).as_posix()

