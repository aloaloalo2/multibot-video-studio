"""Moves a studio's data from backend/data beside its code to the system's place for a program's data,
~/Library/Application Support/VideoKey Studio/Data (user, 5 December 2026: «як звичайна програма… щоб не конфліктувало з
безпекою Мака», «в людини теж може зараз бути папка в іншому місці, її можна теж перенести»).

tools/studio_restart.start runs it before it starts the server, so nothing has the data open. On one disk the folder is
renamed, which takes a moment whatever its size; the studio's text files that wrote the old path then get the new one
(backend/path_rewrite.py, the same rewrite a renamed channel uses), in the data and in the Razgon projects. The old place
keeps a link to the new folder, for a path written somewhere else (a log, a running agent's notes). The channel folder
the author worked in until now is written into the settings as the chosen one.

A journal (Data/moved-from.json) records the move before the rewrite and is marked done after it: a start that was cut
in between finishes the rewrite. Nothing is moved while MULTIBOT_STUDIO_DATA points elsewhere, nor to another disk
(that would copy tens of gigabytes; the data then stays where it is and keeps working).

    python3 tools/move_data.py [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "backend"))
import path_rewrite  # noqa: E402
import workspace_paths  # noqa: E402

JOURNAL = "moved-from.json"


def _write_json(path: Path, value: dict) -> None:
    staged = path.with_name(f".{path.name}.tmp")
    staged.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(staged, path)


def _roots(new: Path) -> list[Path]:
    """Where the old path may be written: the data, the Razgon projects, the program's own support files."""
    roots = [new]
    for razgon in (APP / "razgon-2d-studio" / "projects", workspace_paths.DEFAULT_YOUTUBE_ROOT / "What If" / "razgon-2d-studio" / "projects"):
        if razgon.is_dir():
            roots.append(razgon)
    return roots


def rewrite(old: Path, new: Path) -> int:
    replace = path_rewrite.pairs(old, new)
    # the old folder also as its real path (a Documents folder reached through a link)
    real = Path(os.path.realpath(old)) if old.exists() else old
    if real != old:
        replace += path_rewrite.pairs(real, new)
    files = list(path_rewrite.text_files(_roots(new)))
    support = workspace_paths.support_folder()
    files += [p for p in support.glob("*.json") if p.is_file()]
    found = path_rewrite.changes(files, replace)
    path_rewrite.write(found)
    return len(found)


def remember_youtube_root(new: Path) -> None:
    """The folder of channels the author used so far becomes the chosen one (a new install chooses its own)."""
    settings_path = new / "settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        settings = {}
    if not isinstance(settings, dict) or settings.get("youtube_root"):
        return
    settings["youtube_root"] = str(workspace_paths.DEFAULT_YOUTUBE_ROOT)
    _write_json(settings_path, settings)


def finish(new: Path) -> bool:
    """A move whose rewrite was cut: done now. True when there was one."""
    journal_path = new / JOURNAL
    try:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if journal.get("rewritten"):
        return False
    count = rewrite(Path(journal["from"]), new)
    remember_youtube_root(new)
    _write_json(journal_path, {**journal, "rewritten": True, "files": journal.get("files", 0) + count, "finished_at": time.time()})
    return True


def move(dry_run: bool = False) -> str:
    """What happened, in a line: moved, finished, nothing to do, or why not."""
    if os.environ.get("MULTIBOT_STUDIO_DATA"):
        return "MULTIBOT_STUDIO_DATA задано: дані лишаються там"
    old, new = workspace_paths.LEGACY_DATA, workspace_paths.new_data()
    if new.is_dir() and finish(new):
        return f"Перенесення даних завершено: {new}"
    if not old.is_dir() or old.is_symlink():
        return "Дані вже в системній папці"
    if new.exists() and any(new.iterdir()):
        return f"Не переношу: {new} уже містить дані, а {old} теж. Залишаю {old}"
    new.parent.mkdir(parents=True, exist_ok=True)
    if os.stat(old).st_dev != os.stat(new.parent).st_dev:
        return f"Не переношу: {old} на іншому диску, ніж {new.parent}. Дані працюють там, де є"
    if dry_run:
        return f"Перенесу {old} → {new}"
    if new.exists():
        new.rmdir()
    os.rename(old, new)
    _write_json(new / JOURNAL, {"from": str(old), "to": str(new), "moved_at": time.time(), "rewritten": False})
    try:
        old.symlink_to(new, target_is_directory=True)
    except OSError:
        pass
    finish(new)
    return f"Дані студії перенесено: {old} → {new}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="лише сказати, що буде зроблено")
    print(move(parser.parse_args().dry_run))


if __name__ == "__main__":
    main()
