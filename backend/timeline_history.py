"""Undo and redo history of a project, and the pruning of Razgon renders no step needs any more. Moved out of store.py (4 December 2026).

Import it through ``store``, which re-exports every name here; facade names are reached as ``store.NAME`` so tests
and callers that patch ``store`` keep working."""
from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path


import store


HISTORY_LIMIT = 30


def history_folder(pid: str) -> Path:
    return store.project_dir(pid) / "history"


def migrate_history(pid: str) -> None:
    """Move the old single history.json into one snapshot file per step."""
    legacy = store.project_dir(pid) / "history.json"
    if not legacy.is_file():
        return
    with store.LOCK:
        if not legacy.is_file():
            return
        data = store.read_json(legacy, {"past": [], "future": []})
        for side in ("past", "future"):
            for snapshot in data.get(side, [])[-store.HISTORY_LIMIT:]:
                store.push_history(pid, side, snapshot)
        legacy.unlink()


def history_entries(pid: str, side: str) -> list[Path]:
    folder = store.history_folder(pid) / side
    if not folder.is_dir():
        return []
    return sorted((path for path in folder.iterdir() if path.suffix == ".json" and path.stem.isdigit()), key=lambda path: int(path.stem))


def push_history(pid: str, side: str, snapshot) -> None:
    """One undo or redo step; `snapshot` is the project or its JSON text already made."""
    entries = store.history_entries(pid, side)
    index = int(entries[-1].stem) + 1 if entries else 0
    folder = store.history_folder(pid) / side
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / f".{index}.tmp-{uuid.uuid4().hex}"
    try:
        tmp.write_text(snapshot if isinstance(snapshot, str) else json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(str(tmp), str(folder / f"{index}.json"))
    finally:
        if tmp.exists():
            tmp.unlink()
    for path in entries[:max(0, len(entries) + 1 - store.HISTORY_LIMIT)]:
        path.unlink()


def pop_history(pid: str, side: str) -> dict | None:
    entries = store.history_entries(pid, side)
    if not entries:
        return None
    snapshot = store.read_json(entries[-1])
    entries[-1].unlink()
    return snapshot


def clear_history(pid: str, side: str) -> None:
    for path in store.history_entries(pid, side):
        path.unlink()


RAZGON_RENDER = re.compile(r"(frame_\d{3}|music_sfx)(-[0-9a-f]{8})?\.(mp4|wav|m4a)")   # m4a: the bed of razgon_bridge.py sound


def prune_razgon_renders(pid: str) -> dict:
    """Delete clip renders the Razgon bridge imported and later replaced by a newer render of the same frame.

    Only files the bridge names (frame_NNN.mp4, music_sfx.wav or .m4a) in this project's media folder are candidates. A frame is
    changed in its code and never brought back (user, 30 October 2026: «старі кадри не треба зберігати... міняємо напряму
    код, без можливості повернути назад»), so a render stays only while the timeline shows it. The undo steps that still
    show a replaced one go with it, oldest first, so the steps left form one unbroken chain; redo steps holding one are
    cleared."""
    with store.LOCK:
        project = store.load_project(pid)
        old = store.replaced_razgon_renders(project)
        if not old:
            return {"removed": 0, "bytes": 0}
        store.migrate_history(pid)
        ids = {asset["id"] for asset in old}
        def holds(entry):
            snapshot = store.read_json(entry, {}) or {}
            return bool(ids & {clip.get("asset_id") for track in snapshot.get("tracks", []) for clip in track.get("clips", [])})
        past = store.history_entries(pid, "past")
        holding = [index for index, entry in enumerate(past) if holds(entry)]
        for entry in past[:holding[-1] + 1] if holding else []:
            entry.unlink()
        if any(holds(entry) for entry in store.history_entries(pid, "future")):
            store.clear_history(pid, "future")
        freed = 0
        for asset in old:
            path = Path(asset["path"])
            if path.is_file():
                freed += path.stat().st_size
                path.unlink()
        # The media list is not part of an edit, so the revision stays and an open editor is not interrupted.
        project["assets"] = [asset for asset in project.get("assets", []) if asset.get("id") not in ids]
        store.save_project(project)
    return {"removed": len(old), "bytes": freed}


def replaced_razgon_renders(project: dict) -> list[dict]:
    """The bridge's renders in the project's media that a newer render of the same frame replaced on the timeline: what
    prune_razgon_renders deletes, and what «Звільнити місце» counts (space.old_renders), so both agree."""
    media = {root.resolve() for root in store.media_roots(project)}
    used = {clip.get("asset_id") for track in project.get("tracks", []) for clip in track.get("clips", [])}
    renders = [asset for asset in project.get("assets", []) if Path(asset.get("path", "")).parent.resolve() in media
               and store.RAZGON_RENDER.fullmatch(Path(asset.get("path", "")).name)]
    # only a render that a newer render of the same frame replaced on the timeline goes; a frame the author deleted
    # keeps its file and its undo steps, so «Скасувати» can bring it back. Only a render imported before the one the
    # timeline shows was replaced: one imported after it is a new render on its way to the timeline (the bridge
    # imports a bed, then lays it), and pruning it there failed the film's sound with «Матеріал не знайдено» and
    # left the channel's pause sign (ÓRBITA X, 28 November 2026). The assets list keeps the import order.
    order = {asset["id"]: index for index, asset in enumerate(project.get("assets", []))}
    shown = {}
    for asset in renders:
        if asset.get("id") in used:
            name = store.RAZGON_RENDER.fullmatch(Path(asset["path"]).name).group(1)
            shown[name] = max(shown.get(name, -1), order[asset["id"]])
    return [asset for asset in renders if asset.get("id") not in used
            and order[asset["id"]] < shown.get(store.RAZGON_RENDER.fullmatch(Path(asset["path"]).name).group(1), -1)]


def history_state(pid: str) -> dict:
    store.migrate_history(pid)
    return {"can_undo": bool(store.history_entries(pid, "past")), "can_redo": bool(store.history_entries(pid, "future"))}
