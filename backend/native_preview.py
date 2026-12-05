"""The native preview of the Mac app (user, 5 December 2026: «роби повноцінну програму»): the export's own GPU renderer
draws the preview, so what the author sees is what «Експорт MP4» writes.

The film is cut into windows of WINDOW seconds. A window is prepared by the export's own preparation (engine/gpu_prepare.py
with STUDIO_GPU_WINDOW_START, as engine/still.py does), with the motion code of that window rendered to video and only
its CapCut seams drawn. The prepared gpu-project.json is kept under the project's cache in native-preview/w<NNNN>-<key>,
the key made of what lies in the window: an edit elsewhere in the film keeps the window. The engine
(engine/preview_engine.swift, built here, one process for the studio) reads these windows and sends the page JPEG frames
over a local WebSocket guarded by a token. Razgon code frames are not drawn: the page keeps its live Razgon view there.

The preparation stands aside for an export (it waits while one is made) and runs under nice. At most CAP bytes of windows
are kept for all projects; the oldest go first."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import store
import platform_os

APP_ROOT = Path(__file__).resolve().parents[1]
ENGINE = APP_ROOT / "engine"
WINDOW = 20.0
CAP = 3 * 1024 ** 3
MARGIN = 1.0      # a clip this close to the window's edges belongs to it (transitions reach over the edge)

_LOCK = threading.Lock()              # one preparation at a time: each is a GPU and ffmpeg job of its own
_STATE: dict = {}                     # (pid, index) → {"status": "preparing"|"ready"|"failed", ...}
_STATE_LOCK = threading.Lock()
_ENGINE: dict = {}


def folder(project: dict) -> Path:
    return store.project_dir(project["id"]) / "native-preview"


def window_bounds(project_total: float, index: int) -> tuple[float, float]:
    start = index * WINDOW
    return start, min(project_total, start + WINDOW)


def _total(manifest: dict) -> float:
    return max([float(c["start"]) + float(c["duration"]) for layer in manifest.get("timeline_layers", [])
                for c in layer.get("clips", []) if c.get("type", c.get("kind")) != "audio"] or [0.0])


def _window_part(manifest: dict, start: float, end: float) -> dict:
    """The manifest as far as the window sees it: its own clips (audio left out) and everything that is not a clip."""
    layers = []
    for layer in manifest.get("timeline_layers", []):
        clips = [c for c in layer.get("clips", []) if c.get("type", c.get("kind")) != "audio"
                 and float(c["start"]) < end + MARGIN and float(c["start"]) + float(c["duration"]) > start - MARGIN]
        if clips:   # a layer with nothing in the window (the voice's, another part's) changes nothing it draws
            layers.append({**{k: v for k, v in layer.items() if k != "clips"}, "clips": clips})
    return {**{k: v for k, v in manifest.items() if k != "timeline_layers"}, "timeline_layers": layers}


def window_key(manifest: dict, start: float, end: float) -> str:
    part = _window_part(manifest, start, end)
    text = json.dumps([part, round(float(start), 4), round(float(end), 4), _renderer()], sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


_RENDERER: dict = {}


def _renderer() -> str:
    if str(ENGINE) not in sys.path:
        sys.path.append(str(ENGINE))
    from render_cache import renderer_version
    stamp = max((p.stat().st_mtime for p in ENGINE.glob("*.py")), default=0), max((p.stat().st_mtime for p in ENGINE.glob("*.swift")), default=0)
    if _RENDERER.get("stamp") != stamp:
        _RENDERER.update(stamp=stamp, version=renderer_version(ENGINE))
    return _RENDERER["version"]


def _exports_running() -> bool:
    import export_queue
    return bool(export_queue.exports_working())


def prepare(project: dict, index: int, wait_for_exports: bool = True) -> dict:
    """The window `index` of the film prepared for the engine: {"project": path of gpu-project.json, "start", "end"}."""
    import capcut_previews
    import timeline_manifest as manifests
    manifest = capcut_previews.preview_manifest(project)
    total = _total(manifest)
    start, end = window_bounds(total, index)
    if end <= start:
        raise store.StudioError("Цей момент поза роликом", 404)
    key = window_key(manifest, start, end)
    target = folder(project) / f"w{index:04d}-{key}"
    ready = target / "gpu-project.json"
    if ready.is_file():
        os.utime(target)
        return {"project": str(ready), "start": start, "end": end, "index": index, "key": key}
    with _LOCK:
        if ready.is_file():
            return {"project": str(ready), "start": start, "end": end, "index": index, "key": key}
        while wait_for_exports and _exports_running():
            time.sleep(2)
        work = target.with_name(target.name + ".part")
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        try:
            import motion_code
            with motion_code.background():   # the window's motion code yields to the editor's own requests
                windowed = manifests.code_rendered(project, manifest, start - MARGIN, end + MARGIN)
            manifest_path = work / "manifest.json"
            store.atomic_json(manifest_path, windowed)
            env = {**os.environ, "STUDIO_GPU_CPU_FALLBACK": "1", "STUDIO_GPU_PROCEDURAL_GRADIENT": "1",
                   "STUDIO_GPU_PERSISTENT_CACHE": "1", "STUDIO_GPU_WINDOW_START": f"{start:.6f}",
                   "STUDIO_CAPCUT_WINDOW": f"{start - 2:.3f},{end + 2:.3f}",
                   "MULTIBOT_RENDER_CACHE": str(store.project_dir(project["id"]) / "render-cache")}
            result = subprocess.run([*platform_os.nice_prefix(10), sys.executable, str(ENGINE / "gpu_prepare.py"), str(manifest_path), str(work), f"{end:.6f}"],
                                    capture_output=True, text=True, env=env, timeout=1800)
            if result.returncode or not (work / "gpu-project.json").is_file():
                raise store.StudioError("Вікно перегляду не підготувалося: " + (result.stdout + result.stderr)[-600:], 500)
            # the window's paths stay valid after the rename: gpu_prepare writes absolute paths into work
            text = (work / "gpu-project.json").read_text(encoding="utf-8").replace(str(work), str(target))
            (work / "gpu-project.json").write_text(text, encoding="utf-8")
            shutil.rmtree(target, ignore_errors=True)
            os.replace(work, target)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        for old in folder(project).glob(f"w{index:04d}-*"):
            if old != target and not old.name.endswith(".part"):
                shutil.rmtree(old, ignore_errors=True)
        _limit()
    return {"project": str(ready), "start": start, "end": end, "index": index, "key": key}


def _size(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _limit(cap: int = CAP) -> None:
    windows = [p for p in store.PROJECTS_ROOT.glob("*/native-preview/w*") if p.is_dir() and not p.name.endswith(".part")]
    windows.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    used = 0
    for path in windows:
        used += _size(path)
        if used > cap:
            shutil.rmtree(path, ignore_errors=True)


def request(project: dict, moment: float) -> dict:
    """The window holding `moment`: ready now, or being prepared in the background (and the next one after it)."""
    index = max(0, int(float(moment) // WINDOW))
    answer = _status(project, index)
    if answer["status"] == "ready":
        _start(project, index + 1)
    return answer


def _status(project: dict, index: int) -> dict:
    import capcut_previews
    manifest = capcut_previews.preview_manifest(project)
    start, end = window_bounds(_total(manifest), index)
    if end <= start:
        return {"status": "outside", "index": index}
    key = window_key(manifest, start, end)
    ready = folder(project) / f"w{index:04d}-{key}" / "gpu-project.json"
    if ready.is_file():
        return {"status": "ready", "index": index, "project": str(ready), "start": start, "end": end}
    state = _start(project, index, key)
    return {"index": index, "start": start, "end": end, **{k: v for k, v in state.items() if k != "key"}}


def _start(project: dict, index: int, key: str | None = None) -> dict:
    slot = (project["id"], index)
    with _STATE_LOCK:
        state = _STATE.get(slot)
        if state and state.get("status") == "preparing":
            return state
        if state and state.get("status") == "failed" and state.get("key") == key and time.time() - state.get("at", 0) < 60:
            return state
        state = {"status": "preparing", "key": key, "at": time.time()}
        _STATE[slot] = state

    def run():
        try:
            fresh = store.load_project(project["id"])
            prepare(fresh, index)
            done = {"status": "ready", "at": time.time()}
        except Exception as error:  # noqa: BLE001 (any failure is shown, never thrown into the server)
            done = {"status": "failed", "error": str(error)[-400:], "key": key, "at": time.time()}
        with _STATE_LOCK:
            _STATE[slot] = done

    threading.Thread(target=run, name=f"native-preview-{index}", daemon=True).start()
    return state


# --- the engine ------------------------------------------------------------------------------------------------------

def engine() -> dict:
    """The running engine's port and token, started (and built when its sources changed) on first use."""
    with _STATE_LOCK:
        process = _ENGINE.get("process")
        if process and process.poll() is None:
            return {"port": _ENGINE["port"], "token": _ENGINE["token"]}
    if sys.platform != "darwin":
        raise store.StudioError("Нативний перегляд працює лише на Mac", 409)
    if str(ENGINE) not in sys.path:
        sys.path.append(str(ENGINE))
    import gpu_export
    version = hashlib.sha256((ENGINE / "preview_engine.swift").read_bytes() + (ENGINE / "gpu_compose.swift").read_bytes()).hexdigest()[:16]
    binary = store.DATA_ROOT / "native-preview" / f"preview-engine-{version}"
    if not binary.is_file():
        binary.parent.mkdir(parents=True, exist_ok=True)
        result = gpu_export.compile_swift(ENGINE, "preview_engine.swift", binary)
        if result.returncode:
            raise store.StudioError("Рушій перегляду не зібрався: " + result.stderr[-600:], 500)
        for old in binary.parent.glob("preview-engine-*"):
            if old != binary:
                old.unlink(missing_ok=True)
    token = secrets.token_urlsafe(24)
    process = subprocess.Popen([str(binary)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                               env={**os.environ, "PREVIEW_TOKEN": token, "PREVIEW_ROOT": str(store.DATA_ROOT)})
    line = process.stdout.readline()
    try:
        port = int(json.loads(line)["port"])
    except (ValueError, KeyError, TypeError):
        process.kill()
        raise store.StudioError("Рушій перегляду не запустився", 500)
    with _STATE_LOCK:
        _ENGINE.update(process=process, port=port, token=token)
    return {"port": port, "token": token}
