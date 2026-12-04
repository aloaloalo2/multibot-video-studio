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
    h.json_response(languages.overview(m.group(1), compact=True))


@routes.get(PID + r"/languages/voices")
def voices(h, m, query):
    h.json_response(languages.voice_options(m.group(1)))


@routes.get(PID + r"/languages/([a-z]{2})/cost")
def cost(h, m, query):
    h.json_response(languages.cost_breakdown(*m.groups()))


@routes.get(PID + r"/languages/([a-z]{2})/alignment")
def alignment(h, m, query):
    h.json_response(languages.alignment_timeline(*m.groups()))


@routes.get(PID + r"/languages/original")
def original(h, m, query):
    h.serve_media(languages.original_file(m.group(1)))


@routes.get(PID + r"/languages/original/thumbnail")
def original_thumbnail(h, m, query):
    cover = languages.cover(store.load_project(m.group(1)))
    if not cover:
        raise store.StudioError("Прев'ю ще немає", 404)
    h.serve_thumbnail(cover, download=_first(query, "download"))


@routes.get(PID + r"/languages/([a-z]{2})/waveform")
def waveform(h, m, query):
    pid, code = m.groups()
    _current_voice(pid, code, "Текст змінено. Спершу оновіть озвучку.")
    h.cached_json_file(*waveforms.peaks_file(languages.file_path(pid, code, "voice"), store.project_dir(pid) / "waveforms"))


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
    h.serve_thumbnail(languages.language_thumbnails.version_file(*m.groups()), download=_first(query, "download"), cache=True)


@routes.get(r"/api/elevenlabs/balance")
def eleven_balance(h, m, query):
    h.json_response(languages.eleven_api.balance(refresh=_first(query, "refresh") == "1"))
