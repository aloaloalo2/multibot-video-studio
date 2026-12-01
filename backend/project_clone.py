"""«Клонувати» on a project card copies the whole episode into a new one (user, 29 November 2026: «кнопку на картки
клонувати, вона буде клонувати проект цілий»).

The clone gets a new id, the name «<name> (копія)» and its own episode folder beside the original's, with the original's
files in it; the studio's project folder is copied too: montage, assets and their media, plan, voice, languages,
thumbnails. On APFS every file is a clone that shares its blocks with the original until one of them changes, so even a
long 4K episode costs no disk space. The paths and the id inside the copied text files are rewritten to the clone's
(path_rewrite), so the clone never edits the original's files.

Not copied: caches the studio makes again (renders, stills, waveforms), the undo history, the running jobs' state
(production request, upscale, export lock), the original's spending and its publication. The link to a Razgon project is
left out too: both projects would edit the same animation, so a cloned animated film starts without its code frames.
"""
from __future__ import annotations

import os
import re
import time
import uuid
from pathlib import Path

import path_rewrite
import store

SKIP = {"renders", "render-cache", "stills", "history", "waveforms", "performance", "spend", "kept",
        "agent-export.lock", "upscale.json", "stream-media.json", "stream-claude.json", "production-request.json", "production-edits.json", "completion-notices.json",
        "project-costs.json", "razgon-link.json", "episode-pause.json", "publishing.json"}


def copy_tree(source: Path, target: Path, skip=frozenset()) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        if item.name in skip or item.is_symlink():
            continue
        if item.is_dir():
            copy_tree(item, target / item.name)
        elif item.is_file():
            store.clone_or_copy(item, target / item.name)


def free_folder(parent: Path, name: str) -> Path:
    import episode_folder
    base = episode_folder.folder_name(name) or "Копія"
    path, n = parent / base, 2
    while path.exists():
        path, n = parent / f"{base} {n}", n + 1
    return path


def clone(pid: str) -> dict:
    original = store.load_project(pid)
    # a name is at most 100 characters: a long title is cut so that « (копія)» still fits (29 November 2026: the
    # fireplace's 95-character title failed with «Невірна назва проєкту»)
    suffix = " (копія)"
    base = re.sub(r"[/\\\x00]+", " ", str(original.get("name") or "Випуск")).strip()[:100 - len(suffix)].rstrip()
    name = store.validated_name(base + suffix)
    new_id = uuid.uuid4().hex[:24]
    source_dir, target_dir = store.project_dir(pid), store.PROJECTS_ROOT / new_id
    old_episode = Path(original["episode_path"]) if original.get("episode_path") else None
    new_episode = free_folder(old_episode.parent, name) if old_episode and old_episode.parent.is_dir() else None
    copy_tree(source_dir, target_dir, SKIP)
    try:
        if new_episode:
            if old_episode.is_dir():
                copy_tree(old_episode, new_episode)
            else:
                new_episode.mkdir(parents=True)
        replace = [(pid.encode(), new_id.encode())]
        if new_episode:
            replace = path_rewrite.pairs(old_episode, new_episode) + replace
        path_rewrite.write(path_rewrite.changes(path_rewrite.text_files([target_dir]), replace))
        with store.LOCK:
            project = store.read_json(target_dir / "project.json", {})
            project.update(id=new_id, name=name, created_at=round(time.time() * 1000), revision=0)
            if new_episode:
                project["episode_path"] = str(new_episode)
            for key in ("deleted_at", "hidden"):
                project.pop(key, None)
            store.atomic_json(target_dir / "project.json", project)
    except Exception:
        import shutil
        shutil.rmtree(target_dir, ignore_errors=True)
        if new_episode and new_episode.exists():
            shutil.rmtree(new_episode, ignore_errors=True)
        raise
    try:
        store.note_topics(store.get_channel_folder(original["channel_id"]))
    except (store.StudioError, OSError):
        pass
    return store.load_project(new_id)
