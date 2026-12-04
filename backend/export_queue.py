"""The export queue and its render workers: one render at a time across channels, each job's state on disk, the
manifest built for the engine and the Razgon blocks rendered before it. Moved out of app.py (4 December 2026);
the server's routes call it as ``export_queue.<name>``."""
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
import project_reads
import api_library
import api_languages
import api_project_info
import api_project_edits
from timeline_manifest import build as timeline_manifest, valid_local_source
import thumbnails
import updater

APP_ROOT = Path(__file__).resolve().parents[1]


ENGINE_SCRIPT = APP_ROOT / "engine" / "render.py"


JOBS_ROOT = store.DATA_ROOT / "jobs"


JOBS_LOCK = threading.RLock()


ACTIVE_EXPORTS = {}


EXPORT_CONDITION = threading.Condition(JOBS_LOCK)


EXPORT_RUNNING = None


YOUTUBE_LONG_LIMIT = 42610   # 11:50:10, the longest long export under YouTube's 12-hour upload limit


def channel_bitrate(project: dict) -> int:
    """The quality the channel chose, as the card's «Експортувати» and «Автоекспорт» export."""
    settings = store.read_channel_settings(store.get_channel_folder(project["channel_id"]), {}) or {}
    quality = "max" if settings.get("video_quality") == "max" else store.DEFAULT_VIDEO_QUALITY   # «Стандартна» is gone (26 November 2026)
    return store.video_bitrates(int(project.get("width") or 1920), int(project.get("height") or 1080),
                                int(project.get("fps") or 25))[store.VIDEO_QUALITIES.index(quality)]


def active_export(project_id):
    with JOBS_LOCK:
        for entry in ACTIVE_EXPORTS.values():
            if entry['job']['project_id'] == project_id:
                return dict(entry['job'])
    return None


STOP_GRACE = 8   # seconds a cancelled export has to stop on SIGTERM before its whole group is killed


def cancel_export(jid):
    with JOBS_LOCK:
        entry = ACTIVE_EXPORTS.get(jid)
        if not entry:
            job = load_job(jid)
            if job['status'] in {'cancelled', 'complete', 'failed'}:
                return job
            raise store.StudioError('Активний експорт не знайдено', 409)
        if entry['job']['status'] in {'complete', 'failed', 'cancelled'}:
            return dict(entry['job'])
        entry['cancel'] = True
        entry['job']['status'] = 'cancelling'
        save_job(entry['job'])
        _export_queue_positions()
        EXPORT_CONDITION.notify_all()
        process = entry.get('process')
        if process and process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            def force_stop():
                # the whole group, even when its leader is gone: a Razgon render left behind by razgon_bridge.py export
                # outlives a SIGTERM and holds the job's output open, so the export would read as stopping for ever
                try: os.killpg(process.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError): pass
            timer = threading.Timer(STOP_GRACE, force_stop)
            timer.daemon = True
            timer.start()
        return dict(entry['job'])


def normalize_for_engine(project: dict, code_stills: bool = False) -> dict:
    """Convert UI manifest to deterministic scene/track render manifest. code_stills leaves motion code as code
    (timeline_manifest.code_drawn / code_rendered turn what is needed into pictures or video): only the export itself
    renders every code clip of the film."""
    if project.get("schema_version") == 2:
        return timeline_manifest(project, code_stills=code_stills)
    if not project.get("scenes"):
        raise store.StudioError("Додайте кадри перед експортом")
    assets = {asset["id"]: asset for asset in store.discover_assets(project)}
    rendered_scenes = []
    for scene in project["scenes"]:
        kind = scene.get("type")
        if kind not in {"video", "image", "text", "color"}:
            raise store.StudioError("Невідомий тип кадру")
        source = None
        if kind in {"video", "image"}:
            aid = scene.get("asset_id")
            asset = assets.get(aid)
            if asset is None:
                raise store.StudioError("Для кадру «%s» ще не вибрано матеріал" % scene.get("title", ""))
            source = Path(asset["path"]).resolve()
            if not valid_local_source(source, project):
                raise store.StudioError("Матеріал кадру недоступний")
        transition = scene.get("transition", {"type": "cut", "duration": 0})
        transition_kind = transition.get("type", "cut")
        if transition_kind not in {"cut", "crossfade", "swipe", "wipe"}:
            raise store.StudioError("Цей перехід ще не підтримує експорт: " + str(transition_kind))
        layers = copy.deepcopy(scene.get("layers", []))
        rendered_scenes.append({"id": scene["id"], "type": kind, "source": str(source) if source else None, "duration": float(scene["duration"]), "trim_start": float(scene.get("trim_start", 0)), "transition_out": {"type": transition_kind, "duration": float(transition.get("duration", 0))}, "text": scene.get("text", scene.get("title", "")) if kind == "text" else None, "color": scene.get("color", "#101114"), "layers": layers})
    for track in project.get("tracks", []):
        if track.get("type") != "text":
            continue
        for clip in track.get("clips", []):
            absolute_start = float(clip["start"])
            absolute_end = absolute_start + float(clip["duration"])
            for original, rendered in zip(project["scenes"], rendered_scenes):
                scene_start = float(original["start"])
                scene_end = scene_start + float(original["duration"])
                overlap_start = max(absolute_start, scene_start)
                overlap_end = min(absolute_end, scene_end)
                if overlap_end > overlap_start:
                    rendered["layers"].append({"type": "text", "text": clip["text"], "x": 0.5, "y": 0.5, "width": 0.8, "height": 0.3, "opacity": 1.0, "start": overlap_start - scene_start, "duration": overlap_end - overlap_start, "keyframes": []})
    rendered_tracks = []
    for track in project.get("tracks", []):
        if track.get("type") not in {"voice", "music", "sfx"}:
            continue
        for clip in track.get("clips", []):
            aid = clip.get("asset_id")
            asset = assets.get(aid)
            if asset is None:
                raise store.StudioError("У звуковій доріжці бракує файлу")
            source = Path(asset["path"]).resolve()
            if not valid_local_source(source, project):
                raise store.StudioError("Аудіофайл недоступний")
            rendered_tracks.append({"kind": track["type"], "source": str(source), "volume": float(clip.get("volume", 1.0)), "start": float(clip.get("start", 0)), "duration": float(clip.get("duration", 0)), "trim_start": float(clip.get("trim_start", 0))})
    return {"width": int(project.get("width", 1920)), "height": int(project.get("height", 1080)), "fps": int(project.get("fps", 30)), "scenes": rendered_scenes, "tracks": rendered_tracks}


def job_path(jid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{24}", jid):
        raise store.StudioError("Завдання не знайдено", 404)
    return JOBS_ROOT / (jid + ".json")


def load_job(jid: str) -> dict:
    path = job_path(jid)
    if not path.is_file():
        raise store.StudioError("Завдання не знайдено", 404)
    with JOBS_LOCK:   # an export is saved and registered under this lock: read it the same way
        job = store.read_json(path)
        stale = job.get("id") not in ACTIVE_EXPORTS if isinstance(job, dict) else False
    # an export this server does not run (the studio restarted under it) is not running any more; speech jobs, saved
    # in the same folder, answer for themselves (analysis_jobs.owner_alive)
    if stale and not job.get("type") and job.get("status") in {"queued", "running", "cancelling"}:
        job = {**job, "status": "failed", "error": job.get("error") or "Експорт перервано: студію перезапустили. Запустіть його знову"}
    return job


def save_job(job: dict) -> None:
    with JOBS_LOCK:
        store.atomic_json(job_path(job["id"]), job)
        try:
            completion_notices.record(job)
        except (OSError, ValueError, store.StudioError) as error:
            print(f'Completion notice not saved: {error}', flush=True)
        if job.get("status") == "done":
            import auto_pipeline   # imported here: it starts exports through this module
            auto_pipeline.expect_publish(job["project_id"])   # its channel spins on until the publication is queued
            auto_pipeline.kick()   # the channel's «Автопублікація» takes the finished export now


@job_timing.measure('verification')
def _check_render(path: Path) -> None:
    if not path.is_file() or path.stat().st_size < 1024:
        raise RuntimeError("Рендер не створив повний відеофайл")
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        result = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,width,height", "-show_entries", "format=duration", "-of", "json", str(path)], capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise RuntimeError("Готовий файл не пройшов перевірку відео")
        info = json.loads(result.stdout)
        if not info.get("streams") or float(info.get("format", {}).get("duration", 0)) <= 0:
            raise RuntimeError("Готовий файл має порожній відеопотік")


def _render_razgon_blocks(job: dict, entry: dict, mixed: dict, render_manifest: Path) -> None:
    """A mixed episode's export, first part: razgon_bridge.py frames renders the Razgon code blocks (or reuses the clips
    rendered from the same code), then the manifest draws each block from its clip for the engine that follows."""
    started_at, clips, error, heads = time.monotonic(), None, None, {}
    with JOBS_LOCK:
        if entry['cancel']:
            return
        planned = store.read_json(render_manifest) or {}
        early, after = razgon_export.leads(planned, mixed), razgon_export.tails(planned, mixed)
        process = subprocess.Popen(machine.yielding(razgon_export.frames_command(mixed, early, after)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        entry['process'] = process
    try:
        for line in process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue   # render.mjs's own lines
            if event.get('stage') == 'error':
                error = str(event.get('message') or '')[:2000]
            elif event.get('stage') == 'razgon_frames_done':
                clips = event.get('clips') or {}
                heads = event.get('heads') or {}
            elif event.get('stage') == 'razgon':
                with JOBS_LOCK:
                    if entry['cancel']:
                        break
                    share = max(0.0, min(1.0, float(event.get('progress', 0))))
                    job.update(stage='razgon_frames', progress=max(job['progress'], EXPORT_PREP + round((EXPORT_RAZGON_END - EXPORT_PREP) * share)), razgon_completed=int(event.get('completed', 0)), razgon_total=int(event.get('total', 0)))
                    elapsed = time.monotonic() - started_at
                    job['remaining_seconds'] = round(elapsed * (1 - share) / share) if share >= .02 else None
                    save_job(job)
        returncode = process.wait()
    finally:
        process.stdout.close()
    if entry['cancel']:
        return
    if returncode or clips is None:
        raise RuntimeError('Кадри Razgon: ' + (error or f'код {returncode}'))
    manifest = store.read_json(render_manifest)
    razgon_export.point_blocks_at_clips(manifest, mixed, clips, heads)
    store.atomic_json(render_manifest, manifest)
    with JOBS_LOCK:
        # Code frames end at EXPORT_RAZGON_END; the engine continues from here.
        job.update(stage='preparing', progress=max(job['progress'],EXPORT_RAZGON_END), remaining_seconds=None)
        save_job(job)


def prep_positions() -> None:
    """Each export whose code clips wait for a free slot gets its place in that line, «Підготовка в черзі · № 2» on its
    card (user, 3 December 2026: «варто було б»): the slots served them in order, but the card said only «Готуємо
    експорт» at 0%. An export whose clips are drawing now, or that has none left to wait for, shows no number."""
    import motion_code
    drawing, waiting = motion_code._SLOTS.ranks()
    with JOBS_LOCK:
        line = sorted((entry for entry in ACTIVE_EXPORTS.values()
                       if entry.get('preparing') and entry.get('rank') is not None and not entry['cancel']),
                      key=lambda entry: entry['rank'])
        place = 0
        for entry in line:
            job = entry['job']
            position = None
            if entry['rank'] not in drawing and entry['rank'] in waiting:
                place += 1
                position = place
            if job.get('prep_position') != position:
                if position is None:
                    job.pop('prep_position', None)
                else:
                    job['prep_position'] = position
                save_job(job)


def _export_queue_positions() -> None:
    """Called under JOBS_LOCK; queued jobs are ordered by their accepted submission."""
    waiting = [entry['job'] for entry in ACTIVE_EXPORTS.values()
               if entry['job']['status'] == 'queued' and not entry['cancel'] and not entry.get('preparing')]
    for position, job in enumerate(waiting, 1):
        if job.get('queue_position') != position:
            job['queue_position'] = position
            save_job(job)


@job_timing.track('export', project='job', job='job')
def _queued_render_worker(job: dict, *args) -> None:
    """A single render slot across channels, with cancellable FIFO waiting."""
    global EXPORT_RUNNING
    try:
        with job_timing.span('queue'), EXPORT_CONDITION:
            entry = ACTIVE_EXPORTS[job['id']]
            while not entry['cancel']:
                first = next((item['job']['id'] for item in ACTIVE_EXPORTS.values()
                              if item['job']['status'] == 'queued' and not item['cancel'] and not item.get('preparing')), None)
                if EXPORT_RUNNING is None and first == job['id']:
                    EXPORT_RUNNING = job['id']
                    job.update(status='running', stage='preparing', queue_position=None)
                    save_job(job)
                    break
                EXPORT_CONDITION.wait()
            _export_queue_positions()
        # A cancelled waiting job follows the existing cleanup path without starting an encoder.
        _render_worker(job, *args)
    except Exception as error:
        with JOBS_LOCK:
            entry = ACTIVE_EXPORTS.pop(job['id'], None)
            if entry:
                job.update(status='failed', error=str(error), queue_position=None)
                try:
                    save_job(job)
                finally:
                    guard = entry.pop('project_guard', None)
                    if guard:
                        guard.close()
            for file in args[:2]:
                file.unlink(missing_ok=True)
    finally:
        with EXPORT_CONDITION:
            if EXPORT_RUNNING == job['id']:
                EXPORT_RUNNING = None
            try:
                _export_queue_positions()
            finally:
                EXPORT_CONDITION.notify_all()


@job_timing.measure('rendering')
def _current_destination(job: dict, destination: Path) -> Path:
    """The export's file goes to the episode's folder as it is now: an episode renamed while it rendered (its folder
    followed the new name) must not get its old folder made again for the file (user, 3 December 2026: «тільки що
    папку воно створило і створило не по новій назві»)."""
    try:
        project = store.load_project(job['project_id'])
        old, new = Path(job.get('episode_path') or ''), Path(project.get('episode_path') or '')
        if not job.get('episode_path') or not project.get('episode_path') or old == new or not new.is_dir():
            return destination
        folder = new / destination.parent.relative_to(old)
        moved = export_names.destination(folder, project.get('name'),
            [e['destination'] for e in ACTIVE_EXPORTS.values() if e.get('destination') and e.get('job') is not job])
        job['export_filename'], job['episode_path'] = moved.name, str(new)
        return moved
    except Exception:
        return destination


def _render_worker(job: dict, render_manifest: Path, staging: Path, destination: Path, command: list[str] | None = None, mixed: dict | None = None) -> None:
    with JOBS_LOCK:
        entry = ACTIVE_EXPORTS[job['id']]
        if not entry['cancel']:
            job['status'] = 'running'
            save_job(job)
    try:
        if entry['cancel']:
            return
        if mixed:
            _render_razgon_blocks(job, entry, mixed, render_manifest)
            if entry['cancel']:
                return
        started_at = time.monotonic()
        if command is None and not ENGINE_SCRIPT.is_file():
            raise RuntimeError("Рушій експорту ще не встановлено")
        own_command = command is not None
        command = command or [sys.executable, str(ENGINE_SCRIPT), "--project", str(render_manifest), "--output", str(staging)]
        render_data = store.read_json(render_manifest)
        scene_total = len(render_data.get("scenes", [])) or sum(len(layer.get("clips", [])) for layer in render_data.get("timeline_layers", []))
        with JOBS_LOCK:
            if entry['cancel']:
                return
            # the engine's render cache lives with the episode (next to its renders/), so it goes with the episode folder
            # an export never draws a still's window: a CapCut window left over in this process drew every other seam as a cut
            env = {**{k: v for k, v in os.environ.items() if k not in STILL_ONLY_ENV}, "MULTIBOT_RENDER_CACHE": str(render_manifest.parent.parent / "render-cache")}
            process = subprocess.Popen(machine.yielding(command), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True, env=env)
            entry['process'] = process
        def terminate_group():
            try: os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError): pass
        timeout = threading.Timer(4 * 3600, terminate_group)
        timeout.daemon = True
        timeout.start()
        render_error = None
        verification_started_at = None
        current_scene = None
        # a film the engine draws starts its render at EXPORT_PREP; an all-Razgon film reports its own progress from 0
        render_floor = EXPORT_RAZGON_END if mixed else (0 if own_command else EXPORT_PREP)
        # the last lines the render printed that are not progress: a crash's traceback ends there (an export failed with
        # only «код 1» on 23 November 2026, its cause thrown away with the other lines)
        plain_tail = collections.deque(maxlen=12)
        try:
            progress_from = render_floor if mixed or not own_command else None
            for line in process.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    if line.strip():
                        plain_tail.append(line.strip()[:400])
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get('stage') == 'scene_start':
                    current_scene = event.get('scene')
                elif event.get('stage') == 'error':
                    render_error = str(event.get('message') or 'Помилка обробки відео')
                total = max(1, int(event.get("total", scene_total)))
                prep = None   # a share of the preparation band, laid on the card as it is
                if event.get('stage') == 'preparing_cloud':
                    progress=0
                    stage='preparing_cloud'
                    job['cloud_total']=total
                    job['cloud_completed']=max(0,min(total,int(event.get('completed',0))))
                    prep = EXPORT_PREP_MOTION + round((EXPORT_PREP - 1 - EXPORT_PREP_MOTION) * job['cloud_completed'] / total)
                    if job['cloud_completed']==total:
                        started_at=time.monotonic()
                elif event.get('stage') == 'validated':
                    progress=0
                    stage='rendering'
                elif event.get('stage') == 'gpu_start':
                    progress=0
                    stage='rendering'
                    job['render_mode']='gpu'
                elif event.get('stage') == 'gpu_fallback':
                    progress=0
                    stage='rendering'
                    job['render_mode']='standard'
                    job['gpu_fallback']=True
                    job['gpu_fallback_reason']=str(event.get('message') or '')[:2000]
                    render_floor = max(render_floor,job['progress'])
                    progress_from = render_floor
                    started_at=time.monotonic()
                elif event.get("stage") == "scene_done":
                    rendered = float(event.get('rendered_duration', 0))
                    total_duration = float(event.get('total_duration', 0))
                    progress = min(80, round(80 * rendered / total_duration)) if total_duration > 0 else min(80, round(80 * int(event.get("completed", event.get("scene", 0))) / total))
                    stage = 'rendering'
                elif event.get("stage") == "compose":
                    progress = min(98, 80 + round(18 * float(event.get("progress", 0))))
                    stage = 'composing'
                elif event.get('stage') == 'razgon':
                    # razgon_bridge.py export: Razgon draws the frames, then the glue and the sound mix (razgon_export.py)
                    progress = min(99, round(99 * float(event.get('progress', 0))))
                    stage = str(event.get('phase') or 'rendering')
                    # frames rendered by an earlier export count from the start: the time left follows this run's own pace
                    progress_from = progress if progress_from is None else progress_from
                    if 'total' in event:
                        job['razgon_completed'], job['razgon_total'] = int(event.get('completed', 0)), int(event['total'])
                elif event.get('stage') == 'verify':
                    if verification_started_at is None:
                        verification_started_at = time.monotonic()
                    verification_progress = max(0.0,min(1.0,float(event.get('progress',0))))
                    progress = min(99,98+int(verification_progress*2))
                    stage = 'verifying'
                elif event.get('stage') == 'stream_copy_ready' and job.get('export_target') == 'both':
                    short = staging.with_name(staging.stem + '-short.mp4')
                    destination = _current_destination(job, destination)
                    short_destination = destination.with_name(destination.stem + ' (Stream Studio).mp4')
                    _check_render(short)
                    stream_media.validate_optimized(short)
                    short_destination.parent.mkdir(parents=True, exist_ok=True)
                    with export_delivery.prepared(short, short_destination, lambda: entry['cancel'], preserve_source=True) as ready:
                        with JOBS_LOCK:
                            if not entry['cancel']:
                                export_delivery.publish(ready, short_destination)
                                job['stream_output_path'] = str(short_destination)
                                save_job(job)
                    continue
                elif event.get('stage') == 'stream_fast' and job.get('stream_fast'):
                    progress = max(0, min(98, int(event.get('progress', 0))))
                    stage = 'rendering'
                else:
                    continue
                if prep is not None and not mixed and not own_command:
                    progress = prep
                elif event.get('stage') != 'verify':
                    progress = round(render_floor + (98-render_floor)*max(0,min(98,progress))/98)
                with JOBS_LOCK:
                    if not entry['cancel']:
                        job['progress'] = max(job['progress'],progress)
                        job_timing.advance('verification' if stage == 'verifying' else 'rendering')
                        job['stage'] = stage
                        elapsed = max(0.0, time.monotonic() - started_at)
                        if stage == 'verifying':
                            verify_elapsed=max(0.0,time.monotonic()-verification_started_at)
                            job['remaining_seconds']=round(verify_elapsed*(1-verification_progress)/verification_progress) if verification_progress>=.02 else None
                        else:
                            made=job['progress']-(progress_from or 0)
                            minimum_progress = 5 if job.get('stream_fast') else 1
                            job['remaining_seconds']=round(elapsed*(100-job['progress'])/made) if made>=minimum_progress else None
                        save_job(job)
            returncode = process.wait()
        finally:
            timeout.cancel()
            process_cleanup.stop_group(process)
            process.stdout.close()
        if entry['cancel']:
            return
        if returncode:
            prefix = f'Сцена {current_scene}: ' if current_scene and not (render_error or '').startswith('Сцена ') else ''
            cause = next((l for l in reversed(plain_tail) if re.search(r'Error|error|Exception|failed|Помилка', l)), plain_tail[-1] if plain_tail else '')
            fallback = (f'процес зупинено сигналом {-returncode}' if returncode < 0 else f'код {returncode}') + (f': {cause}' if cause else '')
            raise RuntimeError(prefix + (render_error or fallback))
        _check_render(staging)
        if job.get('stream_optimized') and not job.get('stream_fast'):
            optimized = staging.with_name(staging.stem + '-stream.mp4')
            with JOBS_LOCK:
                job.update(stage='optimizing', progress=90, remaining_seconds=None)
                save_job(job)
                process = subprocess.Popen(machine.yielding(stream_media.optimized_command(staging, optimized, job.get('fps') or 25)), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True)
                entry['process'] = process
            try:
                _, error = process.communicate()
                if entry['cancel']: return
                if process.returncode: raise RuntimeError('Не вдалося підготувати відео для Stream Studio: ' + error[-1200:])
                stream_media.validate_optimized(optimized)
                os.replace(optimized, staging)
            finally:
                optimized.unlink(missing_ok=True)
        if not job.get('stream_output_path'):
            destination = _current_destination(job, destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with JOBS_LOCK:
            job.update(stage='saving', remaining_seconds=None)
            save_job(job)
        with job_timing.span('saving'), export_delivery.prepared(staging, destination, lambda: entry['cancel']) as ready:
            with JOBS_LOCK:
                if entry['cancel']:
                    return
                export_delivery.publish(ready, destination)
                job["status"] = "complete"
                job["output_path"] = str(destination)
                job["progress"] = 100
        # the film is final: its language soundtracks follow the timeline's sound (music, effects, video sound)
        try:
            language_mix.refresh_later(job["project_id"], "export")
        except Exception as error:
            print(f'Export saved; language soundtrack refresh not started: {error}', flush=True)
    except Exception as exc:
        with JOBS_LOCK:
            if not entry['cancel']:
                job["status"] = "failed"
                job["error"] = str(exc)
    finally:
        process_cleanup.stop_group(entry.get('process'))
        if staging.exists():
            staging.unlink()
        staging.with_name(staging.stem + '-short.mp4').unlink(missing_ok=True)
        render_manifest.unlink(missing_ok=True)   # the job file keeps what was exported; the manifest was only its input
        with JOBS_LOCK:
            if entry['cancel']:
                job.update(status='cancelled', error=None, output_path=None)
            try:
                save_job(job)
            finally:
                ACTIVE_EXPORTS.pop(job['id'], None)
                guard = entry.pop('project_guard', None)
                if guard:
                    guard.close()


def start_export(project: dict, confirmation: bool, bitrate=None, prepared: str | None = None, stream_optimized=False, youtube_long=False, youtube_hours=None) -> dict:
    """`prepared` is the id of the job _prepare_then_export showed while it rendered the motion code: the export keeps it,
    so the card, the channel's check and the export list follow one job."""
    if confirmation is not True:
        raise store.StudioError("Підтвердіть фінальний експорт після перегляду проєкту")
    # an export writes its scenes and the film before it publishes: on a nearly full disk it failed after an hour with
    # «No space left on device» and filled the disk for everything else (25 November 2026); the button and the
    # channel's automatic export both stop here
    free = shutil.disk_usage(store.DATA_ROOT).free
    if free < EXPORT_MIN_FREE:
        raise store.StudioError(f"Мало місця на диску: вільно {free / 1024 ** 3:.1f} ГБ, для експорту потрібно хоча б "
                                f"{EXPORT_MIN_FREE // 1024 ** 3} ГБ. Звільніть місце й запустіть експорт ще раз.", 507)
    # the export window's three choices for this episode's size and frame rate (store.video_bitrates)
    choices = store.video_bitrates(int(project.get("width") or 1920), int(project.get("height") or 1080), int(project.get("fps") or 25))
    if bitrate is not None and bitrate not in choices:
        raise store.StudioError("Невідома якість відео", 400)
    readiness = store.plan_readiness(project)
    if not readiness["export_ready"]:
        raise store.StudioError(readiness["reason"], 409)
    if project["id"] in production.ACTIVE or project["id"] in director.ACTIVE:
        # the export locks the project: the agent's next frame would fail and the film would miss what it is making
        raise store.StudioError("Над випуском зараз працює режисер або агент кадрів. Експортуйте, коли він закінчить", 409)
    import motion_code
    if not youtube_long and not prepared and motion_code.pending(project):
        return _prepare_then_export(project, bitrate, stream_optimized)
    razgon = razgon_export.export_job(project)
    # a mixed episode: the bridge renders its Razgon code blocks first, then the engine exports the timeline
    mixed = razgon if razgon and razgon.get("mixed") else None
    razgon = None if mixed else razgon
    manifest = razgon or normalize_for_engine(project)
    if not razgon:
        # the quality picked in the export window; an all-Razgon film keeps the bridge's own encoding
        manifest["video_bitrate"] = bitrate or choices[0]
    if youtube_long:
        if razgon or mixed or not stream_export.plan(manifest):
            raise store.StudioError('Для довгого експорту потрібна доріжка з однаковими повторами відео.', 409)
        # whole cycles only, so the film ends with its music instead of cutting a track mid-way: the cycle repeats as
        # many times as fit under 11:50:10, YouTube's 12-hour limit with a margin (user, 2 December 2026)
        cycle = float(manifest.get('duration') or 0)
        if cycle <= 0:
            raise store.StudioError('Не вдалося визначити тривалість циклу.', 409)
        # the author picks the length in hours, 7 by default (3 December 2026)
        limit = YOUTUBE_LONG_LIMIT
        if isinstance(youtube_hours, (int, float)) and not isinstance(youtube_hours, bool) and youtube_hours > 0:
            limit = min(YOUTUBE_LONG_LIMIT, float(youtube_hours) * 3600)
        manifest['youtube_seconds'] = round(max(1, math.floor(limit / cycle)) * cycle, 3)
        manifest['keep_stream_copy'] = stream_optimized
    jid = prepared or uuid.uuid4().hex[:24]
    output_folder = Path(project["episode_path"])
    channel = store.get_channel_folder(project["channel_id"], include_disabled=True)
    if not store.under(output_folder, channel):
        raise store.StudioError("Папка експорту поза каналом")
    export_subfolder = store.global_settings()["export_subfolder"]
    if export_subfolder:
        output_folder = output_folder / export_subfolder
    if not store.under(output_folder, Path(project["episode_path"])):
        raise store.StudioError("Папка експорту поза випуском")
    render_dir = store.cache_dir(project) / "renders"
    render_dir.mkdir(parents=True, exist_ok=True)
    # An export needs room for its chunks, the joined picture and the final file (about three times the film) and the
    # episode folder for the result: say so before an hour of rendering, not after.
    seconds = float(project.get("duration") or 0)
    need = 2 * 1024 ** 3 + int(seconds * 3 * 1024 ** 2)
    for place in {render_dir, output_folder if output_folder.exists() else Path(project["episode_path"])}:
        try:
            free = shutil.disk_usage(place).free
        except OSError:
            continue
        if free < need:
            raise store.StudioError(f"Для експорту бракує місця на диску: вільно {free / 1024 ** 3:.1f} ГБ, потрібно близько "
                                    f"{need / 1024 ** 3:.1f} ГБ. Звільніть місце (кнопка «Звільнити місце» на картці випуску) і спробуйте ще раз.", 507)
    manifest_path = render_dir / (jid + ".json")
    staging = render_dir / (jid + ".mp4")
    store.atomic_json(manifest_path, manifest)
    job = {"id": jid, "project_id": project["id"], "status": "queued", "progress": 0, "stage": "preparing", "remaining_seconds": None, "output_path": None, "error": None, 'stream_optimized': stream_optimized is True, 'fps': int(project.get('fps') or 25)}
    if razgon:
        # every frame of the film; the ones the timeline already holds rendered are done (the bridge adds its cached ones)
        job.update(razgon_completed=len(razgon["clips"]) - razgon["render"], razgon_total=len(razgon["clips"]))
    if mixed:
        job.update(razgon_completed=0, razgon_total=len(set(mixed["blocks"].values())))
    with JOBS_LOCK:
        existing = active_export(project['id'])
        handed = ACTIVE_EXPORTS.get(jid) if prepared else None   # the job _prepare_then_export still holds for us
        if handed is not None and not (handed.get('preparing') and existing and existing['id'] == jid):
            handed = None
        if handed is not None and handed['cancel']:
            manifest_path.unlink(missing_ok=True)
            raise store.StudioError("Експорт скасовано", 409)
        if existing and handed is None:
            manifest_path.unlink(missing_ok=True)
            return existing
        # what a killed or crashed export of this project left behind: GPU work folders and old manifests
        for stale in render_dir.glob(".mbvs-gpu-*"):
            shutil.rmtree(stale, ignore_errors=True)
        for stale in render_dir.glob("*.json"):
            if stale != manifest_path:
                stale.unlink(missing_ok=True)
        guard = agent_runtime.acquire_project_guard(project['id'], 'export')
        if guard is None:
            manifest_path.unlink(missing_ok=True)
            raise store.StudioError("Дочекайтеся завершення роботи агента або експорту.", 409)
        try:
            if store.load_project(project['id']).get('revision', 0) != project.get('revision', 0):
                raise store.StudioError("Проєкт змінився перед експортом. Спробуйте ще раз.", 409)
            destination = export_names.destination(output_folder, project.get('name'),
                [entry['destination'] for entry in ACTIVE_EXPORTS.values() if entry.get('destination')])
            job['export_filename'] = destination.name
            job['episode_path'] = project['episode_path']
            save_job(job)
            ACTIVE_EXPORTS[jid] = {'job': job, 'process': None, 'cancel': False, 'project_guard': guard,
                                   'destination': str(destination)}
            _export_queue_positions()
            command = razgon_export.command(manifest_path, staging) if razgon else None
            if (stream_optimized or youtube_long) and not razgon and not mixed and stream_export.plan(manifest):
                job['stream_fast'] = True
                job['export_target'] = 'both' if youtube_long and stream_optimized else 'youtube' if youtube_long else 'stream'
                save_job(job)
                command = [sys.executable, stream_export.__file__, str(manifest_path), str(staging)]
            threading.Thread(target=_queued_render_worker, args=(job, manifest_path, staging, destination, command, mixed), daemon=True).start()
        except Exception:
            ACTIVE_EXPORTS.pop(jid, None)
            guard.close()
            manifest_path.unlink(missing_ok=True)
            _export_queue_positions()
            EXPORT_CONDITION.notify_all()
            raise
    return job


# The first half of an export is its preparation, so the card moves before the frames render (user, 29 November 2026:
# «0 крутиться просто і все… до 10% хай там по чуть-чуть набирається», then «даже 30%», then «на 50»): the motion-code
# layers rendered ahead fill 0–20%, the engine's preparation of the scenes (preparing_cloud, scene by scene) 20–49%, the
# start of the render 50%; the render goes on from 50%. A film with Razgon blocks draws them from 50% to 70%.
EXPORT_PREP = 50


EXPORT_PREP_MOTION = 20


EXPORT_RAZGON_END = 70


def _prepare_then_export(project: dict, bitrate=None, stream_optimized=False) -> dict:
    """The motion-code clips the film still needs are rendered before the export is queued, in the background: rendered
    inside the request they held «Експортувати» for minutes with nothing on the card, and every press started the same
    renders again (user, 28 November 2026: «експорт кнопка не ворк»). The card shows the export at once («Готуємо
    експорт»); a press meanwhile gets the same job, «Скасувати» stops it before the queue."""
    pid = project["id"]
    with JOBS_LOCK:
        existing = active_export(pid)
        if existing:
            return existing
        job = {"id": uuid.uuid4().hex[:24], "project_id": pid, "status": "queued", "progress": 0, "stage": "preparing",
               "remaining_seconds": None, "output_path": None, "error": None}
        save_job(job)
        accepted = time.time()
        entry = {'job': job, 'process': None, 'cancel': False, 'preparing': True, 'rank': accepted}
        ACTIVE_EXPORTS[job["id"]] = entry

    def work():
        import motion_code
        with motion_code.ranked(accepted):   # its code clips wait behind those of the exports pressed before it
            run()

    def run():
        import motion_code
        error = None
        def prepared(done, total):
            with JOBS_LOCK:
                if not entry['cancel']:
                    job['progress'] = max(job['progress'], round(EXPORT_PREP_MOTION * done / max(1, total)))
                    save_job(job)
        try:
            motion_code.render_all(store.load_project(pid), prepared)
        except Exception as failure:   # noqa: BLE001 - the export's own call reports a clip that still fails
            print(f"[export] {pid}: motion code not rendered ahead: {failure}", flush=True)
        with JOBS_LOCK:
            entry.pop('rank', None)
            if job.pop('prep_position', None) is not None:
                save_job(job)
        prep_positions()
        # the job stays in ACTIVE_EXPORTS until start_export puts the export itself in its place: taken out here, it read
        # «Експорт перервано: студію перезапустили» for the minutes the manifest took, and the restart guard did not see
        # it (2 December 2026, Karl Brenner: a slow motion-code layer rendered inside that gap)
        with JOBS_LOCK:
            cancelled = entry['cancel']
            if cancelled:
                ACTIVE_EXPORTS.pop(job["id"], None)
        if not cancelled:
            try:
                start_export(store.load_project(pid), True, bitrate, prepared=job["id"], stream_optimized=stream_optimized)
                return
            except Exception as failure:   # noqa: BLE001 - the card shows why
                error = str(failure)
            with JOBS_LOCK:
                if ACTIVE_EXPORTS.get(job["id"]) is entry:
                    ACTIVE_EXPORTS.pop(job["id"], None)
                cancelled = entry['cancel']
        job.update(status='cancelled' if cancelled else 'failed', error=None if cancelled else error, queue_position=None)
        save_job(job)
        with EXPORT_CONDITION:
            EXPORT_CONDITION.notify_all()

    threading.Thread(target=work, name=f"export-prepare-{pid}", daemon=True).start()
    return dict(job)


_LATEST_EXPORTS = {'stamp': None, 'jobs': {}}


def stopped_exports() -> dict:
    """{project id: its latest export job} when that job stopped (failed or cut by a restart), read once per change of the
    jobs folder: the card says «Експорт зупинився на 40% · Продовжити» (user, 28 November 2026: «краще на карточці…
    писати… щоб видно було»). A cancel is the author's own and stays quiet."""
    try:
        stamp = JOBS_ROOT.stat().st_mtime_ns
    except OSError:
        return {}
    if _LATEST_EXPORTS['stamp'] != stamp:
        latest = {}
        for path in JOBS_ROOT.glob('*.json'):
            try:
                job = store.read_json(path)
                when = path.stat().st_mtime
            except (OSError, ValueError, store.StudioError):
                continue
            if isinstance(job, dict) and job.get('project_id') and 'output_path' in job and not job.get('type'):
                if when > latest.get(job['project_id'], (0, None))[0]:
                    latest[job['project_id']] = (when, job)
        _LATEST_EXPORTS.update(stamp=stamp, jobs={pid: job for pid, (_, job) in latest.items()})
    found = {}
    for pid, job in _LATEST_EXPORTS['jobs'].items():
        if job.get('status') in {'queued', 'running', 'cancelling'} and job.get('id') not in ACTIVE_EXPORTS:
            job = {**job, 'status': 'failed'}   # cut by a restart (load_job)
        if job.get('status') in {'failed', 'error'}:
            found[pid] = {'id': job.get('id'), 'progress': round(float(job.get('progress') or 0)), 'error': job.get('error')}
    return found


def recent_exports(pid: str, limit: int = 5, episode_path=None) -> list[dict]:
    """The project's latest export jobs, newest first (running, finished, failed or cancelled)."""
    if episode_path is None:
        episode_path = store.load_project(pid).get('episode_path')
    episode = Path(episode_path) if episode_path else None
    found = []
    for path in sorted(JOBS_ROOT.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True)[:400]:
        try:
            job = store.read_json(path)
            if isinstance(job, dict) and job.get("project_id") == pid and job.get("id"):
                job = load_job(job["id"])   # an export cut by a restart reads as stopped, not «running 37%»
        except (OSError, ValueError, store.StudioError):
            continue
        if isinstance(job, dict) and job.get("project_id") == pid and "output_path" in job:
            found.append({key: job.get(key) for key in ("id", "status", "progress", "stage", "remaining_seconds", "output_path", "error",
                                                         "razgon_completed", "razgon_total", "render_mode", "export_target", "stream_output_path", "stream_optimized")})
            if episode:
                for key in ('output_path', 'stream_output_path'):
                    recorded = job.get(key)
                    if not recorded or Path(recorded).is_file():
                        continue
                    old = Path(recorded)
                    for parent in old.parents:
                        if parent.parent != episode.parent:
                            continue
                        moved = episode / old.relative_to(parent)
                        if moved.is_file() and store.under(moved, episode):
                            found[-1][key] = str(moved)
                        break
            found[-1]["updated_at"] = round(path.stat().st_mtime)
            if len(found) >= limit:
                break
    return found


STILL_ONLY_ENV = {"STUDIO_CAPCUT_WINDOW", "STUDIO_GPU_WINDOW_START"}   # set only for a still, never handed to an export


EXPORT_MIN_FREE = 4 * 1024 ** 3   # the least free space an export starts with


def exports_working() -> bool:
    """An export of any film is being made now (waiting ones in the queue do not count). The warm-up of an opened
    episode stood aside only for that episode's own export and took the three browsers of the motion code from another
    film's export (2 December 2026 audit)."""
    with JOBS_LOCK:
        return any(entry['job'].get('status') in {'running', 'cancelling'} or entry.get('preparing') for entry in ACTIVE_EXPORTS.values())
