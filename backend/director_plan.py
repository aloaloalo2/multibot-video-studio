"""The frame plan a director writes for a photo or video channel (user, 31 October 2026: «план завжди робить клод-код,
тобто режисер… на основі тих пропорцій, які були вказані в каналі»).

Once the voice is recognised the plan follows it sentence by sentence. The director (Claude Opus 5.5, backend/director.py)
reads those sentences and the channel's format shares (`sentences`), groups whole sentences into frames by meaning,
gives each frame a format and a short idea of its picture, and hands the frames back (`apply`). The Studio checks them
before it saves: every sentence once and in order, no more sentences in a frame than the channel allows, only formats
the channel uses, the channel's opening format, at most five frames of one format in a row (Razgon scenes excepted)
and each format's share of the film within SHARE_TOLERANCE of the channel's. The times come from the voice, as for
every synced plan, and the frames keep their groups through later recognitions (planner.keep_director_frames).
"""
from __future__ import annotations

import re

import planner
import store

SHARE_TOLERANCE = 5.0   # percentage points between a format's share of the film and the channel's share
HOST_GOOD_WORDS = 10      # a host frame on the script's times: about this many words (frame 20 of Астрофізика UA)
HOST_MAX_WORDS = 23       # and never more (frame 11)
HOST_MAX_SECONDS = 3.0    # a host frame on the voice's own times (Avatar III repeats itself in a longer take)
HOST_SECONDS_SLACK = .5   # «орієнтовно до 3 секунд»
# and never shorter: the frame gives half a second on each side to its neighbours (planner.HOST_INSET), so a shorter phrase
# would show the host for a blink (user, 26 November 2026: «від 2,5 секунд… мінімальну кількість… слів»)
HOST_MIN_SECONDS = 2.5
HOST_MIN_WORDS = 6


def kept_host_frames(project: dict) -> list[list[int]]:
    """The sentence numbers of every host frame whose HeyGen video already stands on the timeline: a new direction keeps
    them as they are, so the host is never filmed again (user, 26 November 2026: «перероби цей проект… не генеруй заново
    ведучого»)."""
    try:
        plan = store.load_project_plan(project["id"]) or {}
        made = set(store.made_frames(project, plan))
    except (store.StudioError, OSError, KeyError):
        return []
    kept, first = [], 1
    for frame in plan.get("frames") or []:
        count = len(frame.get("sentences") or [])
        if frame.get("format") == "host" and frame.get("number") in made and count:
            kept.append(list(range(first, first + count)))
        first += count
    return kept


def avatar_iv_first(project: dict) -> bool:
    """The channel makes its first host frame with Avatar IV, which the author is happy with at any length."""
    try:
        import heygen_frames
        return bool(heygen_frames.first_frame_settings(project).get('enabled'))
    except Exception:   # noqa: BLE001 — no HeyGen settings: no exception for the first frame
        return False
RUN_LIMIT = 5
# what each format shows, for the director choosing one for a line of the voice
HINTS = {"stock_video": "реальне відео зі стоків: люди, побут, природа, рух",
         "stock_photo": "реальне фото зі стоків",
         "generated_photo": "картинка, яку згенерують саме під цю репліку, коли стоку не знайти",
         "generated_video": "відео, яке згенерують під репліку",
         "razgon_2d": "процес чи механізм у русі, намальований кодом",
         "animation": "вільна кодова анімація: схеми, діаграми, рухомі фігури, підписи й асети; окремий формат від Razgon",
         "text": "коротка важлива теза текстом на весь кадр",
         "host": "кадр із ведучим"}


def synced_plan(pid: str) -> dict:
    plan = store.load_project_plan(pid)
    if not plan or plan.get("timing", {}).get("status") not in {"audio_synced", "script_estimate"}:
        raise store.StudioError("Спершу додайте озвучку: план кадрів робиться за нею")
    return plan


def channel_settings(project: dict) -> dict:
    """The channel's saved settings with the episode's own format shares when it has them (as plan_settings_match
    reads them), so a director's plan is held to the shares the episode asks for and is not shown as stale."""
    channel = next((c for c in store.list_channels() if c["id"] == project.get("channel_id")), None)
    if not channel:
        raise store.StudioError("Канал проєкту не знайдено", 404)
    settings = dict(channel.get("settings") or {})
    if project.get("plan_weights") is not None:
        settings["weights"] = store.capped_weights(project["plan_weights"])
        settings.pop('weights_auto', None)
    result = planner.effective_settings(settings)
    # a host frame on any channel (user, 5 November 2026): first and last frame, never two in a row, spread evenly
    if float((result.get("weights") or {}).get("host", 0) or 0) > 0 or 'host' in result.get('weights_auto', []):
        result["host_even_distribution"] = True
    return result


def shares(settings: dict) -> dict[str, float]:
    """The channel's formats with their share of the film in percent."""
    weights = {key: float(value) for key, value in settings["weights"].items() if float(value or 0) > 0}
    for key in settings.get('weights_auto', []):
        weights.setdefault(key, 0.0)
    total = sum(weights.values())
    if not total:
        raise store.StudioError("У налаштуваннях каналу немає жодного формату з часткою")
    return {key: round(100 * value / total, 1) for key, value in weights.items()}


OPENING_FRAMES = 3
CONTINUES = re.compile(r"(?i)^\s*(та сама|той самий|те саме|ті самі|та ж|той же|те ж|продовж|далі та сама|та же|тот же|то же|те же|продолж)")


def _video(settings: dict, chosen: str) -> str:
    if chosen != "video":
        return chosen
    weights = settings["weights"]
    return max(("stock_video", "generated_video"), key=lambda key: (float(weights.get(key, 0)), key == "stock_video"))


def opening(settings: dict, force_host: bool = True) -> list:
    """The format each of the film's first frames must have, in order; None leaves that frame to the director.
    «Початок ролика» names up to three frames (user, 25 November 2026: «перший кадр, там анімація, другий кадр, там
    такий-то»); a channel that names none keeps its older single format and count. A host channel opens with the host
    unless the sequence names the first frame itself."""
    sequence = settings.get("opening_sequence")
    if isinstance(sequence, list) and any(item != "auto" for item in sequence):
        result = [None if item == "auto" else _video(settings, item) for item in sequence[:OPENING_FRAMES]]
    else:
        chosen = _video(settings, settings.get("first_clip_format", "auto"))
        result = [] if chosen == "auto" else [chosen] * int(settings.get("first_clip_count", 1))
    # the channel's own «Початок ролика» with the host in it already places him (PARALAXE: frame 2): forcing him into frame 1
    # as well put him in two frames in a row, which the same rules forbid (29 November 2026)
    if force_host and settings.get("host_even_distribution") and not (result and result[0]) and "host" not in result:
        result = ["host"] + result[1:]
    while result and result[-1] is None:
        result.pop()
    return result


def closing(settings: dict) -> list:
    """The format each of the film's last frames must have, the last one last; None leaves that frame to the director.
    «Кінець ролика» names up to three frames, as «Початок ролика» does (user, 26 November 2026: «є початок ролика, а ще
    хочу кінець ролика»)."""
    sequence = settings.get("closing_sequence")
    if not (isinstance(sequence, list) and any(item != "auto" for item in sequence)):
        return []
    result = [None if item == "auto" else _video(settings, item) for item in sequence[-OPENING_FRAMES:]]
    while result and result[0] is None:
        result.pop(0)
    return result


def voice(plan: dict) -> tuple[list[str], list[dict]]:
    return ([text for frame in plan["frames"] for text in frame["sentences"]],
            [item for frame in plan["frames"] for item in frame["sentence_timings"]])


def sentences(pid: str) -> dict:
    """What the director needs: the voice's sentences with their times and the channel's formats."""
    project = store.load_project(pid)
    plan, settings = synced_plan(pid), channel_settings(project)
    texts, timings = voice(plan)
    rules = opening(settings)
    ending = closing(settings)
    targets = shares(settings)
    return {"sentences": [{"number": number, "text": text, "start": timing["start"], "end": timing["end"]}
                          for number, (text, timing) in enumerate(zip(texts, timings), 1)],
            "duration": float(plan["timing"]["audio"]["duration"]), "shares": targets,
            # times estimated from the script while the voice is made; Whisper's times replace them, frames stay
            "estimated": plan["timing"].get("status") == "script_estimate",
            "labels": {key: planner.LABELS.get(key, key) for key in targets}, "hints": {key: HINTS.get(key, "") for key in targets},
            "generated_image_style": settings.get("generated_image_style", ""),
            "tolerance": SHARE_TOLERANCE,
            **({"ceilings": {"animation": store.CODE_ANIMATION_CAP}} if "animation" in targets else {}),
            "auto_formats": settings.get('weights_auto', []),
            "opening": [{"number": number, "format": kind} for number, kind in enumerate(rules, 1) if kind] or None,
            # the last frames counted from the end: 1 is the film's last frame
            "closing": [{"from_end": len(ending) - index, "format": kind} for index, kind in enumerate(ending) if kind] or None,
            "host_rules": {"first_frame": bool(rules) and rules[0] == "host", "last_frame": not (ending or [None])[-1] and "host" not in ending, "no_consecutive": True,
                           "good_words": HOST_GOOD_WORDS, "max_words": HOST_MAX_WORDS, "max_seconds": HOST_MAX_SECONDS, "min_seconds": HOST_MIN_SECONDS, "min_words": HOST_MIN_WORDS,
                           "avatar_iv_first": avatar_iv_first(project), "share_is_ceiling": True,
                           "kept_frames": kept_host_frames(project),
                           "even_distribution": True} if settings.get("host_even_distribution") else None}


def apply(pid: str, frames, dry_run: bool = False, lenient: bool = False) -> dict:
    """Check the director's frames and, unless dry_run, save them as the plan. Returns {"ok", "problems", "shares", ...}."""
    project = store.load_project(pid)
    plan, settings = synced_plan(pid), channel_settings(project)
    texts, timings = voice(plan)
    # no limit of sentences a frame (user, 21 November 2026: «це обмеження ми прибираємо взагалі»): a limit cut one
    # continuous scene of the Jupiter film into two frames that jumped against each other
    targets = shares(settings)
    labels = {key: planner.LABELS.get(key, key) for key in targets}
    if not isinstance(frames, list) or not frames:
        raise store.StudioError("Передайте кадри: список frames")
    problems, groups, kinds, ideas, musics, expected = [], [], [], [], [], 1
    for index, frame in enumerate(frames, 1):
        numbers = frame.get("sentences") if isinstance(frame, dict) else None
        if not isinstance(numbers, list) or not numbers or not all(isinstance(n, int) and not isinstance(n, bool) for n in numbers):
            problems.append(f"Кадр {index}: sentences має бути списком номерів речень")
            continue
        if numbers != list(range(expected, expected + len(numbers))):
            problems.append(f"Кадр {index}: речення мають іти підряд від {expected}, а тут {numbers}")
        kind = frame.get("format")
        if kind not in targets:
            problems.append(f"Кадр {index}: формату «{kind}» канал не використовує; можна: " + ", ".join(targets))
        expected = numbers[-1] + 1
        groups.append(numbers)
        kinds.append(kind)
        ideas.append(str(frame.get("idea") or frame.get("visual") or "").strip())
        musics.append(str(frame.get("music") or "").strip().lower()[:30])
    if not problems and expected - 1 != len(texts):
        problems.append(f"Кадри покривають речення 1–{expected - 1}, а в озвучці їх {len(texts)}")
    if problems:
        return {"ok": False, "problems": problems}
    # one continuous scene is one frame (user, 25 November 2026: «та сама сцена, але розбита на 4 кадри»): an idea that
    # says it goes on from the frame before, in the same format, belongs to that frame
    for index in range(1, len(kinds)):
        if kinds[index] == kinds[index - 1] and CONTINUES.match(ideas[index] or ""):
            problems.append(f"Кадр {index + 1} продовжує сцену кадру {index} («{ideas[index][:60]}…»): безперервна сцена має бути одним "
                            f"кадром, об'єднай їхні речення в один кадр")
    for number, (wanted, kind) in enumerate(zip(opening(settings, force_host=not lenient), kinds), 1):
        if wanted and kind != wanted:
            problems.append(f"Кадр {number} за початком ролика в налаштуваннях каналу має бути «{labels.get(wanted, wanted)}»")
    ending = closing(settings)
    for offset, wanted in enumerate(ending):
        index = len(kinds) - len(ending) + offset
        if wanted and 0 <= index < len(kinds) and kinds[index] != wanted:
            problems.append(f"Кадр {index + 1} за кінцем ролика в налаштуваннях каналу має бути «{labels.get(wanted, wanted)}»")
    planned = {tuple(group): kind for group, kind in zip(groups, kinds)}
    keep = kept_host_frames(project)
    for group in keep:
        if planned.get(tuple(group)) != "host":
            problems.append(f"Кадр ведучого з реченнями {group[0]}–{group[-1]} уже знятий у HeyGen і стоїть на таймлайні: лиши його "
                            f"окремим кадром host із тими самими реченнями")
    run = 1
    for index in range(1, len(kinds)):
        run = run + 1 if kinds[index] == kinds[index - 1] else 1
        if run > RUN_LIMIT and kinds[index] not in planner.UNLIMITED_RUN_FORMATS:
            problems.append(f"Кадри {index + 2 - run}–{index + 1}: понад {RUN_LIMIT} кадрів «{labels[kinds[index]]}» поспіль")
            run = 1
    duration = float(plan["timing"]["audio"]["duration"])
    try:
        filmed_groups = {tuple(group) for group in keep}
        insets = [(planner.HOST_INSET, planner.HOST_INSET_END) if kind == "host" and tuple(group) not in filmed_groups else 0 for kind, group in zip(kinds, groups)]
        sentence_groups = [[texts[n - 1] for n in group] for group in groups]
        times = planner.aligned_times(sentence_groups, timings, duration, None, insets)
        spoken_times = planner.aligned_times(sentence_groups, timings, duration, None)   # a host's length is his whole phrase
    except ValueError as error:
        raise store.StudioError(str(error)) from None
    seconds = {key: 0.0 for key in targets}
    for kind, (start, end) in zip(kinds, times):
        seconds[kind] += end - start
    # a host frame is short, a phrase or two (user, 26 November 2026: frame 20 of Астрофізика UA, 10 words in 4.1 s, is the
    # kind; frame 11, 23 words, the most; frame 63, 28 words in 11.9 s, too long: a long take shows HeyGen's avatar
    # repeating itself). On times estimated from the script it is counted in words; on the voice's own times, in seconds.
    # The first frame, when the channel makes it with Avatar IV, is free of this.
    if "host" in targets:
        estimated = (plan.get("timing") or {}).get("status") == "script_estimate"
        free = next((i for i, kind in enumerate(kinds) if kind == "host"), None) if avatar_iv_first(project) else None
        filmed = {tuple(group) for group in keep}
        # a host frame the channel's «Початок»/«Кінець ролика» puts at a fixed place gets whatever sentence falls there: it
        # may be long (PARALAXE, sentences of 10–12 s at frame 2 and the penultimate), so the length limit leaves it alone
        start_rules = [item for item in (settings.get("opening_sequence") or [])[:OPENING_FRAMES]] if isinstance(settings.get("opening_sequence"), list) else []
        end_rules = [item for item in (settings.get("closing_sequence") or [])[-OPENING_FRAMES:]] if isinstance(settings.get("closing_sequence"), list) else []
        placed = {i for i, wanted in enumerate(start_rules) if wanted == "host"} | {
            len(kinds) - len(end_rules) + j for j, wanted in enumerate(end_rules) if wanted == "host"}
        for i, kind in enumerate(kinds):
            if kind != "host" or i == free or tuple(groups[i]) in filmed:   # a filmed host frame stays as it is
                continue
            if i in placed:
                continue
            words = sum(len(texts[n - 1].split()) for n in groups[i])
            length = spoken_times[i][1] - spoken_times[i][0]
            if estimated and words > HOST_MAX_WORDS:
                problems.append(f"Кадр {i + 1} (ведучий): {words} слів, а ведучому до {HOST_MAX_WORDS}, найкраще близько "
                                f"{HOST_GOOD_WORDS}. Дай ведучому коротшу фразу, а довге речення іншому формату")
            elif estimated and words < HOST_MIN_WORDS:
                problems.append(f"Кадр {i + 1} (ведучий): {words} слів, а ведучому щонайменше {HOST_MIN_WORDS}: пів секунди з кожного "
                                f"боку кадру відходять сусідам. Дай ведучому довшу фразу або віддай цю іншому формату")
            elif not estimated and length < HOST_MIN_SECONDS:
                problems.append(f"Кадр {i + 1} (ведучий): {length:.1f} с, а ведучому щонайменше {HOST_MIN_SECONDS:g} с: пів секунди з "
                                f"кожного боку кадру відходять сусідам. Дай ведучому довшу фразу або віддай цю іншому формату")
            elif not estimated and length > HOST_MAX_SECONDS + HOST_SECONDS_SLACK:
                problems.append(f"Кадр {i + 1} (ведучий): {length:.1f} с, а ведучого показуй до {HOST_MAX_SECONDS:g} с. "
                                f"Дай ведучому коротку фразу, а довгу іншому формату")
    if settings.get("host_even_distribution") and "host" in targets:
        hosts = [i for i, kind in enumerate(kinds) if kind == "host"]
        if any(b == a + 1 for a, b in zip(hosts, hosts[1:])):
            problems.append("Ведучий не може бути у двох кадрах поспіль")
        # the channel's own «Кінець ролика» names the last frame's format and wins over this general rule (user, 26 November
        # 2026: Астрофізика UA closes on Razgon; the director stopped between the two rules)
        if not lenient and kinds and kinds[-1] != "host" and not (closing(settings) or [None])[-1] and "host" not in closing(settings):
            problems.append("Останній кадр ролику має бути з ведучим")
        if hosts:
            starts = [times[i][0] for i in hosts]
            ideal = duration / len(hosts)
            # a long stretch with no phrase short enough for the host cannot hold him (PARALAXE: none of 2.5–3 s between 9:24
            # and 15:38): only a gap that has such a phrase inside counts as uneven
            fits = [timing["start"] for timing in timings
                    if HOST_MIN_SECONDS <= timing["end"] - timing["start"] <= HOST_MAX_SECONDS + HOST_SECONDS_SLACK]
            spans = list(zip(starts, starts[1:] + [duration]))
            if not lenient and any(b - a > ideal * 2 and any(a < t < b for t in fits) for a, b in spans):
                problems.append("Розподіліть ведучого рівномірно по всьому ролику: завелика перерва між появами")
    covered = sum(seconds.values()) or 1
    actual = {key: round(100 * value / covered, 1) for key, value in seconds.items()}
    for key, target in targets.items():
        # the host's share is a ceiling: with few short phrases in the voice there are fewer host frames, and that is
        # right (user, 26 November 2026: «якщо не буде там тих 15%, ну нічого страшного»)
        if key == "host" and actual[key] < target:
            continue
        # the studio's own rescue of a stuck plan moves a few host frames to other formats and lets the shares drift
        if not lenient and key not in settings.get('weights_auto', []) and abs(actual[key] - target) > SHARE_TOLERANCE:
            problems.append(f"«{labels[key]}»: {actual[key]:.1f}% тривалості замість {target:.1f}% (допуск ±{SHARE_TOLERANCE:g})")
    # code animation has a ceiling on every channel, «Авто» or not (user, 2 December 2026: «більше 10 ніколи… може бути
    # 11, 12, типу случайно»)
    ceiling = store.CODE_ANIMATION_CAP + store.CODE_ANIMATION_SLACK
    if not lenient and actual.get("animation", 0) > ceiling:
        problems.append(f"«{planner.LABELS['animation']}»: {actual['animation']:.1f}% тривалості, а в жодному ролику її не більше "
                        f"{store.CODE_ANIMATION_CAP}% (випадково до {ceiling}%): дай частині цих кадрів інший формат каналу")
    result = {"ok": not problems, "problems": problems, "frames": len(groups), "shares": actual, "targets": targets,
              "auto_formats": settings.get('weights_auto', [])}
    if problems or dry_run:
        return result
    made = []
    for number, (group, kind, idea, music, (start, end), inset) in enumerate(zip(groups, kinds, ideas, musics, times, insets), 1):
        frame = {"number": number, "start": round(start, 3), "end": round(end, 3), "sentences": [texts[n - 1] for n in group],
                 "sentence_timings": [dict(timings[n - 1]) for n in group], "format": kind}
        if inset:
            frame["host_inset"], frame["host_inset_end"] = inset   # its edges sit inside the host's speech (planner.aligned_times)
        if idea:
            frame["visual"] = idea
        if music:
            frame["music"] = music   # the director's music mark (music_library.frame_marks)
        made.append(frame)
    new_plan = dict(plan, frames=made, frame_source=planner.DIRECTOR_FRAME_SOURCE, opening_clip_split=False,
                    settings_snapshot=settings, settings_signature=planner.settings_signature(settings),
                    settings_scope="project" if project.get("plan_weights") is not None else "channel")
    new_plan.pop("director_stale", None)
    new_plan["report"] = dict(plan.get("report", {}), frames=len(made), format_seconds={key: round(value, 3) for key, value in seconds.items()})
    try:
        planner.validate_synced_plan(new_plan, duration)
    except ValueError as error:
        raise store.StudioError(str(error)) from None
    store.attach_plan(pid, new_plan)
    return result


HOST_PROBLEM = re.compile(r"^Кадр (\d+) \(ведучий\): ")


def rescue(pid: str, path=None) -> dict | None:
    """«Створити відео» must end in a film, not in the director's prose (user, 29 November 2026: «я нажав кнопку створити,
    все, створюється ролик… а зараз він мені відповідає там прямо в студії… для чого це мені треба?»). When the director
    stops without a saved plan, the studio takes the frames it left in director-frames.json and, if only the host's rules
    are in the way, gives the offending host frames a neighbouring-free format of the channel and saves the plan itself:
    a host frame too long, or the later of two in a row; the last-frame and evenness rules are dropped. Anything else
    (sentences, formats, shares) stays the director's. Returns the saved result, or None."""
    source = path or store.project_dir(pid) / "director-frames.json"
    data = store.read_json(source, None)
    frames = data.get("frames") if isinstance(data, dict) else data
    if not isinstance(frames, list) or not frames:
        return None
    frames = [dict(frame) for frame in frames if isinstance(frame, dict)]
    settings = channel_settings(store.load_project(pid))
    targets = shares(settings)
    spare = [key for key, _ in sorted(targets.items(), key=lambda item: -item[1]) if key not in ("host", "text")]
    spare = [key for key in spare if key != "animation"] or spare   # code animation has a ceiling: it is not the spare format
    if not spare:
        return None
    start_rules = (settings.get("opening_sequence") or [])[:OPENING_FRAMES] if isinstance(settings.get("opening_sequence"), list) else []
    end_rules = (settings.get("closing_sequence") or [])[-OPENING_FRAMES:] if isinstance(settings.get("closing_sequence"), list) else []
    placed = {i for i, wanted in enumerate(start_rules) if wanted == "host"} | {
        len(frames) - len(end_rules) + j for j, wanted in enumerate(end_rules) if wanted == "host"}

    def swap(i):
        around = {frames[j].get("format") for j in (i - 1, i + 1) if 0 <= j < len(frames)}
        frames[i]["format"] = next((key for key in spare if key not in around), spare[0])
        frames[i]["idea"] = (frames[i].get("idea") or "").strip() or "кадр замість ведучого"

    changed = 0
    for _ in range(6):
        result = apply(pid, frames, dry_run=True, lenient=True)
        if result.get("ok"):
            saved = apply(pid, frames, lenient=True)
            if saved.get("ok"):
                store.atomic_json(source, {"frames": frames})
                return {**saved, "repaired": changed}
            return None
        problems = result.get("problems") or []
        fixable = [p for p in problems if HOST_PROBLEM.match(p) or "двох кадрах поспіль" in p]
        if len(fixable) != len(problems):
            return None   # something else than the host: the director's to fix, not the studio's
        for problem in fixable:
            match = HOST_PROBLEM.match(problem)
            if match and "щонайменше" not in problem:
                i = int(match.group(1)) - 1
                if i not in placed:
                    swap(i); changed += 1
            elif "двох кадрах поспіль" in problem:
                hosts = [i for i, frame in enumerate(frames) if frame.get("format") == "host"]
                for a, b in zip(hosts, hosts[1:]):
                    if b == a + 1:
                        target = b if b not in placed else a if a not in placed else None
                        if target is not None:
                            swap(target); changed += 1
                        break
            elif match:   # too short a host phrase
                i = int(match.group(1)) - 1
                if i not in placed:
                    swap(i); changed += 1
    return None
