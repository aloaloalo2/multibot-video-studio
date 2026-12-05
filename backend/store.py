"""Persistent, non-destructive local project model for VideoKey Studio."""

from __future__ import annotations

import bisect
import copy
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import uuid
from pathlib import Path

import display_text
import font_catalog
import graphics
import joins
import number_text
import planner
import typography
import word_blacklist
import workspace_paths

# Some names here are not used in this file: the modules split out of store reach them as store.X, so tests that patch
# store.X patch them too.
from studio_errors import StudioError, UKRAINIAN  # noqa: F401
from storage_io import atomic_json, atomic_text, read_json, read_snapshot  # noqa: F401
from timeline_model import (  # noqa: F401
    apply_group_action, clip_by_id, finite_float, keep_overlays_on_top, layer_by_id, recompute_timeline,
    recompute_universal_duration, reconcile_scene_groups, scene_by_id, validated_keyframes, validated_preset,
    validated_text_layout,
)


YOUTUBE_ROOT = workspace_paths.youtube_root()
YOUTUBE_ROOT_CHOSEN = workspace_paths.chosen_youtube_root() is not None


def youtube_root_chosen() -> bool:
    """The author chose the folder of videos (or the studio works in another one than its default)."""
    return YOUTUBE_ROOT_CHOSEN or YOUTUBE_ROOT != workspace_paths.DEFAULT_YOUTUBE_ROOT


def razgon_link(project: dict) -> dict | None:
    """Read the authoritative Studio animation link, with legacy episode fallback for migration."""
    episode = Path(project.get("episode_path") or "")
    try:
        kept = project_dir(project["id"]) / "razgon-link.json"
    except (StudioError, KeyError):
        kept = None
    link = read_json(kept, None) if kept is not None else None
    if not isinstance(link, dict) or not link.get("project"):
        link = read_json(episode / "razgon.json", None) if project.get("episode_path") else None
    if isinstance(link, dict) and link.get("project"):
        if kept is not None and read_json(kept, None) != link:
            try:
                atomic_json(kept, link)
            except OSError:
                pass
    else:
        link = read_json(kept, None) if kept is not None else None
        if not isinstance(link, dict) or not link.get("project"):
            link = find_razgon_project(project.get("id"))
            if not link:
                return None
            if kept is not None:
                try:
                    atomic_json(kept, link)
                except OSError:
                    pass
    old, home = str(YOUTUBE_ROOT / "What If" / "razgon-2d-studio"), str(APP_ROOT / "razgon-2d-studio")
    if not Path(link.get("razgon_root") or "").is_dir() and Path(home).is_dir():
        link = {key: home + value[len(old):] if isinstance(value, str) and value.startswith(old) else value for key, value in link.items()}
    return link


_FOUND_RAZGON: dict[str, tuple[float, dict | None]] = {}


def find_razgon_project(pid: str | None) -> dict | None:
    """The Razgon project made for this studio project, found by the studio's id its story/studio_frames.json holds:
    an episode deleted before the studio kept its link still finds its animation."""
    if not pid:
        return None
    seen = _FOUND_RAZGON.get(pid)
    if seen and time.time() - seen[0] < 300:   # the list reads every project often: one search per 5 minutes a project
        return seen[1]
    found = None
    for root in (APP_ROOT / "razgon-2d-studio", YOUTUBE_ROOT / "What If" / "razgon-2d-studio"):
        for frames in root.glob("projects/*/story/studio_frames.json"):
            data = read_json(frames, None)
            if isinstance(data, dict) and data.get("project_id") == pid:
                found = {"razgon_root": str(root), "project": str(frames.parents[1])}
                break
        if found:
            break
    _FOUND_RAZGON[pid] = (time.time(), found)
    return found


def razgon_voice(project: dict, aid: str) -> Path | None:
    """The voice of an animated episode as its Razgon project keeps it (input/…, config.json's voiceover), when the
    asset is that voice: the studio's copy for an episode whose folder is gone."""
    link = razgon_link(project)
    if not link:
        return None
    razgon = Path(link["project"])
    frames = read_json(razgon / "story" / "studio_frames.json", None)
    config = read_json(razgon / "config.json", None)
    if not isinstance(config, dict) or not config.get("voiceover"):
        return None
    voice = razgon / config["voiceover"]
    if not voice.is_file():
        return None
    # the voice by its id (the bridge's record), the plan's voice, or the sound clip that runs the whole film from its
    # start: a copy put on the timeline under another id is the same voice (user, 2 November 2026: «озвучка пропала»)
    if isinstance(frames, dict) and frames.get("voice_asset_id") == aid:
        return voice
    try:
        plan_voice = (((load_project_narration(project["id"]) or {}).get("timing") or {}).get("audio") or {}).get("asset_id")
    except (StudioError, OSError, ValueError, KeyError):
        plan_voice = None
    if plan_voice == aid:
        return voice
    film = float(project.get("duration") or 0) or float((frames or {}).get("duration") or 0)
    for track in project.get("tracks", []):
        for clip in track.get("clips", []):
            if (clip.get("asset_id") == aid and clip.get("kind") == "audio" and float(clip.get("start") or 0) < 0.5
                    and film and float(clip.get("duration") or 0) >= 0.9 * film
                    and (clip.get("title") or "").strip().lower() in {"озвучка", "voiceover", "narration"}):
                return voice
    return None


def razgon_rel() -> str:
    """The Razgon working copy as a path from YOUTUBE, for the agents' briefs: in the studio's folder since 1 November
    2026 (tools/razgon_sync.move_home), in What If before the move."""
    home, old = APP_ROOT / "razgon-2d-studio", YOUTUBE_ROOT / "What If" / "razgon-2d-studio"
    place = old if (old / "render.mjs").is_file() and not (home / "render.mjs").is_file() else home
    return place.relative_to(YOUTUBE_ROOT).as_posix() if YOUTUBE_ROOT in place.parents else str(place)
APP_ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = workspace_paths.data_root()   # ~/Library/Application Support/VideoKey Studio/Data (workspace_paths.py)
PROJECTS_ROOT = DATA_ROOT / "projects"
# the longest film: 12 hours, YouTube's own limit for an upload (user, 29 November 2026: a 24/7 fireplace of 11:53;
# it was 10 hours)
MAX_SECONDS = 43200
DISABLED_PATH = DATA_ROOT / "disabled_channels.json"
GLOBAL_SETTINGS_PATH = DATA_ROOT / "settings.json"
# A channel's video format (its settings, «Формат відео»): the size and frame rate every new episode gets, and the
# quality the export window starts from. The bitrates grow with the picture: 2 Mbit/s suits Full HD, not 4K.
VIDEO_SIZES = {"1280x720": "HD", "1920x1080": "Full HD", "2560x1440": "2K", "3840x2160": "4K"}
VIDEO_FPS = (24, 25, 30, 50, 60)
VIDEO_QUALITIES = ("standard", "high", "max")
# «Висока» unless a channel chose otherwise (26 November 2026, «щоб експорт в мене був золотий»): at «Стандартна»,
# 2 Mbit/s for Full HD, the host frames came out at 38.7 dB on average and 27.4 dB at worst against a 40 Mbit/s
# render, at 8 Mbit/s 42.7 and 30.9; the dark animation scenes take less than the target either way.
# a channel that chose nothing: Full HD at 25 frames a second (user, 1 November 2026)
DEFAULT_VIDEO_SIZE, DEFAULT_VIDEO_FPS, DEFAULT_VIDEO_QUALITY = "1920x1080", 25, "high"
VIDEO_BITRATES = {"1280x720": (1_000_000, 4_000_000, 6_000_000), "1920x1080": (2_000_000, 8_000_000, 12_000_000),
                  "2560x1440": (4_000_000, 14_000_000, 20_000_000), "3840x2160": (8_000_000, 32_000_000, 48_000_000)}


def video_bitrates(width: int, height: int, fps: int) -> tuple[int, int, int]:
    """The export window's three bitrates for this picture: by its size (the nearest of VIDEO_SIZES by pixels), half as
    much again at 50 or 60 frames a second."""
    pixels = width * height
    size = min(VIDEO_SIZES, key=lambda key: abs(int(key.split("x")[0]) * int(key.split("x")[1]) - pixels))
    factor = 1.5 if fps > 30 else 1
    return tuple(int(rate * factor) for rate in VIDEO_BITRATES[size])


GLOBAL_DEFAULTS = {"export_subfolder": "", "word_blacklist": [], "publish_runway": True}
PLAN_CONFIG = "video-plan.json"
MEDIA_EXTENSIONS = {".mp4": "video", ".mov": "video", ".webm": "video", ".mkv": "video", ".m4v": "video", ".jpg": "image", ".jpeg": "image", ".png": "image", ".webp": "image", ".bmp": "image", ".tif": "image", ".tiff": "image", ".wav": "audio", ".aiff": "audio", ".aif": "audio", ".mp3": "audio", ".m4a": "audio", ".aac": "audio", ".flac": "audio", ".ogg": "audio", ".opus": "audio"}
LOCK = threading.RLock()
_DURATION_CACHE = {}
_AUDIO_HASH_CACHE = {}


def global_settings() -> dict:
    saved = read_json(GLOBAL_SETTINGS_PATH, {})
    # only today's keys: a size and frame rate saved by an older studio now live in each channel's settings
    values = {key: saved.get(key, value) for key, value in GLOBAL_DEFAULTS.items()} if isinstance(saved, dict) else dict(GLOBAL_DEFAULTS)
    chosen = youtube_root_chosen()
    return {**values, 'youtube_root': str(YOUTUBE_ROOT) if chosen else '', 'youtube_root_chosen': chosen}


def require_youtube_root() -> None:
    """A new channel or episode waits for the author's folder of videos (user, 5 December 2026: «він не зможе створити
    проект, поки не вибере папку в настройках, куди будуть проекти всі зберігатися»)."""
    if not youtube_root_chosen():
        raise StudioError("Спершу виберіть папку для роликів: Налаштування → Папка YouTube", 409)


def validated_youtube_root(value) -> Path:
    if not isinstance(value, str) or not value.strip() or '\x00' in value:
        raise StudioError('Укажіть папку YouTube')
    try:
        folder = Path(value.strip()).expanduser()
        if not folder.is_absolute():
            raise StudioError('Укажіть повний шлях до папки YouTube')
        folder = folder.resolve(strict=True)
        if not folder.is_dir():
            raise StudioError('Оберіть папку YouTube')
        if under(folder, APP_ROOT) or under(folder, DATA_ROOT) or has_channel_settings(folder):
            raise StudioError('Оберіть спільну папку з каналами')
        if not os.access(folder, os.R_OK | os.W_OK | os.X_OK):
            raise StudioError('Немає доступу до читання та запису в цю папку')
        next(folder.iterdir(), None)
    except (OSError, RuntimeError, ValueError):
        raise StudioError('Папка недоступна. Перевірте шлях і підключення диска') from None
    return folder


def app_rel() -> str:
    return workspace_paths.app_relative_to(YOUTUBE_ROOT)


def update_global_settings(patch: dict) -> dict:
    global YOUTUBE_ROOT, YOUTUBE_ROOT_CHOSEN
    if not isinstance(patch, dict) or set(patch) - (set(GLOBAL_DEFAULTS) | {'youtube_root'}):
        raise StudioError("Невідоме загальне налаштування")
    with LOCK:
        settings = {**global_settings(), **patch}
        settings.pop('youtube_root_chosen', None)
        try:
            settings['word_blacklist']=word_blacklist.normalize(settings['word_blacklist'])
        except ValueError as error:
            raise StudioError(str(error)) from None
        settings['publish_runway'] = settings.get('publish_runway') is not False
        subfolder = settings["export_subfolder"]
        if not isinstance(subfolder, str) or len(subfolder) > 80 or subfolder in {".", ".."} or any(ch in subfolder for ch in "/\\\x00") or subfolder != subfolder.strip():
            raise StudioError("Папка експорту має бути однією назвою без роздільників")
        root = validated_youtube_root(settings['youtube_root']) if 'youtube_root' in patch else YOUTUBE_ROOT
        # the folder is written only once the author chose it: another setting saved before that keeps it unchosen
        if 'youtube_root' in patch or youtube_root_chosen():
            settings['youtube_root'] = str(root)
        else:
            settings.pop('youtube_root', None)
        atomic_json(GLOBAL_SETTINGS_PATH, settings)
        YOUTUBE_ROOT = root
        YOUTUBE_ROOT_CHOSEN = YOUTUBE_ROOT_CHOSEN or 'youtube_root' in patch
    return global_settings()


def project_dir(pid: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{24}", pid):
        raise StudioError("Проєкт не знайдено", 404)
    folder = PROJECTS_ROOT / pid
    if not folder.is_dir():
        raise StudioError("Проєкт не знайдено", 404)
    return folder


def project_path(pid: str) -> Path:
    return project_dir(pid) / "project.json"


def project_created_at(project: dict, folder: Path) -> int:
    value = project.get("created_at")
    if type(value) in (int, float) and math.isfinite(value) and value > 0:
        return round(value * 1000 if value < 1e11 else value)
    stat = folder.stat()
    return round(getattr(stat, "st_birthtime", stat.st_mtime) * 1000)


def _file_key(stat) -> tuple:
    return (stat.st_mtime_ns, stat.st_size, stat.st_ino)


def _video_stamp(project: dict) -> tuple:
    """What joins.anchor reads besides the project: the length of each video a clip plays (joins._video_spare)."""
    paths = {asset.get("id"): asset.get("path") for asset in project.get("assets", []) if isinstance(asset, dict)}
    stamps = set()
    for track in project.get("tracks", []):
        for clip in track.get("clips", []):
            path = paths.get(clip.get("asset_id")) if clip.get("kind") == "video" else None
            if path:
                try:
                    stamps.add((path, *_file_key(os.stat(path))[:2]))
                except OSError:
                    stamps.add((path, None, None))
    return tuple(sorted(stamps, key=str))


# The transitions' leads of the last read of each project (joins.anchor: 0.3 s on a film of 500 clips and 100 seams,
# asked by every read of the project). A lead depends only on the file, the channel logo bound into it and the videos'
# lengths, so the same version of the three gets the same leads back.
_ANCHORS: dict[str, tuple[tuple, list]] = {}


def _anchor_key(file_key: tuple, project: dict) -> tuple:
    return (file_key, project.get("branding_version"), _video_stamp(project))


def _remember_anchors(pid: str, key: tuple, project: dict) -> None:
    _ANCHORS[pid] = (key, [(join.get("lead"), join.get("anchor")) for join in project.get("join_transitions", [])])


def load_project(pid: str) -> dict:
    path = project_path(pid)
    try:
        file_key = _file_key(path.stat())
    except OSError:
        file_key = None
    data = read_json(path)
    if not isinstance(data, dict):
        raise StudioError("Пошкоджено файл проєкту", 500)
    if data.get("deleted_at"):
        raise StudioError("Проєкт видалено зі списку", 404)
    data["created_at"] = project_created_at(data, path.parent)
    import logo_layer, joins
    project = logo_layer.bind(upgrade_legacy_project(data))
    if file_key is None or not project.get("join_transitions"):
        return joins.anchor(project)
    key = _anchor_key(file_key, project)
    hit = _ANCHORS.get(pid)
    leads = hit[1] if hit and hit[0] == key else None
    if leads is None or len(leads) != len(project.get("join_transitions", [])):
        joins.anchor(project)
        _remember_anchors(pid, key, project)
        return project
    for join, (lead, end) in zip(project["join_transitions"], leads):
        join["lead"] = lead
        if end is None:
            join.pop("anchor", None)
        else:
            join["anchor"] = end
    return project


def item_layers(project: dict) -> dict:
    if project.get("layer_mode") == "item":
        return project
    previous = copy.deepcopy(project.get("tracks", []))
    tracks = []
    for old in previous:
        for index, clip in enumerate(old.get("clips", [])):
            tracks.append({**old, "id": old["id"] if index == 0 else old["id"] + "-" + clip["id"], "name": clip.get("title") or f"Шар {len(tracks) + 1}", "type": "universal", "z_index": len(tracks), "clips": [clip]})
    if not tracks:
        tracks = [{"id": "layer-1", "name": "Шар 1", "type": "universal", "z_index": 0, "clips": []}]
    project["previous_layer_layout"] = previous
    project["tracks"] = tracks
    project["layer_mode"] = "item"
    return project


def upgrade_legacy_project(project: dict) -> dict:
    if project.get("schema_version") == 2:
        return item_layers(project)
    previous_scenes = copy.deepcopy(project.get("scenes", []))
    previous_tracks = copy.deepcopy(project.get("tracks", []))
    visual = {"id": "legacy-visual", "name": "Відео", "type": "universal", "z_index": 0, "clips": []}
    for scene in previous_scenes:
        kind = scene.get("type", "image")
        clip = {"id": scene.get("id") or uuid.uuid4().hex[:12], "kind": "animation" if kind == "color" else kind, "start": scene.get("start", 0), "duration": scene.get("duration", 5), "trim_start": scene.get("trim_start", 0), "volume": scene.get("volume", 1), "title": scene.get("title", "Кадр"), "asset_id": scene.get("asset_id"), "text": scene.get("text", scene.get("title", "")) if kind == "text" else "", "transition": scene.get("transition", {"type": "cut", "duration": 0}), "x": .5, "y": .5, "width": 1, "height": 1, "scale": 1, "opacity": 1, "keyframes": scene.get("keyframes", []), "content_type": "shape" if kind == "color" else None, "color": scene.get("color", "#101114")}
        visual["clips"].append(clip)
    universal_tracks = [visual]
    for old in previous_tracks:
        clips = []
        for clip in old.get("clips", []):
            kind = "text" if old.get("type") == "text" else "audio"
            clips.append({"id": clip.get("id") or uuid.uuid4().hex[:12], "kind": kind, "start": clip.get("start", 0), "duration": clip.get("duration", 1), "trim_start": clip.get("trim_start", 0), "volume": clip.get("volume", 1), "title": clip.get("text", old.get("name", "Кліп")), "asset_id": clip.get("asset_id"), "text": clip.get("text", ""), "audio_role": old.get("type", "audio"), "transition": {"type": "cut", "duration": 0}, "x": .5, "y": .5, "width": 1, "height": 1, "scale": 1, "opacity": 1, "keyframes": []})
        if clips:
            universal_tracks.append({"id": "legacy-" + str(old.get("id", len(universal_tracks))), "name": old.get("name", "Шар"), "type": "universal", "z_index": len(universal_tracks), "clips": clips})
    project["legacy_backup"] = {"scenes": previous_scenes, "tracks": previous_tracks}
    project["schema_version"] = 2
    project["scenes"] = []
    project["tracks"] = universal_tracks
    recompute_universal_duration(project)
    return item_layers(project)


def save_project(project: dict) -> tuple | None:
    """Write project.json; returns the written file's key (mtime, size, inode), taken from the new file before it
    replaces the old one, so a cache keyed on it can never describe somebody else's write."""
    path = project_path(project["id"])
    if "created_at" not in project:
        project["created_at"] = project_created_at(read_json(path, {}), path.parent)
    # compact: indent=2 makes json use its pure-Python encoder, 0.1-0.3 s for a film of 500 clips against 7 ms
    text = json.dumps(project, ensure_ascii=False, separators=(",", ":"))
    tmp = path.with_name(path.name + ".tmp-" + uuid.uuid4().hex)
    try:
        tmp.write_text(text, encoding="utf-8")
        key = _file_key(tmp.stat())
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            tmp.unlink()
    return key


def owned_razgon_project(project: dict) -> Path | None:
    """The Razgon animation folder made for this studio project only: its story/studio_frames.json names this project's id.
    It goes with the project (user, 17 November 2026: «я видаляю проект з студії, а його файли лишаються… вони ж мають
    видалятися»); a folder that names another project, or none, is never touched."""
    try:
        link = razgon_link(project) or {}
    except (OSError, StudioError):
        return None
    folder = Path(link.get("project") or "")
    if not link.get("project") or folder.parent.name != "projects" or not folder.is_dir():
        return None
    owner = read_json(folder / "story" / "studio_frames.json", None)
    return folder if isinstance(owner, dict) and owner.get("project_id") == project.get("id") else None


def project_bytes(pid: str) -> int:
    """What deleting the project frees: its files in the studio, without hard links that the episode folder still holds,
    the episode's VideoKey folder and the project's own Razgon animation, which go with it."""
    project = read_json(project_path(pid), {}) or {}
    project.setdefault("id", pid)
    razgon = owned_razgon_project(project)
    roots = [project_dir(pid)] + ([Path(project["episode_path"]) / EPISODE_STORE] if project.get("episode_path") else []) + ([razgon] if razgon else [])
    return sum(stat.st_size for root in roots if root.is_dir() for item in root.rglob("*")
               if not item.is_symlink() and item.is_file() and (stat := item.stat()).st_nlink == 1)


def delete_project(pid: str) -> int:
    """Delete the project from the studio's disk: its folder with the montage, imported media, renders, history and
    thumbnail (user, 31 October 2026: «щоб вона видаляла проект з диску саме в студії»). The episode folder in the
    channel stays as it is. Returns the bytes freed."""
    with LOCK:
        project = read_json(project_path(pid), {}) or {}
        project.setdefault("id", pid)
        freed = project_bytes(pid)
        razgon = owned_razgon_project(project)   # found before the project's folder (and its link) goes
        shutil.rmtree(project_dir(pid))
        if razgon:
            shutil.rmtree(razgon, ignore_errors=True)
            _FOUND_RAZGON.pop(pid, None)
        # the episode's VideoKey folder holds what the studio brought in for it: it goes with the project, the author's
        # own files in the episode folder stay
        store = Path(project["episode_path"]) / EPISODE_STORE if project.get("episode_path") else None
        if store and store.is_dir():
            shutil.rmtree(store, ignore_errors=True)
    return freed


def restore_hidden_projects() -> list[str]:
    """A project stays in the studio when its episode folder is deleted (user, 1 November 2026: «якщо я видаляю з
    YouTube папку… в студії вона хай залишається… там є код, прев'ю, заголовок»). An earlier version hid such projects
    and marked them `episode_gone_at` to delete them later; this takes every mark off, at each start. Returns their ids."""
    restored = []
    if not PROJECTS_ROOT.is_dir():
        return restored
    for folder in PROJECTS_ROOT.iterdir():
        path = folder / "project.json"
        if not path.is_file():
            continue
        with LOCK:
            project = read_json(path, None)
            if isinstance(project, dict) and project.pop("episode_gone_at", None) is not None:
                save_project(project)
                restored.append(folder.name)
    return restored


def restore_project(pid: str) -> dict:
    with LOCK:
        project = read_json(project_path(pid))
        if not isinstance(project, dict):
            raise StudioError("Пошкоджено файл проєкту", 500)
        if project.pop("deleted_at", None):
            project["revision"] = project.get("revision", 0) + 1
            save_project(project)
        return upgrade_legacy_project(project)


def project_cover_asset(project: dict) -> str | None:
    """Choose montage media without probing files or starting a render."""
    assets = {asset["id"]: asset for asset in project.get("assets", [])}
    scene_ids = {ident for group in project.get("scene_groups", []) if group.get("role", "scene") == "scene" for ident in group.get("clip_ids", [])}
    candidates = [clip for layer in project.get("tracks", []) for clip in layer.get("clips", [])
                  if clip.get("kind") in {"video", "image"} and assets.get(clip.get("asset_id"), {}).get("kind") in {"video", "image"}]
    scene_media = [clip for clip in candidates if clip["id"] in scene_ids]
    if scene_media:
        candidates = scene_media
    if not candidates:
        return None
    return min(candidates, key=lambda clip: float(clip.get("start", 0)))["asset_id"]


def picture_count(project: dict) -> int:
    """Made frames: pictures on the timeline apart from the channel's logo and plate, or for a Razgon episode the frames
    drawn as code that only the export renders (the thumbnail needs a few)."""
    pictures = sum(clip.get("kind") in {"video", "image"} and not re.search("Логотип|Плашка", clip.get("title") or "")
                   for track in project.get("tracks", []) for clip in track.get("clips", []))
    if not razgon_link(project):
        return pictures
    import frame_progress   # it reads the project through this module
    return max(pictures, len(frame_progress.drawn(project["id"], project)))


def film_clips(project: dict) -> list[dict]:
    """Clips that are frames of the film itself: anything but sound, the channel's logo and plate (groups with the role
    «overlay» and clips titled «Логотип» or «Плашка»). The montage opens with the first of them (frontend editorUnlocked)."""
    overlay = {cid for group in project.get("scene_groups", []) if group.get("role") == "overlay" for cid in group.get("clip_ids", [])}
    return [clip for track in project.get("tracks", []) for clip in track.get("clips", [])
            if clip.get("kind") != "audio" and clip.get("id") not in overlay and not re.search("Логотип|Плашка", clip.get("title") or "")]


def channel_animated(channel: Path) -> bool:
    return (read_channel_settings(channel, {}) or {}).get("channel_kind") == "animated"


def project_plan_mode(project: dict) -> str:
    """A project's own choice, with its saved creation settings for legacy projects."""
    mode = project.get('plan_mode', (project.get('settings') or {}).get('plan_mode', 'director'))
    return 'direct' if mode == 'direct' else 'director'


def project_animated(project: dict) -> bool:
    if project.get('project_kind') in {'regular', 'animated'}:
        return project['project_kind'] == 'animated'
    try:
        return channel_animated(get_channel_folder(project["channel_id"], include_disabled=True))
    except (StudioError, KeyError):
        return False


def made_frames(project: dict, plan: dict | None) -> list[int]:
    """Numbers of the plan's frames that are made. An animated film's frame is made once its scene is written
    (frame_progress.py); another channel's frame once a clip of the film covers its middle, a Razgon code block
    counting only when its scene is written too."""
    frames = (plan or {}).get("frames") or []
    if project_animated(project):
        import frame_progress   # it reads the project through this module
        return sorted(set(frame_progress.drawn(project["id"], project)))
    # clips sorted by start with the furthest end so far: a frame looks only at the clips that can cover its middle
    # (a film of 500 frames and 3000 clips was 70 ms a project on every read of the list)
    clips = sorted((clip for clip in film_clips(project) if not clip.get("frame_background")),
                   key=lambda clip: float(clip["start"]))
    starts = [float(clip["start"]) for clip in clips]
    reach, furthest = [], float("-inf")
    for clip in clips:
        furthest = max(furthest, float(clip["start"]) + float(clip["duration"]))
        reach.append(furthest)
    drawn = None
    made = []
    for index, frame in enumerate(frames):
        middle = (float(frame["start"]) + float(frame["end"])) / 2
        number = int(frame.get("number") or index + 1)
        at = bisect.bisect_right(starts, middle) - 1
        while at >= 0 and reach[at] > middle:
            clip = clips[at]
            at -= 1
            if not middle < float(clip["start"]) + float(clip["duration"]):
                continue
            if clip.get("kind") == "animation" and re.fullmatch(r"Razgon · кадр \d{3}", clip.get("title") or ""):
                if drawn is None:
                    import frame_progress
                    drawn = set(frame_progress.drawn(project["id"], project))
                if number not in drawn:
                    continue
            made.append(number)
            break
    return made


def listed_plan(project: dict) -> dict | None:
    """The project's plan for reading only, from the plan cache, without parsing project.json again."""
    path = project_plan_file(project)
    return cached_plan(path, private=False)[0] if path else None


def production_state(project: dict) -> dict | None:
    """The production request as the project list shows it: its state and how many of the asked frames are made."""
    request = project.get("production_request") or {}
    # Listing is read-only. A helper process has no copy of the server's ACTIVE set;
    # it must never turn a live agent into a failed job. Startup/server job checks settle interruptions.
    if not request.get("status"):
        return None
    state = {"status": request["status"], "frames": int(request.get("frames") or 0), "first": int(request.get("first") or 1),
             "limit": bool(request.get("limit")), "paused": bool(request.get("paused"))}
    state['finished_at']=request.get('finished_at')
    if request.get('stage'):state['stage']=request['stage']   # «kit»: the card reads «Підготовка»
    if request.get('error'):state['error']=str(request['error'])[:600]
    import production
    if project.get('id') in production.ACTIVE and not (request.get('paused') or request.get('limit')):
        state['status']='in_progress'
    if request.get('quality'):
        state['quality'] = {'passed': request['quality'].get('passed')}
    if request["status"] in {"requested", "in_progress", "failed"}:
        try:
            plan = listed_plan(project)
        except (StudioError, OSError, ValueError):
            plan = None
        # every made frame of the asked ones, earlier runs too: the card reads «86 з 107» for the whole film (user,
        # 4 November 2026: «краще залишити 107… всі кадри, які зроблені»), not «64 з 85» counted from the first gap
        state["made"] = sum(1 for number in made_frames(project, plan) if 1 <= number <= state["frames"])
    return state


def same_path(a, b) -> bool:
    """Two paths to the same place, whatever Unicode form their Cyrillic letters take (macOS keeps some names in NFD)."""
    norm = lambda p: unicodedata.normalize("NFC", str(Path(p).resolve()))
    return norm(a) == norm(b)


def project_for_episode(cid: str, episode) -> dict | None:
    """The live project of this channel kept in this episode folder. Reads only each project.json, not the list rows
    (covers, progress, plans), so it is cheap enough to run under LOCK."""
    if not PROJECTS_ROOT.is_dir():
        return None
    for folder in PROJECTS_ROOT.iterdir():
        try:
            item = read_json(folder / "project.json")
        except (OSError, ValueError, StudioError):
            continue
        if isinstance(item, dict) and not item.get("deleted_at") and item.get("channel_id") == cid and item.get("episode_path") \
                and same_path(item["episode_path"], episode):
            return item
    return None


_LISTED: dict[str, tuple[tuple, dict]] = {}


def listed_project(path: Path) -> dict:
    """A project.json as the list reads it, parsed and upgraded once per version of the file: the channel page asks for
    the list every few seconds while an agent works, and a long episode's file is megabytes of timeline."""
    stat = path.stat()
    key = (stat.st_mtime_ns, stat.st_size)
    cached = _LISTED.get(str(path))
    if cached and cached[0] == key:
        return cached[1]
    item = upgrade_legacy_project(read_json(path))
    _LISTED[str(path)] = (key, item)
    return item


_LISTED_ROWS: dict = {}


def _listed_row(path: Path, item: dict) -> dict:
    """What a card shows that depends on the timeline alone, counted once per version of project.json: the list walked
    every clip of every film for its cover, its clip count and its pictures on each read, every few seconds (user,
    2 December 2026: «швидкість… щоб студія… жерла дуже мало ресурсів»). The pictures of a Razgon film also count the
    frames drawn as code, which change while its agent works without touching project.json: those stay counted live
    (None here) until the run is over."""
    cached = _LISTED_ROWS.get(str(path))
    if cached and cached[0] is item:
        return cached[1]
    running = (item.get("production_request") or {}).get("status") in {"requested", "in_progress", "failed"}
    row = {"cover": project_cover_asset(item), "scene_count": sum(len(track.get("clips", [])) for track in item.get("tracks", [])),
           "pictures": None if running and razgon_link(item) else picture_count(item)}
    _LISTED_ROWS[str(path)] = (item, row)
    return row


def list_projects(cid: str | None = None) -> list[dict]:
    if cid is not None:
        get_channel_folder(cid, include_disabled=True)
    if not PROJECTS_ROOT.is_dir():
        return []
    result = []
    for folder in PROJECTS_ROOT.iterdir():
        path = folder / "project.json"
        if not path.is_file():
            continue
        try:
            item = listed_project(path)
            if not item.get("deleted_at") and (cid is None or item.get("channel_id") == cid):
                row = _listed_row(path, item)
                cover_asset_id = row["cover"]
                result.append({"id": item["id"], "name": item["name"], "channel_id": item["channel_id"], "duration": item.get("duration", 0), "revision": item.get("revision", 0), "episode_path": item.get("episode_path"), "status": "draft", "has_plan": bool(item.get("plan_source")), "plan_stage": plan_readiness(item, stage_only=True)["stage"] if item.get("plan_source") else None, "scene_count": row["scene_count"], "pictures": row["pictures"] if row["pictures"] is not None else picture_count(item), "created_at": project_created_at(item, folder), "updated_at": round(path.stat().st_mtime * 1000)})
                result[-1]["plan_mode"] = project_plan_mode(item)
                result[-1]["cover_asset_id"] = cover_asset_id
                # the film's length is its voice's, not how far the timeline is filled (a 30-minute film with four frames
                # placed read «00:04» on its card)
                if item.get("plan_source") or result[-1]["plan_mode"] == "direct":
                    try:
                        source = load_project_narration(item["id"]) if result[-1]["plan_mode"] == "direct" else listed_plan(item)
                        audio = ((source or {}).get("timing") or {}).get("audio") or {}
                        if audio.get("duration"):
                            result[-1]["voice_duration"] = float(audio["duration"])
                    except (StudioError, OSError, ValueError, TypeError):
                        pass
                result[-1]["production_request"] = production_state(item)
                # the thumbnail the studio keeps (thumbnail_gen.preview), or one still only in the episode folder
                episode = Path(item.get("episode_path") or "") if item.get("episode_path") else None
                previews = [folder / "preview" / "Превью.png"] + ([episode / name for name in ("Превью.png", "Превью.jpg", "Превью.jpeg")] if episode else [])
                stamps = [path.stat().st_mtime_ns for path in previews if path.is_file()]
                if stamps:
                    result[-1]["preview_mtime"] = max(stamps)
        except (ValueError, KeyError, TypeError, AttributeError, OSError, StudioError):
            continue
    return sorted(result, key=lambda item: (-item["created_at"], item["name"].casefold(), item["id"]))


def validated_name(name: str) -> str:
    if not isinstance(name, str):
        raise StudioError("Укажіть назву проєкту")
    name = name.strip()
    if not 1 <= len(name) <= 100 or name in {".", ".."} or any(ch in name for ch in "/\\\x00"):
        raise StudioError("Невірна назва проєкту")
    return name


def validated_episode_path(channel: Path, raw: str | None, name: str) -> Path:
    path = Path(raw).expanduser().resolve() if raw else (channel / name).resolve()
    if not under(path, channel) or path == channel.resolve():
        raise StudioError("Папка випуску має бути всередині каналу")
    return path


def episode_title(folder: Path) -> str | None:
    """The first A/B title in the episode's «Метаданные.txt»: the video's name on YouTube, if it is written yet."""
    meta = folder / "Метаданные.txt"
    if not meta.is_file():
        return None
    lines = meta.read_text(encoding="utf-8", errors="replace").splitlines()
    for i, line in enumerate(lines):
        if re.match(r"\s*(ТАЙТЛ|ЗАГОЛОВ|HEADLINE|TITLE)", line, re.I):
            return next((item.strip() for item in lines[i + 1:] if item.strip() and not item.startswith("=")), None)
    return None


def follow_title(project: dict) -> bool:
    """A project is called by its video's first title (user, 30 October 2026: «заголовок має відповідати ... тайтлу»).
    A name the author chose stays: only one that is still the episode folder's name follows the title."""
    folder = Path(project.get("episode_path") or "")
    title = episode_title(folder) if project.get("episode_path") and folder.is_dir() else None
    if not title or project.get("name") == title or unicodedata.normalize("NFC", project.get("name") or "") != unicodedata.normalize("NFC", folder.name):
        return False
    try:
        project["name"] = validated_name(title)
    except StudioError:
        return False
    return True


def create_project(cid: str, name: str, episode_path: str | None = None) -> dict:
    require_youtube_root()
    channel = get_channel_folder(cid)
    name = validated_name(name)
    episode = validated_episode_path(channel, episode_path, name)
    try:
        name = validated_name(episode_title(episode) or name)      # the video's title names the project when it is written
    except StudioError:
        pass
    pid = uuid.uuid4().hex[:24]
    folder = PROJECTS_ROOT / pid
    # every episode has its folder in the channel from the start: its pictures and videos go there
    episode.mkdir(parents=True, exist_ok=True)
    # the channel's video format, or the studio's defaults for a channel that has none
    plan_config = read_channel_settings(channel, {}) or {}
    size = tuple(int(n) for n in plan_config.get("video_size", DEFAULT_VIDEO_SIZE).split("x"))
    fps = plan_config.get("video_fps", DEFAULT_VIDEO_FPS)
    with LOCK:
        folder.mkdir(parents=True, exist_ok=False)
        project = {"id": pid, "name": name, "channel_id": cid, "channel_name": unicodedata.normalize("NFC", channel.name), "episode_path": str(episode), "created_at": round(time.time() * 1000), "schema_version": 2, "layer_mode": "item", "revision": 0, "width": size[0], "height": size[1], "fps": fps, "duration": 0.0, "scenes": [], "tracks": [{"id": "layer-1", "name": "Шар 1", "type": "universal", "z_index": 0, "clips": []}], "assets": [], "settings": read_channel_settings(channel, {})}
        if plan_config.get('stream_24_7') is True:
            project['tracks'].insert(0, {'id':'music-1', 'name':'Музика', 'type':'universal', 'z_index':0, 'clips':[]})
            project['tracks'][1]['z_index'] = 1
            project['tracks'][1]['name'] = 'Відео'   # a stream's picture row says what it holds (user, 3 December 2026)
        project["plan_mode"] = "direct" if plan_config.get("plan_mode") == "direct" else "director"
        project["project_kind"] = "animated" if plan_config.get("channel_kind") == "animated" else "regular"
        atomic_json(folder / "project.json", project)
        import language_defaults
        language_defaults.apply(project)
    note_topics(channel)
    return project


def note_topics(channel: Path) -> None:
    """The Studio's internal channel title ledger takes the new title (backend/topics.py); a problem never stops the action."""
    try:
        import topics
        topics.update(channel)
    except (OSError, StudioError, ImportError):
        pass


def apply_action(pid: str, action: str, payload: dict, expected_revision: int | None = None) -> dict:
    with LOCK:
        project = load_project(pid)
        if expected_revision is not None and expected_revision != project.get("revision", 0):
            raise StudioError("Проєкт змінився. Оновіть сторінку перед правкою", 409)
        migrate_history(pid)
        if action in {"undo", "redo"}:
            source, target = ("past", "future") if action == "undo" else ("future", "past")
            previous = pop_history(pid, source)
            if previous is None:
                raise StudioError("Немає дії для повернення")
            previous = upgrade_legacy_project(previous)
            push_history(pid, target, project)
            # Undo restores the montage, not the media library: files imported or cleaned up since that step stay as they are now.
            current = {asset["id"]: asset for asset in project.get("assets", [])}
            restored = [asset for asset in previous.get("assets", []) if asset.get("id") not in current and Path(asset.get("path", "")).is_file()]
            previous["assets"] = list(current.values()) + restored
            # undo is about the montage: the plan, the frame agent's request, the episode's own shares, its voice text and
            # its restart stay as they are now (an undo once brought a finished run back to «in progress»)
            for key in ("plan_source", "plan_updated_at", "plan_original_source", "production_request", "plan_weights",
                        "voice_script", "restarted_at", "name"):
                if key in project:
                    previous[key] = project[key]
                else:
                    previous.pop(key, None)
            previous["revision"] = project.get("revision", 0) + 1
            save_project(previous)
            return previous
        # the step before the edit, as the text its undo file holds (a deep copy and a second encoding cost 30 ms more)
        previous = json.dumps(project, ensure_ascii=False, separators=(",", ":"))
        if not isinstance(payload, dict):
            raise StudioError("Параметри дії мають бути об'єктом")
        if project.get("schema_version") == 2 and (action in {"add_scene", "add_track_clip", "remove_track_clip", "trim_scene", "move_scene", "split_scene", "replace_scene_asset", "add_text", "delete_scene", "duplicate_scene"} or action == "set_transition" and "clip_id" not in payload):
            raise StudioError("Оновіть редактор: ця дія належить старому формату проєкту")
        _EDIT.joins = False
        try:
            _apply_edit(pid, project, action, payload)
            if _EDIT.joins:
                # the leads of the transitions once for the whole edit: a batch of 20 clip moves anchored 20 times
                import joins
                joins.anchor(project)
        finally:
            reconciled, _EDIT.joins = _EDIT.joins, None
        project["revision"] = project.get("revision", 0) + 1
        push_history(pid, "past", previous)
        clear_history(pid, "future")
        key = save_project(project)
        if reconciled and key:
            _remember_anchors(pid, _anchor_key(key, project), project)
        return project


def _apply_edit(pid: str, project: dict, action: str, payload: dict) -> None:
    if action == "batch":
        edits = payload.get("actions")
        if not isinstance(edits, list) or not 1 <= len(edits) <= 1800:
            raise StudioError("Invalid batch size")
        for edit in edits:
            if not isinstance(edit, dict) or not apply_universal_action(project, edit.get("type"), edit.get("payload", {})):
                raise StudioError("Unsupported batch action")
    elif action == "set_plan_mode":
        mode = payload.get('mode')
        if mode not in {'director', 'direct'}:
            raise StudioError('Невірний режим плану')
        if mode == 'direct' and project_animated(project):
            raise StudioError('Анімаційний ролик робиться тільки з планом кадрів: режисер ділить озвучку на кадри, агент малює їх кодом.', 409)
        import director, production
        if pid in director.ACTIVE or pid in production.ACTIVE:
            raise StudioError('Спочатку призупиніть створення кадрів або режисуру', 409)
        project['plan_mode'] = mode
    elif action == "rename_project":
        project["name"] = validated_name(payload.get("name"))
    elif not apply_universal_action(project, action, payload):
        raise StudioError("Дію ще не підтримано: " + str(action))


def request_production(pid: str, frames) -> dict:
    """«Почати створення ролика»: the author asks the frame agent (production.py) to make the first N frames.

    Any channel: an animated film once the director has split it, a photo channel once its plan follows the voice.
    The same request is mirrored next to the episode so a terminal agent sees it without the Studio.
    """
    with LOCK:
        project = load_project(pid)
        if project_plan_mode(project) == "direct":
            raise StudioError("Режим «Без плану»: створюйте ролик у вкладці «Монтаж» або через API", 409)
        plan = load_project_plan(pid)
        if not plan or plan.get("timing", {}).get("status") != "audio_synced":
            raise StudioError("Спершу додайте озвучку, щоб план став «За озвучкою»")
        animated = project_animated(project)
        if animated and plan.get("frame_source") != planner.DIRECTOR_FRAME_SOURCE:
            raise StudioError("Кадри ще не розбиті режисером. Дочекайтеся режисури")
        if True:   # an animated film or a photo channel's Razgon frames
            import director
            if pid in director.RETIMING or director.workspace_estimated(pid):
                # frames drawn on shots still timed from the script would miss the voice
                raise StudioError("Режисуру ще переносимо на справжній час озвучки. Зачекайте хвилину", 409)
        if plan.get("director_stale"):
            raise StudioError("Сценарій розходиться з озвучкою. Режисер має заново розбити кадри")
        if (project.get("production_request") or {}).get("status") in {"requested", "in_progress"}:
            raise StudioError("Агент уже створює кадри цього ролика", 409)
        import director
        if pid in director.ACTIVE:
            raise StudioError("Режисер ще розкладає озвучку на кадри. Дочекайтеся, поки він закінчить", 409)
        total = len(plan["frames"])
        try:
            count = int(frames)
        except (TypeError, ValueError):
            raise StudioError("Вкажіть кількість кадрів") from None
        if not 1 <= count <= total:
            raise StudioError(f"Кількість кадрів має бути від 1 до {total}")
        # made frames (drawn as code, or on the timeline) are not asked for again: that would only start the agent
        # over the same frames
        made = set(made_frames(project, plan))
        host_frames = [frame for frame in plan['frames'][:count] if frame.get('format') == 'host' and frame.get('number') not in made]
        if host_frames:
            import heygen_frames
            heygen_frames.validate(project, plan)
        if set(range(1, count + 1)) <= made:
            raise StudioError(f"Кадри 1–{count} уже створені: їх видно в «Монтажі». Готовий ролик збирає «Експорт MP4».", 409)
        # the first frame the agent makes: frames already made before it are not part of this request's progress
        first = next(n for n in range(1, count + 1) if n not in made)
        chosen = plan["frames"][:count]
        request = {"id": uuid.uuid4().hex[:12], "frames": count, "first": first, "total_frames": total,
                   "start": chosen[0]["start"], "end": chosen[-1]["end"], "status": "requested",
                   "created_at": time.time(), "script_sha256": plan["script_sha256"]}
        project["production_request"] = request
        project["revision"] = project.get("revision", 0) + 1
        save_project(project)
        atomic_json(project_dir(pid) / "production-request.json", request)
        return project


# Parts of the store that live in modules of their own since 4 December 2026. They import store and reach its names as
# store.X, so import them only through store; store.X stays valid for every name below.
from timeline_actions import (  # noqa: E402,F401
    frame_background, apply_universal_action, _EDIT, _reconcile_joins, apply_text_binding,
)
from timeline_history import (  # noqa: E402,F401
    HISTORY_LIMIT, history_folder, migrate_history, history_entries, push_history, pop_history, clear_history,
    RAZGON_RENDER, prune_razgon_renders, replaced_razgon_renders, history_state,
)
from project_media import (  # noqa: E402,F401
    media_kind, media_duration, EPISODE_STORE, CHANNEL_OTHER, channel_extra, media_dir, _code_words, _code_assets,
    cache_dir, media_roots, AGENT_EPISODE_FOLDERS, _rewrite_paths, relocate_media, asset_record, discover_assets,
    _DISCOVERED, discovered, asset_available, resolve_asset, clone_or_copy, claim_media_name, import_asset_file,
    import_asset_stream,
)
from plan_store import (  # noqa: E402,F401
    import_plan, validate_plan, attach_timed_narration, attach_plan, _PLAN_CACHE, _SYNCED_PLAN_CACHE,
    project_plan_file, plan_file_key, cached_plan, load_project_plan, load_project_source, load_project_narration,
    save_project_source, project_from_plan, plan_settings_match, _MEMOS_LOADED, _MEMOS_DIRTY, _MEMOS_LOCK,
    _MEMOS_AT_EXIT, _memo_load, _memo_save, _memo_flush, audio_fingerprint, narration_data, plan_readiness,
    save_voice_script, await_voice, generate_project_plan, number_fixes, import_plan_data,
)
from channel_store import (  # noqa: E402,F401
    under, _CHANNEL_IDS, channel_id, channel_settings_path, channel_settings_source, CODE_ANIMATION_CAP,
    CODE_ANIMATION_SLACK, WEIGHT_ORDER, PICTURE_FORMATS, UNAVAILABLE_FORMATS, drop_unavailable_formats,
    cap_code_animation, capped_weights, cap_code_animation_at_start, read_channel_settings, has_channel_settings,
    channel_rules_source, disabled_ids, _FOLDERS, FOLDERS_TTL, _folders_key, channel_folders, _channel_folders,
    get_channel_folder, DEFAULT_DIRECTOR_MODEL, DIRECTOR_MODELS, capcut_effects, _valid_heygen_identity,
    validate_settings, _shown_sound, channel_record, channel_director_model, channel_effort, list_channels,
    reorder_channels, add_channel, create_channel, disable_channel, update_channel_settings, follow_channel_kind,
)
