"""A project's frame plan: attaching, loading and caching plans and narration sources, plan readiness, generation through the planner, the voice-first wait and number fixes. Moved out of store.py (4 December 2026).

Import it through ``store``, which re-exports every name here; facade names are reached as ``store.NAME`` so tests
and callers that patch ``store`` keep working."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import shutil
import threading
import time
import unicodedata
import uuid
from pathlib import Path

import planner
import number_text
from studio_errors import StudioError

import store


def import_plan(cid: str, plan_path: str, name: str | None = None) -> dict:
    channel = store.get_channel_folder(cid)
    path = Path(plan_path).expanduser().resolve()
    if not path.is_file() or path.suffix.lower() != ".json" or not store.under(path, channel):
        raise StudioError("План має бути JSON-файлом у папці каналу")
    return store.import_plan_data(cid, store.read_json(path), name or path.parent.name, str(path.parent), str(path))


def validate_plan(plan: dict) -> dict:
    if not isinstance(plan, dict) or not isinstance(plan.get("frames"), list) or not plan["frames"]:
        raise StudioError("У плані немає кадрів")
    for frame in plan["frames"]:
        if not isinstance(frame, dict):
            raise StudioError("У плані є некоректний кадр")
        start, end = float(frame["start"]), float(frame["end"])
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            raise StudioError("У плані є кадр без тривалості")
        if frame.get("format") not in {"stock_video", "generated_video", "stock_photo", "generated_photo", "animation", "razgon_2d", "text", "host"}:
            raise StudioError("У плані є невідомий формат")
        if not isinstance(frame.get("sentences", []), list):
            raise StudioError("У плані є некоректні речення")
    return copy.deepcopy(plan)


def attach_timed_narration(project: dict, source: dict) -> bool:
    """Put the exact timed source on the montage once; never substitute another recording."""
    timing = source.get("timing") or {}
    audio = timing.get("audio") or {}
    if timing.get("status") != "audio_synced" or not audio.get("sha256"):
        return False
    for track in project.get("tracks", []):
        for clip in track.get("clips", []):
            if clip.get("kind") == "audio":
                try:
                    asset = store.resolve_asset(project, clip.get("asset_id"))
                    if store.audio_fingerprint(Path(asset["path"])) == audio["sha256"]:
                        return False
                except (StudioError, OSError):
                    pass
    for asset in store.discover_assets(project):
        if asset.get("kind") != "audio":
            continue
        path = Path(asset["path"])
        if store.audio_fingerprint(path) != audio["sha256"]:
            continue
        project.setdefault("tracks", []).append({"id": uuid.uuid4().hex[:12], "name": "Озвучка", "type": "universal",
            "z_index": len(project.get("tracks", [])), "clips": [{"id": uuid.uuid4().hex[:12], "kind": "audio",
            "asset_id": asset["id"], "start": 0, "duration": float(audio["duration"]), "trim_start": 0,
            "volume": 1, "title": "Озвучка"}]})
        return True
    return False


def attach_plan(pid: str, plan: dict) -> dict:
    plan = store.validate_plan(plan)
    with store.LOCK:
        project = store.load_project(pid)
        path = store.project_dir(pid) / "imported-plan.json"
        current = store.read_json(path, None) if path.is_file() else None
        if ((plan.get("timing") or {}).get("status") == "script_estimate" and isinstance(current, dict)
                and (current.get("timing") or {}).get("status") == "audio_synced"):
            # A director on the script finished after Whisper had timed the voice (16 November 2026): his frames go
            # onto the real times instead of putting the estimate back over them
            try:
                plan = planner.keep_director_frames(dict(current, frame_source=None), plan)
            except (ValueError, TypeError, KeyError):
                plan = dict(current, director_stale=True)
        planner.snap_frames(plan, project.get("fps") or 25)   # frame edges on whole video frames
        if path.is_file():
            versions = store.project_dir(pid) / "plan-history"
            versions.mkdir(exist_ok=True)
            shutil.copy2(path, versions / (str(time.time_ns()) + ".json"))
        store.atomic_json(path, plan)
        project["plan_source"] = str(path)
        store.attach_timed_narration(project, plan)
        project["plan_updated_at"] = time.time()
        project["revision"] = project.get("revision", 0) + 1
        store.save_project(project)
        return project


_PLAN_CACHE = {}


_SYNCED_PLAN_CACHE = {}


def project_plan_file(project: dict) -> Path | None:
    source = project.get("plan_source")
    if not source:
        return None
    path = Path(source).resolve()
    if path.suffix.lower() != ".json" or not (store.under(path, store.project_dir(project["id"])) or store.under(path, Path(project["episode_path"]))):
        raise StudioError("Файл плану недоступний", 404)
    if not path.is_file():
        raise StudioError("Файл плану не знайдено", 404)
    return path


def plan_file_key(path: Path) -> tuple:
    stat = path.stat()
    return (str(path), stat.st_mtime_ns, stat.st_size)


def cached_plan(path: Path, private: bool = True) -> tuple[dict, tuple]:
    """Parse and upgrade a plan once per file version. Pass private=False only to read without changing it."""
    key = store.plan_file_key(path)
    entry = store._PLAN_CACHE.get(key[0])
    if not entry or entry[0] != key:
        entry = (key, planner.upgrade_legacy_number_format(store.validate_plan(store.read_json(path))))
        store._PLAN_CACHE[key[0]] = entry
        # many server threads read these caches: walk a copy of the keys and drop entries that may already be gone
        for stale in [item for item in list(store._SYNCED_PLAN_CACHE) if item[0][0] == key[0] and item[0] != key]:
            store._SYNCED_PLAN_CACHE.pop(stale, None)
    plan = entry[1]
    return (copy.deepcopy(plan) if private else plan), key


def load_project_plan(pid: str) -> dict | None:
    path = store.project_plan_file(store.load_project(pid))
    return store.cached_plan(path)[0] if path else None


def load_project_source(pid: str) -> dict | None:
    """Real narration/transcription metadata, separate from any director's frame plan."""
    store.load_project(pid)
    source = store.read_json(store.project_dir(pid) / "source-timing.json")
    return source if isinstance(source, dict) else None


def load_project_narration(pid: str) -> dict | None:
    """The active workflow's narration; a preserved source cannot override a director-mode plan."""
    project = store.load_project(pid)
    if store.project_plan_mode(project) == "direct":
        source = store.load_project_source(pid)
        if source is not None:
            return source
        try:
            return store.load_project_plan(pid)
        except (StudioError, OSError, ValueError, TypeError, KeyError):
            # A legacy frame plan is optional in direct montage. A broken old attachment cannot hide source controls.
            return None
    return store.load_project_plan(pid)


def save_project_source(project: dict, script: str, *, narration=None, timings=None) -> dict:
    """Keep narration and measured phrases without inventing frames or changing the editable montage."""
    if not isinstance(script, str) or not script.strip():
        raise StudioError("Додайте сценарій випуску")
    if narration is not None and timings is not None:
        raise StudioError("Передайте один файл таймінгів")
    script = script.strip()
    source = {"schema_version": 1, "script": script,
              "script_sha256": hashlib.sha256(script.encode()).hexdigest(),
              "timing": {"status": "awaiting_voice"}, "updated_at": time.time()}
    audio = None
    if narration is not None:
        audio = store.narration_data(Path(project["episode_path"]), narration, project["id"])
        sentences = narration.get("sentences")
    elif timings is not None:
        if not isinstance(timings, dict):
            raise StudioError("Додайте таймінги фраз")
        audio = {"duration": timings.get("duration")}
        if timings.get("audio_sha256"):
            if not re.fullmatch(r"[0-9a-f]{64}", str(timings["audio_sha256"])):
                raise StudioError("Некоректний відбиток аудіо у файлі таймінгів")
            audio["sha256"] = timings["audio_sha256"]
        if timings.get("asset_id"):
            asset = store.resolve_asset(project, timings["asset_id"])
            if asset.get("kind") != "audio":
                raise StudioError("Виберіть аудіофайл озвучки")
            path = Path(asset["path"])
            measured = store.media_duration(path)
            if not measured or abs(measured - float(audio.get("duration") or 0)) > .002:
                raise StudioError("Тривалість озвучки не відповідає таймінгам")
            digest = store.audio_fingerprint(path)
            if audio.get("sha256") and audio["sha256"] != digest:
                raise StudioError("Файл озвучки змінився. Додайте нові таймінги фраз")
            audio.update(asset_id=asset["id"], name=asset["name"], sha256=digest)
        sentences = timings.get("sentences")
    if audio is not None:
        try:
            sentences = planner.validate_sentence_timings(script, sentences, audio.get("duration"))
        except (ValueError, TypeError) as error:
            raise StudioError(str(error)) from None
        source["timing"] = {"status": "audio_synced", "audio": audio, "sentences": sentences}
        source["spoken_script"] = script
        source["spoken_script_sha256"] = source["script_sha256"]
    with store.LOCK:
        current = store.load_project(project["id"])
        old = store.load_project_source(project["id"])
        if audio is None and old and old.get("script_sha256") == source["script_sha256"]:
            source = old
        store.atomic_json(store.project_dir(project["id"]) / "source-timing.json", source)
        store.attach_timed_narration(current, source)
        current["voice_script"] = {"text": script, "sha256": source["script_sha256"], "saved_at": time.time()}
        current["revision"] = current.get("revision", 0) + 1
        store.save_project(current)
    return {"project": current, "plan": None, "source": source,
            "plan_url": f"/channels/{current['channel_id']}/projects/{current['id']}/plan",
            "awaiting_voice": source["timing"]["status"] != "audio_synced", "settings_match": None}


def project_from_plan(cid: str, name: str, episode_path: str, plan: dict) -> dict:
    plan = store.validate_plan(plan)
    channel = store.get_channel_folder(cid)
    episode = store.validated_episode_path(channel, episode_path, store.validated_name(name))
    with store.LOCK:
        existing = store.project_for_episode(cid, episode)
        project = store.load_project(existing["id"]) if existing else store.create_project(cid, name, str(episode))
        return store.attach_plan(project["id"], plan)


def plan_settings_match(pid: str, plan: dict | None) -> bool | None:
    if not plan or not plan.get("settings_signature"):
        return None
    project = store.load_project(pid)
    channel = store.get_channel_folder(project["channel_id"], include_disabled=True)
    settings = store.read_channel_settings(channel, {})
    if project.get("plan_weights") is not None:
        settings["weights"] = store.capped_weights(project["plan_weights"])
    return plan["settings_signature"] == planner.settings_signature(settings)


_MEMOS_LOADED = set()


_MEMOS_DIRTY = {}   # file name → its cache, waiting to be written


_MEMOS_LOCK = threading.Lock()


_MEMOS_AT_EXIT = False


def _memo_load(name: str, cache: dict) -> None:
    """What earlier runs of the studio measured (rows of a three-part key and its value), read once a process."""
    if name in store._MEMOS_LOADED:
        return
    store._MEMOS_LOADED.add(name)
    try:
        for row in json.loads((store.DATA_ROOT / name).read_text()):
            cache.setdefault(tuple(row[:3]), row[3])
    except (OSError, ValueError, TypeError, IndexError):
        pass


def _memo_save(name: str, cache: dict) -> None:
    """The measurements saved for the next start: a moment later and once for all that was measured meanwhile (the
    first opening of a film measures some seventy files in a row), and at the process's end."""
    pass
    with store._MEMOS_LOCK:
        first = not store._MEMOS_DIRTY
        store._MEMOS_DIRTY[name] = (store.DATA_ROOT / name, cache)
        if not first:
            return
        if not store._MEMOS_AT_EXIT:
            store._MEMOS_AT_EXIT = True
            import atexit
            atexit.register(store._memo_flush)
    import _thread   # a bare thread: it must not hold the process open, and the tests stand in for threading.Thread
    _thread.start_new_thread(lambda: (time.sleep(1.0), store._memo_flush()), ())


def _memo_flush(limit: int = 20000) -> None:
    """Written together with what other processes saved meanwhile: each process used to write only its own view over
    the file, so the server's start found 1024 durations of some 170 episodes and the first opening of an episode ran
    ffprobe 23-74 times again, 1.5-3 s (2 December 2026)."""
    with store._MEMOS_LOCK:
        waiting = dict(store._MEMOS_DIRTY)
        store._MEMOS_DIRTY.clear()
    for target, cache in waiting.values():
        try:
            for row in json.loads(target.read_text()):
                cache.setdefault(tuple(row[:3]), row[3])
        except (OSError, ValueError, TypeError, IndexError):
            pass
        try:
            part = target.with_name(f"{target.stem}.{os.getpid()}.{threading.get_ident()}.part")
            part.write_text(json.dumps([[*key, value] for key, value in list(cache.items())[-limit:]]))
            os.replace(part, target)
        except OSError:
            pass


def audio_fingerprint(path):
    stat = path.stat()
    key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns)
    if key not in store._AUDIO_HASH_CACHE:
        # kept on disk like the durations: the first opening of an episode after a start read every sound file whole
        # again, 0.3-0.5 s of a long film (2 December 2026)
        store._memo_load("audio-hash-cache.json", store._AUDIO_HASH_CACHE)
    if key not in store._AUDIO_HASH_CACHE:
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        store._AUDIO_HASH_CACHE[key] = digest.hexdigest()
        store._memo_save("audio-hash-cache.json", store._AUDIO_HASH_CACHE)
    return store._AUDIO_HASH_CACHE[key]


def narration_data(episode, narration, project_id=None):
    if not isinstance(narration, dict) or not isinstance(narration.get("sentences"), list):
        raise StudioError("Додайте озвучку та файл таймінгів фраз")
    if narration.get("audio_path"):
        path = Path(narration["audio_path"]).expanduser().resolve()
        if not store.under(path, episode) or not path.is_file() or store.media_kind(path) != "audio":
            raise StudioError("Озвучка має бути аудіофайлом у папці цього випуску")
        asset = store.asset_record(path, project_id or "pending")
    elif project_id and narration.get("asset_id"):
        asset = store.resolve_asset(store.load_project(project_id), narration["asset_id"])
        path = Path(asset["path"])
        if asset.get("kind") != "audio":
            raise StudioError("Виберіть аудіофайл озвучки")
    else:
        raise StudioError("Додайте файл готової озвучки")
    duration = store.media_duration(path)
    if not duration:
        raise StudioError("Не вдалося визначити тривалість озвучки")
    digest = store.audio_fingerprint(path)
    if narration.get("audio_sha256") and narration["audio_sha256"] != digest:
        raise StudioError("Файл озвучки змінився. Додайте нові таймінги фраз")
    return {"asset_id": asset["id"], "name": asset["name"], "duration": duration, "sha256": digest}


def plan_readiness(project, plan=None, stage_only=False):
    """Derive readiness from the audio bytes and complete phrase timings, never a label."""
    mode = store.project_plan_mode(project)
    result = {"plan_mode": mode, "editor_ready": mode == "direct",
              "stage": "draft", "plan_ready": False, "export_ready": False,
              "reason": "Це чернетка. Додайте таймінги фраз із готової озвучки"}
    if mode == "direct":
        film_ids = {clip.get("id") for clip in store.film_clips(project)}
        visible = [clip for track in project.get("tracks", []) if not track.get("hidden")
                   for clip in track.get("clips", []) if clip.get("id") in film_ids
                   and float(clip.get("opacity", 1)) > 0 and float(clip.get("duration", 0)) > 0]
        ready = bool(visible) and float(project.get("duration") or 0) > 0
        result.update(stage="direct", export_ready=ready,
                      reason="" if ready else "Додайте кадри на таймлайн у вкладці «Монтаж»")
        return result
    try:
        key = None
        if plan is None:
            path = store.project_plan_file(project)
            plan, key = store.cached_plan(path, private=False) if path else (None, None)
        if not plan:
            result["reason"] = "Спочатку додайте озвучку на сторінці «План ролика»"
            return result
        if plan.get("timing", {}).get("status") != "audio_synced":
            return result
        audio = plan["timing"].get("audio", {})
        duration = audio.get("duration")
        # Full validation re-derives every number and timing; a plan file that has not changed gives the same answer.
        if key is None:
            planner.validate_synced_plan(plan, duration)
        else:
            missing = object()
            verdict = store._SYNCED_PLAN_CACHE.get((key, duration), missing)
            if verdict is missing:
                try:
                    planner.validate_synced_plan(plan, duration)
                    verdict = None
                except ValueError as error:
                    verdict = str(error)
                store._SYNCED_PLAN_CACHE[(key, duration)] = verdict
            if verdict is not None:
                raise ValueError(verdict)
        result.update(stage="audio_synced", plan_ready=True, editor_ready=bool(store.film_clips(project)), reason="Додайте повну озвучку на таймлайн для експорту")
        if stage_only:
            return result
        # a muted layer plays nothing in the export (app.normalize_for_engine): its voice does not count
        clips = [(bool(track.get("muted")), clip) for track in project.get("tracks", []) for clip in track.get("clips", [])]
        full_voice = muted_voice = False
        voice_ids = set()
        for muted, clip in clips:
            # the voice is the timed file itself, or any copy of it with the same bytes: timings attached by a file path
            # name the audio by an id made before the project had it, which no timeline clip carries (GORBUNOV-23)
            same = not audio.get("asset_id") or clip.get("asset_id") == audio["asset_id"]
            if clip.get("kind") != "audio" or not same and not audio.get("sha256"):
                continue
            asset = store.resolve_asset(project, clip.get("asset_id"))
            path = Path(asset["path"])
            measured = store.media_duration(path)
            if asset.get("kind") != "audio" or not measured or abs(measured - duration) > .002 or audio.get("sha256") and audio["sha256"] != store.audio_fingerprint(path):
                if same:
                    result["reason"] = "Озвучка на таймлайні не відповідає файлу таймінгів"
                continue
            if muted:
                muted_voice = True
                continue
            voice_ids.add(clip["id"])
            whole = abs(float(clip.get("start", 0))) < .001 and abs(float(clip.get("trim_start", 0))) < .001 and abs(float(clip.get("duration", 0)) - duration) < .002 and float(clip.get("volume", 1)) > 0
            full_voice = full_voice or whole
        if full_voice and len(voice_ids) > 1:
            # a second copy of the voice (a piece left on another layer) would play twice over the film
            full_voice = False
            result["reason"] = "Озвучка стоїть на таймлайні двічі: приберіть зайву копію"
        if not full_voice and muted_voice:
            result["reason"] = "Шар з озвучкою вимкнено: увімкніть звук озвучки перед експортом"
        if full_voice:
            if abs(float(project.get("duration", 0)) - duration) > max(.002, 1 / max(1, int(project.get("fps", 30)))):
                result["reason"] = "Тривалість монтажу має відповідати готовій озвучці"
            else:
                result.update(export_ready=True, reason="")
    except (StudioError, ValueError, TypeError, KeyError, OSError) as error:
        result["reason"] = str(error) if isinstance(error, (ValueError, StudioError)) else "Перевірте озвучку та таймінги фраз"
    return result


def save_voice_script(pid, text, *, source='author', expected_sha256=None):
    """Persist the author's current editor text, preserving earlier versions locally."""
    if not isinstance(text, str) or not 10 <= len(text.strip()) <= 200000:
        raise StudioError('Введіть сценарій від 10 до 200 000 символів')
    digest = hashlib.sha256(text.encode()).hexdigest()
    with store.LOCK:
        project = store.load_project(pid)
        previous = project.get('voice_script') or {}
        previous_text = previous.get('text') or ''
        if expected_sha256 is not None and hashlib.sha256(previous_text.encode()).hexdigest() != expected_sha256:
            raise StudioError('Сценарій уже змінено. Оновіть випуск.', 409)
        if previous_text == text:
            return previous
        if previous_text:
            old_digest = hashlib.sha256(previous_text.encode()).hexdigest()
            store.atomic_json(store.project_dir(pid)/'script-history'/f'{time.time_ns()}-{old_digest[:12]}.json', previous)
        record = {'text': text, 'sha256': digest, 'saved_at': time.time(), 'source': source}
        project['voice_script'] = record
        project['revision'] = project.get('revision', 0) + 1
        store.save_project(project)
        return record


def await_voice(cid: str, name: str, episode: Path, script, project_id=None) -> dict:
    """An episode gets no plan before its voice: the Studio keeps the script and waits.

    Its frames come from the director (Claude Opus 5.5) once the voice is recognised, never from the sentence
    splitter. A draft cut from the script alone moves to the plan history; a plan that follows the voice or the
    director is left alone."""
    if not isinstance(script, str) or not script.strip():
        raise StudioError("Додайте сценарій випуску")
    with store.LOCK:
        if project_id:
            project = store.load_project(project_id)
            if project["channel_id"] != cid or Path(project["episode_path"]).resolve() != episode:
                raise StudioError("Проєкт належить іншому випуску")
        else:
            found = store.project_for_episode(cid, episode)
            project = store.load_project(found["id"]) if found else store.create_project(cid, name, str(episode))
        plan = store.load_project_plan(project["id"])
        if plan and (plan.get("frame_source") or plan.get("timing", {}).get("status") == "audio_synced"):
            raise StudioError("План уже йде за озвучкою або режисурою. Нову озвучку додайте в плані випуску", 409)
        if plan:
            versions = store.project_dir(project["id"]) / "plan-history"
            versions.mkdir(exist_ok=True)
            for path in (store.project_plan_file(project), episode / "План видео.json"):
                if path is not None and path.is_file():
                    shutil.move(str(path), versions / (str(time.time_ns()) + "-" + path.name))
            project.pop("plan_source", None)
            project.pop("plan_updated_at", None)
        digest = hashlib.sha256(script.encode()).hexdigest()
        project["voice_script"] = {"text": script, "sha256": digest, "saved_at": time.time()}
        renamed = store.follow_title(project)
        project["revision"] = project.get("revision", 0) + 1
        store.save_project(project)
    if renamed:
        store.note_topics(episode.parent)
    url = f"/channels/{cid}/projects/{project['id']}/plan"
    return {"project": project, "plan": None, "plan_url": url, "awaiting_voice": True, "script_sha256": digest}


def generate_project_plan(cid: str, name: str, episode_path: str, *, script=None, script_path=None, duration=None, hints=None, project_id=None, narration=None, timings=None, weights=None, use_channel_weights=False) -> dict:
    """The only planning entry point. Read saved channel settings at execution time."""
    # an existing episode keeps working when its channel is switched off (a recognition that ends after it); a new one
    # cannot be started there
    channel = store.get_channel_folder(cid, include_disabled=project_id is not None)
    episode = store.validated_episode_path(channel, episode_path, store.validated_name(name))
    if script is not None and script_path is not None:
        raise StudioError("Передайте текст або файл сценарію")
    if script_path is not None:
        path = Path(script_path).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() != ".txt" or not store.under(path, episode):
            raise StudioError("Сценарій має бути TXT-файлом у папці випуску")
        script = path.read_text(encoding="utf-8-sig")
    mode_project = store.load_project(project_id) if project_id else store.project_for_episode(cid, episode)
    if (store.project_plan_mode(mode_project) if mode_project else (store.read_channel_settings(channel, {}) or {}).get("plan_mode")) == "direct":
        with store.LOCK:
            existing = store.load_project(project_id) if project_id else store.project_for_episode(cid, episode)
            if existing and (existing["channel_id"] != cid or Path(existing["episode_path"]).resolve() != episode):
                raise StudioError("Проєкт належить іншому випуску")
            project = existing or store.create_project(cid, name, str(episode))
            return store.save_project_source(project, script, narration=narration, timings=timings)
    # No channel gets a plan split from the script alone: it waits for the voice, and the director makes the frames
    # (user, 31 October 2026: «без озвучки план не може бути згенерований. І план завжди робить клод-код»).
    if narration is None and timings is None:
        return store.await_voice(cid, store.validated_name(name), episode, script, project_id)
    with store.LOCK:
        settings = store.validate_settings(store.read_channel_settings(channel, {}))
        if project_id:
            existing_project = store.load_project(project_id)
        else:
            found = store.project_for_episode(cid, episode)
            existing_project = store.load_project(found["id"]) if found else None
        if use_channel_weights:
            weights = None
        elif weights is None and existing_project:
            weights = store.capped_weights(existing_project.get("plan_weights"))
        if weights is not None:
            settings = store.validate_settings({**settings, "weights": weights})
        if narration is not None and timings is not None:
            raise StudioError("Передайте один файл таймінгів")
        audio = store.narration_data(episode, narration, existing_project["id"] if existing_project else None) if narration is not None else None
        alignment = narration.get("sentences") if audio else None
        if timings is not None:
            if not isinstance(timings, dict) or not isinstance(timings.get("sentences"), list):
                raise StudioError("У файлі потрібні тривалість озвучки та таймінги всіх фраз")
            audio = {"duration": timings.get("duration")}
            if timings.get("audio_sha256"):
                if not re.fullmatch(r"[0-9a-f]{64}", str(timings["audio_sha256"])):
                    raise StudioError("Некоректний відбиток аудіо у файлі таймінгів")
                audio["sha256"] = timings["audio_sha256"]
            alignment = timings["sentences"]
        build_script = script
        previous_plan = None
        if existing_project:
            previous_plan = store.load_project_plan(existing_project["id"])
            if previous_plan and previous_plan.get("spoken_script") and script in {
                    number_text.to_digits(previous_plan["spoken_script"]),
                    planner.script_digits(previous_plan["spoken_script"], previous_plan.get("number_fixes"))}:
                build_script = previous_plan["spoken_script"]
        try:
            if audio and alignment is None:
                raise ValueError("Додайте таймінги кожної фрази")
            plan = planner.build_plan(build_script, settings, unicodedata.normalize("NFC", channel.name), audio["duration"] if audio else duration, hints, alignment)
        except (ValueError, TypeError, OverflowError) as exc:
            raise StudioError(str(exc)) from None
        if audio:
            plan["timing"]["audio"] = audio
            plan = planner.digitize_synced_plan(plan)
            # the agent's manual number writing survives a rebuild for every sentence the voice still says
            kept = {key: value for key, value in ((previous_plan or {}).get("number_fixes") or {}).items()
                    if key in set(planner.split_sentences(plan["spoken_script"]))}
            if kept:
                plan = planner.apply_number_fixes(plan, kept)
            planner.validate_synced_plan(plan, audio["duration"])
            # An animated film keeps its director's frames through every rebuild of the plan.
            try:
                plan = planner.keep_director_frames(plan, previous_plan)
            except (ValueError, TypeError, KeyError) as exc:
                raise StudioError("Кадри режисера не вдалося перенести на нову озвучку: " + str(exc)) from None
        plan["settings_scope"] = "project" if weights is not None else "channel"
        plan["channel_id"] = cid
        plan["generated_at"] = time.time()
        if project_id:
            project = store.load_project(project_id)
            if project["channel_id"] != cid or Path(project["episode_path"]).resolve() != episode:
                raise StudioError("Проєкт належить іншому випуску")
            project = store.attach_plan(project_id, plan)
        else:
            project = store.project_from_plan(cid, name, str(episode), plan)
        if weights is not None:
            project["plan_weights"] = copy.deepcopy(weights)
            store.save_project(project)
        elif use_channel_weights:
            project.pop("plan_weights", None)
            store.save_project(project)
        url = f"/channels/{cid}/projects/{project['id']}/plan"
        plan["report"].update(project_id=project["id"], plan_url=url)
        output = store.project_dir(project["id"]) / "imported-plan.json"
        plan["report"]["json"] = str(output)
        if audio:
            spoken_path = episode / "Сценарий для озвучки.txt"
            if spoken_path.exists() and spoken_path.read_text(encoding="utf-8-sig") != plan["spoken_script"]:
                spoken_path = store.project_dir(project["id"]) / "source-history" / ("Озвученный сценарий " + plan["spoken_script_sha256"][:12] + ".txt")
            store.atomic_text(spoken_path, plan["spoken_script"])
            formatted_path = episode / "Сценарий.txt"
            if formatted_path.exists() and formatted_path.read_text(encoding="utf-8-sig") not in {script, build_script, plan["script"]}:
                formatted_path = episode / "Сценарий для студии.txt"
            store.atomic_text(formatted_path, plan["script"])
            plan["spoken_script_file"] = str(spoken_path)
            plan["report"]["formatted_script"] = str(formatted_path)
        store.atomic_json(output, plan)
        return {"project": project, "plan": plan, "plan_url": url, "settings_match": True}


def number_fixes(pid: str, fixes=None, dry_run: bool = False) -> dict:
    """The sentences whose number writing the formatter changed, and the agent's manual choices for them.

    With `fixes` ({spoken sentence: studio text}) they are checked (only the writing of numbers may differ) and,
    unless dry_run, saved into the plan, its frames and the episode's «Сценарий.txt»."""
    project = store.load_project(pid)
    plan = store.load_project_plan(pid)
    if not plan or plan.get("number_format") != "digits_after_whisper":
        raise StudioError("Числа правлять тільки в плані за озвучкою")
    spoken = plan["spoken_script"]
    locale = number_text.detect_locale(spoken)
    current = plan.get("number_fixes") or {}
    rows = []
    for number, sentence in enumerate(planner.split_sentences(spoken), 1):
        auto = number_text.to_digits(sentence, locale)
        if auto != sentence or sentence in current:
            rows.append({"number": number, "spoken": sentence, "auto": auto, "text": current.get(sentence, auto)})
    if fixes is None:
        return {"sentences": rows, "fixes": len(current)}
    if not isinstance(fixes, dict):
        raise StudioError("Передайте fixes: {фраза озвучки: текст студії}")
    try:
        updated = planner.apply_number_fixes(plan, {**current, **fixes})
        planner.validate_synced_plan(updated, float(updated["timing"]["audio"]["duration"]))
    except (ValueError, KeyError, TypeError) as exc:
        raise StudioError(str(exc)) from None
    changed = sum(1 for a, b in zip(plan["timing"]["sentences"], updated["timing"]["sentences"]) if a.get("text") != b.get("text"))
    result = {"ok": True, "changed": changed, "fixes": len(updated.get("number_fixes") or {})}
    if dry_run:
        return result
    store.attach_plan(pid, updated)
    episode = Path(project.get("episode_path") or "")
    formatted = episode / "Сценарий.txt"
    if episode.is_dir() and (not formatted.exists() or formatted.read_text(encoding="utf-8-sig") == plan["script"]):
        store.atomic_text(formatted, updated["script"])
        result["script_file"] = str(formatted)
    return result


def import_plan_data(cid: str, plan: dict, name: str, episode_path: str | None = None, source_path: str | None = None) -> dict:
    plan = store.validate_plan(plan)
    # A draft is only an attachment. It must never materialize a video timeline.
    if plan.get("timing", {}).get("status") != "audio_synced":
        return store.project_from_plan(cid, name, episode_path or str(store.get_channel_folder(cid) / store.validated_name(name)), plan)
    frames = plan.get("frames") if isinstance(plan, dict) else None
    if not isinstance(frames, list) or not frames:
        raise StudioError("У плані немає кадрів")
    scenes = []
    for frame in frames:
        if not isinstance(frame, dict):
            raise StudioError("У плані є некоректний кадр")
        start = float(frame["start"])
        end = float(frame["end"])
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
            raise StudioError("У плані є кадр без тривалості")
        fmt = str(frame.get("format", "generated_photo"))
        kind = "video" if fmt.endswith("video") else "image" if fmt.endswith("photo") else "text" if fmt == "text" else "color"
        sentences = frame.get("sentences", [])
        if not isinstance(sentences, list):
            raise StudioError("У плані є некоректні речення")
        text = " ".join(str(item) for item in sentences)
        scenes.append({"id": uuid.uuid4().hex[:12], "start": start, "duration": end - start, "trim_start": 0.0, "title": text[:120] or "Кадр", "type": kind, "format": fmt, "asset_id": None, "transition": {"type": "cut", "duration": 0.0}, "volume": 1.0, "layers": []})
    project = store.create_project(cid, name, episode_path)
    ready = store.plan_readiness(project, plan)
    if not ready["plan_ready"]:
        raise StudioError(ready["reason"])
    project["tracks"][0]["clips"] = [{"id": scene["id"], "kind": "animation" if scene["format"] == "animation" else scene["type"] if scene["type"] != "color" else "animation", "start": scene["start"], "duration": scene["duration"], "trim_start": 0, "volume": 1, "title": scene["title"], "asset_id": None, "text": scene["title"] if scene["type"] == "text" else "", "content_type": "shape" if scene["type"] == "color" else None, "color": "#101114", "transition": {"type": "cut", "duration": 0}, "x": .5, "y": .5, "width": 1, "height": 1, "scale": 1, "opacity": 1, "keyframes": []} for scene in scenes]
    project.pop("layer_mode", None)
    store.item_layers(project)
    audio = plan["timing"]["audio"]
    if audio.get("asset_id"):
        project["tracks"].append({"id": "narration", "name": "Озвучка", "type": "universal", "z_index": len(project["tracks"]), "clips": [{"id": uuid.uuid4().hex[:12], "kind": "audio", "asset_id": audio["asset_id"], "start": 0, "duration": audio["duration"], "trim_start": 0, "volume": 1, "title": audio["name"]}]})
    store.recompute_universal_duration(project)
    imported_path = store.project_dir(project["id"]) / "imported-plan.json"
    planner.snap_frames(plan, project.get("fps") or 25)   # frame edges on whole video frames
    store.atomic_json(imported_path, plan)
    project["plan_source"] = str(imported_path)
    if source_path:
        project["plan_original_source"] = source_path
    store.save_project(project)
    return project
