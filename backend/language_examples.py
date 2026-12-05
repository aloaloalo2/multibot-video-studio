"""Voice examples a translation is spoken from: the channel's and the episode's own recordings, the original's start, their preparation and what the recognition heard in them. Moved out of languages.py (4 December 2026).

Import it through ``languages``, which re-exports every name here; facade names are reached as ``languages.NAME`` so tests
and callers that patch ``languages`` keep working."""
from __future__ import annotations

import platform_os
import uuid
from pathlib import Path

import language_defaults
import eleven_api
import heygen_voice
import store

import languages


# The voice of a translation always comes from an example in that very language (user, 2 November 2026: «переклад
# будемо брати завжди від прикладу ролика на мові… або запис, або закинути приклад носія»): a clone copies the
# pronunciation of its example with the timbre, so an example in the language carries no foreign accent. The channel
# keeps one example a language for all its episodes («в настройках каналу»), and an episode may have its own instead
# («якщо ні, то можна закинути свій»), which wins. Either is the author's own voice recorded in the page or a file of any
# speaker. There is no fallback to the original's voice: it brought its accent along.
PASSAGE_CHARS = 380


CHANNEL_VOICES = "Голоси для перекладу"


def passage(text: str) -> str:
    """The passage of the translation the author may read aloud: about twenty-five seconds of whole sentences."""
    return languages.sample_text_at(text, languages.PASSAGE_CHARS)


def channel_voice_dir(cid: str) -> Path:
    return store.channel_extra(store.get_channel_folder(cid), languages.CHANNEL_VOICES)


def read_example(folder: Path, stem: str, source: str) -> dict | None:
    audio, said = folder / f"{stem}.mp3", folder / f"{stem}.txt"
    if not (audio.is_file() and said.is_file()):
        return None
    # the overview asks for the same example about thirty times a language (voice keys, estimates, samples)
    found = languages.view_memo(lambda: ("example", str(folder), stem, source,
                               *(languages._stamp(path) for path in (audio, said, folder / f"{stem}.json", folder / f"{stem}-normalized.mp3"))),
                      lambda: languages._read_example(folder, stem, source))
    return dict(found) if found else None


def _read_example(folder: Path, stem: str, source: str) -> dict | None:
    audio, said = folder / f"{stem}.mp3", folder / f"{stem}.txt"
    audio, meta = languages.prepared_example(audio, folder / f"{stem}.json")
    stamp = audio.stat().st_mtime_ns
    return {"path": audio, "text": said.read_text(encoding="utf-8").strip(), "duration": store.media_duration(audio),
            "heard": meta.get("heard", True), "filename": meta.get("filename") or f"{stem}.mp3",
            "from": source, "stamp": stamp, "meta": folder / f"{stem}.json",
            "fish_model": meta.get("fish_model") if meta.get("fish_stamp") == stamp else None}


def own_voice(pid: str, code: str | None) -> dict | None:
    """The episode's own example for a language, if the author dropped one in."""
    if not code or (languages.load_state(pid).get('languages',{}).get(code) or {}).get('channel_reference'):
        return None
    return languages.read_example(languages.work_dir(pid, code), "own-voice", "episode")


def channel_voice(cid: str | None, code: str | None) -> dict | None:
    if not cid or not code or code not in languages.LANGUAGES:
        return None
    try:
        return language_defaults.reference(cid, code) or languages.read_example(languages.channel_voice_dir(cid), languages.LANGUAGES[code][0], "channel")
    except store.StudioError:
        return None


def voice_for(pid: str, code: str | None, original: bool = True) -> dict | None:
    """The example a language is voiced from: the episode's own, else the channel's, else (user, 2 November 2026: «хай
    кнопка працює навіть якщо… лише оригінал є») the start of the original voice, with its accent."""
    if not code:
        return None
    if ((languages.load_state(pid).get("languages") or {}).get(code) or {}).get("use_original_voice"):
        return languages.original_example(pid) if original else None
    own = languages.own_voice(pid, code)
    if own:
        return own
    try:
        cid = languages.project_for(pid).get("channel_id")
    except store.StudioError:
        cid = None
    return languages.channel_voice(cid, code) or (languages.original_example(pid) if original else None)


REFERENCE_SECONDS = 22


def spoken_words(pid: str) -> list[dict]:
    """The words of the latest recognition with their times (script words with ASR time)."""
    pointer = store.read_json(store.project_dir(pid) / "analysis-state.json", {}) or {}
    if not pointer.get("job_id"):
        return []
    report = store.read_json(store.project_dir(pid) / "analysis" / pointer["job_id"] / "result.json", {}) or {}
    return [word for word in report.get("aligned_words") or [] if isinstance(word, dict) and "end" in word]


def original_example(pid: str) -> dict | None:
    """About twenty seconds of the original voice from its start, cut after a whole word, with exactly the words said in
    it; made once and kept. None when the episode has no voice."""
    work = languages.work_dir(pid)
    audio_path, text_path = work / "reference.mp3", work / "reference.txt"
    if not (audio_path.is_file() and text_path.is_file()):
        try:
            src = languages.source(store.load_project(pid))
        except store.StudioError:
            return None
        if not src["voice"]:
            return None
        said = [word for word in languages.spoken_words(pid) if float(word["end"]) <= languages.REFERENCE_SECONDS]
        if len(said) >= 8:
            end, text = float(said[-1]["end"]) + 0.15, " ".join(str(word["text"]) for word in said)
        else:            # no recognition kept: the script's opening at about fifteen characters a second
            end, text = float(languages.REFERENCE_SECONDS), languages.sample_text_at(src["script"], int(languages.REFERENCE_SECONDS * 15))
        if not text.strip():
            return None
        work.mkdir(parents=True, exist_ok=True)
        try:
            languages.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(src["voice"]), "-t", f"{end:.2f}", "-af", languages.EXAMPLE_FILTER, "-ac", "1",
                 "-b:a", "160k", str(audio_path)], "вирізати зразок голосу")
        except RuntimeError:
            return None
        text_path.write_text(text.strip(), encoding="utf-8")
        store.atomic_json(work / "reference.json", {"example_level_version": languages.EXAMPLE_LEVEL_VERSION,
                          "example_source_stamp": languages.example_source_stamp(audio_path), "example_normalized_copy": False})
    return languages.read_example(work, "reference", "original")


NO_VOICE = ("Додайте приклад голосу цією мовою: запишіть себе або закиньте запис носія мови, тут чи в налаштуваннях "
            "каналу. Озвучка скопіює саме цей голос і вимову")


# An example is made mono in floating point and brought to a speech level with headroom (user, 2 November 2026: «закинув
# мп4 ролика як приклад… озвучує голос аж перегруз… роблю тихіше, але все одно рипить»): a loud stereo video folded to
# mono by `-ac 1` adds both channels and went over full scale (+2.3 dB on a mastered track), the MP3 clipped, and Fish
# cloned the crackle into every line.
EXAMPLE_FILTER = "aformat=sample_fmts=flt:channel_layouts=mono,loudnorm=I=-18:TP=-2:LRA=11,aresample=44100"


EXAMPLE_LEVEL_VERSION = 2  # full-duration references, including normalization of legacy uploads


def example_source_stamp(audio: Path) -> str:
    stat = audio.stat()
    return f"{stat.st_mtime_ns}:{stat.st_size}"


def prepared_example(audio: Path, meta_path: Path) -> tuple[Path, dict]:
    """Normalize legacy references once, retaining their source and invalidating old clone ids."""
    with meta_path.with_suffix(".level.lock").open("a+") as lock:
        platform_os.flock(lock.fileno(), platform_os.LOCK_EX)
        meta = store.read_json(meta_path, {}) or {}
        copy = audio.with_name(audio.stem + "-normalized.mp3")
        stamp = languages.example_source_stamp(audio)
        if meta.get("example_level_version") == languages.EXAMPLE_LEVEL_VERSION and meta.get("example_source_stamp") == stamp:
            if not meta.get("example_normalized_copy"):
                return audio, meta
            if copy.is_file():
                return copy, meta
        if meta.get("example_level_version") == 1 and meta.get("example_source_stamp") == stamp:
            # Already-normalized originals need no re-encoding or clone invalidation. A v1 sidecar may have been
            # shortened to 45 s; rebuild it from its preserved source only when it lost the tail.
            current = copy if meta.get("example_normalized_copy") else audio
            original_length = store.media_duration(audio) if current != audio and current.is_file() else None
            current_length = store.media_duration(current) if original_length else None
            if current == audio or (current_length and current_length >= original_length - 0.1):
                meta["example_level_version"] = languages.EXAMPLE_LEVEL_VERSION
                store.atomic_json(meta_path, meta)
                return current, meta
        temp = audio.with_name(audio.stem + "-" + uuid.uuid4().hex + ".mp3")
        try:
            languages.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(audio), "-vn",
                 "-af", languages.EXAMPLE_FILTER, "-ac", "1", "-b:a", "160k", str(temp)], "вирівняти гучність прикладу голосу")
            temp.replace(copy)
        finally:
            temp.unlink(missing_ok=True)
        for name in ("fish_model", "fish_stamp", "fish_refused_stamp", "fish_refused_at"):
            meta.pop(name, None)
        meta.update(example_level_version=languages.EXAMPLE_LEVEL_VERSION, example_source_stamp=stamp, example_normalized_copy=True)
        store.atomic_json(meta_path, meta)
        return copy, meta


def store_example(folder: Path, stem: str, code: str, stream, size: int, said: str, filename: str = "") -> None:
    """Preserve the full recording as a normalized mono MP3 and recognize all its words."""
    if not 0 < size <= 200 * 1024 * 1024:
        raise store.StudioError("Запис завеликий або порожній", 413)
    folder.mkdir(parents=True, exist_ok=True)
    raw = folder / f"{stem}.upload"
    with raw.open("wb") as out:
        left = size
        while left > 0:
            chunk = stream.read(min(left, 1024 * 1024))
            if not chunk:
                break
            out.write(chunk)
            left -= len(chunk)
    target = folder / f"{stem}.mp3"
    try:
        languages.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(raw), "-vn", "-af", languages.EXAMPLE_FILTER, "-ac", "1",
             "-b:a", "160k", str(target)], "прочитати запис")
    except RuntimeError as error:
        raise store.StudioError(str(error)) from None
    finally:
        raw.unlink(missing_ok=True)
    length = store.media_duration(target) or 0
    if length < 5:
        target.unlink(missing_ok=True)
        raise store.StudioError("Запис закороткий: потрібно хоча б 10 секунд мови")
    # the speaker may say anything in the language: the recording is recognised locally, so Fish gets its own words
    found = languages.heard(target, length, code)
    if not found and not str(said or "").strip():
        target.unlink(missing_ok=True)
        raise store.StudioError("Студія не змогла розпізнати слова в записі. Спробуйте чистіший запис без музики")
    (folder / f"{stem}.txt").write_text((found or str(said).strip()) + "\n", encoding="utf-8")
    # whether the words came from the recording itself: when not, Fish gets the passage, right only if it was read
    filename = Path(str(filename or "").replace("\\", "/")).name.strip()[:255] or f"{stem}.mp3"
    store.atomic_json(folder / f"{stem}.json", {"heard": bool(found), "filename": filename, "example_level_version": languages.EXAMPLE_LEVEL_VERSION,
                      "example_source_stamp": languages.example_source_stamp(target), "example_normalized_copy": False})
    target.with_name(target.stem + "-normalized.mp3").unlink(missing_ok=True)


def drop_example(folder: Path, stem: str) -> None:
    for suffix in (".mp3", ".txt", ".json"):
        (folder / f"{stem}{suffix}").unlink(missing_ok=True)
    (folder / f"{stem}-normalized.mp3").unlink(missing_ok=True)


def save_own_voice(pid: str, code: str, stream, size: int, said: str, filename: str = "") -> dict:
    languages.check_code(code)
    store.load_project(pid)
    with languages.LOCK:
        if languages.busy(pid, code, "voice"):
            raise store.StudioError("Зачекайте, доки закінчиться дія з цією мовою", 409)
        languages.store_example(languages.work_dir(pid, code), "own-voice", code, stream, size, said, filename)
        languages.drop_samples(languages.work_dir(pid, code))
        data=languages.load_state(pid)
        item=data.setdefault("languages",{}).setdefault(code,{})
        item.pop("use_original_voice",None)
        item.pop("voice_ids",None)
        item.pop("channel_reference",None)
        item["custom_reference"]=True
        languages.save_state(pid,data)
    return languages.overview(pid)


def remove_own_voice(pid: str, code: str) -> dict:
    languages.check_code(code)
    with languages.LOCK:
        if languages.busy(pid,code,"voice"):raise store.StudioError("Дочекайтеся завершення озвучення перед зміною голосу.",409)
        languages.drop_example(languages.work_dir(pid, code), "own-voice")
        languages.drop_samples(languages.work_dir(pid, code))
        data=languages.load_state(pid)
        data.setdefault("languages",{}).setdefault(code,{}).update(use_original_voice=True,custom_reference=True)
        languages.save_state(pid,data)
    return languages.overview(pid)


def channel_voices(cid: str) -> dict:
    import channel_translation_voices
    store.get_channel_folder(cid)
    saved = language_defaults.settings(cid)
    narration = None
    if saved:
        provider = saved.get("provider") if saved.get("provider") in languages.PROVIDERS else "fishaudio"
        engine = (saved.get("eleven_engine") or languages.ELEVEN_MODEL) if provider == "elevenlabs" else (saved.get("fish_engine") or languages.FISH_ENGINE)
        models = {item["id"]: item for item in eleven_api.FALLBACK} if provider == "elevenlabs" else languages.FISH_ENGINES
        if provider=='heygen':
            engine=heygen_voice.model_id(saved.get('heygen_model'))
            models={row['id']:row for row in languages.heygen_models()}
        style = (saved.get("fish_styles") or {}).get(engine, saved.get("fish_style")) if provider == "fishaudio" else None
        narration = {"provider": provider, "provider_name": languages.PROVIDERS[provider]["name"],
                     "engine": engine, "engine_name": models.get(engine, {}).get("name") or engine,
                     "style": style, "style_name": languages.FISH_STYLES.get(style, {}).get("name")}
    found = []
    for code in languages.LANGUAGES:
        example = languages.channel_voice(cid, code)
        remote=language_defaults.remote_ids(cid,code)
        if example or remote:
            found.append({"code": code, "name": languages.LANGUAGES[code][0], "label": languages.lang_name(code), "duration": example["duration"],
                          "heard": example["heard"], "stamp": example["stamp"], "filename": example["filename"],
                          "settings":channel_translation_voices.choices(cid,code)} if example else {
                          "code":code,"name":languages.LANGUAGES[code][0],"label":languages.lang_name(code),"remote_only":True,
                          "settings":channel_translation_voices.choices(cid,code)})
    return {"voices": found, "narration_defaults": narration,"voice_controls":True,"narration_options":channel_translation_voices.options(),
            "languages": [{"code": code, "name": names[0], "label": names[1]} for code, names in languages.LANGUAGES.items()],
            "folder": str(languages.channel_voice_dir(cid))}


def save_channel_voice(cid: str, code: str, stream, size: int, said: str, filename: str = "") -> dict:
    languages.check_code(code)
    languages.store_example(languages.channel_voice_dir(cid), languages.LANGUAGES[code][0], code, stream, size, said, filename)
    language_defaults.forget_voice(cid,code)
    return languages.channel_voices(cid)


def remove_channel_voice(cid: str, code: str) -> dict:
    languages.check_code(code)
    languages.drop_example(languages.channel_voice_dir(cid), languages.LANGUAGES[code][0])
    language_defaults.forget_voice(cid,code,remove_language=True)
    return languages.channel_voices(cid)


def channel_voice_file(cid: str, code: str) -> Path:
    languages.check_code(code)
    example = languages.channel_voice(cid, code)
    if not example:
        raise store.StudioError("Прикладу голосу немає", 404)
    return example["path"]


def heard(path: Path, length: float, code: str) -> str | None:
    """The words of a short recording, by the studio's own recognition; None when it is not available or hears little."""
    try:
        import speech
        words, _ = speech.transcribe(path, length, lambda *args, **kwargs: None, language=code)
    except Exception:            # no model on this Mac, a busy GPU: the passage's text stands
        return None
    text = " ".join(str(word.get("text") or "").strip() for word in words).strip()
    return text if len(text.split()) >= 5 else None
