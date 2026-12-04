"""Read routes of one project: the project itself, its plan, exports, the agent summary, stills, recognition, the
studio agent, streams, assets, waveforms, thumbnails and CapCut readiness. Moved out of ``app.Handler.route_get``
(4 December 2026)."""
from __future__ import annotations

import copy
import threading

import agent_runtime
import agent_storage
import agent_view
import analysis_jobs
import capcut_previews
import derived
import export_queue
import languages
import razgon_live
import routes
import space
import status_views
import store
import stream_claude
import stream_media
import stream_workspace
import studio_state
import thumbnail_compare
import thumbnail_gen
import waveforms
from project_reads import listed



@routes.get(r"/api/projects/([0-9a-f]{24})")
def project(h, m, query):
    answer = studio_state.paused_view(m.group(1))
    capcut_previews.warm_capcut(m.group(1), answer)   # the episode is opened: its CapCut seams are drawn ahead
    return h.json_response({"project": answer})


@routes.get(r"/api/projects/([0-9a-f]{24})/plan")
def plan(h, m, query):
    pid = m.group(1)
    project = store.load_project(pid)
    if store.project_plan_mode(project) == "direct":
        return h.json_response({"plan": None, "source": store.load_project_narration(pid), "settings_match": None})
    plan = store.load_project_plan(pid)
    return h.json_response({"plan": plan, "source": None, "settings_match": store.plan_settings_match(pid, plan)})


@routes.get(r"/api/projects/([0-9a-f]{24})/export/active")
def export_active(h, m, query):
    return h.json_response({'job': export_queue.active_export(m.group(1))})


@routes.get(r"/api/projects/([0-9a-f]{24})/exports")
def exports(h, m, query):
    listed(m.group(1))
    return h.json_response({"active": export_queue.active_export(m.group(1)), "jobs": export_queue.recent_exports(m.group(1))})


@routes.get(r"/api/projects/([0-9a-f]{24})/branding")
def branding(h, m, query):
    project=store.load_project(m.group(1))
    if (query.get('version') or [''])[0]==project.get('branding_version','off'):
        return h.json_response({'unchanged':True})
    return h.json_response({'project':project})


@routes.get(r"/api/projects/([0-9a-f]{24})/summary")
def summary(h, m, query):
    # one summary of a project is worked out at a time: six requests for the same film used to work it out six
    # times side by side, 120–145 s each, and slowed every other answer of the studio (2 December 2026)
    with derived._DERIVED_LOCK:
        turn = derived._SUMMARY_TURNS.setdefault(m.group(1), threading.Lock())
    with turn:
        project = store.load_project(m.group(1))
        key = derived._derived_key(project)
        with derived._DERIVED_LOCK:
            hit = derived._SUMMARIES.get(project["id"])
        if hit and hit[0] == key:
            summary = copy.deepcopy(hit[1])
        else:
            readiness, gains = derived.derived_state(project)
            summary = agent_view.project_summary({**project, "audio_gain": gains}, readiness)
            with derived._DERIVED_LOCK:
                derived._SUMMARIES[project["id"]] = (key, copy.deepcopy(summary))
    wanted = (query.get("frames") or [""])[0]
    if wanted:
        # «10-20», «46,49» or «3,10-12»: the agents write all three
        spans = []
        for part in wanted.replace(" ", "").split(","):
            low, _, high = part.partition("-")
            try:
                spans.append((float(low), float(high or low)))
            except ValueError:
                raise store.StudioError("Кадри вкажіть так: 10-20 або 46,49")
        summary["frames"] = [row for row in summary["frames"] if isinstance(row["n"], int) and any(low <= row["n"] <= high for low, high in spans)]
    if (query.get("issues") or [""])[0] in {"1", "true"}:
        summary["frames"] = [row for row in summary["frames"] if row["issues"]]
    if (query.get("format") or [""])[0] == "text":
        lines = summary["head"] + [row["line"] + "".join("\n       ! " + issue for issue in row["issues"]) for row in summary["frames"]]
        lines += ["Проблеми: " + ("немає" if not summary["issues"] else str(len(summary["issues"])))] + ["  " + issue for issue in summary["issues"] if not issue.startswith("кадр ")]
        return h.text_response("\n".join(lines) + "\n")
    return h.json_response(summary)


@routes.get(r"/api/projects/([0-9a-f]{24})/stills/(still-[0-9a-f]{20}(?:-\d{2})?\.png)")
def still_file(h, m, query):
    target = store.cache_dir(store.listed_project(store.project_dir(m.group(1)) / "project.json")) / "stills" / m.group(2)
    if not target.is_file():
        raise store.StudioError("Стоп-кадр не знайдено", 404)
    return h.serve_media(target)


@routes.get(r"/api/projects/([0-9a-f]{24})/analysis")
def analysis(h, m, query):
    return h.json_response(analysis_jobs.latest(m.group(1), export_queue.load_job, compact=(query.get('compact') or [''])[0]=='1'))


@routes.get(r"/api/projects/([0-9a-f]{24})/create-video")
def create_video(h, m, query):
    return h.json_response(analysis_jobs.creation_status(store.load_project(m.group(1)), export_queue.load_job))


@routes.get(r"/api/projects/([0-9a-f]{24})/razgon-live")
def razgon_live_status(h, m, query):
    return h.json_response(razgon_live.status(m.group(1)))


@routes.get(r"/api/projects/([0-9a-f]{24})/agent")
def agent(h, m, query):
    project_id = m.group(1)
    conversation = agent_storage.get_conversation(project_id)
    return h.json_response({"messages": conversation["messages"], "costs": agent_storage.cost_summary(conversation["costs"]), "job": agent_runtime.snapshot(project_id), "settings": agent_storage.get_settings(project_id)})


@routes.get(r"/api/projects/([0-9a-f]{24})/stream-claude")
def stream_claude_state(h, m, query):
    return h.json_response({'job': stream_claude.state(m.group(1))})


@routes.get(r"/api/projects/([0-9a-f]{24})/stream-media")
def stream_media_state(h, m, query):
    return h.json_response({'job': stream_media.status(m.group(1)), 'operations': ['loop', 'audio_loop', 'fill_loop', 'upscale'], 'controls': ['pause', 'resume']})


@routes.get(r"/api/projects/([0-9a-f]{24})/stream-workspace")
def stream_workspace_read(h, m, query):
    return h.json_response(stream_workspace.read(m.group(1)))


@routes.get(r"/api/projects/([0-9a-f]{24})/assets")
def assets(h, m, query):
    project = store.load_project(m.group(1))
    return h.json_response({"assets": [asset for asset in store.discover_assets(project) if store.asset_available(project, asset)]})


@routes.get(r"/api/projects/([0-9a-f]{24})/assets/([0-9a-f]{20})/waveform")
def waveform(h, m, query):
    # the project is read once per version of its file for the whole burst: a film opens with some forty of
    # these at once, and each used to parse the megabyte of its timeline again (2 December 2026)
    import media_delivery
    project,asset=media_delivery.resolve(*m.groups())
    if asset.get('kind') not in {'audio','video'}:raise store.StudioError('Waveform requires audio')
    return h.cached_json_file(*waveforms.peaks_file(asset['path'],store.project_dir(project['id'])/'waveforms'))


@routes.get(r"/api/projects/([0-9a-f]{24})/thumbnail")
def thumbnail(h, m, query):
    if (query.get('compact') or [''])[0]=='1':
        listed(m.group(1))
        return h.json_response({'compact':True,'job':status_views.job(thumbnail_gen.state(m.group(1))),
                                   'thumbnail_jobs':languages.thumbnail_status(m.group(1))})
    return h.json_response({**thumbnail_gen.defaults(m.group(1)), **languages.thumbnail_gallery(m.group(1))})


@routes.get(r"/api/projects/([0-9a-f]{24})/thumbnails/([^/]+\.png)")
def thumbnail_version(h, m, query):
    return h.serve_thumbnail(thumbnail_gen.version_file(*m.groups()), download=(query.get('download') or [None])[0])


@routes.get(r"/api/projects/([0-9a-f]{24})/thumbnail-reference/([0-9a-f]{64}\.jpg)")
def thumbnail_reference(h, m, query):
    return h.serve_media(thumbnail_compare.source(*m.groups()), cache=True)


@routes.get(r"/api/projects/([0-9a-f]{24})/space")
def space_project(h, m, query):
    return h.json_response({**space.usage(m.group(1)), "exporting": bool(export_queue.active_export(m.group(1)))})


@routes.get(r"/api/projects/([0-9a-f]{24})/capcut-ready")
def capcut_ready(h, m, query):
    project = store.load_project(m.group(1))
    capcut_previews.warm_capcut(project["id"], project)   # the rest is drawn ahead in the background
    ready = capcut_previews.capcut_ready(project)
    return h.json_response({"ready": ready, "urls": capcut_previews.capcut_ready_urls(project, ready), "revision": project.get("revision")})
