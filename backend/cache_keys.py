"""Once after the data folder moved: the waveforms and library thumbnails made under a file's full path take the keys
that no longer depend on it (workspace_paths.stable), so no project counts them again (user, 5 December 2026: «озвучка
на таймлайні все одно дуже довго грузиться»: a long voice's waveform took 2-20 s on the first open of each project)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import store
import workspace_paths

WAVEFORM_BINS = 8000


def _names(path: Path, prefixes: list[str]) -> set[str]:
    """Every full path the file had: the old data folder's and the new one's."""
    tail = workspace_paths.stable(path, store.DATA_ROOT)
    names = {str(path), os.path.realpath(path)}
    if tail.startswith("@data/"):
        names |= {prefix + tail[len("@data"):] for prefix in prefixes}
    return names


def _sources(folder: Path) -> list[Path]:
    try:
        project = json.loads((folder / "project.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    paths = [Path(a["path"]) for a in project.get("assets", []) if isinstance(a, dict) and a.get("path")]
    return paths + list((folder / "languages").glob("*/voice.*"))


def _move(folder: Path, old_names: set[str], new_name: str) -> int:
    target = folder / new_name
    if target.exists():
        return 0
    for name in old_names:
        old = folder / name
        if old.is_file():
            os.replace(old, target)
            return 1
    return 0


def adopt_moved() -> int:
    root = store.DATA_ROOT
    journal = store.read_json(root / "moved-from.json", {}) or {}
    if not journal.get("from"):
        return 0
    prefixes = list(dict.fromkeys([str(root.resolve()), str(journal["from"]), os.path.realpath(journal["from"])]))
    changed = 0
    for folder in (root / "projects").iterdir() if (root / "projects").is_dir() else []:
        waves, thumbs = folder / "waveforms", folder / "thumbnails"
        if not waves.is_dir() and not thumbs.is_dir():
            continue
        for source in _sources(folder):
            try:
                stat = source.stat()
            except OSError:
                continue
            names = _names(source, prefixes)
            stable = workspace_paths.stable(source, root)
            if waves.is_dir():
                new = hashlib.sha256((stable + str(stat.st_size) + str(stat.st_mtime_ns) + str(WAVEFORM_BINS)).encode()).hexdigest()
                olds = {hashlib.sha256((n + str(stat.st_size) + str(stat.st_mtime_ns) + str(WAVEFORM_BINS)).encode()).hexdigest() + ".json" for n in names}
                changed += _move(waves, olds, new + ".json")
            if thumbs.is_dir():
                new = hashlib.sha256(f"{stable}:{stat.st_size}:{stat.st_mtime_ns}".encode()).hexdigest()[:24]
                olds = {hashlib.sha256(f"{n}:{stat.st_size}:{stat.st_mtime_ns}".encode()).hexdigest()[:24] + ".webp" for n in names}
                changed += _move(thumbs, olds, new + ".webp")
    return changed
