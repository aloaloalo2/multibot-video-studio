"""Read routes of the studio as a whole: the project list, what runs now, updates and restarts, the export queue,
and CapCut previews. Moved out of ``app.Handler.route_get`` (4 December 2026)."""
from __future__ import annotations

import threading

import auto_pipeline
import capcut_previews
import channel_voice_lab
import completion_notices
import episode_pause
import export_queue
import production
import published
import routes
import server_control
import space
import store
import stream_publish
import studio_state



@routes.get(r"/api/space")
def space_all(h, m, query):
    return h.json_response(space.all_usage(studio_state.cleanup_blocked))


@routes.get(r"/api/update")
def update_state(h, m, query):
    return h.json_response({**server_control.UPDATE_MANAGER.public_state(), 'boot': server_control.UPDATE_BOOT, 'restarting': server_control.UPDATE_RESTARTING, 'queued': server_control.UPDATE_QUEUED})


@routes.get(r"/api/studio/restart")
def restart_state(h, m, query):
    return h.json_response(server_control.local_restart_status())


@routes.get(r"/api/projects")
def project_list(h, m, query):
    completion_notices.index_exports(export_queue.JOBS_ROOT)
    projects = store.list_projects((query.get("channel") or [None])[0])
    auto_settings = {}
    stopped = export_queue.stopped_exports()
    for item in projects:
        item['export_stopped'] = None if export_queue.active_export(item['id']) else stopped.get(item['id'])
        item["freeable"] = space.freeable(item["id"])   # «Звільнити місце» only when there is something to free
        receipts = store.read_json(completion_notices.path(item['id']), {}) or {}
        item['last_export_at'] = (receipts.get('export') or {}).get('at', 0)
        project = store.listed_project(store.project_dir(item['id']) / 'project.json')
        item['completion_notice'] = completion_notices.notice(project, receipts)
        item['ready_stage'] = completion_notices.ready_stage(project, receipts, item)
        item['published'] = published.check(item)   # the blue Finder tag, kept even without the folder
        item['publishing'] = published.publishing(item)   # tools/youtube_publish.py prepare is at work
        if item['publishing'] == 'stopped':
            item['publishing_note'] = published.stopped_note(item['id'])
        # the step the channel's automation is about to do: the card shows it coming, not a button to press
        try:
            if item.get('channel_id') not in auto_settings:
                auto_settings[item.get('channel_id')] = store.read_channel_settings(store.get_channel_folder(item['channel_id']), {}) or {}
            if auto_settings[item.get('channel_id')].get('stream_24_7'):
                item['stream_project'] = True
                export_outputs = stream_publish.outputs(export_queue.recent_exports(item['id'], 400, item.get('episode_path')))
                item['publication_targets'] = list(export_outputs)
                item['stream_upload'] = stream_publish.status(item['id'], export_outputs.get('stream'))
            item['auto_due'] = auto_pipeline.listed(item, project, auto_settings[item.get('channel_id')])
            if item.get('stream_project') and auto_pipeline.stream_due(item['id'], item.get('channel_id'), auto_settings[item.get('channel_id')], export_outputs.get('stream'), item.get('stream_upload')):
                item['auto_due'] = item['auto_due'] or 'stream'
        except (store.StudioError, OSError, KeyError, ValueError):
            item['auto_due'] = None
        item['episode_paused'] = episode_pause.resumable(item['id'])
        item['episode_pause_label'] = episode_pause.label(item['id']) if item['episode_paused'] else None
        if (item.get('production_request') or {}).get('status') in {'requested', 'in_progress'} and item['id'] not in production.ACTIVE:
            # a card must not read «Створюємо кадри» for a run no agent works on (it was put right only when
            # the project was opened; 16 November 2026 stability pass)
            try:
                settled = production.settle(item['id'])
                if settled is not None:
                    item['production_request'] = {**item['production_request'], **{k: settled.get(k) for k in ('status', 'paused', 'paused_by', 'error', 'limit')}}
            except (store.StudioError, OSError, ValueError):
                pass
    return h.json_response({"projects": projects})


@routes.get(r"/api/exports/active")
def exports_active(h, m, query):
    with export_queue.JOBS_LOCK:
        jobs=[dict(entry['job']) for entry in export_queue.ACTIVE_EXPORTS.values()
              if entry['job'].get('status') in {'queued','running','cancelling'}]
    return h.json_response({'jobs':jobs})


@routes.get(r"/api/paused-projects")
def paused_projects(h, m, query):
    return h.json_response({"projects": studio_state.paused_projects(), "exports": studio_state.stopped_export_projects()})


@routes.get(r"/api/studio/status")
def studio_status(h, m, query):
    with export_queue.JOBS_LOCK:
        jobs = [dict(entry['job']) for entry in export_queue.ACTIVE_EXPORTS.values()]
    result = studio_state.channel_completion_status(studio_state.studio_work_status(jobs), jobs)
    result['busy'] += ['озвучення: тест голосу каналу' for _ in channel_voice_lab.ACTIVE.copy()]
    return h.json_response(result)


@routes.get(r"/api/capcut/effects/(capcut_e\d{2})/preview\.webm")
def capcut_effect_preview(h, m, query):
    if m.group(1) not in store.capcut_effects():
        raise store.StudioError("Ефект не знайдено", 404)
    # a drawn effect is served at once: behind the lock it waited for transitions being drawn (11 s each) and
    # the effects showed late on the frames (user, 25 November 2026: «довго грузяться… ефекти не видно»)
    # each effect behind its own lock: behind the one CAPCUT_LOCK the editor's three or four effects waited for
    # each other, 13–24 s for previews already drawn on the disk (3 December 2026)
    target = capcut_previews.EFFECT_PREVIEWS.get(m.group(1))
    if target is None or not target.is_file():
        with capcut_previews.EFFECT_LOCKS.setdefault(m.group(1), threading.Lock()):
            target = capcut_previews.EFFECT_PREVIEWS.get(m.group(1))
            if target is None or not target.is_file():
                target = capcut_previews.capcut_run(["--effect", m.group(1)], timeout=300)
                capcut_previews.EFFECT_PREVIEWS[m.group(1)] = target
    return h.serve_media(target)


@routes.get(r"/api/capcut/media/(transition-direct-capcut-[0-9a-f]{24}\.mp4)")
def capcut_media(h, m, query):
    target = store.DATA_ROOT / "capcut-cache" / m.group(1)
    if not target.is_file():
        raise store.StudioError("Прев'ю переходу не знайдено", 404)
    return h.serve_media(target)


@routes.get(r"/api/jobs/([0-9a-f]{24})")
def job(h, m, query):
    return h.json_response({"job": export_queue.load_job(m.group(1))})
