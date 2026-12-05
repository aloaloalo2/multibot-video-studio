"""Stills of the export at a moment, drawn by the export's own renderer (engine/still.py). Moved out of app.py (4 December 2026)."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import store
import export_queue
import platform_os

APP_ROOT = Path(__file__).resolve().parents[1]


STILL_SCRIPT = APP_ROOT / "engine" / "still.py"


STILL_LOCK = threading.Lock()


def export_still(project: dict, moment: float, frames: int = 1, cpu: bool = False) -> dict:
    """A still of the export at `moment` (the first of `frames` frames), drawn by the export's own renderer on a
    window of the render manifest (engine/still.py), to hold against the preview at the same moment. Razgon code
    frames are not rendered here: they stay code until «Експорт MP4» (user, 30 October 2026)."""
    manifest = export_queue.normalize_for_engine(project, code_stills=True)
    from render_cache import renderer_version
    key = hashlib.sha256(json.dumps([manifest, round(float(moment), 4), int(frames), bool(cpu), renderer_version(APP_ROOT / "engine")],
                                    sort_keys=True, default=str).encode()).hexdigest()[:20]
    folder = store.cache_dir(project) / "stills"
    folder.mkdir(parents=True, exist_ok=True)
    output = folder / f"still-{key}.png"
    info_path = folder / f"still-{key}.json"
    notes = [f"«{clip.get('title')}» тут код Razgon: на стоп-кадрі його немає, його малює тільки «Експорт MP4»"
             for track in project.get("tracks", []) for clip in track.get("clips", [])
             if str(clip.get("title", "")).startswith("Razgon") and float(clip["start"]) <= moment < float(clip["start"]) + float(clip["duration"])]
    if info_path.is_file() and all(Path(path).is_file() for path in store.read_json(info_path, {}).get("outputs", [])):
        return {**store.read_json(info_path), "cached": True, "notes": notes}
    with STILL_LOCK:
        manifest_path = folder / f"still-{key}-manifest.json"
        code_folder = folder / f"still-{key}-code"
        import timeline_manifest as manifests
        # motion code is drawn for this moment only (one frame), or rendered for the clips of this stretch (a run of frames)
        if int(frames) <= 1:
            manifest = manifests.code_drawn(project, manifest, [float(moment)], code_folder)[0]
        else:
            manifest = manifests.code_rendered(project, manifest, float(moment), float(moment) + int(frames) / float(manifest.get("fps", 30)))
        store.atomic_json(manifest_path, manifest)
        try:
            result = subprocess.run([*platform_os.nice_prefix(10), sys.executable, str(STILL_SCRIPT), "--project", str(manifest_path), "--time", str(moment),
                                     "--output", str(output), "--frames", str(int(frames))] + (["--cpu"] if cpu else []),
                                    capture_output=True, text=True, timeout=900,
                                    env={**os.environ, "MULTIBOT_RENDER_CACHE": str(folder.parent / "render-cache")})
        finally:
            manifest_path.unlink(missing_ok=True)
            shutil.rmtree(code_folder, ignore_errors=True)
        try:
            info = json.loads(result.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            info = {"error": (result.stdout + result.stderr)[-1500:]}
        if result.returncode or info.get("error"):
            raise store.StudioError("Стоп-кадр не вийшов: " + str(info.get("error") or "")[-600:], 500)
        info["urls"] = [f"/api/projects/{project['id']}/stills/{Path(path).name}" for path in info["outputs"]]
        store.atomic_json(info_path, info)
        # about the last twenty stills of a project: a 1080p PNG takes some 3 MB
        stills = sorted(folder.glob("still-*"), key=lambda item: item.stat().st_mtime, reverse=True)
        for old in stills[40:]:
            old.unlink(missing_ok=True)
    return {**info, "cached": False, "notes": notes}
