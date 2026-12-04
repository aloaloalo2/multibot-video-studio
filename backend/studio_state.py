"""What the studio is doing now: the work of each project, the busy list a restart or an update waits for, the
paused episodes and stopped exports the sidebar offers to continue, and what each channel finished. Moved out of
app.py (4 December 2026)."""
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
import capcut_previews
import export_queue
import project_reads
import api_library
import api_languages
import api_project_info
import api_project_edits
from timeline_manifest import build as timeline_manifest, valid_local_source

from project_reads import listed

APP_ROOT = Path(__file__).resolve().parents[1]


BUSY_WORDS = {"режисура": "режисер", "створення кадрів": "агент кадрів", "музика й ефекти": "збирання музики й ефектів",
              "прев'ю": "агент прев’ю", "агент студії": "агент студії",
              "розпізнавання озвучки": "розпізнавання озвучки", "експорт": "експорт",
              "перенесення службових файлів після запуску": "перенесення файлів після запуску"}


def paused_projects() -> list[dict]:
    """Every episode of every channel waiting for play: paused, or its frames stopped half way, the same test the card
    uses for its round play (user, 2 December 2026: «таблетка… 4 проекти на паузі… play всіх проектів»)."""
    import completion_notices
    out = []
    if not store.PROJECTS_ROOT.is_dir():
        return out
    # each project.json as the list keeps it and only what the pill asks: the whole list (covers, plans, pictures of
    # every film) took a second of a busy server every twenty seconds for a number that is mostly zero
    for folder in store.PROJECTS_ROOT.iterdir():
        try:
            item = store.listed_project(folder / "project.json")
            if item.get("deleted_at"):
                continue
            pid = item['id']
            if pid in production.ACTIVE:
                continue
            waiting = episode_pause.resumable(pid)
            request = (item.get('production_request') or {}) if not waiting else {}
            if request.get('status') == 'failed':
                request = store.production_state(item) or {}   # with «made», counted only for a stopped run
            if not waiting and request.get('status') == 'failed':
                exported = ((store.read_json(completion_notices.path(pid), {}) or {}).get('export') or {}).get('at', 0)
                total, made = int(request.get('frames') or 0), int(request.get('made') or 0)
                waiting = not exported > float(request.get('finished_at') or 0) and (made < total or (request.get('quality') or {}).get('passed') is False)
            if waiting:
                out.append({'id': pid, 'name': item.get('name'), 'channel_id': item.get('channel_id')})
        except (store.StudioError, OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    return out


def stopped_export_projects() -> list[dict]:
    """Every episode whose latest export stopped (failed, or cut by a restart) and that the card offers to continue:
    the second pill of the sidebar, «2 експорти зупинено», with one round play for them all (user, 2 December 2026:
    «там, де експорт зупинився, таку саму кнопку універсальну зроби»)."""
    out = []
    for pid, job in export_queue.stopped_exports().items():
        try:
            if export_queue.active_export(pid):
                continue
            item = store.listed_project(store.project_dir(pid) / "project.json")
            if item.get("deleted_at") or (store.read_json(published.path(pid), {}) or {}).get("at"):
                continue   # a published film shows no «Експорт зупинився» on its card either
            out.append({"id": pid, "name": item.get("name"), "channel_id": item.get("channel_id"), "progress": job.get("progress")})
        except (store.StudioError, OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    return out


def resume_stopped_exports() -> dict:
    """The pill's round play: each stopped export starts again as its card's «Продовжити» starts it, and they stand in
    the one export queue. One that cannot start is named; the others still go."""
    started, errors = [], []
    for item in stopped_export_projects():
        try:
            project = store.load_project(item["id"])
            export_queue.start_export(project, True, export_queue.channel_bitrate(project))
            started.append(item["id"])
        except store.StudioError as failure:
            errors.append(f"{item.get('name')}: {failure}")
    return {"started": started, "errors": errors}


def resume_project(pid: str, part=None) -> list:
    """Play of one episode, as its card's round button (production-resume). Returns what could not go on: the pause is
    lifted before its steps start, so a step that refused must be said, not lost (2 December 2026 audit)."""
    if part and part != "production":
        return episode_pause.resume(pid, {part}).get("errors") or []
    if episode_pause.resumable(pid):
        return episode_pause.resume(pid).get("errors") or []
    production.resume(pid)
    return []


def busy_words(busy: list[str]) -> str:
    """«Зараз працює режисер» from the busy list's «режисура: What If / … (id)» lines."""
    names = list(dict.fromkeys(BUSY_WORDS.get(line.split(":")[0].split(" ")[0] if line.startswith("експорт") else line.split(":")[0], "агент")
                               for line in busy))
    return "Зараз працює " + " і ".join(names[:2])


def busy_candidates() -> set[str]:
    """Projects whose work runs in this server now: only these can be busy, the rest need not be read."""
    # .copy() is one step under the interpreter lock: a set changing while it is iterated would throw
    return (project_narration.ACTIVE.copy() | director.ACTIVE.copy() | director.RETIMING.copy() | production.ACTIVE.copy() | razgon_sound.ACTIVE.copy() | event_sounds_running() | thumbnail_gen.ACTIVE.copy() | languages.active_projects() | set(agent_runtime.JOBS.copy())
            | set(analysis_jobs.ACTIVE_PROJECTS.copy().values()) | stream_claude.ACTIVE.copy() | stream_media.ACTIVE.copy())


def cleanup_blocked(pid):
    if export_queue.active_export(pid):
        return "Зараз іде експорт"
    if pid in busy_candidates() and any(value in agent_view.BUSY for value in project_jobs(pid).values()):
        return "У проєкті триває робота"
    import episode_ideas
    if any(job.get('project_id') == pid for job in episode_ideas.active_work()):
        return "Створюється сценарій"
    return space.busy(pid)


def project_jobs(pid: str) -> dict:
    """{what: status} of the work that runs for one project besides its export."""
    # only the saved request is needed here, not the whole read; a project unreadable for a moment still reports the
    # rest of its work, so a restart keeps waiting for it
    try:
        request = listed(pid).get("production_request")
    except (store.StudioError, OSError, ValueError):
        request = None
    def status(read):
        try:
            return (read() or {}).get("status")
        except (store.StudioError, OSError, ValueError, KeyError):
            return None
    jobs = {"озвучення сценарію": status(lambda: project_narration.work_job(pid)),
            "розпізнавання озвучки": status(lambda: analysis_jobs.latest(pid, export_queue.load_job, compact=True, include_report=False).get("job")),
            "режисура": status(lambda: director.state(pid)),
            "створення кадрів": request.get("status") if isinstance(request, dict) else None,
            "музика й ефекти": status(lambda: razgon_sound.state(pid)),
            "прев'ю": status(lambda: thumbnail_gen.state(pid)),
            "мови": 'running' if languages.busy(pid) else status(lambda: next((job for job in (languages.load_state(pid).get("jobs") or {}).values() if job.get("status") == "running"),
                                        languages.load_state(pid).get("job"))),
            "агент студії": status(lambda: agent_runtime.snapshot(pid)),
            "Claude таймлайна": status(lambda: stream_claude.state(pid)),
            "обробка відео": status(lambda: stream_media.state(pid))}
    # A worker owns its slot until cleanup and the next-stage registration finish,
    # even if its terminal receipt was already written.
    # the move of a direction onto the real voice is the director's work too: the card and the channel spin, and a
    # restart waits for it (it took up to 10 minutes unseen; 16 November 2026 stability pass)
    for kind, owned in {'озвучення сценарію': project_narration.ACTIVE,
                        'режисура': director.ACTIVE | director.RETIMING, 'створення кадрів': production.ACTIVE,
                        'музика й ефекти': razgon_sound.ACTIVE | event_sounds_running(), "прев'ю": thumbnail_gen.ACTIVE,
                        'розпізнавання озвучки': set(analysis_jobs.ACTIVE_PROJECTS.copy().values())}.items():
        if pid in owned and jobs[kind] not in agent_view.BUSY:
            jobs[kind] = 'running'
    return jobs


def event_sounds_running() -> set:
    """Projects whose sounds are being laid from their frames' code (event_sounds.py): a restart waits for them."""
    import event_sounds
    with event_sounds.LOCK:
        return set(event_sounds.RUNNING)


def status_of(read):
    try:
        return (read() or {}).get('status')
    except (store.StudioError, OSError, ValueError, KeyError):
        return None


def channel_task_outcome(task):
    kind, cid, pid = task['kind'], task['channel_id'], task.get('project_id')
    if kind == 'експорт':
        return export_queue.load_job(task['job_id']).get('status')
    if kind == 'публікація':   # on YouTube: done with its blue check, otherwise it stopped
        return 'done' if (store.read_json(published.path(pid), {}) or {}).get('at') else 'stopped'
    if kind == 'зразок голосу':
        return store.read_json(channel_voice_lab.folder(cid) / 'job.json', {}).get('status')
    if kind == 'зразок перекладу':
        return store.read_json(channel_translation_voices.folder(cid, task['language']) / 'job.json', {}).get('status')
    if kind in {'створення зачинів', 'створення сценарію', 'створення метаданих', 'редактура сценарію', 'ідеї'}:
        import episode_ideas
        data = episode_ideas.read_project(pid) if pid else episode_ideas.read(cid)
        return 'cancelled' if data.get('cancelled') else data.get('status')
    if kind == 'музика й ефекти' and not status_of(lambda: razgon_sound.state(pid)):
        # a regular film's sounds laid from its frames' code (event_sounds.py) keep no receipt; only Razgon's own sound
        # run writes one. Its end is no failure: a missing receipt showed the channel's pause sign although the frames
        # were made (user, 27 November 2026: «кадри готові, а галочки біля каналу не було, а лише пауза»)
        return 'done'
    if kind == 'створення кадрів':
        request = listed(pid).get('production_request') or {}
        if request.get('paused') and (request.get('paused_by') == 'user' or
                                      request.get('paused_by') is None and str(request.get('error') or '').startswith('Призупинено на ваше прохання')):
            return 'paused_by_user'
    result = project_jobs(pid).get(kind)
    if result == 'paused' and episode_pause.paused(pid) is not None:
        return 'paused_by_user'   # the author's round pause stopped it, not a failure (it read «зупинилась сама»)
    return result


def channel_completion_status(result, exports):
    tasks = list(result['activities'])
    for job in exports:
        if job.get('status') in agent_view.BUSY:
            try:
                cid = store.listed_project(store.project_dir(job['project_id']) / 'project.json').get('channel_id')
                tasks.append({'channel_id': cid, 'project_id': job['project_id'], 'kind': 'експорт', 'job_id': job['id']})
            except (OSError, ValueError, store.StudioError):
                pass
    for cid in channel_voice_lab.ACTIVE.copy():
        result['active_channels'] = sorted(set(result['active_channels']) | {cid})
        tasks.append({'channel_id': cid, 'kind': 'зразок голосу'})
    for cid, code in channel_translation_voices.ACTIVE.copy():
        tasks.append({'channel_id': cid, 'kind': 'зразок перекладу', 'language': code})
    for pid, cid in published.active_projects().items():
        tasks.append({'channel_id': cid, 'project_id': pid, 'kind': 'публікація'})
    try:
        published.ensure_session()   # a queue nobody takes opens a publishing session
    except Exception:
        pass
    result['channel_notices'] = channel_activity.notices.update(result['active_channels'], tasks, channel_task_outcome)
    try:
        result['channel_runway'] = publish_runway()
    except Exception:
        result['channel_runway'] = {}
    return result


_RUNWAY_CHANNELS: dict = {}


def publish_runway() -> dict:
    """Days a channel's videos are scheduled ahead: the latest scheduled date of its published episodes less today (user,
    3 December 2026: «ще 2 дні не треба ніякі ролики робити»). Off in the studio's settings, empty."""
    if not store.global_settings().get('publish_runway', True):
        return {}
    from datetime import date
    latest = {}
    for mark in store.PROJECTS_ROOT.glob('*/published.json'):
        when = str((store.read_json(mark, {}) or {}).get('scheduled') or '')[:10]
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', when):
            continue
        # an episode never changes its channel: its project.json (megabytes of timeline) is read once, not every 5 s
        # (3 December 2026: this made the status poll take 0.4 s)
        cid = _RUNWAY_CHANNELS.get(mark.parent.name)
        if cid is None:
            cid = _RUNWAY_CHANNELS[mark.parent.name] = (store.read_json(mark.parent / 'project.json', {}) or {}).get('channel_id') or ''
        if cid and when > latest.get(cid, ''):
            latest[cid] = when
    today = date.today()
    return {cid: (date.fromisoformat(when) - today).days for cid, when in latest.items() if date.fromisoformat(when) > today}


def paused_view(pid):
    """The project as the cards read it: with whether the episode waits for play and what it waits with."""
    project = store.load_project(pid)
    return {**project, "episode_paused": episode_pause.resumable(pid), "episode_pause_label": episode_pause.label(pid)}


def studio_work_status(exports):
    result = agent_view.studio_status(exports, project_jobs, busy_candidates())
    for pid in stream_publish.running():
        result['busy'].append('завантаження у Stream Studio: ' + pid)
    # an episode on the author's pause shows «на паузі» at once while the phrase being made still finishes: its channel
    # does not spin for that tail (user, 17 November 2026: «тут спінер крутить, а на проектах нічого нема»). The busy list
    # keeps it, so a restart still waits for it.
    paused = {pid for pid in {a.get('project_id') for a in result.get('activities', [])} if pid and episode_pause.paused(pid)}
    def started_after_pause(activity):
        # work the author starts by hand on a paused episode (a language's voice) is its own and shows on the card (user,
        # 18 November 2026: «корбин перекладає мову, але його зміни нема на проєкті»: Russian voiced while the episode
        # held its pause from the day before)
        if activity.get('kind') != 'мови':
            return False
        since = (episode_pause.paused(activity['project_id']) or {}).get('paused_at') or 0
        try:
            jobs = (languages.load_state(activity['project_id']).get('jobs') or {}).values()
        except (OSError, ValueError, store.StudioError):
            return False
        return any(isinstance(job, dict) and job.get('status') == 'running' and (job.get('started_at') or 0) > since for job in jobs)
    # only the work the pause stopped is hidden; another part that runs meanwhile shows as it is (user, 19 November 2026:
    # «озвучка на паузі, але план створюється… краще показати те, що створюється»)
    parts = {'озвучення сценарію': 'narration', 'режисура': 'director', 'створення кадрів': 'production', 'мови': 'languages',
             'створення зачинів': 'writing', 'створення сценарію': 'writing', 'створення метаданих': 'writing',
             'редактура сценарію': 'writing'}
    def held(activity):
        stopped = (episode_pause.paused(activity['project_id']) or {}).get('stopped') or {}
        part = parts.get(activity.get('kind'))
        return not stopped or part is None or part in stopped or (part == 'director' and 'retime' in stopped)
    if paused:
        result['activities'] = [a for a in result['activities'] if a.get('project_id') not in paused or started_after_pause(a) or not held(a)]
        result['active_channels'] = sorted(set(result.get('exporting_channels', [])) | {a.get('channel_id') for a in result['activities'] if a.get('channel_id')})
    # A live frame worker must block an update even when its project metadata
    # is temporarily unreadable or its final receipt was already written.
    visible={item['project_id'] for item in result.get('activities',[]) if item.get('kind')=='створення кадрів'}
    for pid in production.ACTIVE.copy()-visible:
        result['busy'].append('створення кадрів: '+pid)
        result.setdefault('activities',[]).append({'project_id':pid,'kind':'створення кадрів','status':'running'})

    # what a language lane does now, so the project card can say «Перекладаємо · DE» (user, 15 November 2026)
    for item in result.get('activities', []):
        if item.get('kind') == 'мови':
            try:
                state = languages.load_state(item['project_id'])
                jobs = [job for job in (state.get('jobs') or {}).values() if isinstance(job, dict) and job.get('status') == 'running']
                item['jobs'] = [{'kind': job.get('kind'), 'code': job.get('code'),
                                 **({'queued': True, 'queue_position': job.get('queue_position')} if job.get('queued') else {})} for job in jobs]
            except (OSError, ValueError, store.StudioError):
                item['jobs'] = []
        elif item.get('kind') == 'режисура':
            # the director's run makes the film's kit after the plan: the card reads «Підготовка» then
            item['stage'] = ('retime' if item['project_id'] in director.RETIMING and item['project_id'] not in director.ACTIVE
                             else (director.state(item['project_id']) or {}).get('stage'))
    if STARTUP_STATE.get('current') == 'migrate_at_start':   # project files are moved right after a start
        result['busy'].append('перенесення службових файлів після запуску')
    if trending_videos.busy():
        result['busy'].append('оновлення добірки конкурентів')
    if trending_popular.busy():
        result['busy'].append('оновлення популярних відео конкурентів')
    if title_translation.busy():
        result['busy'].append('переклад заголовка')
    if channel_translation_voices.busy():
        result['busy'].append('зразки голосів перекладу')
        result['active_channels']=sorted(set(result['active_channels'])|{cid for cid,code in channel_translation_voices.ACTIVE.copy()})
    import episode_ideas
    result.setdefault('activities', [])
    result.setdefault('active_channels', [])
    for data in episode_ideas.active_work():
        cid = data['channel_id']
        kind = 'редактура сценарію' if data.get('editing_status')=='running' or data['stage']=='editing' else {'openings': 'створення зачинів', 'metadata': 'створення метаданих'}.get(data['stage'], 'створення сценарію')
        result['busy'].append(kind + ': ' + (data.get('project_id') or cid))
        result['active_channels'] = sorted(set(result['active_channels']) | {cid})
        result['activities'].append({'project_id': data.get('project_id'), 'channel_id': cid, 'kind': kind if data.get('project_id') else 'ідеї', 'status': 'running'})
    # how many episodes of each channel are at work now, a grey number by the channel's spinner (user, 15 November 2026)
    working = {}
    for item in result['activities']:
        if item.get('project_id'):
            working.setdefault(item['project_id'], item.get('channel_id'))
    for job in exports:
        if job.get('status') in agent_view.BUSY and job.get('project_id'):
            working.setdefault(job['project_id'], None)
    for pid, cid in published.active_projects().items():   # queued for or going through its YouTube publication
        working.setdefault(pid, cid)
    counts = {}
    for pid, cid in working.items():
        if not cid:
            try:
                cid = store.listed_project(store.project_dir(pid) / 'project.json').get('channel_id')
            except (OSError, ValueError, store.StudioError):
                continue
        if cid:
            counts[cid] = counts.get(cid, 0) + 1
    result['channel_projects'] = counts
    # the channel's own work has no episode card to spin: the channel page names it, or the sidebar spinner reads as
    # a stuck episode (user, 17 November 2026: «спінери не сходяться… там крутиться, тут нічого не крутиться»)
    channel_work = {}
    for cid in channel_voice_lab.ACTIVE.copy():
        sample = store.read_json(channel_voice_lab.folder(cid) / 'job.json', {}) or {}
        channel_work.setdefault(cid, []).append('Зразок голосу' if sample.get('status') in agent_view.BUSY else 'Голос каналу')
    for cid, code in channel_translation_voices.ACTIVE.copy():
        channel_work.setdefault(cid, []).append('Зразок голосу перекладу · ' + str(code).upper())
    result['channel_work'] = channel_work
    return result


def channel_transfer_idle(cid):
    store.get_channel_folder(cid)
    with export_queue.JOBS_LOCK:
        exports = [dict(entry['job']) for entry in export_queue.ACTIVE_EXPORTS.values()]
    if cid in studio_work_status(exports)['active_channels'] or channel_voice_lab.in_use(cid):
        raise store.StudioError('Дочекайтеся завершення роботи в цьому каналі перед перенесенням налаштувань.', 409)


STARTUP_STATE = {"done": False, "current": None}
