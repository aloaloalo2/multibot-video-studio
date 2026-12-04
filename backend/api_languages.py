"""Read routes of the «Мови» tab: the overview, voices, costs, alignment and the files of each language.
Moved out of ``app.Handler.route_get`` (4 December 2026)."""
from __future__ import annotations

import languages
import routes
import store
import waveforms

PID = r"/api/projects/([0-9a-f]{24})"


def _first(query, key):
    return (query.get(key) or [None])[0]


def _current_voice(pid: str, code: str, note: str) -> None:
    voice = (languages.load_state(pid).get("languages", {}).get(code) or {}).get("voice") or {}
    if not languages.voice_matches_text(pid, code, voice):
        raise store.StudioError(note, 409)


@routes.get(PID + r"/languages")
def overview(h, m, query):
    return h.json_response(languages.overview(m.group(1), compact=True))


@routes.get(PID + r"/languages/voices")
def voices(h, m, query):
    return h.json_response(languages.voice_options(m.group(1)))


@routes.get(PID + r"/languages/([a-z]{2})/cost")
def cost(h, m, query):
    return h.json_response(languages.cost_breakdown(*m.groups()))


@routes.get(PID + r"/languages/([a-z]{2})/alignment")
def alignment(h, m, query):
    return h.json_response(languages.alignment_timeline(*m.groups()))


@routes.get(PID + r"/languages/original")
def original(h, m, query):
    return h.serve_media(languages.original_file(m.group(1)))


@routes.get(PID + r"/languages/original/thumbnail")
def original_thumbnail(h, m, query):
    cover = languages.cover(store.load_project(m.group(1)))
    if not cover:
        raise store.StudioError("Прев'ю ще немає", 404)
    return h.serve_thumbnail(cover, download=_first(query, "download"))


@routes.get(PID + r"/languages/([a-z]{2})/waveform")
def waveform(h, m, query):
    pid, code = m.groups()
    _current_voice(pid, code, "Текст змінено. Спершу оновіть озвучку.")
    return h.cached_json_file(*waveforms.peaks_file(languages.file_path(pid, code, "voice"), store.project_dir(pid) / "waveforms"))


@routes.get(PID + r"/languages/([a-z]{2})/file/(sample-[a-z0-9_.\-]+|voice|thumbnail|own)")
def language_file(h, m, query):
    pid, code, kind = m.groups()
    if kind == "voice":
        _current_voice(pid, code, "Текст змінено. Попередню озвучку збережено в кеші; спершу оновіть її.")
        if query.get("download"):
            for report in (languages.translation_check(pid, code), languages.voice_language_check(pid, code)):
                if report["state"] != "ok":
                    raise store.StudioError(languages.language_quality.message(report), 409)
    serve = h.serve_thumbnail if kind == "thumbnail" else h.serve_media
    serve(languages.file_path(pid, code, kind), download=_first(query, "download"))


@routes.get(PID + r"/languages/([a-z]{2})/thumbnails/(v[1-9][0-9]*\.png)")
def thumbnail_version(h, m, query):
    return h.serve_thumbnail(languages.language_thumbnails.version_file(*m.groups()), download=_first(query, "download"), cache=True)


@routes.get(r"/api/elevenlabs/balance")
def eleven_balance(h, m, query):
    return h.json_response(languages.eleven_api.balance(refresh=_first(query, "refresh") == "1"))


# --- changes ----------------------------------------------------------------------------------------------------

@routes.post(PID + r"/languages/cancel")
def cancel(h, m, body):
    return h.json_response(languages.cancel(m.group(1), body.get("slot") or None))


@routes.post(PID + r"/languages/defaults/apply")
def defaults_apply(h, m, body):
    return h.json_response(languages.language_defaults.apply_existing(m.group(1)))


@routes.post(PID + r"/languages/defaults")
def defaults_save(h, m, body):
    return h.json_response(languages.language_defaults.save(m.group(1), body.get("code")))


@routes.post(PID + r"/languages/provider")
def provider(h, m, body):
    return h.json_response(languages.set_provider(m.group(1), str(body.get("provider") or ""), body.get("engine") or None,
                                           body.get("style") or None, body.get("code") or None, body.get("voice_id")))


@routes.post(PID + r"/languages/thumbnail-options")
def thumbnail_options(h, m, body):
    return h.json_response(languages.save_thumbnail_options(m.group(1), body.get("add_flag")))


@routes.post(PID + r"/languages/([a-z]{2})/thumbnail/recover")
def thumbnail_recover(h, m, body):
    return h.json_response(languages.recover_thumbnail(*m.groups()))


@routes.post(PID + r"/languages/([a-z]{2})/translation-model")
def translation_model(h, m, body):
    return h.json_response(languages.set_translation_model(*m.groups(), body.get("model")))


@routes.post(PID + r"/languages/([a-z]{2})(?:/(text|remove|translate|sample|voice|thumbnail|save-audio|refit|own-voice/remove))?")
def language_action(h, m, body):
    import episode_pause
    pid, code, action = m.groups()
    if not action:
        return h.json_response(languages.add(pid, code))
    if action == "remove":
        return h.json_response(languages.remove(pid, code))
    if action == "own-voice/remove":
        return h.json_response(languages.remove_own_voice(pid, code))
    if action == "text":
        return h.json_response(languages.save_text(pid, code, body.get("text"), body.get("title")))
    job = languages.start(pid, action, code, body.get("provider"), body.get("wishes"), body.get("sentences"), body.get("add_flag"),
                          body.get("preserve_text", False), cache_only=body.get("cache_only", False), use_hero=body.get("use_hero"),
                          base=body.get("base"), expected_provider=body.get("expected_provider"))
    episode_pause.started_by_hand(pid, "languages", kind=action, code=code)   # no more «paused» on the card
    return h.json_response({"job": job}, 202)
