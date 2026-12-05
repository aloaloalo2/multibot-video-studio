"""Scene planning owned and executed by VideoKey Studio."""
from __future__ import annotations
import copy
import hashlib
import json
import math
import re
from collections import defaultdict
import number_text

SETTING_DEFAULTS = {
    "short_sentence_words": 5, "max_sentences_per_scene": 4,
    "words_per_minute": 145, "first_clip_seconds": 0,
    "first_clip_format": "auto", "first_clip_count": 1, "opening_sequence": ["auto", "auto", "auto"], "closing_sequence": ["auto", "auto", "auto"],
    "motion_easing": "ease_in_out", "generated_image_style": "",
}


def effective_settings(settings: dict) -> dict:
    # Retired opening fields must never influence a new plan.
    result = {**{key: settings.get(key, value) for key, value in SETTING_DEFAULTS.items()},
              "weights": copy.deepcopy(settings.get("weights", {}))}
    if settings.get('weights_auto'):
        result['weights_auto'] = sorted(settings['weights_auto'])
    return result


def settings_signature(settings: dict) -> str:
    raw = json.dumps(effective_settings(settings), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()

LABELS = {
    "generated_video": "Створене відео",
    "stock_video": "Стокове відео",
    "generated_photo": "Створені зображення",
    "stock_photo": "Стокове фото",
    "animation": "Кодова анімація",
    "razgon_2d": "2D-анімація VideoKey Motion",
    "text": "Текстова сцена",
    "host": "Ведучий",
}
UNLIMITED_RUN_FORMATS = {"razgon_2d"}
def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    # Preserve ordinary abbreviations and decimal points before splitting.
    placeholders = {"т.д.": "т¤д¤", "т.п.": "т¤п¤", "н.е.": "н¤е¤", "Dr.": "Dr¤", "Mr.": "Mr¤"}
    for old, new in placeholders.items():
        text = text.replace(old, new)
    # German dates use an ordinal dot before a capitalized month, not a sentence boundary.
    text = re.sub(r"\b(0?[1-9]|[12]\d|3[01])\.(?=\s+(?:Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\b)",
                  r"\1¤", text)
    parts = re.split(r"(?<=[.!?…])\s+(?=[«„“\"(\w])", text)
    return [p.replace("¤", ".").strip() for p in parts if p.strip()]


def word_count(sentence: str) -> int:
    return len(re.findall(r"[\wÀ-ÿА-Яа-яЁёІіЇїЄєҐґ]+(?:['’][\wА-Яа-яІіЇїЄєҐґ]+)?", sentence))


def group_sentences(sentences: list[str], short_limit: int, max_per_scene: int) -> list[list[str]]:
    scenes: list[list[str]] = []
    carry: list[str] = []
    for sentence in sentences:
        if word_count(sentence) <= short_limit and len(carry) < max_per_scene - 1:
            carry.append(sentence)
            continue
        scenes.append(carry + [sentence])
        carry = []
    if carry:
        if scenes and len(scenes[-1]) + len(carry) <= max_per_scene:
            scenes[-1].extend(carry)
        else:
            scenes.append(carry)
    return scenes


def estimate_times(groups: list[list[str]], words_per_minute: float, duration: float | None, first_clip_seconds: float = 0) -> list[tuple[float, float]]:
    weights = [max(1, sum(word_count(s) for s in group)) for group in groups]
    total = sum(weights)
    full = duration if duration is not None else total * 60 / words_per_minute
    if first_clip_seconds and len(groups) == 1:
        return [(0.0, duration if duration is not None else first_clip_seconds)]
    if first_clip_seconds and full <= first_clip_seconds:
        raise ValueError("Тривалість першого кліпу перевищує тривалість ролика")
    if first_clip_seconds and len(groups) > 1 and full > first_clip_seconds:
        remaining_weight = sum(weights[1:])
        boundaries = [0.0, first_clip_seconds]
        elapsed = first_clip_seconds
        for weight in weights[1:-1]:
            elapsed += (full - first_clip_seconds) * weight / remaining_weight
            boundaries.append(elapsed)
        boundaries.append(full)
        return list(zip(boundaries[:-1], boundaries[1:]))
    boundaries = [0.0]
    elapsed = 0.0
    for weight in weights[:-1]:
        elapsed += full * weight / total
        boundaries.append(elapsed)
    boundaries.append(full)
    return list(zip(boundaries[:-1], boundaries[1:]))


def assign_formats(times: list[tuple[float, float]], config: dict, hints: dict[int, str] | None = None, groups: list[list[str]] | None = None) -> list[str]:
    formats: list[str | None] = [None] * len(times)
    selected = config.get("first_clip_format", "auto")
    if selected not in {"auto", "video", *LABELS}:
        raise ValueError("Невідомий формат початку")
    opening = list(range(min(len(times), int(config.get("first_clip_count", 1))))) if selected != "auto" else []
    if selected == "video":
        video_weights = config["weights"]
        selected = max(("stock_video", "generated_video"), key=lambda key: (float(video_weights.get(key, 0)), key == "stock_video"))
    for index in opening:
        formats[index] = selected
    # An automatic opening prefers an enabled video format, without introducing
    # a format that the channel has disabled. An explicit first hint wins.
    if times and selected == "auto" and not (hints and 1 in hints):
        enabled_videos = [key for key in ("stock_video", "generated_video") if float(config["weights"].get(key, 0)) > 0]
        if enabled_videos:
            formats[0] = max(enabled_videos, key=lambda key: (float(config["weights"][key]), key == "stock_video"))
    weights = {key: float(value) for key, value in config["weights"].items() if value > 0}
    if not weights:
        raise ValueError("Для автоматичного плану потрібен хоча б один формат")
    total_weight = sum(weights.values())
    # Razgon 2D clips are whole animated scenes with their own internal shots
    # and cuts, so the five-in-a-row alternation rule does not apply to them.
    run_limit = lambda key: math.inf if key in UNLIMITED_RUN_FORMATS else 5
    used = defaultdict(float)
    scene_hints = {}
    if hints and groups:
        sentence_number = 0
        for scene_index, group in enumerate(groups):
            for _ in group:
                sentence_number += 1
                if sentence_number in hints and scene_index not in opening:
                    scene_hints.setdefault(scene_index, hints[sentence_number])
    scheduled = 0.0
    previous, run = None, 0
    for i, (start, end) in enumerate(times):
        duration = end - start
        scheduled += duration
        fixed = formats[i] or scene_hints.get(i)
        if fixed:
            if i not in opening and fixed == previous and run >= run_limit(fixed):
                raise ValueError("Змістова розмітка задає понад п’ять однакових форматів поспіль. Змініть формат одного з кадрів")
            pick = fixed
        else:
            eligible = [key for key in weights if key != previous or run < run_limit(key)]
            if not eligible:
                raise ValueError("Для чергування кадрів додайте частку ще одного формату. Дозволено до п’яти однакових поспіль")
            pick = max(eligible, key=lambda key: (scheduled * weights[key] / total_weight - used[key], key))
        formats[i] = pick
        used[pick] += duration
        run = run + 1 if pick == previous else 1
        previous = pick
    result = [str(item) for item in formats]
    return result


def validate_sentence_timings(script, timings, duration):
    if type(duration) not in (int, float) or not math.isfinite(duration) or duration <= 0:
        raise ValueError("Для таймінгів потрібна виміряна тривалість аудіо")
    sentences = split_sentences(script)
    if not isinstance(timings, list) or len(timings) != len(sentences):
        raise ValueError("Потрібні таймінги кожної фрази сценарію з готової озвучки")
    result, previous = [], 0.0
    for number, (text, item) in enumerate(zip(sentences, timings), 1):
        # The script is the text; timings only give each sentence its time. Their words, digits or number forms are
        # never compared with the script (user, 20 November 2026: «не треба, щоб студія перевіряла фразу, цифри…
        # вона може звучати по-різному»; one German «ein 2. Mal» failed a whole recognition).
        if not isinstance(item, dict):
            raise ValueError(f"Невірний час фрази {number} у готовій озвучці")
        start, end = item.get("start"), item.get("end")
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in (start, end)) or start < previous or end <= start or end > duration + .001:
            raise ValueError(f"Невірний час фрази {number} у готовій озвучці")
        result.append({"number": number, "text": text, "start": start, "end": end})
        previous = end
    return result


def reserve_aligned_opening(groups, timings, duration, seconds):
    """Reserve an exact opening without changing any spoken interval.

    A sentence crossing the opening boundary remains owned by the first frame.
    The next frame starts at the boundary and carries that continuation along
    with its next sentence, avoiding a very short standalone fragment.
    """
    if not 0 < seconds < duration:
        return groups, False
    before = sum(1 for item in timings if item["start"] < seconds)
    flattened = [sentence for group in groups for sentence in group]
    intro, remaining, consumed = flattened[:before], [], 0
    for group in groups:
        take = min(len(group), max(0, before - consumed))
        if group[take:]:
            remaining.append(group[take:])
        consumed += len(group)
    return [intro] + (remaining if remaining else [[]]), True


def frame_edge(seconds: float, fps: float) -> float:
    """A moment on the grid of whole video frames, the same rounding the timeline gives every clip edge."""
    return round(math.floor(float(seconds) * float(fps) + .5 + 1e-8) / float(fps), 6)


def snap_frames(plan: dict, fps) -> dict:
    """The plan's frame edges on whole video frames (user, 26 November 2026: «таймлайн має бути в першу чергу в кадрах…
    все вирівнюватись»). The plan, the timeline and Razgon then hold the same numbers and compare by frames, with no
    tolerance: a frame starting at 12.91 s beside a shot ending at 12.92 s stopped Antropov's run. The sentences keep
    their spoken times; only the frame edges move, by at most half a video frame. `frame_grid` records the rate."""
    fps = float(fps or 25)
    for frame in plan.get("frames") or []:
        start, end = frame_edge(frame["start"], fps), frame_edge(frame["end"], fps)
        frame["start"], frame["end"] = start, max(end, round(start + 1 / fps, 6))
    if plan.get("frames"):
        plan["frame_grid"] = fps
    return plan


# A host frame starts half a second after its first word and ends half a second before its last one; its neighbours take
# those moments and the pauses beside them (user, 26 November 2026: «Аватар 3 буде… відправляти застиглі моменти, якщо
# це буде тиша… кадри сусідні… довші… обрізати його зліва і справа… на півсекунди… як живий монтаж»). The host is then
# always talking on screen, HeyGen gets his speech alone, and every transition at his seams plays over living pictures.
# 0.35 s since 26 November 2026 («підрізай коротше, по 0,35… не по 0,5… Це на майбутнє»); frames placed before keep
# their own `host_inset`
HOST_INSET = .35
# his last moments: 0.2 s since 2 December 2026 («в ведучого в кінці… переходимо до наступного кадра, там 20… замість 30»);
# frames made before keep one `host_inset` for both sides
HOST_INSET_END = .2
HOST_MIN_VISIBLE = 1.5


def host_insets(frame: dict):
    """(seconds cut at the host frame's start, at its end), or 0 for a frame that is not cut."""
    head = float(frame.get("host_inset") or 0)
    return (head, float(frame.get("host_inset_end", head) or 0)) if head else 0


def host_cuts(want, a: float, b: float) -> tuple:
    """The two cuts of a host's speech from a to b, both made smaller alike when he would be seen under HOST_MIN_VISIBLE."""
    head, tail = (float(want[0] or 0), float(want[1] or 0)) if isinstance(want, (tuple, list)) else (float(want or 0),) * 2
    room = max(0.0, b - a - HOST_MIN_VISIBLE)
    share = min(1.0, room / (head + tail)) if head + tail > 0 else 0.0
    return head * share, tail * share


def aligned_times(groups, timings, duration, opening_seconds=None, insets=None):
    boundaries, offset = [0.0], 0
    if opening_seconds is not None:
        if len(groups) < 2 or not 0 < opening_seconds < duration:
            raise ValueError("Невірна межа початкового кліпу")
        boundaries.append(opening_seconds)
        offset = len(groups[0])
        rest = groups[1:-1]
    else:
        rest = groups[:-1]
    for group in rest:
        offset += len(group)
        if offset >= len(timings):
            raise ValueError("Невірні межі продовження фрази")
        boundaries.append(timings[offset]["start"])
    boundaries.append(duration)
    if insets and opening_seconds is None:
        first = 0
        for index, group in enumerate(groups):
            want = (insets[index] or 0) if index < len(insets) else 0
            if want and group:
                a, b = float(timings[first]["start"]), float(timings[first + len(group) - 1]["end"])
                head, tail = host_cuts(want, a, b)
                if index > 0:
                    boundaries[index] = a + head
                if index < len(groups) - 1:
                    boundaries[index + 1] = b - tail
            first += len(group)
    if any(end <= start for start, end in zip(boundaries, boundaries[1:])):
        raise ValueError("Межі кадрів не узгоджуються з озвучкою")
    return list(zip(boundaries[:-1], boundaries[1:]))


def validate_synced_plan(plan, duration):
    timing = plan.get("timing", {})
    # a plan timed from the script (backend/script_timing.py) is checked the same way; only the director works on it
    if timing.get("status") not in {"audio_synced", "script_estimate"}:
        raise ValueError("Це чернетка плану. Додайте готову озвучку та таймінги фраз")
    if not plan.get("frames"):
        raise ValueError("План не містить кадрів")
    script = plan.get("script", "")
    if not script or hashlib.sha256(script.encode("utf-8")).hexdigest() != plan.get("script_sha256"):
        raise ValueError("Сценарій змінився. Оновіть прив’язку до озвучки")
    spoken_script = plan.get("spoken_script", script)
    locale = number_text.detect_locale(spoken_script)
    if plan.get("spoken_script_sha256") and hashlib.sha256(spoken_script.encode("utf-8")).hexdigest() != plan["spoken_script_sha256"]:
        raise ValueError("Озвучений оригінал сценарію змінився")
    fixes = plan.get("number_fixes") if plan.get("number_format") == "digits_after_whisper" else None
    if fixes:
        for key, value in fixes.items():
            problem = check_number_fix(key, value, locale)
            if problem:
                raise ValueError(f"Ручний запис чисел: {problem}")
    if plan.get("number_format") == "digits_after_whisper" and script_digits(spoken_script, fixes) != script:
        raise ValueError("Числовий текст не відповідає озвученому сценарію")
    timings = validate_sentence_timings(spoken_script, timing.get("sentences"), duration)
    if plan.get("number_format") == "digits_after_whisper":
        # the timings keep the spoken words; their studio text is the same sentence in the plan's number writing
        spoken_sentences = split_sentences(spoken_script)
        timings = [{**item, "text": sentence_digits(spoken, locale, fixes)} for item, spoken in zip(timings, spoken_sentences)] \
            if len(spoken_sentences) == len(timings) else [{**item, "text": number_text.to_digits(item["text"], locale)} for item in timings]
    groups = [frame.get("sentences", []) for frame in plan["frames"]]
    expected_sentences = split_sentences(spoken_script)
    if plan.get("number_format") == "digits_after_whisper":
        expected_sentences = [sentence_digits(text, locale, fixes) for text in expected_sentences]
    if [text for group in groups for text in group] != expected_sentences:
        raise ValueError("Кадри не покривають усі фрази сценарію")
    opening = plan.get("opening_clip_split")
    opening_seconds = float(plan.get("settings_snapshot", {}).get("first_clip_seconds", 0)) if opening else None
    if opening:
        if len(groups[0]) != sum(t["start"] < opening_seconds for t in timings):
            raise ValueError("Початковий кліп не відповідає налаштуванню або озвучці")
        allowed_empty = [i for i, group in enumerate(groups) if not group]
        if any(i not in (0, 1) for i in allowed_empty):
            raise ValueError("Порожній кадр не відповідає початку озвучки")
        crossing = next((item for item in timings if item["start"] < opening_seconds < item["end"]), None)
        if crossing and (len(plan["frames"]) < 2 or plan["frames"][1].get("continuation") != crossing):
            raise ValueError("Продовження фрази після вступу не відповідає озвучці")
    expected = aligned_times(groups, timings, duration, opening_seconds, [host_insets(frame) for frame in plan["frames"]])
    # a host cut where his video really moves (live_montage.host_inset) keeps those edges, and his neighbours meet them
    for index, frame in enumerate(plan["frames"]):
        edges = frame.get("host_edges")
        if isinstance(edges, list) and len(edges) == 2 and 0 < index < len(expected) - 1:
            start, end = float(edges[0]), float(edges[1])
            expected[index - 1], expected[index], expected[index + 1] = (expected[index - 1][0], start), (start, end), (end, expected[index + 1][1])
    # a plan on the grid of video frames (snap_frames) has each edge within half a video frame of the spoken one: an edge
    # that falls just on the middle between two frames rounds either way (360.86 s at 25 fps, 26 November 2026)
    slack = .0011 + (.5 / float(plan["frame_grid"]) + 1e-6 if plan.get("frame_grid") else 0)
    offset = 0
    for frame, group, (start, end) in zip(plan["frames"], groups, expected):
        if abs(float(frame["start"]) - start) > slack or abs(float(frame["end"]) - end) > slack or frame.get("sentence_timings") != timings[offset:offset + len(group)]:
            raise ValueError("Таймінги кадрів змінилися. Оновіть план за озвучкою")
        offset += len(group)


def upgrade_legacy_number_format(plan):
    """Read older number formatting using the unchanged spoken source.

    Only migrate a plan that exactly matches the previous formatter and whose
    stored script, sentence timings and frame contents still agree. This does
    not alter the saved plan, frame boundaries, formats or the montage.
    """
    if plan.get('number_format') != 'digits_after_whisper' or plan.get('timing', {}).get('status') != 'audio_synced' or plan.get('number_fixes'):
        return plan
    spoken = plan.get('spoken_script', '')
    script = plan.get('script', '')
    if not spoken or not script or number_text.to_digits(spoken) == script:
        return plan
    if hashlib.sha256(spoken.encode('utf-8')).hexdigest() != plan.get('spoken_script_sha256') or hashlib.sha256(script.encode('utf-8')).hexdigest() != plan.get('script_sha256'):
        return plan
    import legacy_number_text
    if legacy_number_text.to_digits(spoken) != script:
        return plan
    old_sentences = split_sentences(script)
    spoken_sentences = split_sentences(spoken)
    timing = plan.get('timing', {}).get('sentences', [])
    frames = plan.get('frames', [])
    if (len(old_sentences) != len(spoken_sentences) or len(timing) != len(old_sentences)
        or [entry.get('text') for entry in timing] != old_sentences
        or [text for frame in frames for text in frame.get('sentences', [])] != old_sentences
        or [entry for frame in frames for entry in frame.get('sentence_timings', [])] != timing):
        return plan
    updated = copy.deepcopy(plan)
    locale = number_text.detect_locale(spoken)
    formatted = [number_text.to_digits(sentence, locale) for sentence in spoken_sentences]
    updated['script'] = number_text.to_digits(spoken)
    updated['script_sha256'] = hashlib.sha256(updated['script'].encode('utf-8')).hexdigest()
    for item, text in zip(updated['timing']['sentences'], formatted):
        item['text'] = text
    offset = 0
    for frame in updated['frames']:
        count = len(frame['sentences'])
        frame['sentences'] = formatted[offset:offset+count]
        frame['sentence_timings'] = copy.deepcopy(updated['timing']['sentences'][offset:offset+count])
        offset += count
    try:
        validate_synced_plan(updated, updated['timing']['audio']['duration'])
    except (ValueError, TypeError, KeyError):
        return plan
    return updated


def sentence_digits(text: str, locale=None, fixes=None) -> str:
    """One spoken sentence in the studio's number writing: an agent's manual choice first, the formatter otherwise.

    number_text only finds the numbers; whether «полгода» becomes «0,5 года» is a reading decision, so the agent
    may keep words where digits would read wrong (`number_fixes` of the plan, keyed by the spoken sentence)."""
    if fixes and text in fixes:
        return fixes[text]
    return number_text.to_digits(text, locale)


def script_digits(spoken: str, fixes=None) -> str:
    """The whole formatted script: the formatter's text with each manually fixed sentence put back in place."""
    script = number_text.to_digits(spoken)
    if not fixes:
        return script
    locale = number_text.detect_locale(spoken)
    cursor = 0
    for sentence in split_sentences(spoken):
        auto = number_text.to_digits(sentence, locale)
        at = script.find(auto, cursor)
        if at < 0:
            raise ValueError("Не вдалося знайти фразу в числовому тексті: " + sentence[:60])
        chosen = fixes.get(sentence, auto)
        script = script[:at] + chosen + script[at + len(auto):]
        cursor = at + len(chosen)
    return script


def check_number_fix(spoken: str, text: str, locale=None) -> str | None:
    """Why a manual number writing is refused, or None. Only how numbers are written may change, never the words."""
    if not isinstance(text, str) or not text.strip():
        return "порожній текст"
    if number_text.to_digits(text, locale) != number_text.to_digits(spoken, locale):
        return "змінено не лише запис чисел"
    return None


def apply_number_fixes(plan, fixes):
    """A synced plan with these manual number writings in its script, sentence timings and frames."""
    if plan.get("number_format") != "digits_after_whisper" or plan.get("timing", {}).get("status") != "audio_synced":
        raise ValueError("Числа правлять тільки в плані за озвучкою")
    spoken = plan["spoken_script"]
    locale = number_text.detect_locale(spoken)
    sentences = split_sentences(spoken)
    known = set(sentences)
    clean = {}
    for key, value in (fixes or {}).items():
        if key not in known:
            raise ValueError("Такої фрази немає в озвученому сценарії: " + str(key)[:60])
        problem = check_number_fix(key, value, locale)
        if problem:
            raise ValueError(f"{problem}: «{value[:80]}»")
        if value != number_text.to_digits(key, locale):
            clean[key] = value
    plan = copy.deepcopy(plan)
    if clean:
        plan["number_fixes"] = clean
    else:
        plan.pop("number_fixes", None)
    formatted = [sentence_digits(sentence, locale, clean) for sentence in sentences]
    previous = {old: new for old, new in zip((item.get("text") for item in plan["timing"]["sentences"]), formatted)}
    plan["script"] = script_digits(spoken, clean)
    plan["script_sha256"] = hashlib.sha256(plan["script"].encode("utf-8")).hexdigest()
    for item, text in zip(plan["timing"]["sentences"], formatted):
        item["text"] = text
    offset = 0
    for frame in plan["frames"]:
        count = len(frame["sentences"])
        frame["sentences"] = formatted[offset:offset + count]
        frame["sentence_timings"] = [{**item, "text": text} for item, text in zip(frame["sentence_timings"], formatted[offset:offset + count])]
        if frame.get("continuation"):
            frame["continuation"]["text"] = previous.get(frame["continuation"]["text"], frame["continuation"]["text"])
        offset += count
    return plan


# The studio text keeps the numbers in words, as the narrator said them (user, 18 November 2026: «сценарист має писати
# сценарій… з цифрами, але в тексті… максимально природно»; «це ти не маєш нічого оформлювати… це редактура»). The
# formatter that turned them into digits after Whisper wrote «сводится к 1: к массе» and «4 с 500000000 лет» into
# Jupiter; a digit that slips into a script is the editor's to fix before the voice. Off unless turned on again.
DIGITS_AFTER_WHISPER = False


def digitize_synced_plan(plan):
    """Format actual post-ASR text while retaining the immutable spoken source."""
    if plan.get("timing", {}).get("status") != "audio_synced":
        return plan
    if not DIGITS_AFTER_WHISPER:
        # the voiced words stay the studio text, and the plan still names its spoken source: saving a recognition reads
        # it (18 November 2026: without it every recognition failed with KeyError 'spoken_script' and Karl's episode
        # never moved onto its voice)
        plan = copy.deepcopy(plan)
        plan["spoken_script"] = plan["script"]
        plan["spoken_script_sha256"] = hashlib.sha256(plan["script"].encode("utf-8")).hexdigest()
        return plan
    plan = copy.deepcopy(plan)
    source = plan["script"]
    locale = number_text.detect_locale(source)
    plan["spoken_script"] = source
    plan["spoken_script_sha256"] = hashlib.sha256(source.encode("utf-8")).hexdigest()
    plan["number_format"] = "digits_after_whisper"
    plan["script"] = number_text.to_digits(source)
    plan["script_sha256"] = hashlib.sha256(plan["script"].encode("utf-8")).hexdigest()
    for item in plan["timing"]["sentences"]:
        item["text"] = number_text.to_digits(item["text"], locale)
    for frame in plan["frames"]:
        frame["sentences"] = [number_text.to_digits(text, locale) for text in frame["sentences"]]
        frame["sentence_timings"] = [{**item, "text": number_text.to_digits(item["text"], locale)} for item in frame["sentence_timings"]]
        if frame.get("continuation"):
            frame["continuation"]["text"] = number_text.to_digits(frame["continuation"]["text"], locale)
    return plan


def build_plan(script: str, settings: dict, channel_name: str, duration=None, hints=None, alignment=None) -> dict:
    config = effective_settings(settings)
    if not isinstance(script, str) or not script.strip():
        raise ValueError("Додайте текст сценарію")
    if duration is not None and (type(duration) not in (int, float) or not math.isfinite(duration) or duration <= 0):
        raise ValueError("Тривалість має бути додатним числом")
    sentences = split_sentences(script)
    normalized_hints = {}
    if hints is not None:
        if not isinstance(hints, dict):
            raise ValueError("Підказки мають бути об'єктом JSON")
        for key, value in hints.items():
            number = int(key)
            if str(number) != str(key) or not 1 <= number <= len(sentences) or value not in LABELS:
                raise ValueError("Невірна підказка для речення")
            normalized_hints[number] = value
    groups = group_sentences(sentences, int(config["short_sentence_words"]), int(SETTING_DEFAULTS["max_sentences_per_scene"]))
    timings = validate_sentence_timings(script, alignment, duration) if alignment is not None else None
    opening_split = False
    estimated_split = False
    if timings:
        groups, opening_split = reserve_aligned_opening(groups, timings, duration, float(config["first_clip_seconds"]))
    elif len(groups) == 1 and float(config["first_clip_seconds"]) > 0:
        estimated_duration = duration if duration is not None else max(1, sum(word_count(s) for s in groups[0])) * 60 / float(config["words_per_minute"])
        if estimated_duration > float(config["first_clip_seconds"]):
            groups = [groups[0], []]
            estimated_split = True
    times = aligned_times(groups, timings, duration, float(config["first_clip_seconds"]) if opening_split else None) if timings else estimate_times(groups, float(config["words_per_minute"]), estimated_duration if estimated_split else duration, float(config["first_clip_seconds"]))
    formats = assign_formats(times, config, normalized_hints, groups)
    if opening_split and len(formats) > 1 and formats[1] == "text" and config["first_clip_format"] == "auto":
        boundary = float(config["first_clip_seconds"])
        next_sentence = len(groups[0])
        continuing = next_sentence >= len(timings) or timings[next_sentence]["start"] > boundary + .001
        if continuing:
            sentence_numbers = range(next_sentence + 1, next_sentence + 1 + len(groups[1]))
            if any(normalized_hints.get(number) == "text" for number in sentence_numbers):
                raise ValueError("Текстова підказка конфліктує з продовженням вступної фрази. Оберіть для цього кадру візуальний формат")
            choices = sorted((key for key, weight in config["weights"].items() if key != "text" and weight > 0),
                             key=lambda key: (-float(config["weights"][key]), key))
            for candidate in choices + ["generated_photo"]:
                trial = formats[:]
                trial[1] = candidate
                run = 0
                previous = None
                for item in trial:
                    run = run + 1 if item == previous else 1
                    previous = item
                    if run > 5:
                        break
                else:
                    formats = trial
                    break
            else:
                raise ValueError("Не вдалося підібрати візуальний кадр для продовження вступної фрази")
    frames = [{"number": i, "start": round(start, 3), "end": round(end, 3), "sentences": group, "format": fmt}
              for i, (group, (start, end), fmt) in enumerate(zip(groups, times, formats), 1)]
    if estimated_split:
        frames[1]["continuation"] = {"text": groups[0][-1], "approximate": True}
    if timings:
        offset = 0
        for frame, group in zip(frames, groups):
            frame["sentence_timings"] = timings[offset:offset + len(group)]
            offset += len(group)
        if opening_split:
            boundary = float(config["first_clip_seconds"])
            crossing = next((item for item in timings if item["start"] < boundary < item["end"]), None)
            if not frames[1]["sentences"]:
                frames[1]["opening_tail"] = True
            if crossing:
                frames[1]["continuation"] = copy.deepcopy(crossing)
    amounts = defaultdict(float)
    for frame in frames:
        amounts[frame["format"]] += frame["end"] - frame["start"]
    return {
        "generator": "multibot-video-studio", "planner_version": 2,
        "opening_clip_split": opening_split,
        "timing": {"status": "audio_synced" if timings else "draft", "basis": "audio_alignment" if timings else "duration_estimate" if duration is not None else "script_estimate", "sentences": timings or []},
        "settings_snapshot": config, "settings_signature": settings_signature(config),
        "script_sha256": hashlib.sha256(script.encode("utf-8")).hexdigest(),
        "hints": normalized_hints, "script": script, "frames": frames,
        "report": {"channel": channel_name, "frames": len(frames),
                   "duration_seconds": round(times[-1][1], 2),
                   "format_seconds": {key: round(value, 3) for key, value in amounts.items()},
                   "timing_basis": "audio_alignment" if timings else "duration_estimate" if duration is not None else "script"},
    }




DIRECTOR_FRAME_SOURCE = "razgon-direction"


def keep_director_frames(plan, previous):
    """A director's frames survive any rebuild of a synced plan: the same groups of sentences, fresh voice times.

    The frames come from the director (an animated film's Razgon direction, or the frame plan the director writes for a
    photo channel, backend/director_plan.py), never from the sentence planner. When the sentences
    themselves changed, the old grouping no longer fits: the plan keeps the planner frames and is marked
    `director_stale`, so the next step is a new pass of the director.
    """
    if previous and previous.get("director_stale") and plan.get("timing", {}).get("status") == "audio_synced":
        return dict(plan, director_stale=True)   # still waiting for the director: a rebuild must not hide that
    if not previous or previous.get("frame_source") != DIRECTOR_FRAME_SOURCE or plan.get("timing", {}).get("status") != "audio_synced":
        return plan
    sentences = [text for frame in plan["frames"] for text in frame["sentences"]]
    timings = [item for frame in plan["frames"] for item in frame["sentence_timings"]]
    old = [text for frame in previous["frames"] for text in frame["sentences"]]
    if len(old) != len(sentences) or [number_text.to_digits(t) for t in old] != [number_text.to_digits(t) for t in sentences]:
        return dict(plan, director_stale=True)
    groups, offset = [], 0
    for frame in previous["frames"]:
        groups.append(sentences[offset:offset + len(frame["sentences"])])
        offset += len(frame["sentences"])
    times = aligned_times(groups, timings, plan["timing"]["audio"]["duration"], None, [host_insets(f) for f in previous["frames"]])
    frames, offset = [], 0
    for number, (old_frame, group, (start, end)) in enumerate(zip(previous["frames"], groups, times), 1):
        # both cuts of a host frame move together: with the end cut lost the check below expected the start's 0.35 s at
        # the end too and refused every plan with a host («Таймінги кадрів змінилися», 2 December 2026)
        frame = {key: old_frame[key] for key in ("format", "episode", "scene", "visual", "music", "host_inset", "host_inset_end") if key in old_frame}
        frame.update(number=number, start=round(start, 3), end=round(end, 3), sentences=group,
                     sentence_timings=copy.deepcopy(timings[offset:offset + len(group)]))
        frames.append(frame)
        offset += len(group)
    updated = dict(plan, frames=frames, frame_source=DIRECTOR_FRAME_SOURCE, opening_clip_split=False)
    updated.pop("director_stale", None)
    updated["report"] = dict(plan.get("report", {}), frames=len(frames))
    validate_synced_plan(updated, plan["timing"]["audio"]["duration"])
    return updated
