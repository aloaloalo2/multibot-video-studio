"""Read routes that report on a project (script, narration, costs, the director's state, covers, asset files)
and the studio's own settings. Moved out of ``app.Handler.route_get`` (4 December 2026); they need no state of
the running server beyond what their modules keep."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import audio_level
import covers
import credentials
import director
import director_plan
import episode_pause
import frame_progress
import job_timing
import narration_revision
import production_context
import project_costs
import project_narration
import routes
import script_drafts
import script_editing
import spend_report
import store
import style_lab
import thumbnail_gen
import thumbnails
from project_reads import listed

PID = r"/api/projects/([0-9a-f]{24})"
HEALTH = {"service": "multibot-video-studio", "status": "ok", "api_version": 2, "project_schema": 2, "layer_mode": "item",
          "plan_workflow": "audio_required", "manual_project_openings": True, "topic_premise_novelty": True,
          "trending_videos": True, "trending_use_idea": True, "export_queue": True, "create_video": True}


def _first(query, key, default=None):
    return (query.get(key) or [default])[0]


# --- the studio -------------------------------------------------------------------------------------------------

@routes.get(r"/api/health")
@routes.get(r"/health")
def health(h, m, query):
    return h.json_response(HEALTH)


@routes.get(r"/api/extension")
def extension_state(h, m, query):
    import extension
    return h.json_response(extension.state())


@routes.get(r"/api/claude-login")
def claude_login(h, m, query):
    # Claude Code's sign-in on this Mac, for the settings' «Claude Code» section (backend/claude_login.py)
    import claude_login as login
    return h.json_response(login.view())


@routes.get(r"/api/settings")
def settings(h, m, query):
    return h.json_response({"settings": store.global_settings()})


@routes.get(r"/api/video-origins")
def video_origins(h, m, query):
    return h.json_response(store.read_json(store.DATA_ROOT / "video-origins.json", {}) or {})


@routes.get(r"/api/service-keys")
def service_keys(h, m, query):
    return h.json_response({"providers": credentials.providers()})


@routes.get(r"/api/style-cards/([0-9a-f]{20})/([a-z0-9_-]+-0\.jpg)")
def style_card(h, m, query):
    try:
        path = style_lab.card_file(*m.groups())
    except style_lab.StyleLabError as error:
        raise store.StudioError(str(error), 404) from None
    return h.serve_media(path, cache=True)


# the four thumbnails «Адаптувати під мій стиль» copies, shown small beside the box
@routes.get(r"/api/channels/([0-9a-f]{16})/style-thumbnails")
def style_thumbnails(h, m, query):
    store.get_channel_folder(m.group(1))
    return h.json_response({"thumbnails": [f"/api/projects/{pid}/cover" for pid in thumbnail_gen.style_sources(m.group(1))]})


# --- the script and the narration ------------------------------------------------------------------------------

@routes.get(PID + r"/image-provider")
def image_provider(h, m, query):
    import openrouter_images
    pid = m.group(1)
    return h.json_response({**openrouter_images.setting(pid), "spent": openrouter_images.spent(pid)})


@routes.get(PID + r"/script-editing(?:/(status|[0-9a-f]{32}))?")
def editing(h, m, query):
    return h.json_response(script_editing.availability(m.group(1)) if m.group(2) == "status" else script_editing.view(*m.groups()))


@routes.get(PID + r"/script-draft(?:/(history|baseline|stale|[0-9a-f]{32}))?")
def draft(h, m, query):
    pid, kind = m.groups()
    return h.json_response(script_drafts.current(pid) if kind is None else script_drafts.history(pid) if kind == "history"
                    else script_drafts.version(pid, kind))


@routes.get(PID + r"/episode-draft")
def episode_draft(h, m, query):
    import episode_ideas
    pid = m.group(1)
    data = episode_ideas.public(episode_ideas.read_project(pid))
    stopped = (episode_pause.paused(pid) or {}).get("stopped") or {}
    if "writing" in stopped and data.get("status") not in {"queued", "running", "cancelling"}:
        data["writing_paused"] = episode_pause.WRITING.get(stopped["writing"].get("stage"), "Сценарій на паузі")
    return h.json_response(data)


@routes.get(PID + r"/performance")
def performance(h, m, query):
    return h.json_response(job_timing.overview(m.group(1)))


@routes.get(PID + r"/narration/original")
def narration_original(h, m, query):
    speed = _first(query, "speed")
    pid = m.group(1)
    return h.serve_media(project_narration.tempo_preview(pid, speed) if speed is not None else project_narration.original_audio(pid))


@routes.get(PID + r"/narration/revision")
def narration_revision_view(h, m, query):
    return h.json_response(narration_revision.snapshot(m.group(1)))


@routes.get(PID + r"/narration")
def narration(h, m, query):
    listed(m.group(1))
    return h.json_response(project_narration.snapshot(m.group(1)))


@routes.get(PID + r"/number-fixes")
def number_fixes(h, m, query):
    return h.json_response(store.number_fixes(m.group(1)))


# --- the director and the frame agent ----------------------------------------------------------------------------

@routes.get(PID + r"/production-edits")
def production_edits(h, m, query):
    import production_edits as edits
    return h.json_response(edits.overview(m.group(1)))


@routes.get(PID + r"/work")
def work(h, m, query):
    project = store.load_project(m.group(1))
    plan = store.load_project_plan(project["id"]) or {}
    request = project.get("production_request") or {"id": "view", "frames": len(plan.get("frames", []))}
    data = production_context.build(project, request)
    if _first(query, "format", "") == "text":
        return h.text_response(production_context.text(data))
    return h.json_response(data)


@routes.get(PID + r"/activity/(director|production)")
def activity(h, m, query):
    listed(m.group(1))
    return h.json_response({"activity": store.read_json(director.activity_path(*m.groups()), [])})


@routes.get(PID + r"/director")
def director_state(h, m, query):
    listed(m.group(1))
    return h.json_response({"director": director.state(m.group(1))})


@routes.get(PID + r"/director-sentences")
def director_sentences(h, m, query):
    return h.json_response(director_plan.sentences(m.group(1)))


@routes.get(PID + r"/frames-drawn")
def frames_drawn(h, m, query):
    project = store.load_project(m.group(1))
    return h.json_response({"drawn": frame_progress.drawn(m.group(1), project),
                     "made": store.made_frames(project, store.load_project_plan(project["id"]))})


@routes.get(PID + r"/razgon-link")
def razgon_link(h, m, query):
    return h.json_response(store.razgon_link(store.load_project(m.group(1))) or {})


# --- what the project cost and holds ------------------------------------------------------------------------------

@routes.get(PID + r"/costs")
def costs(h, m, query):
    pid = m.group(1)
    listed(pid)
    # Card hover is entirely local; balance refresh retains the conversion basis separately.
    balance = store.read_json(store.DATA_ROOT / "eleven-credit-usd.json", {}) or {}
    data = project_costs.summary(pid, credit_rate=balance.get("credit_usd_rate"))
    data["elevenlabs_basis"] = (balance.get("credit_usd_basis") or "Орієнтовна вартість кредитів")   # no tax since 28 November 2026
    return h.json_response(data)


@routes.get(PID + r"/spend")
def spend(h, m, query):
    # where the director's and frame agent's runs spent the Claude limits (backend/spend_report.py)
    data = spend_report.reports(m.group(1))
    if _first(query, "format", "") == "text":
        shown = data["reports"][:int(_first(query, "limit", "0") or 0) or None]
        body = "\n\n".join(spend_report.text(r) for r in shown) or "Звітів про витрати ще немає"
        return h.text_response(body + f"\n\nУсього за випуск: ${data['total_usd']} у {len(data['reports'])} запусках")
    return h.json_response(data)


@routes.get(PID + r"/disk")
def disk(h, m, query):
    return h.json_response({"bytes": store.project_bytes(m.group(1))})


@routes.get(PID + r"/cover")
def cover(h, m, query):
    try:
        found = covers.get(store.load_project(m.group(1)))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        found = None
    if not found:
        raise store.StudioError("Обкладинки ще немає", 404)
    return h.serve_media(found, cache=True)


@routes.get(PID + r"/assets/([0-9a-f]{20})/thumbnail")
def asset_thumbnail(h, m, query):
    import media_delivery
    project, asset = media_delivery.resolve(*m.groups())
    try:
        path = thumbnails.get(asset["path"], asset["kind"], store.project_dir(project["id"]) / "thumbnails")
    except (ValueError, OSError, subprocess.TimeoutExpired):
        raise store.StudioError("Прев’ю недоступне", 404) from None
    return h.serve_media(path, cache=True)


@routes.get(PID + r"/assets/([0-9a-f]{20})/file")
def asset_file(h, m, query):
    import media_delivery
    project, asset = media_delivery.resolve(*m.groups())
    if query.get("loop_preview") == ["1"] and asset["kind"] == "video":
        return h.serve_media(media_delivery.loop_preview(project, asset))
    # the voice plays its copy at the standard level once it is made (audio_level.leveled)
    token = str(_first(query, "lv", ""))
    file = (audio_level.token_file(Path(asset["path"]), token) if token
            else audio_level.voice_file(project, m.group(2), Path(asset["path"])))
    # ?download=1 saves it under the episode's name (user, 21 November 2026: «озвучка… хочу її скачати»)
    download = None
    if query.get("download"):
        stem = re.sub(r'[\\/:*?"<>|]+', " ", str(project.get("name") or "Озвучка")).strip() or "Озвучка"
        download = f"Озвучка - {stem}{file.suffix}"
    return h.serve_media(file, download=download)
