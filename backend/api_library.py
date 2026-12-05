"""Studio-wide read routes: shared competitors, trending videos, title translation, avatar uniqualization,
limits, and the sound and music catalogues with their previews. Moved out of ``app.Handler.route_get``
(4 December 2026); none of them touches a project, so none is held by an export or an agent."""
from __future__ import annotations

import routes
import store
import title_translation
import trending_popular
import trending_videos


def _first(query, key):
    return (query.get(key) or [None])[0]


@routes.get(r"/api/title-translation")
def title_translation_options(h, m, query):
    return h.json_response(title_translation.options())


@routes.get(r"/api/competitors")
def competitors(h, m, query):
    import channel_competitors
    return h.json_response(channel_competitors.public_shared(channel_competitors.read_shared()))


@routes.get(r"/api/competitors/(UC[A-Za-z0-9_-]{22})/icon")
def competitor_icon(h, m, query):
    import channel_competitors
    raw = channel_competitors.icon_shared(m.group(1))
    if raw is None:
        raise store.StudioError("Немає логотипа конкурента", 404)
    return routes.send_bytes(h, raw, "image/png", "private, max-age=31536000, immutable")


@routes.get(r"/api/trending-videos/icon/([A-Za-z0-9_-]{6,64})")
def trending_icon(h, m, query):
    found = trending_videos.icon(m.group(1))
    if not found:
        raise store.StudioError("Немає картинки", 404)
    data, kind = found
    return routes.send_bytes(h, data, kind, "public, max-age=31536000, immutable")   # the link changes with the picture


@routes.get(r"/api/trending-videos")
def trending(h, m, query):
    return h.json_response(trending_videos.view())


@routes.get(r"/api/trending-videos/popular")
def trending_popular_view(h, m, query):
    return h.json_response(trending_popular.view())


# avatar uniqualization: the avatars, the running job and the pictures made (4 December 2026)
@routes.get(r"/api/avatar-unique")
def avatar_unique_listing(h, m, query):
    import avatar_unique
    return h.json_response(avatar_unique.listing())


@routes.get(r"/api/avatar-unique/([0-9a-f]{16})/file")
def avatar_unique_file(h, m, query):
    import avatar_unique
    return h.serve_media(avatar_unique.file(m.group(1), _first(query, "name")), cache=True)


@routes.post(r"/api/avatar-unique")
def avatar_unique_start(h, m, body):
    import avatar_unique
    body = body or {}
    return h.json_response(avatar_unique.start(body.get("channels"), body.get("wishes")))


@routes.get(r"/api/limits")
def limits(h, m, query):
    import ai_limits   # Claude Code's and Codex's 5-hour limits, from their own local logs
    import spending   # and what the paid services cost today, this week and this month
    return h.json_response({**ai_limits.cached(store.DATA_ROOT), "spending": spending.summary()})


@routes.get(r"/api/audio-effects/([a-z-]+)-v[1234]\.wav")
def audio_effect(h, m, query):
    import narration_effects
    name = m.group(1)
    if name.startswith("noise-"):
        path = narration_effects.microphone_noise(name[6:])
    elif name == "microphone":
        path = narration_effects.microphone_noise()
    else:
        path = narration_effects.impulse(name)
    return h.serve_media(path, cache=True)


@routes.get(r"/api/sound-effects")
def sound_catalog(h, m, query):
    import music_library
    import sfx_library
    import sound_settings
    return h.json_response({"categories": sound_settings.catalog(), "transitions": sound_settings.transition_catalog(),
                     "music_styles": sound_settings.music_catalog(), "library": sfx_library.catalog(),
                     "library_selection": True, "music_library": music_library.public()})


@routes.get(r"/api/sfx-library/([0-9]+)\.wav")
def sfx_library_sound(h, m, query):
    import sfx_library
    row = next((r for r in sfx_library.catalog() if r["mixkit_id"] == m.group(1)), None)
    if row is None:
        raise store.StudioError("Звук не знайдено", 404)
    return h.serve_media(sfx_library.leveled(row), cache=True)


@routes.get(r"/api/sound-effects/([a-z_]+)\.wav")
def sound_preview(h, m, query):
    import sound_settings
    return h.serve_media(sound_settings.preview(m.group(1)), cache=True)


@routes.get(r"/api/music-library/ids")
def music_library_ids(h, m, query):   # Multi Bot marks the «Фонотека» tracks the library already has «✓ VideoKey»
    import music_library
    return h.json_response({"ids": [row["id"] for row in music_library.catalog()]})


@routes.get(r"/api/music-library/([A-Za-z0-9_-]{6,40})\.mp3")
def music_track(h, m, query):
    import music_library
    return h.serve_media(music_library.track_path(m.group(1)), cache=True)


@routes.get(r"/api/music-styles/([a-z]+)\.mp3")
def music_style(h, m, query):
    import sound_settings
    return h.serve_media(sound_settings.music_preview(m.group(1)), cache=True)


@routes.get(r"/api/transition-sounds/([a-z]+)\.wav")
def transition_sound(h, m, query):
    import sound_settings
    return h.serve_media(sound_settings.preview(m.group(1), transition=True), cache=True)


# --- changes ----------------------------------------------------------------------------------------------------

@routes.post(r"/api/title-translation")
def title_translation_translate(h, m, body):
    return h.json_response(title_translation.translate(body))


@routes.post(r"/api/trending-videos/use")
def trending_use(h, m, body):
    return h.json_response(trending_videos.use_idea(body), 202)


@routes.post(r"/api/trending-videos/dismiss")
def trending_dismiss(h, m, body):
    return h.json_response(trending_videos.dismiss(body))


@routes.post(r"/api/trending-videos/refresh")
def trending_refresh(h, m, body):
    return h.json_response(trending_videos.refresh())


@routes.post(r"/api/trending-videos/popular/refresh")
def trending_popular_refresh(h, m, body):
    return h.json_response(trending_popular.refresh())


@routes.post(r"/api/competitors")
def competitor_add(h, m, body):
    import channel_competitors
    return h.json_response(channel_competitors.public_shared(channel_competitors.add_shared((body or {}).get("url"))["competitors"]))


@routes.delete(r"/api/competitors/(UC[A-Za-z0-9_-]{22})")
def competitor_remove(h, m, body):
    import channel_competitors
    return h.json_response(channel_competitors.public_shared(channel_competitors.remove_shared(m.group(1))["competitors"]))


@routes.post(r"/api/service-keys/copy")
def service_key_copy(h, m, body):
    import credentials
    return h.json_response({"key": credentials.copy_provider_key(body.get("provider_id"))})


@routes.post(r"/api/service-keys")
def service_key_save(h, m, body):
    import credentials
    return h.json_response({"provider": credentials.save_provider(body.get("provider_id"), body.get("name"), body.get("key"))})


@routes.post(r"/api/claude-login/(start|code|cancel)")
def claude_login_step(h, m, body):
    import claude_login
    action = m.group(1)
    if action == "start":
        return h.json_response(claude_login.start())
    if action == "code":
        return h.json_response(claude_login.submit_code(body.get("code")))
    return h.json_response(claude_login.cancel())


@routes.post(r"/api/extension/update")
def extension_update(h, m, body):
    import extension
    return h.json_response(extension.update())


@routes.post(r"/api/extension/install")
def extension_install(h, m, body):
    import extension   # the public version into ~/VideoKey Extension, then chrome://extensions and Finder
    return h.json_response(extension.install())


@routes.get(r"/api/desktop-app")
def desktop_app_state(h, m, query):
    import desktop_app   # whether the Mac app is on this Mac, and its install job
    return h.json_response(desktop_app.state())


@routes.post(r"/api/desktop-app/(install|open)")
def desktop_app_action(h, m, body):
    import desktop_app
    return h.json_response(desktop_app.install() if m.group(1) == "install" else desktop_app.open_app())
