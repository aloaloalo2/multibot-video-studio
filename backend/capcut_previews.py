"""CapCut transitions and effects drawn ahead for the editor: one seam's preview on demand, a calm background pass over
the episode the author has open, and the list of seams already drawn. Moved out of app.py (4 December 2026)."""
from __future__ import annotations

import argparse
import collections
import copy
import hashlib
import json
import math
import mimetypes
import os
import re
import signal
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import joins
import machine
import store
import job_timing
import script_drafts
import stream_workspace
import stream_claude
import stream_media
import stream_export
import stream_publish
import status_views
import thumbnail_compare
import script_editing
import technical_files
import covers
import channel_transfer
import channel_api
import trending_videos
import trending_popular
import title_translation
import channel_translation_voices
import style_lab
import director
import spend_report
import project_costs
import production_context
import director_plan
import episode_restart
import export_delivery
import process_cleanup
from work_guard import MUTEX as UPDATE_MUTEX
import frame_progress
import space
import production
import thumbnail_gen
import image_delivery
import languages
import language_mix
import agent_runtime
import agent_storage
import credentials
import analysis_jobs
import razgon_live
import razgon_export
import razgon_sound
import published
import episode_pause
import topics
import audio_level
import waveforms
import export_names
import completion_notices
import project_narration
import narration_revision
import channel_voice_lab
import agent_view
import channel_activity
import montage_ops
import routes
import export_queue
import project_reads
import api_library
import api_languages
import api_project_info
import api_project_edits
from timeline_manifest import build as timeline_manifest, valid_local_source
import thumbnails
import updater

APP_ROOT = Path(__file__).resolve().parents[1]
RESTARTING = lambda: False   # app.py points it at its own restart flag: the background pass stops for a restart


CAPCUT_SCRIPT = APP_ROOT / "engine" / "capcut_fx.py"


CAPCUT_LOCK = threading.Lock()


# seams drawn at once, as many as this computer holds (backend/machine.py): one at a time took ten minutes to prepare a
# film's fifty transitions (25 November 2026), two everywhere until 3 December 2026
CAPCUT_SLOTS = threading.BoundedSemaphore(machine.capcut_drawings())


CAPCUT_JOIN_LOCKS: dict = {}


EFFECT_PREVIEWS: dict = {}   # effect name → its drawn looping preview


EFFECT_LOCKS: dict = {}     # effect name → the lock its first drawing holds


def capcut_run(arguments: list[str], timeout: int = 900) -> Path:
    """engine/capcut_fx.py in its own process (the CapCut drawing loads numpy, scipy and the packages)."""
    result = subprocess.run(["nice", "-n", "10", sys.executable, str(CAPCUT_SCRIPT), *arguments],
                            capture_output=True, text=True, timeout=timeout)
    try:
        info = json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        info = {"error": (result.stdout + result.stderr)[-1500:]}
    if result.returncode or info.get("error"):
        raise store.StudioError("CapCut: " + str(info.get("error") or "")[-600:], 500)
    return Path(info["output"])


RAZGON_BLOCK = re.compile(r"Razgon · кадр \d{3}")


def capcut_touches_code(project: dict, join: dict) -> bool:
    """True when a side of the seam is a Razgon code block, which only the export draws."""
    groups = {g.get("id"): set(g.get("clip_ids") or []) for g in project.get("scene_groups", [])}
    sides = set()
    for ref in (join.get("from_ref"), join.get("to_ref")):
        kind, _, ident = str(ref or "").partition(":")
        sides |= groups.get(ident, set()) if kind == "group" else {ident}
    return any(c.get("id") in sides and c.get("kind") == "animation" and RAZGON_BLOCK.fullmatch(c.get("title") or "")
               for t in project.get("tracks", []) for c in t.get("clips", []))


# a CapCut seam's preview at 1280 px wide: 640 px stretched over the editor's picture looked blurred, «криво» (user,
# 25 November 2026); it is drawn once a seam and kept
PREVIEW_WIDTH = 1280


def razgon_windows(project: dict, join: dict, manifest: dict, width: int) -> None:
    """The Razgon code blocks on the seam's sides as small videos of the transition's window, put into the manifest in
    their place (only this preview's manifest)."""
    import hashlib
    link = store.razgon_link(project)
    if not link:
        raise store.StudioError("Немає проєкту Razgon", 404)
    razgon = Path(link["project"])
    fps = int(manifest.get("fps") or project.get("fps") or 25)
    begin, end = joins.window(join)
    sides = set()
    groups = {g.get("id"): set(g.get("clip_ids") or []) for g in project.get("scene_groups", [])}
    for ref in (join.get("from_ref"), join.get("to_ref")):
        kind, _, ident = str(ref or "").partition(":")
        sides |= groups.get(ident, set()) if kind == "group" else {ident}
    blocks = {c["id"]: c for t in project.get("tracks", []) for c in t.get("clips", [])
              if c.get("id") in sides and c.get("kind") == "animation" and RAZGON_BLOCK.fullmatch(c.get("title") or "")}
    if not blocks:
        return
    home = razgon.parents[1]   # the renderer and the engine draw the picture too: a change of them makes new windows
    watched = [razgon / "config.json", razgon / "story" / "shots.json", *sorted((razgon / "scenes").rglob("*.js")),
               home / "render.mjs", *sorted((home / "engine").glob("*.js"))]
    stamp = hashlib.sha256("|".join(f"{p}:{p.stat().st_mtime_ns}" for p in watched if p.is_file()).encode()).hexdigest()[:12]
    folder = store.cache_dir(project) / "capcut"
    folder.mkdir(parents=True, exist_ok=True)
    # whole frames counted as CapCut's own window counts them (floor of x + 0.5), with one frame to spare each side:
    # round() made 160.5 into 160 while the transition drew frame 160 too, and that last frame had no Razgon picture,
    # the black frame after the transition (user, 25 November 2026: «чорні якісь появляються фрейми… після переходів»)
    a, b = max(0, math.floor(begin * fps + .5 + 1e-8) - 1), math.floor(end * fps + .5 + 1e-8) + 1
    for layer in manifest.get("timeline_layers", []):
        for clip in layer.get("clips", []):
            block = blocks.get(clip.get("id"))
            if not block:
                continue
            first, last = round(float(block["start"]) * fps), round((float(block["start"]) + float(block["duration"])) * fps)
            out = folder / f"razgon-{stamp}-{first}-{last}-{a}-{b}-{width}.mp4"
            if not out.is_file():
                part = out.with_name(out.stem + ".part.mp4")
                command = ["nice", "-n", "10", "node", "render.mjs", "--project", str(razgon), "--from", repr(a / fps), "--to", repr(b / fps),
                           "--within", f"{first / fps!r},{last / fps!r}", "--scale", f"{width / int(manifest.get('width', 1920)):.4f}",
                           "--format", "jpeg", "--out", str(part)] + (["--gl", "gpu"] if sys.platform == "darwin" else [])
                subprocess.run(command, cwd=str(razgon.parents[1]), check=True, capture_output=True, timeout=300)
                part.replace(out)
            clip.update(type="video", source=str(out), content_type=None, start=a / fps, duration=(b - a) / fps, trim_start=0.0,
                        opacity=1, volume=0.0, keyframes=[])


CAPCUT_WARMING: set[str] = set()


CAPCUT_DEMAND = 0   # previews the editor is waiting for right now


CAPCUT_WARMED: dict = {}   # project → the revision whose seams are all drawn


CAPCUT_ASKED: dict = {}   # project → when its editor last asked which seams are drawn (it asks every 4 s while open)


CAPCUT_LEFT = 20   # seconds without that question: the author left the episode and its pass stops


# the warm-up filled the Mac's disk (25 November 2026): it waits while less than this is free
WARM_MIN_FREE = 6 * 1024 ** 3


def warm_capcut(pid: str, project: dict | None = None) -> None:
    """Every CapCut transition of an episode drawn ahead in the background, one at a time and at the lowest priority,
    once the editor has asked for one: a seam the author jumps to played a plain dissolve while its picture was drawn,
    and its sound already glitched (user, 25 November 2026: «звук… гліч. Хоча переход просто прозорість»). Drawn ones come
    from the cache; an export or a change of the project stops the pass and the next request starts it again.
    The pass belongs to the episode on the author's screen and stops soon after its editor stops asking: an episode
    opened and left kept its two workers drawing until its last seam, and three opened in a row loaded the Mac beside
    a frame run and a queue of exports (2 December 2026; user: «деколи щось грузить дуже сильно»)."""
    CAPCUT_ASKED[pid] = time.monotonic()
    if project is not None and CAPCUT_WARMED.get(pid) == project.get("revision"):
        return
    try:   # drawing ahead takes space; with a little left the editor draws a seam only when it is played
        if shutil.disk_usage(store.DATA_ROOT).free < WARM_MIN_FREE:
            return
    except OSError:
        return
    if project is not None and not any(j.get("type") in joins.CAPCUT for j in project.get("join_transitions", [])):
        return
    with CAPCUT_LOCK:
        if pid in CAPCUT_WARMING:
            return
        CAPCUT_WARMING.add(pid)

    def run():
        try:
            project = store.load_project(pid)
            revision = project.get("revision")
            todo = [j for j in sorted(project.get("join_transitions", []), key=lambda j: j["seam"]) if j.get("type") in joins.CAPCUT]
            stopped = threading.Event()

            def worker():
                while todo and not stopped.is_set():
                    if RESTARTING() or export_queue.active_export(pid) or store.load_project(pid).get("revision") != revision\
                            or shutil.disk_usage(store.DATA_ROOT).free < WARM_MIN_FREE\
                            or time.monotonic() - CAPCUT_ASKED.get(pid, 0) > CAPCUT_LEFT:
                        stopped.set()
                        return
                    if CAPCUT_DEMAND:   # the editor's own request draws first
                        time.sleep(.2)
                        continue
                    if export_queue.exports_working():   # an export has the processor and the browsers to itself
                        time.sleep(2)
                        continue
                    try:
                        join = todo.pop(0)
                    except IndexError:
                        return
                    try:
                        import motion_code
                        with motion_code.background():
                            capcut_transition_preview(project, join["id"])
                    except Exception as error:   # noqa: BLE001 - one seam failing never stops the others
                        print(f"CapCut warm-up {pid} {join['id']}: {error}", file=sys.stderr, flush=True)

            workers = [threading.Thread(target=worker, daemon=True) for _ in range(2)]
            for thread in workers:
                thread.start()
            for thread in workers:
                thread.join()
            if not stopped.is_set():
                CAPCUT_WARMED[pid] = revision
        finally:
            with CAPCUT_LOCK:
                CAPCUT_WARMING.discard(pid)

    threading.Thread(target=run, name=f"capcut-warm-{pid}", daemon=True).start()


def capcut_transition_preview(project: dict, join_id: str) -> dict:
    """The CapCut transition of one seam drawn small by the export's own code, for the editor's preview. One seam is
    drawn by one caller at a time; a second asking for it waits and takes the drawn file."""
    with CAPCUT_JOIN_LOCKS.setdefault(join_id, threading.Lock()):
        return _capcut_transition_preview(project, join_id)


_PREVIEW_MANIFESTS: dict = {}


_PREVIEW_MANIFEST_LOCK = threading.Lock()


def preview_manifest(project: dict) -> dict:
    """The engine's manifest of a project, built once per version of it for the transition previews: it took 0.3–1 s
    of the server's own time for every one of 106 seams, and the timeline, pictures and sounds of the open episode waited
    behind it (user, 25 November 2026: «таймлайн… дуже сильно висне»). A fresh copy each time: a Razgon side changes it."""
    key = (project.get("revision"), project.get("branding_version"), project.get("updated_at"))
    with _PREVIEW_MANIFEST_LOCK:
        hit = _PREVIEW_MANIFESTS.get(project["id"])
    if hit and hit[0] == key:
        return json.loads(hit[1])
    text = json.dumps(export_queue.normalize_for_engine(project, code_stills=True), ensure_ascii=False)
    with _PREVIEW_MANIFEST_LOCK:
        _PREVIEW_MANIFESTS[project["id"]] = (key, text)
    return json.loads(text)


def _capcut_transition_preview(project: dict, join_id: str) -> dict:
    join = next((j for j in project.get("join_transitions", []) if j.get("id") == join_id), None)
    if not join or join.get("type") not in joins.CAPCUT:
        raise store.StudioError("Перехід CapCut на цьому стику не знайдено", 404)
    import timeline_manifest as manifests
    # the seam's own motion code only: every code clip of the film was rendered for one seam's preview (2 December 2026)
    manifest = manifests.code_rendered(project, preview_manifest(project), float(join["seam"]) - 3, float(join["seam"]) + 3)
    width = PREVIEW_WIDTH
    height = max(2, round(width * int(manifest.get("height", 1080)) / int(manifest.get("width", 1920)) / 2) * 2)
    if capcut_touches_code(project, join):
        # A Razgon frame is code until «Експорт MP4» renders it: the seam's Razgon sides are drawn here for the
        # transition's own time only, small, each kept to its frame and alive past its edge (renderFrame within), so the
        # preview shows the real CapCut transition (user, 25 November 2026: «бачу лише… прозорість… не бачу самого
        # переходу»); with the empty backing alone it showed a dark gradient (Antropov's seam 1→2)
        try:
            razgon_windows(project, join, manifest, width)
        except (store.StudioError, OSError, subprocess.SubprocessError, ValueError, KeyError) as error:
            print(f"CapCut preview: Razgon side not drawn: {error}", file=sys.stderr, flush=True)
            capcut_mark_ready(project["id"], join)
            return {"live": True, "seam": join["seam"], "duration": join["duration"], "type": join["type"]}
    folder = store.cache_dir(project) / "capcut"
    folder.mkdir(parents=True, exist_ok=True)
    manifest_path = folder / f"preview-{join_id}.json"
    with CAPCUT_SLOTS:
        store.atomic_json(manifest_path, manifest)
        try:
            output = capcut_run(["--manifest", str(manifest_path), "--clip", "capcut-" + join_id, "--width", str(width), "--height", str(height)])
        finally:
            manifest_path.unlink(missing_ok=True)
    url = f"/api/capcut/media/{output.name}"
    capcut_mark_ready(project["id"], join, url, project)
    return {"url": url, "seam": join["seam"], "duration": join["duration"], "type": join["type"]}


CAPCUT_READY: dict = {}   # {project id: {join id: (type, duration, seam)}}: the CapCut transitions drawn for the preview


CAPCUT_READY_LOCK = threading.Lock()   # its own: CAPCUT_LOCK is held while an effect's preview is drawn


CAPCUT_URLS: dict = {}    # {project id: {join id: (sides, url)}}: the drawn film of a seam and the two frames it was drawn from


def capcut_sides(project: dict, join: dict) -> str:
    """The clips of the two frames at a seam as they are now (time, trim, source, place and motion): a preview drawn
    from other pictures is not handed out as ready."""
    clips = {c["id"]: c for t in project.get("tracks", []) for c in t.get("clips", [])}
    groups = {g["id"]: g for g in project.get("scene_groups", [])}
    sides = []
    for ref in (join.get("from_ref"), join.get("to_ref")):
        group = groups.get(str(ref or "").split(":")[-1]) or {}
        sides.append([[c.get(k) for k in ("id", "start", "duration", "trim_start", "asset_id", "x", "y", "scale", "opacity", "keyframes", "code")]
                      for c in (clips.get(i) for i in group.get("clip_ids", [])) if c])
    return hashlib.sha256(json.dumps(sides, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _capcut_ready_file(pid: str) -> Path:
    return store.project_dir(pid) / "capcut" / "ready.json"


def _capcut_load(pid: str) -> None:
    """The drawn seams of an episode as the last server left them: after a restart the editor played them only once the
    warm-up had confirmed each one again, a minute later (26 November 2026). A film whose file is gone is not taken."""
    if pid in CAPCUT_READY:
        return
    CAPCUT_READY[pid], CAPCUT_URLS[pid] = {}, {}
    try:
        saved = store.read_json(_capcut_ready_file(pid), {}) or {}
    except (OSError, ValueError, store.StudioError):
        return
    for jid, item in saved.items():
        try:
            name = str(item["url"]).rsplit("/", 1)[-1]
            if not (store.DATA_ROOT / "capcut-cache" / name).is_file():
                continue
            CAPCUT_READY[pid][jid] = tuple(item["key"])
            CAPCUT_URLS[pid][jid] = (item["sides"], item["url"])
        except (KeyError, TypeError, ValueError):
            continue


def capcut_mark_ready(pid: str, join: dict, url: str | None = None, project: dict | None = None) -> None:
    with CAPCUT_READY_LOCK:
        _capcut_load(pid)
        key = (join.get("type"), round(float(join.get("duration", 0)), 3), round(float(join.get("seam", 0)), 3))
        CAPCUT_READY.setdefault(pid, {})[join["id"]] = key
        if url and project is not None:
            CAPCUT_URLS.setdefault(pid, {})[join["id"]] = (capcut_sides(project, join), url)
            saved = {jid: {"key": list(CAPCUT_READY[pid][jid]), "sides": sides, "url": film}
                     for jid, (sides, film) in CAPCUT_URLS[pid].items() if jid in CAPCUT_READY[pid]}
            try:
                _capcut_ready_file(pid).parent.mkdir(parents=True, exist_ok=True)
                store.atomic_json(_capcut_ready_file(pid), saved)
            except OSError:
                pass


def capcut_ready(project: dict) -> list:
    """The ids of the project's CapCut transitions whose preview is drawn as they are now (type, length and seam): the
    timeline marks the others white until they are (user, 25 November 2026: «переходи, які сині… зроби їх білі, якщо вони
    не показуються ще такими, як вони мають бути»)."""
    with CAPCUT_READY_LOCK:
        _capcut_load(project["id"])
    drawn, films = CAPCUT_READY.get(project["id"], {}), CAPCUT_URLS.get(project["id"], {})
    # a seam drawn as a film counts only while its two frames are as drawn: a frame whose motion the agent changed later
    # kept the seam blue, the editor no longer took the old film and played no transition until it was drawn again
    # (user, 28 November 2026: «14-15 кадр нема переходу хоча є синій перехід»); a Razgon code seam has no film
    return [j["id"] for j in project.get("join_transitions", []) if j.get("type") in joins.CAPCUT
            and drawn.get(j["id"]) == (j.get("type"), round(float(j.get("duration", 0)), 3), round(float(j.get("seam", 0)), 3))
            and (j["id"] not in films or films[j["id"]][0] == capcut_sides(project, j))]


def capcut_ready_urls(project: dict, ready: list) -> dict:
    """{join id: url} of the drawn seams whose two frames are unchanged since: the editor plays them at once, with no
    request a seam (user, 26 November 2026: «переходи в прев'ю, щоб моментально я міг їх просто подивитися»)."""
    films = CAPCUT_URLS.get(project["id"], {})
    by_id = {j["id"]: j for j in project.get("join_transitions", [])}
    answer = {}
    for jid in ready:
        hit = films.get(jid)
        if hit and jid in by_id and hit[0] == capcut_sides(project, by_id[jid]):
            answer[jid] = hit[1]
    return answer
