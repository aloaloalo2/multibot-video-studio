"""The server's own life: updates from GitHub (checked, queued while work runs, applied in a quiet moment), a
restart asked for from the studio, and the count of changes in flight that both wait for. Moved out of app.py
(4 December 2026)."""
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
import studio_state
import capcut_previews
import export_queue
import project_reads
import api_library
import api_languages
import api_project_info
import api_project_edits

import updater

APP_ROOT = Path(__file__).resolve().parents[1]


UPDATE_MANAGER = updater.Updater(APP_ROOT)


UPDATE_BOOT = uuid.uuid4().hex


UPDATE_RESTARTING = False


LOCAL_RESTART_PROCESS = None


LOCAL_RESTART_ERROR = None


# Changes run side by side; the mutex only guards this count and the restart flag, so a slow still, picker or upload
# no longer holds every other edit (the export's cancel button among them). An update waits until the count is its own.
IN_FLIGHT = 0


IN_FLIGHT_DONE = threading.Condition(UPDATE_MUTEX)


def restart_after_update():
    global UPDATE_RESTARTING
    try:
        os.execv(sys.executable, [sys.executable, *sys.argv])
    except OSError:
        traceback.print_exc()
        UPDATE_MANAGER.state = {'status': 'restart_failed'}
        UPDATE_RESTARTING = False


def check_local_restart():
    """Check restart blockers while holding UPDATE_MUTEX."""
    if UPDATE_RESTARTING:raise store.StudioError('Студія вже готується до перезапуску.',409)
    if IN_FLIGHT>1:raise store.StudioError('Студія зараз зберігає зміни. Дочекайтеся завершення.',409)
    if channel_voice_lab.ACTIVE:raise store.StudioError('Генерується зразок голосу. Дочекайтеся завершення.',409)
    with export_queue.JOBS_LOCK:exports=[dict(x['job']) for x in export_queue.ACTIVE_EXPORTS.values()]
    busy=studio_state.studio_work_status(exports)['busy']
    if busy:raise store.StudioError(studio_state.busy_words(busy)+'. Перезапуск доступний після завершення.',409)


def prepare_local_restart():
    """Close the mutation gate atomically with the final busy check."""
    global UPDATE_RESTARTING
    with UPDATE_MUTEX:
        check_local_restart()
        UPDATE_RESTARTING=True
        def expire():
            global UPDATE_RESTARTING
            with UPDATE_MUTEX:UPDATE_RESTARTING=False
        timer=threading.Timer(30,expire);timer.daemon=True;timer.start()
        return {'prepared':True,'pid':os.getpid()}


def local_restart_status():
    global LOCAL_RESTART_PROCESS, LOCAL_RESTART_ERROR
    with UPDATE_MUTEX:
        process = LOCAL_RESTART_PROCESS
        if process is not None and process.poll() is not None:
            _, detail = process.communicate()
            LOCAL_RESTART_PROCESS = None
            if process.returncode:
                LOCAL_RESTART_ERROR = detail.strip() or 'Перезапуск студії не вдався.'
        return {'boot': UPDATE_BOOT, 'restarting': LOCAL_RESTART_PROCESS is not None, 'error': LOCAL_RESTART_ERROR}


def begin_local_restart():
    global LOCAL_RESTART_PROCESS, LOCAL_RESTART_ERROR
    with UPDATE_MUTEX:
        if LOCAL_RESTART_PROCESS is not None and LOCAL_RESTART_PROCESS.poll() is None:
            return {'boot': UPDATE_BOOT}
        check_local_restart()
        try:
            LOCAL_RESTART_PROCESS = subprocess.Popen(
                [sys.executable, str(APP_ROOT / 'tools' / 'studio_restart.py')],
                cwd=APP_ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, text=True, start_new_session=True,
            )
        except OSError:
            raise store.StudioError('Не вдалося запустити перезапуск студії.',500) from None
        LOCAL_RESTART_ERROR = None
        return {'boot': UPDATE_BOOT}


def begin_update():
    global UPDATE_RESTARTING
    with UPDATE_MUTEX:
        if UPDATE_RESTARTING:
            raise store.StudioError('Студія вже оновлюється.', 409)
        if channel_voice_lab.ACTIVE:raise store.StudioError('Генерується зразок голосу. Дочекайтеся завершення.',409)
        if not IN_FLIGHT_DONE.wait_for(lambda: IN_FLIGHT <= 1, timeout=30):
            raise store.StudioError('Зараз студія зберігає зміни', 409)
        with export_queue.JOBS_LOCK:
            if export_queue.ACTIVE_EXPORTS:
                raise store.StudioError('Зараз іде експорт', 409)
            if analysis_jobs.ACTIVE_JOBS:
                raise store.StudioError('Зараз розпізнається озвучка', 409)
        # the restart would also cut the director, the frame agent, a thumbnail or the studio's agent mid-run, the same
        # work studio_restart.py waits for
        busy = studio_state.studio_work_status([])["busy"]
        if busy:
            # a short line by the update button, without episode names or ids (user, 1 November 2026)
            raise store.StudioError(studio_state.busy_words(busy), 409)
        try:
            UPDATE_MANAGER.apply()
        except updater.UpdateError as error:
            raise store.StudioError(str(error), 409) from error
        UPDATE_RESTARTING = True
        timer = threading.Timer(1.0, restart_after_update)
        timer.daemon = True
        timer.start()
        return True


# An update asked for while the director, an agent or an export works waits here, on the server, and starts by itself
# once the work ends: the page may be reloaded or closed meanwhile (user, 1 November 2026).
UPDATE_QUEUED = None   # the reason it waits («Зараз працює режисер»), or None


def queue_update(reason: str) -> None:
    global UPDATE_QUEUED
    with UPDATE_MUTEX:
        start = UPDATE_QUEUED is None
        UPDATE_QUEUED = reason
    if start:
        threading.Thread(target=_queued_update, daemon=True).start()


def _queued_update() -> None:
    global UPDATE_QUEUED
    while UPDATE_QUEUED is not None:
        time.sleep(15)
        try:
            begin_update()
            UPDATE_QUEUED = None
        except store.StudioError as error:
            if str(error).startswith('Зараз '):
                UPDATE_QUEUED = str(error)
            else:
                UPDATE_QUEUED = None   # a stopped update shows its own reason on the button


# The studio updates itself (user, 26 November 2026: «автооновлення, щоб не нажимати ту кнопку… не обов'язково навіть її
# показувати»): a new version on GitHub is applied once nothing runs (the same wait as the button's: exports, recognition,
# the director, the agents, a voice sample) and the author has changed nothing for a while, then the studio restarts.
# A version that failed to apply is not tried again by itself; the button still retries it.
LAST_CHANGE = 0.0


AUTO_UPDATE_QUIET = 120   # seconds without an edit before the studio restarts under the author


def auto_update() -> None:
    if UPDATE_MANAGER.state.get('status') != 'available' or UPDATE_QUEUED is not None or UPDATE_RESTARTING:
        return
    if time.time() - LAST_CHANGE < AUTO_UPDATE_QUIET:
        return
    try:
        begin_update()
    except store.StudioError as error:
        if str(error).startswith('Зараз '):
            queue_update(str(error))   # waits for the work to end, as a pressed button does


def update_loop():
    while True:
        UPDATE_MANAGER.refresh()
        try:
            auto_update()
        except Exception:   # noqa: BLE001 — the check goes on every two minutes
            traceback.print_exc()
        time.sleep(120)
