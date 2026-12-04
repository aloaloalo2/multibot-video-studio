"""A project's derived state (production readiness, voice gains, the agent summary), computed once per version of what it reads. Moved out of app.py (4 December 2026)."""
from __future__ import annotations

import copy
import os
import threading

import store
import audio_level


_DERIVED = {}


_SUMMARIES = {}


_SUMMARY_TURNS = {}


_DERIVED_LOCK = threading.Lock()


def _derived_key(project: dict) -> tuple:
    """Everything plan_readiness and voice_gains read: the project's timing fields and audio clips, the plan file's
    version and the version of every audio file on the timeline."""
    try:
        plan = store.project_plan_file(project)
        plan_key = store.plan_file_key(plan) if plan else None
    except (store.StudioError, OSError):
        plan_key = "unreadable"
    try:
        source_path = store.project_dir(project["id"]) / "source-timing.json"
        source_key = store.plan_file_key(source_path) if source_path.is_file() else None
    except (store.StudioError, OSError, KeyError):
        source_key = None
    paths = {asset.get("id"): asset.get("path") for asset in project.get("assets", [])}
    audio = []
    for track in project.get("tracks", []):
        for clip in track.get("clips", []):
            if clip.get("kind") != "audio":
                continue
            path = paths.get(clip.get("asset_id"))
            try:
                stat = os.stat(path) if path else None
            except OSError:
                stat = None
            audio.append((clip.get("asset_id"), path, stat and (stat.st_size, stat.st_mtime_ns), clip.get("start"), clip.get("duration"),
                          clip.get("trim_start"), clip.get("volume"), bool(track.get("muted"))))
    return (project.get("revision"), project.get('branding_version'), project.get("duration"), project.get("fps"), project.get("episode_path"), plan_key, source_key, tuple(audio), store.project_plan_mode(project))


def derived_state(project: dict, tokens: bool = False):
    """(production readiness, voice gains) of a project, computed once per version of what they read: every project
    response carries both, and measuring them again took most of a request on a long episode. With tokens=True also the
    voice files' tokens (audio_level.voice_state), decided with the gains."""
    key = _derived_key(project)
    with _DERIVED_LOCK:
        hit = _DERIVED.get(project["id"])
    if not (hit and hit[0] == key):
        readiness = store.plan_readiness(project)
        gains, files = audio_level.voice_state(project)
        hit = (key, readiness, gains, files)
        with _DERIVED_LOCK:
            _DERIVED[project["id"]] = hit
    result = (copy.deepcopy(hit[1]), dict(hit[2]))
    return result + (dict(hit[3]),) if tokens else result
