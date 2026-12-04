"""Change routes of a project and a channel that need no state of the running server: script drafts, titles,
thumbnails, the frame agent's edits, a stream's workspace and the studio agent's settings. Moved out of
``app.Handler.route_mutation`` (4 December 2026); they still pass the export and agent locks of
``app.Handler.handle_request``, which runs before any route."""
from __future__ import annotations

import agent_runtime
import agent_storage
import production
import routes
import script_drafts
import store
import stream_media
import stream_workspace
import thumbnail_gen

PID = r"/api/projects/([0-9a-f]{24})"
CHANNEL = r"/api/channels/([0-9a-f]{16})"


# --- the script and the title ------------------------------------------------------------------------------------

@routes.patch(PID + r"/script-draft")
def draft_save(h, m, body):
    return h.json_response(script_drafts.save(m.group(1), body))


@routes.post(PID + r"/script-draft/restore")
def draft_restore(h, m, body):
    return h.json_response(script_drafts.restore(m.group(1), body))


@routes.post(PID + r"/title-translation")
def title_translation(h, m, body):
    import title_idea
    return h.json_response(title_idea.translate(body.get("text")))


@routes.post(PID + r"/title-idea")
def title_idea_rewrite(h, m, body):
    import title_idea
    return h.json_response(title_idea.rewrite(m.group(1), body.get("idea")))


# --- the channel ------------------------------------------------------------------------------------------------

# the channel's signature closing, written once by the frame agent of its first film that ends on the host and kept
# for the channel's next films (user, 26 November 2026: «щоб в канала була своя особливість… не як шаблон»)
@routes.post(PID + r"/closing-signature")
def closing_signature(h, m, body):   # an empty text only reads it
    cid = store.load_project(m.group(1))["channel_id"]
    current = str(store.read_channel_settings(store.get_channel_folder(cid), {}).get("closing_signature") or "")
    if (body or {}).get("text") and not current:
        text = " ".join(str((body or {}).get("text") or "").split())[:600]
        if len(text) < 20:
            raise store.StudioError("Опишіть фірмову кінцівку каналу одним-двома реченнями", 400)
        store.update_channel_settings(cid, {"closing_signature": text})
        current = text
    return h.json_response({"signature": current})


# the music or SFX row's volume set on a film, kept as the channel's default for its next films (26 November 2026)
@routes.post(CHANNEL + r"/sound-level")
def sound_level(h, m, body):
    family, volume = (body or {}).get("family"), (body or {}).get("volume")
    if family not in ("music", "sfx") or isinstance(volume, bool) or not isinstance(volume, (int, float)):
        raise store.StudioError("Невірна гучність", 400)
    channel = store.update_channel_settings(m.group(1), {"sound": {"levels": {family: float(volume)}}})
    return h.json_response({"levels": ((channel.get("settings") or {}).get("sound") or {}).get("levels", {})})


# a stream from the author's own idea: the episode with its chosen music and thumbnail (backend/stream_episode.py)
@routes.post(CHANNEL + r"/stream-episode")
def stream_episode(h, m, body):
    import stream_episode as episode
    return h.json_response(episode.create(m.group(1), body or {}), 201)


# «Власна ідея» of a new episode: five DeepSeek titles for the author's idea (22 November 2026)
@routes.post(CHANNEL + r"/idea-titles")
def idea_titles(h, m, body):
    import episode_ideas
    body = body or {}
    try:
        answer = episode_ideas.idea_titles(m.group(1), body.get("idea"),
                                           body.get("exclude") if isinstance(body.get("exclude"), list) else None,
                                           body.get("music") if isinstance(body.get("music"), list) else None,
                                           body.get("no_music") is True)
    except (ValueError, RuntimeError) as error:
        raise store.StudioError(str(error), 400 if isinstance(error, ValueError) else 502) from None
    return h.json_response(answer)


# --- pictures -----------------------------------------------------------------------------------------------------

@routes.post(PID + r"/image-provider(/draw)?")
def image_provider(h, m, body):
    import openrouter_images
    pid = m.group(1)
    if m.group(2):
        return h.json_response(openrouter_images.draw(pid, body.get("prompt"), body.get("aspect_ratio") or "3:2",
                                                      body.get("quality") or "medium"))
    return h.json_response(openrouter_images.set_provider(pid, body.get("provider"), body.get("model"), body.get("all") is True))


@routes.post(PID + r"/thumbnail")
def thumbnail(h, m, body):
    return h.json_response({"job": thumbnail_gen.start(
        m.group(1), body.get("title"), body.get("script"), body.get("wishes"), body.get("writer") or "claude",
        body.get("base") or None, use_hero=body.get("use_hero"), reference_id=body.get("reference_id"),
        channel_wishes=body.get("channel_wishes") is True, drawer=body.get("drawer") or "openrouter")}, 202)


@routes.post(PID + r"/thumbnail/logo")
def thumbnail_logo(h, m, body):
    import thumbnail_logo as logo
    return h.json_response(logo.place(m.group(1), str(body.get("base") or ""), body.get("x"), body.get("y"), body.get("width"), body.get("image")))


@routes.post(PID + r"/thumbnail/edit")
def thumbnail_edit(h, m, body):
    import thumbnail_logo as logo
    return h.json_response(logo.edit(m.group(1), str(body.get("base") or ""), body.get("adjust"), body.get("layers") or []))


@routes.post(PID + r"/thumbnail/adjust")
def thumbnail_adjust(h, m, body):
    import thumbnail_logo as logo
    return h.json_response(logo.adjust(m.group(1), str(body.get("base") or ""), body.get("contrast", 0), body.get("brightness", 0),
                                body.get("sharpness", 0), body.get("shadows", 0), body.get("highlights", 0), body.get("saturation", 0)))


@routes.post(PID + r"/thumbnail/choose")
def thumbnail_choose(h, m, body):
    return h.json_response(thumbnail_gen.choose(m.group(1), str(body.get("name") or "")))


# --- the frame agent's edits --------------------------------------------------------------------------------------

@routes.post(PID + r"/production-fix")
def production_fix(h, m, body):
    return h.json_response({"project": production.fix(m.group(1), body.get("notes"), frame_numbers=body.get("frame_numbers"))})


@routes.post(PID + r"/production-edits(?:/([0-9a-f]{16})/cancel)?")
def production_edits(h, m, body):
    import production_edits as edits
    if m.group(2):
        return h.json_response(edits.cancel(m.group(1), m.group(2)), 202)
    return h.json_response(edits.enqueue(m.group(1), body.get("notes"), body.get("frame_numbers"), body.get("client_id")), 202)


# --- a stream and the studio agent --------------------------------------------------------------------------------

@routes.patch(PID + r"/stream-workspace")
def stream_workspace_save(h, m, body):
    return h.json_response(stream_workspace.save(m.group(1), body))


@routes.post(PID + r"/stream-ambience")
def stream_ambience(h, m, body):
    import stream_ambience as ambience
    return h.json_response(ambience.generate(m.group(1), str(body.get("kind") or ""), str(body.get("layer_id") or "")))


@routes.post(PID + r"/stream-media-control")
def stream_media_control(h, m, body):
    return h.json_response({"job": stream_media.control(m.group(1), body.get("action"))})


@routes.post(PID + r"/agent/settings")
def agent_settings(h, m, body):
    return h.json_response({"settings": agent_storage.set_settings(m.group(1), body.get("reasoning_effort"))})


@routes.post(PID + r"/agent/cancel")
def agent_cancel(h, m, body):
    return h.json_response({"job": agent_runtime.cancel(m.group(1))}, 202)
