"""Channels: their folders, ids and settings (validated, capped and saved), the channel list and its order. Moved out of store.py (4 December 2026).

Import it through ``store``, which re-exports every name here; facade names are reached as ``store.NAME`` so tests
and callers that patch ``store`` keep working."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import time
import unicodedata
from pathlib import Path

import font_catalog
import graphics
import joins
from studio_errors import StudioError

import store


def under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


_CHANNEL_IDS: dict = {}


def channel_id(folder: Path) -> str:
    # remembered per path: a «Мови» page read asked it 9 000 times, each a full path resolve (17 November 2026 audit)
    key = str(folder)
    found = store._CHANNEL_IDS.get(key)
    if found is None:
        found = store._CHANNEL_IDS[key] = hashlib.sha256(str(folder.resolve()).encode()).hexdigest()[:16]
    return found


def channel_settings_path(folder: Path) -> Path:
    """Canonical configuration stays with the Studio's other channel data."""
    return store.DATA_ROOT / "channels" / store.channel_id(folder) / "settings.json"


def channel_settings_source(folder: Path) -> Path:
    """Read old installations without creating or mirroring files in YouTube."""
    internal = store.channel_settings_path(folder)
    return internal if internal.exists() else folder / store.PLAN_CONFIG


# Code animation («Кодова анімація»: schemes, figures and labels drawn by code) takes at most a tenth of a film on every
# channel (user, 2 December 2026: «щоб більше 10 ніколи в ніяких проєктах кодова інфографіка не могла бути фізично… може
# бути 11, 12, типу случайно так вийде»). The share cannot be saved above the cap, a file saved before is read capped, and
# the director's plan is refused above the cap plus CODE_ANIMATION_SLACK points (director_plan.apply).
CODE_ANIMATION_CAP = 10


CODE_ANIMATION_SLACK = 2


WEIGHT_ORDER = ("generated_video", "generated_photo", "animation", "razgon_2d", "host", "text")   # the settings page's order


PICTURE_FORMATS = ("generated_photo", "razgon_2d", "stock_photo", "generated_video", "stock_video")


# Formats the studio cannot make yet: video made for a line (user, 3 December 2026: «немає ніякої можливості поки робити
# відео… завжди 0 і сірим»). Their share is 0 and what they had goes to the created pictures; the settings page shows
# them greyed out (UNAVAILABLE_FORMATS in frontend/app.js).
UNAVAILABLE_FORMATS = ("generated_video", "stock_video")


def drop_unavailable_formats(settings) -> bool:
    """Move the share of a format the studio cannot make to the created pictures, in place. True when it changed."""
    weights = settings.get("weights") if isinstance(settings, dict) else None
    if not isinstance(weights, dict):
        return False
    try:
        moved = [key for key in store.UNAVAILABLE_FORMATS if float(weights.get(key) or 0) > 0]
    except (TypeError, ValueError):
        return False
    for key in moved:
        weights["generated_photo"] = (weights.get("generated_photo") or 0) + weights.pop(key)
    for key in store.UNAVAILABLE_FORMATS:
        weights.pop(key, None)
    auto = settings.get("weights_auto")
    if isinstance(auto, list) and any(key in store.UNAVAILABLE_FORMATS for key in auto):
        settings["weights_auto"] = [key for key in auto if key not in store.UNAVAILABLE_FORMATS]
        moved = moved or ["auto"]
    return bool(moved)


def cap_code_animation(settings) -> bool:
    """Bring the code animation's share down to the cap, in place (and the formats the studio cannot make to 0). The freed share goes to the channel's other «Авто»
    formats equally (as the settings page splits them), else to its picture formats by their shares, never to the host
    or the text frames. True when the shares changed."""
    dropped = store.drop_unavailable_formats(settings)
    weights = settings.get("weights") if isinstance(settings, dict) else None
    try:
        over = isinstance(weights, dict) and float(weights.get("animation") or 0) > store.CODE_ANIMATION_CAP
    except (TypeError, ValueError):
        return dropped
    if not over:
        return dropped
    whole = all(type(value) is int for value in weights.values())
    freed = weights["animation"] - store.CODE_ANIMATION_CAP
    weights["animation"] = store.CODE_ANIMATION_CAP
    auto = settings.get("weights_auto") if isinstance(settings.get("weights_auto"), list) else []
    others = [key for key in store.WEIGHT_ORDER if key in auto and key != "animation"]
    if others:
        rest = sum(weights.get(key) or 0 for key in others) + freed
        each, extra = divmod(rest, len(others)) if whole else (rest / len(others), 0)
        for index, key in enumerate(others):
            weights[key] = each + (1 if index < extra else 0)
        return True
    takers = [key for key in store.PICTURE_FORMATS if (weights.get(key) or 0) > 0] or ["generated_photo"]
    total = sum(weights.get(key) or 0 for key in takers)
    exact = [freed * (weights.get(key) or 0) / total if total else freed / len(takers) for key in takers]
    parts = [math.floor(value) for value in exact] if whole else exact
    if whole:
        left = freed - sum(parts)
        for index in sorted(range(len(takers)), key=lambda i: (parts[i] - exact[i], i))[:left]:
            parts[index] += 1
    for key, part in zip(takers, parts):
        weights[key] = (weights.get(key) or 0) + part
    return True


def capped_weights(weights):
    """An episode's own shares (plan_weights) under the same cap; the saved value is not changed."""
    if not isinstance(weights, dict):
        return weights
    settings = {"weights": copy.deepcopy(weights)}
    store.cap_code_animation(settings)
    return settings["weights"]


def cap_code_animation_at_start() -> None:
    """Channels saved with more code animation than the cap are written once with the capped shares."""
    for config in sorted((store.DATA_ROOT / "channels").glob("*/settings.json")):
        settings = store.read_json(config, None)
        if isinstance(settings, dict) and store.cap_code_animation(settings):
            with store.LOCK:
                store.atomic_json(config, settings)
            print(f"[settings] code animation capped at {store.CODE_ANIMATION_CAP}% in {config.parent.name}: {settings['weights']}", flush=True)


def read_channel_settings(folder: Path, default=None):
    settings = store.read_json(store.channel_settings_source(folder), default)
    store.cap_code_animation(settings)
    return settings


def has_channel_settings(folder: Path) -> bool:
    return store.channel_settings_source(folder).is_file()


def channel_rules_source(folder: Path) -> Path:
    internal = store.DATA_ROOT / "channels" / store.channel_id(folder) / "channel-rules.md"
    return internal if internal.exists() else folder / "AGENTS.md"


def disabled_ids() -> set[str]:
    value = store.read_json(store.DISABLED_PATH, [])
    return set(value if isinstance(value, list) else [])


_FOLDERS: dict = {}


FOLDERS_TTL = 2.0   # seconds a listing of the channel folders is reused while nothing in it changed


def _folders_key():
    def stamp(path):
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return None
    return (str(store.YOUTUBE_ROOT), str(store.DATA_ROOT), stamp(store.YOUTUBE_ROOT), stamp(store.DISABLED_PATH), stamp(store.DATA_ROOT / "channels"))


def channel_folders(include_disabled=False) -> list[Path]:
    # one «Мови» read walked the YOUTUBE folder 476 times (2–3.6 s a poll every 2 s); the listing is kept for two
    # seconds and dropped at once when the folder, the disabled list or the channels' settings change
    key, now = store._folders_key(), time.monotonic()
    cached = store._FOLDERS.get(include_disabled)
    if cached and cached[0] == key and now - cached[1] < store.FOLDERS_TTL:
        return list(cached[2])
    result = store._channel_folders(include_disabled)
    store._FOLDERS[include_disabled] = (key, now, result)
    return list(result)


def _channel_folders(include_disabled=False) -> list[Path]:
    result = []
    disabled = store.disabled_ids()
    if not store.YOUTUBE_ROOT.is_dir():
        return result
    for folder in store.YOUTUBE_ROOT.iterdir():
        if not folder.is_dir() or not store.has_channel_settings(folder):
            continue
        if include_disabled or store.channel_id(folder) not in disabled:
            result.append(folder)
    return sorted(result, key=lambda item: unicodedata.normalize("NFC", item.name).casefold())


def get_channel_folder(cid: str, include_disabled=False) -> Path:
    for folder in store.channel_folders(include_disabled=include_disabled):
        if store.channel_id(folder) == cid:
            return folder
    raise StudioError("Канал не знайдено", 404)


DEFAULT_DIRECTOR_MODEL = "claude-opus-5-5"


DIRECTOR_MODELS = {DEFAULT_DIRECTOR_MODEL, "claude-fable-5-2"}


def capcut_effects() -> dict:
    """The CapCut effects a clip may carry (frontend/capcut-catalog.json, engine/capcut_fx.py draws them)."""
    return json.loads((store.APP_ROOT / "frontend" / "capcut-catalog.json").read_text(encoding="utf-8"))["effects"]


def _valid_heygen_identity(value, optional=()):
    if not isinstance(value, dict) or set(value).difference(optional) != {'id', 'name'}:
        return False
    return (isinstance(value['id'], str) and re.fullmatch(r'[A-Za-z0-9_-]{1,200}', value['id']) is not None
            and isinstance(value['name'], str) and 1 <= len(value['name'].strip()) <= 200)


def validate_settings(value: dict) -> dict:
    if not isinstance(value, dict):
        raise StudioError("Налаштування мають бути об'єктом")
    if not isinstance(value.get("claude_effort", "high"), str) or value.get("claude_effort", "high") not in {"low", "medium", "high", "xhigh"}:
        raise StudioError("Невідомий рівень зусиль агента")
    interval = value.get("publish_interval_days", 1)
    if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= 10:
        raise StudioError("Інтервал публікації має бути від 1 до 10 днів")
    if not isinstance(value.get("director_model", store.DEFAULT_DIRECTOR_MODEL), str) or value.get("director_model", store.DEFAULT_DIRECTOR_MODEL) not in store.DIRECTOR_MODELS:
        raise StudioError("Невідома модель режисера")
    if "sound" in value:
        import sound_settings
        try: value["sound"] = sound_settings.normalize(value["sound"])
        except ValueError as error: raise StudioError(str(error)) from None
    name = value.get("display_name")
    if name is not None and (not isinstance(name, str) or not name.strip() or len(name.strip()) > 80):
        raise StudioError("Назва каналу має містити від 1 до 80 символів")
    avatar = value.get('heygen_avatar')
    if avatar is not None:
        if not store._valid_heygen_identity(avatar, optional=('look',)):
            raise StudioError('Невірно вибраний аватар HeyGen.')
        if 'look' in avatar and not store._valid_heygen_identity(avatar['look']):
            raise StudioError('Невірно вибраний образ HeyGen.')
    if value.get("plan_mode", "director") not in {"director", "direct"}:
        raise StudioError("Невідомий режим створення ролика")
    if "transitions" in value:
        # «Переходи» of the channel (user, 14 November 2026): which transitions the montage may pick and on what share
        # of the seams it puts one (montage_ops.transitions)
        chosen = value["transitions"]
        if not isinstance(chosen, dict) or not isinstance(chosen.get("allowed", []), list):
            raise StudioError("Невірні налаштування переходів")
        unknown = [t for t in chosen.get("allowed", []) if t not in joins.CHOICES]
        if unknown:
            raise StudioError("Невідомі переходи: " + ", ".join(map(str, unknown[:5])))
        # the share left the settings (user, 25 November 2026: «студія… сама рішати… обмежень не буде»)
        value["transitions"] = {"allowed": list(dict.fromkeys(chosen.get("allowed", [])))}
    if value.get("motion_easing", "ease_in_out") not in {"linear", "ease_in", "ease_out", "ease_in_out"}:
        raise StudioError("Невідомий тип руху")
    if value.get("text_look", "varied") not in {"varied", "dim"}:
        raise StudioError("Невідомий вигляд текстових вставок")
    if 'typography' in value:
        if not isinstance(value['typography'],dict):raise StudioError('Invalid typography')
        if 'accent_font_family' in value['typography']:
            try:graphics.validate({'font_family':value['typography']['accent_font_family']})
            except (ValueError,TypeError) as error:raise StudioError(str(error)) from None
        # the channel's second and extra fonts, to combine with the main one (user, 26 November 2026); empty: none
        for key in ('second_font_family','extra_font_family'):
            if value['typography'].get(key):
                try:graphics.validate({'font_family':value['typography'][key]})
                except (ValueError,TypeError) as error:raise StudioError(str(error)) from None
        try:graphics.validate(value['typography'])
        except (ValueError,TypeError) as error:raise StudioError(str(error))
    if not isinstance(value.get("generated_image_style", ""), str) or len(value.get("generated_image_style", "")) > 4000:
        raise StudioError("Побажання до зображень мають містити до 4000 символів")
    if not isinstance(value.get("thumbnail_wishes", ""), str) or len(value.get("thumbnail_wishes", "")) > 4000:
        raise StudioError("Побажання до прев’ю мають містити до 4000 символів")
    if not isinstance(value.get("script_wishes", ""), str) or len(value.get("script_wishes", "")) > 30000:
        raise StudioError("Побажання сценаристу мають містити до 30000 символів")
    for flag in ('auto_narration', 'auto_montage', 'auto_opening', 'auto_translation', 'auto_translation_voice', 'auto_export', 'auto_publish', 'auto_stream_upload'):
        if type(value.get(flag, False)) is not bool:
            raise StudioError("Автоматичні дії мають бути увімкнені або вимкнені")
    weights = value.get("weights")
    auto_formats = value.get('weights_auto', [])
    if not isinstance(auto_formats, list) or any(not isinstance(key, str) for key in auto_formats) or len(auto_formats) != len(set(auto_formats)) or any(key not in {'generated_video', 'generated_photo', 'animation', 'razgon_2d', 'text', 'host'} for key in auto_formats):
        raise StudioError('Невірні автоматичні формати кадрів.')
    if not isinstance(weights, dict) or not weights:
        raise StudioError("Задайте частки форматів")
    allowed = {"stock_video", "generated_video", "stock_photo", "generated_photo", "animation", "razgon_2d", "text", "host"}
    if set(weights) - allowed:
        raise StudioError("Невідомий формат у частках")
    if any(type(item) not in (int, float) or not math.isfinite(item) or item < 0 for item in weights.values()):
        raise StudioError("Частки не можуть бути від'ємними")
    if abs(sum(weights.values()) - 100) > 0.001:
        raise StudioError("Сума часток має дорівнювати 100%")
    if weights.get("animation", 0) > store.CODE_ANIMATION_CAP:
        raise StudioError(f"Кодова анімація займає не більше {store.CODE_ANIMATION_CAP}% ролика")
    if not isinstance(value.get("first_clip_format", "auto"), str) or value.get("first_clip_format", "auto") not in allowed | {"auto", "video"}:
        raise StudioError("Невідомий формат початку")
    if type(value.get("first_clip_count", 1)) is not int or not 1 <= value.get("first_clip_count", 1) <= 30:
        raise StudioError("Кількість початкових кадрів має бути від 1 до 30")
    first_host = value.get("heygen_first_frame", {})
    if (not isinstance(first_host, dict) or set(first_host) - {"enabled", "expressiveness", "motion_prompt"}
            or not isinstance(first_host.get("enabled", True), bool)
            or first_host.get("expressiveness", "medium") not in {"low", "medium", "high"}
            or not isinstance(first_host.get("motion_prompt", ""), str) or len(first_host.get("motion_prompt", "")) > 600):
        raise StudioError("Невірні налаштування першого кадру ведучого")
    sequence = value.get("opening_sequence", ["auto"])
    if (not isinstance(sequence, list) or not 1 <= len(sequence) <= 3
            or any(not isinstance(item, str) or item not in allowed | {"auto", "video"} for item in sequence)):
        raise StudioError("Невірний початок ролика: до трьох кадрів, кожен «Авто» або формат каналу")
    closing = value.get("closing_sequence", ["auto"])
    if (not isinstance(closing, list) or not 1 <= len(closing) <= 3
            or any(not isinstance(item, str) or item not in allowed | {"auto", "video"} for item in closing)):
        raise StudioError("Невірний кінець ролика: до трьох кадрів, кожен «Авто» або формат каналу")
    for key, lo, hi in (("first_clip_seconds", 0, 60), ("words_per_minute", 1, 1000)):
        if key in value and (type(value[key]) not in (int, float) or not math.isfinite(value[key]) or not lo <= value[key] <= hi):
            raise StudioError("Невірне значення: " + key)
    for key, lo, hi in (("opening_clip_count", 1, 30), ("opening_seconds", 10, 600), ("short_sentence_words", 1, 15), ("max_sentences_per_scene", 1, 10)):
        if key in value:
            try:
                number = float(value[key])
            except (TypeError, ValueError):
                raise StudioError("Невірне значення: " + key) from None
            if not math.isfinite(number) or not lo <= number <= hi:
                raise StudioError("Невірне значення: " + key)
            if key in {"opening_clip_count", "short_sentence_words", "max_sentences_per_scene"} and number != int(number):
                raise StudioError("Потрібне ціле число: " + key)
    if "video_size" in value and value["video_size"] not in store.VIDEO_SIZES:
        raise StudioError("Невідома роздільність відео")
    if "video_fps" in value and value["video_fps"] not in store.VIDEO_FPS:
        raise StudioError("Невідома частота кадрів")
    if "video_quality" in value and value["video_quality"] not in store.VIDEO_QUALITIES:
        raise StudioError("Невідома якість відео")
    if "host_graphics" in value and not isinstance(value["host_graphics"], bool):
        raise StudioError("Невірне значення: host_graphics")
    if "accents" in value and not isinstance(value["accents"], bool):
        raise StudioError("Невірне значення: accents")
    if "people_style" in value and value["people_style"] not in {"stickman", "real", "real_older"}:
        raise StudioError("Невірне значення: people_style")
    if "opening_clip_types" in value and (not isinstance(value["opening_clip_types"], list) or any(item not in allowed for item in value["opening_clip_types"])):
        raise StudioError("Невірні типи вступних кліпів")
    import channel_branding
    try:
        channel_branding.validate(value)
    except channel_branding.BrandingError as error:
        raise StudioError(str(error)) from None
    return value


def _shown_sound(settings: dict) -> dict:
    """The channel's sound as the settings page shows it: a choice saved with the SFX list before 21 November 2026 reads
    in today's names (sound_settings.normalize), so the page ticks the same sounds the studio uses. The file stays as it is."""
    if not isinstance(settings.get("sound"), dict):
        return settings
    import sound_settings
    try:
        return {**settings, "sound": sound_settings.normalize(settings["sound"])}
    except ValueError:
        return settings


def channel_record(folder: Path) -> dict:
    # The name shown in the Studio can differ from the folder: the folder path is the channel's id, so it never moves.
    settings = store.read_channel_settings(folder, {})
    name = (settings.get("display_name") or "").strip() or folder.name
    icon = store.DATA_ROOT / "channels" / store.channel_id(folder) / "icon.png"
    try:
        icon_url = f"/api/channels/{store.channel_id(folder)}/icon?v={icon.stat().st_mtime_ns}"
    except FileNotFoundError:
        icon_url = None
    import channel_hero
    return {"hero_reference": channel_hero.info(store.channel_id(folder)), "icon_url": icon_url, "id": store.channel_id(folder), "name": unicodedata.normalize("NFC", name), "folder_name": unicodedata.normalize("NFC", folder.name),
            "path": str(folder), "settings": store._shown_sound(settings)}


def channel_director_model(project: dict) -> str:
    try:
        settings = store.read_channel_settings(store.get_channel_folder(project["channel_id"], include_disabled=True), {})
    except (StudioError, KeyError):
        return store.DEFAULT_DIRECTOR_MODEL
    value = settings.get("director_model", store.DEFAULT_DIRECTOR_MODEL)
    return value if isinstance(value, str) and value in store.DIRECTOR_MODELS else store.DEFAULT_DIRECTOR_MODEL


def channel_effort(project: dict) -> str:
    try:
        settings = store.read_channel_settings(store.get_channel_folder(project["channel_id"], include_disabled=True), {})
    except (StudioError, KeyError):
        return "high"
    value = settings.get("claude_effort", "high")
    return value if isinstance(value, str) and value in {"low", "medium", "high", "xhigh"} else "high"


def list_channels() -> list[dict]:
    channels = [store.channel_record(folder) for folder in store.channel_folders()]
    saved = store.read_json(store.DATA_ROOT / "channel-order.json", [])
    order = {cid: index for index, cid in enumerate(saved) if isinstance(cid, str)} if isinstance(saved, list) else {}
    return sorted(channels, key=lambda channel: order.get(channel["id"], len(order)))


def reorder_channels(ids) -> list[dict]:
    if not isinstance(ids, list) or not all(isinstance(cid, str) for cid in ids) or len(set(ids)) != len(ids):
        raise StudioError("Передайте список каналів без повторів")
    with store.LOCK:
        channels = store.list_channels()
        if set(ids) != {channel["id"] for channel in channels}:
            raise StudioError("Список каналів змінився. Оновіть сторінку та спробуйте ще раз", 409)
        store.atomic_json(store.DATA_ROOT / "channel-order.json", ids)
        return store.list_channels()


def add_channel(folder: Path, copy_from: str | None = None) -> dict:
    store.require_youtube_root()
    folder = folder.expanduser().resolve()
    if folder.parent != store.YOUTUBE_ROOT.resolve() or not folder.is_dir():
        raise StudioError("Оберіть папку каналу всередині налаштованої папки YouTube")
    config = store.channel_settings_path(folder)
    with store.LOCK:
        if (folder / store.PLAN_CONFIG).exists():
            import technical_files
            technical_files.migrate_channel(folder)
        if not config.exists():
            # only a channel the author chose is copied; otherwise the new channel starts clean (user, 19 November 2026:
            # «я створив канал, і одразу підтягнулися всі побажання… з чистих»)
            template = store.read_channel_settings(store.get_channel_folder(copy_from), None) if copy_from else None
            if not template:
                template = {"short_sentence_words": 5, "max_sentences_per_scene": 4, "words_per_minute": 145, "opening_seconds": 90, "opening_clip_count": 6, "opening_clip_types": ["stock_video"] * 6, "weights": {"stock_video": 10, "stock_photo": 45, "generated_photo": 35, "animation": 10}}
            store.atomic_json(config, template)
        disabled = store.disabled_ids()
        disabled.discard(store.channel_id(folder))
        store.atomic_json(store.DISABLED_PATH, sorted(disabled))
    return store.channel_record(folder)


def create_channel(name: str, copy_from: str | None = None) -> dict:
    store.require_youtube_root()
    name = store.validated_name(name)
    folder = store.YOUTUBE_ROOT / name
    if folder.exists():
        if not folder.is_dir() or not store.has_channel_settings(folder):
            raise StudioError("Папка з такою назвою вже існує. Виберіть іншу назву")
        return store.add_channel(folder, copy_from)
    folder.mkdir(parents=False)
    return store.add_channel(folder, copy_from)


def disable_channel(cid: str) -> None:
    folder = store.get_channel_folder(cid)
    with store.LOCK:
        disabled = store.disabled_ids()
        disabled.add(store.channel_id(folder))
        store.atomic_json(store.DISABLED_PATH, sorted(disabled))


def update_channel_settings(cid: str, patch: dict) -> dict:
    folder = store.get_channel_folder(cid)
    current = store.read_channel_settings(folder, {})
    if not isinstance(patch, dict):
        raise StudioError("Налаштування мають бути об'єктом")
    next_value = copy.deepcopy(current)
    next_value.update(patch)
    if "typography" in patch and isinstance(next_value['typography'], dict) and next_value['typography'].get('unified') is True:
        family = next_value['typography'].get('font_family')
        if not isinstance(family, str) or family not in font_catalog.FONT_FAMILIES:
            raise StudioError("Невідомий шрифт каналу")
        next_value['typography'] = {**next_value['typography'], 'accent_font_family': family}
        next_value['animation'] = {**(next_value.get('animation') or {}), 'title_font': family}
    if 'sound' in patch:
        import sound_settings
        try: next_value['sound'] = sound_settings.merge(current.get('sound'), patch['sound'])
        except ValueError as error: raise StudioError(str(error)) from None
    if "weights" in patch:
        next_value["weights"] = patch["weights"]
    store.validate_settings(next_value)
    if "opening_clip_count" in patch:
        existing_types = list(next_value.get("opening_clip_types") or [])
        count = int(next_value["opening_clip_count"])
        next_value["opening_clip_types"] = (existing_types + ["stock_video"] * count)[:count]
    store.validate_settings(next_value)
    with store.LOCK:
        import technical_files
        technical_files.migrate_channel(folder)
        store.atomic_json(store.channel_settings_path(folder), next_value)
        if next_value.get("channel_kind") != current.get("channel_kind"):
            store.follow_channel_kind(cid, next_value.get("channel_kind"))
    return store.channel_record(folder)


def follow_channel_kind(cid: str, kind) -> list[str]:
    """A project keeps the kind its channel had when it was made, so a finished film never changes under the author. An
    episode with no frame plan and no frame work yet follows the channel's new kind (user, 17 November 2026: Karl's
    channel became animated, and the Venus episode made just before still came out as a photo film). Returns their ids."""
    target = "animated" if kind == "animated" else "regular"
    moved = []
    if not store.PROJECTS_ROOT.is_dir():
        return moved
    with store.LOCK:
        for folder in store.PROJECTS_ROOT.iterdir():
            project = store.read_json(folder / "project.json", None)
            if not isinstance(project, dict) or project.get("channel_id") != cid or project.get("project_kind") == target:
                continue
            try:
                plan_path = store.project_plan_file(project)
                plan = store.cached_plan(plan_path)[0] if plan_path else None
            except (OSError, StudioError, ValueError):
                continue   # unreadable plan: leave the project as it is
            if project.get("production_request") or (isinstance(plan, dict) and plan.get("frames")):
                continue
            project["project_kind"] = target
            store.atomic_json(folder / "project.json", project)
            moved.append(project["id"])
    return moved
