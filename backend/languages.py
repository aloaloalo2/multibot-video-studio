"""The «Мови» tab: an episode's voice in other languages, and its thumbnail with the words translated.

The user (2 November 2026): «вкладку в проекті після превью мультиязик… перекладаємо сценарій… озвучуємо через апі з тим
самим голосом… вибрати язик… ціну… послухати превью»; «відео ролик перекладати я поки не хочу, лише аудіо і превью».

For each language the author picks:
1. the script and the video's title are translated by DeepSeek through OpenRouter (the studio's key); the author may
   correct the text before it is voiced;
2. the author's own voice is cloned once a provider from a minute of the episode's voice (ElevenLabs or Fish Audio, the
   author's key in the studio's settings) and a short sample is voiced first, to be heard before paying for the whole;
3. the whole text is voiced in parts, glued, brought to the studio's level (−16 LUFS) and fitted to the video's length
   (sped up by at most FIT_MAX when longer, silence after when shorter), so it goes to YouTube as an audio track;
4. the cover is redrawn by Codex with only its words translated.

Work files stay in the studio (data/projects/<id>/languages/<code>); the voice, the text and the thumbnail are copied
next to the video, «<episode>/Мови/<language>/», while the episode folder exists.
"""
from __future__ import annotations

import hashlib
import platform_os
import functools
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager
from pathlib import Path

import credentials
import dubbing_fit
import language_mix
import language_defaults
import language_thumbnails
import image_delivery
import language_quality
import eleven_api
import heygen_voice
import eleven_voices
import voice_cache
import narration_pacing
import narration_audio
import narration_profile
import numeric_comparison
import translation_budget
import translation_recovery
import translation_linguist
import translation_costs
import store
import job_timing

LANGUAGES = {
    "en": ("English", "англійська"), "uk": ("Українська", "українська"), "ru": ("Русский", "російська"),
    "de": ("Deutsch", "німецька"), "es": ("Español", "іспанська"), "fr": ("Français", "французька"),
    "pt": ("Português", "португальська"), "it": ("Italiano", "італійська"), "pl": ("Polski", "польська"),
    "tr": ("Türkçe", "турецька"), "nl": ("Nederlands", "нідерландська"), "hi": ("हिन्दी", "гінді"),
    "ar": ("العربية", "арабська"), "ja": ("日本語", "японська"), "ko": ("한국어", "корейська"), "zh": ("中文", "китайська"),
    "id": ("Bahasa Indonesia", "індонезійська"), "cs": ("Čeština", "чеська"), "ro": ("Română", "румунська"),
    "kk": ("Қазақша", "казахська"),
}
# English names for the translator's brief
ENGLISH = {"en": "English", "uk": "Ukrainian", "ru": "Russian", "de": "German", "es": "Spanish", "fr": "French",
           "pt": "Portuguese", "it": "Italian", "pl": "Polish", "tr": "Turkish", "nl": "Dutch", "hi": "Hindi",
           "ar": "Arabic", "ja": "Japanese", "ko": "Korean", "zh": "Simplified Chinese", "id": "Indonesian",
           "cs": "Czech", "ro": "Romanian", "kk": "Kazakh"}

# Conservative product allowlist: do not infer a country's flag from a shared language.
THUMBNAIL_FLAGS = {
    "uk": {"code":"UA","name":"Україна","english":"Ukraine","flag":"🇺🇦"},
    "pl": {"code":"PL","name":"Польща","english":"Poland","flag":"🇵🇱"},
    "ja": {"code":"JP","name":"Японія","english":"Japan","flag":"🇯🇵"},
    "cs": {"code":"CZ","name":"Чехія","english":"Czechia","flag":"🇨🇿"},
    "id": {"code":"ID","name":"Індонезія","english":"Indonesia","flag":"🇮🇩"},
    "kk": {"code":"KZ","name":"Казахстан","english":"Kazakhstan","flag":"🇰🇿"},
}

# What one voiced character costs, as the providers' price pages said on 2 November 2026; shown as an estimate.
PROVIDERS = {
    "elevenlabs": {"name": "ElevenLabs", "per_char": None, "bytes": False, "unit": "credits",
                   "note": "Кредити ElevenLabs"},
    "fishaudio": {"name": "Fish Audio", "per_char": 15 / 1_000_000, "bytes": True,
                  "note": "Голос копіюється з прикладу нижче"},
    "heygen": {"name": "HeyGen", "bytes": False, "note": "Голос HeyGen для цієї мови"},
}
ELEVEN = "https://api.elevenlabs.io/v1"
ELEVEN_MODEL = eleven_api.DEFAULT_MODEL
FISH = "https://api.fish.audio"
# Fish's engines (user, 2 November 2026: «там безкоштовно… є різні рушії в фіші»): S2.1 Pro Free costs nothing under
# fair use; the paid ones bill UTF-8 bytes. Every one clones the voice inline from a reference in the request
# (MessagePack), so no voice model is created: a free account's model limit is 0.
FISH_ENGINES = {"s2.1-pro-free": {"name": "S2.1 Pro Free", "per_char": 0.0, "note": "безкоштовно"},
                "s2.1-pro": {"name": "S2.1 Pro", "per_char": 15 / 1_000_000, "note": "платний, потрібен баланс API Fish"},
                # the expressive one (user: «чому драма не додав»): Fish's docs give $50 per million UTF-8 bytes, and a launch
                # promotion of $10 until 12 November 2026, 17:00 UTC; S1 left the list as an old model (user, 2 November 2026)
                "drama-3": {"name": "Drama 3", "per_char": 50 / 1_000_000, "promo": (10 / 1_000_000, 1794502800),
                            "note": "найвиразніший, $10 за 1 млн байтів до 12 листопада, потім $50"}}
FISH_ENGINE = "s2.1-pro-free"
TRANSLATE_CHUNK = 5000
DEEPSEEK_TRANSLATION_MODEL = "deepseek/deepseek-v4.1-flash-1017"
DEFAULT_TRANSLATION_MODEL = "minimax/minimax-m3.1-flash"
# Reasoning support checked against OpenRouter's public model catalog, 3 November 2026.
TRANSLATION_MODELS = {
    DEFAULT_TRANSLATION_MODEL: {"name": "MiniMax M3.1 Flash", "reasoning": {"effort": "low"}},
}
TRANSLATION_REPAIR_MODEL = DEEPSEEK_TRANSLATION_MODEL
TRANSLATION_REQUEST_MODELS = {**TRANSLATION_MODELS,
    TRANSLATION_REPAIR_MODEL: {"name": "DeepSeek V4.1 Flash", "reasoning": {"enabled": False}}}
VOICE_CHUNK = 2400
SAMPLE_CHARS = 900           # about a minute (user, 2 November 2026: «дозволь слухати більше»)
FIT_MAX = dubbing_fit.MAX_SPEED
TIMEOUT = 300
# Jobs run side by side (user, 2 November 2026: «перекладалось текст, я нажав перекласти превью, і воно зупиняє
# переклад?»): one a language for its text and voice (they share the text), and one a language for its thumbnail; other
# languages go on at the same time. A job's key is «<pid>|<code>|<group>»; its slot in the state is «<code>|<group>».
ACTIVE: set[str] = set()
CANCEL: set[str] = set()      # jobs the author stopped
PROCS: dict[str, subprocess.Popen] = {}


def group_of(kind: str) -> str:
    return "thumbnail" if kind == "thumbnail" else "voice"


def job_key(pid: str, code: str, group: str) -> str:
    return f"{pid}|{code}|{group}"


def active_projects() -> set[str]:
    return {key.split("|", 1)[0] for key in ACTIVE.copy()}


def busy(pid: str, code: str | None = None, group: str | None = None) -> bool:
    for key in ACTIVE.copy():
        own, own_code, own_group = key.split("|")
        if own == pid and (code is None or own_code == code) and (group is None or own_group == group):
            return True
    return False
LOCK = threading.RLock()


class Stop(Exception):
    pass


_VIEW = threading.local()


@contextmanager
def project_reads():
    """Within one read-only view, load each project once: `store.load_project` re-anchors every join of the
    timeline (0.3 s on a long film) and the overview asked for it about twenty times."""
    previous = getattr(_VIEW, "projects", None)
    _VIEW.projects = previous if previous is not None else {}
    try:
        yield
    finally:
        _VIEW.projects = previous


def view_memo(key, compute):
    """Reuse a value within the current read-only view (`project_reads`); outside one, compute it.
    `key` may be a function, so a key that stats files costs nothing outside a view."""
    memo = getattr(_VIEW, "projects", None)
    if memo is None:
        return compute()
    key = key() if callable(key) else key
    if key not in memo:
        memo[key] = compute()
    return memo[key]


def _stamp(path: Path):
    try:
        stat = path.stat()
        return stat.st_mtime_ns, stat.st_size
    except OSError:
        return None


def project_for(pid: str) -> dict:
    memo = getattr(_VIEW, "projects", None)
    if memo is None:
        return store.load_project(pid)
    try:
        stat = store.project_path(pid).stat()
        stamp = (pid, stat.st_mtime_ns, stat.st_size)
    except (OSError, store.StudioError):
        stamp = (pid, None)
    if stamp not in memo:
        memo[stamp] = store.load_project(pid)
    return memo[stamp]


def lang_name(code: str) -> str:
    return LANGUAGES[code][1]


def check_code(code: str) -> str:
    if code not in LANGUAGES:
        raise store.StudioError("Невідома мова", 404)
    return code


def work_dir(pid: str, code: str | None = None) -> Path:
    base = store.project_dir(pid) / "languages"
    return base / code if code else base


def state_path(pid: str) -> Path:
    return work_dir(pid) / "languages.json"


def load_state(pid: str) -> dict:
    data = store.read_json(state_path(pid), {})
    data = data if isinstance(data, dict) else {}
    for job in [data.get("job"), *(data.get("jobs") or {}).values()]:
        if isinstance(job, dict) and job.get("status") == "running" and job_key(pid, job.get("code"), group_of(job.get("kind", ""))) not in ACTIVE and not job_owner_alive(job):
            job.update(status="failed", error="Студію перезапустили під час роботи. Спробуйте ще раз.")
    return data


def job_owner_alive(job: dict) -> bool:
    owner=job.get('owner_pid')
    if not isinstance(owner,int) or owner<=0 or owner==os.getpid():return False
    try:platform_os.kill(owner,0)
    except OSError:return False
    return True


def save_state(pid: str, data: dict) -> None:
    work_dir(pid).mkdir(parents=True, exist_ok=True)
    store.atomic_json(state_path(pid), data)


def update(pid: str, change) -> dict:
    with LOCK:
        data = load_state(pid)
        change(data)
        save_state(pid, data)
        return data


def episode_dir(project: dict, code: str) -> Path | None:
    """«<episode>/Мови/<language>» next to the video, while the episode folder is there."""
    folder = Path(project.get("episode_path") or "")
    if project.get("episode_path") and folder.is_dir():
        return folder / "Мови" / LANGUAGES[code][0]
    return None


def source(project: dict) -> dict:
    """The episode's script, title, voice and its length."""
    plan = store.load_project_narration(project["id"]) or {}
    script = (plan.get("script") or plan.get("spoken_script") or "").strip()
    folder = Path(project.get("episode_path") or "")
    if not script and project.get("episode_path") and (folder / "Сценарий.txt").is_file():
        script = (folder / "Сценарий.txt").read_text(encoding="utf-8", errors="replace").strip()
    title = (store.episode_title(folder) if project.get("episode_path") and folder.is_dir() else None) or project["name"]
    audio = ((plan.get("timing") or {}).get("audio") or {})
    voice = voice_file(project, audio, plan)
    duration = (store.media_duration(voice) if voice else None) or audio.get("duration")
    return {"script": script, "title": title, "voice": voice, "duration": float(duration) if duration else None}


def voice_file(project: dict, audio: dict, plan: dict | None = None) -> Path | None:
    """The episode's own voice, looked for the way the plan's player does and further (user, 2 November 2026: «Не
    знайдено озвучку випуску»): the plan's asset; the recording the studio levels to 100% (`audio_gain`), as timings
    attached by a path name the voice by an id made before the project had the file; a file path in the timings; the
    longest sound clip on the timeline that starts the film and is not music."""
    def candidates():
        # Lazily, in the same order: the plan's asset usually resolves at once, and measuring every
        # sound clip's gain (`voice_gains`) took seconds on a film with hundreds of effects.
        yield audio.get("asset_id")
        import audio_level
        try:
            yield from project.get("audio_gain") or audio_level.voice_gains(project, plan)
        except (OSError, ValueError, store.StudioError):
            pass
        clips = sorted((clip for track in project.get("tracks", []) for clip in track.get("clips", [])
                        if clip.get("kind") == "audio" and float(clip.get("start") or 0) < 1
                        and "музик" not in (clip.get("title") or "").lower() and "music" not in (clip.get("title") or "").lower()),
                       key=lambda clip: -float(clip.get("duration") or 0))
        yield from (clip.get("asset_id") for clip in clips)
    tried = set()
    for aid in candidates():
        if not aid or aid in tried:
            continue
        tried.add(aid)
        try:
            path = Path(store.resolve_asset(project, aid)["path"])
        except (store.StudioError, KeyError, OSError):
            continue
        if path.is_file():
            return path
    for key in ("path", "source_path", "file"):
        path = Path(str(audio.get(key) or ""))
        if audio.get(key) and path.is_file():
            return path
    # an animated episode: the voice its Razgon project keeps (config.json's voiceover)
    try:
        link = store.razgon_link(project)
        config = store.read_json(Path(link["project"]) / "config.json", None) if link else None
        if isinstance(config, dict) and config.get("voiceover") and (Path(link["project"]) / config["voiceover"]).is_file():
            return Path(link["project"]) / config["voiceover"]
    except (OSError, ValueError, KeyError, TypeError, store.StudioError):
        pass
    return None


def price(provider: str, text: str, engine: str | None = None) -> float | None:
    """What voicing the text costs; None when the provider names no price for the engine."""
    spec = PROVIDERS[provider]
    if provider == "heygen":
        return heygen_voice.estimate({'text':text,'heygen_model':heygen_voice.model_id(engine)})['amount']
    if provider == "elevenlabs":
        rate = eleven_api.estimate_rate(engine or ELEVEN_MODEL)
        return round(len(text) * rate, 2) if rate is not None else None
    fish = FISH_ENGINES.get(engine or FISH_ENGINE, FISH_ENGINES[FISH_ENGINE]) if provider == "fishaudio" else None
    rate = (fish["promo"][0] if fish.get("promo") and time.time() < fish["promo"][1] else fish["per_char"]) if fish else spec["per_char"]
    if rate is None:
        return None
    return round(len(text.encode("utf-8") if spec["bytes"] else text) * rate, 2)


def voice_estimate(pid: str, code: str, provider: str, text: str) -> dict:
    """Only missing exact takes are billable; fitting and joining are local."""
    engine=provider_engine(pid,provider,code)
    segments=synced_segments(pid,code)
    texts=line_texts(pid,code) if segments else chunks(text,VOICE_CHUNK)
    identity,aliases=voice_cache_context(pid,code,provider)
    cached=voice_cache.candidates(work_dir(pid,code),identity,aliases)
    missing=list(dict.fromkeys(t for t in texts if t not in cached))
    outgoing="".join(missing)
    estimate_price=fixed_price(provider,engine)
    costs=[estimate_price(line) for line in missing]
    base=round(sum(costs),6 if provider=='heygen' else 2) if all(cost is not None for cost in costs) else None
    return {"base":base,"paid_timing_retries":False,
            "total":len(texts),"reused":len(texts)-len(missing),"generate":len(missing),
            "characters":len(outgoing),
            "unit":"credits" if provider=="elevenlabs" else "usd"}


# Sampling controls variation, not speaker similarity. Drama starts at the hosted API's standard 0.7 / 0.7;
# an engine keeps its own choice so switching from S2 does not carry its livelier setting into Drama.
FISH_STYLES = {"exact": {"name": "Стабільніше", "temperature": 0.5, "top_p": 0.6},
               "normal": {"name": "Звичайно", "temperature": 0.7, "top_p": 0.7},
               "lively": {"name": "Живіше", "temperature": 0.9, "top_p": 0.8}}
FISH_STYLE = "lively"           # user, 2 November 2026: «живіше варіант краще озвучує… на ру»
FISH_ENGINE_STYLES = {"drama-3": "normal"}


def fish_style(pid: str, code: str | None = None) -> str:
    data = narration_settings(pid,code)
    engine = fish_engine(pid,code)
    styles = data.get("fish_styles")
    style = styles.get(engine) if isinstance(styles, dict) else data.get("fish_style")
    return style if style in FISH_STYLES else FISH_ENGINE_STYLES.get(engine, FISH_STYLE)


def fish_engine(pid: str, code: str | None = None) -> str:
    engine = narration_settings(pid,code).get("fish_engine")
    return engine if engine in FISH_ENGINES else FISH_ENGINE


def eleven_engine(pid: str, code: str | None = None) -> str:
    return narration_settings(pid,code).get("eleven_engine") or ELEVEN_MODEL


def narration_settings(pid: str, code: str | None = None) -> dict:
    """Resolve absent choices from channel defaults without replacing explicit episode choices."""
    found = view_memo(lambda: ("narration", pid, code, _stamp(state_path(pid))), lambda: _narration_settings(pid, code))
    return {**found, "fish_styles": dict(found["fish_styles"])}


def _narration_settings(pid: str, code: str | None = None) -> dict:
    saved=language_defaults.settings(project_for(pid)['channel_id'],code)
    data=load_state(pid)
    if code:
        data={**data,**((data.get('languages') or {}).get(code,{}).get('narration') or {})}
    styles={**(saved.get('fish_styles') or {}),**(data.get('fish_styles') or {})}
    if not isinstance(data.get('fish_styles'),dict) and data.get('fish_style') in FISH_STYLES:
        styles[data.get('fish_engine') or saved.get('fish_engine') or FISH_ENGINE]=data['fish_style']
    return {**saved,**data,'fish_styles':styles}


def provider_engine(pid: str, provider: str, code: str | None = None) -> str:
    if provider == 'heygen':
        return heygen_voice.model_id(narration_settings(pid,code).get('heygen_model'))
    return eleven_engine(pid,code) if provider == "elevenlabs" else fish_engine(pid,code)


def narration_choices(pid: str, code: str | None = None) -> dict:
    data=narration_settings(pid,code)
    return {'provider':data.get('provider') if data.get('provider') in PROVIDERS else 'fishaudio',
            'eleven_engine':eleven_engine(pid,code),'fish_engine':fish_engine(pid,code),
            'heygen_model':heygen_voice.model_id(data.get('heygen_model')),'heygen_voice_id':data.get('heygen_voice_id') or '',
            'fish_style':fish_style(pid,code),'fish_styles':dict(data.get('fish_styles') or {})}


def text_hash(pid: str, code: str) -> str:
    path = work_dir(pid, code) / "text.txt"
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.is_file() else ""


def made_with(pid: str, provider: str, code: str) -> dict:
    """What a voicing was made with: the voice (provider, engine, likeness, example) and the text, so the card shows a
    voicing only while all of it still holds (user, 2 November 2026: «щоб воно дівалось після будь-яких змін, бо не
    ясно, хто це згенерив»)."""
    model=provider_engine(pid,provider,code)
    if provider=='heygen':engine=heygen_voice.MODELS[model]
    elif provider=='elevenlabs':engine=(eleven_api.model(model) or {}).get('name')
    else:engine=FISH_ENGINES[model]['name']
    style = FISH_STYLES.get(fish_style(pid,code), {}).get("name") if provider == "fishaudio" else None
    return {"voice_key": voice_key(pid, provider, code), "text_hash": text_hash(pid, code),
            "made_by": " · ".join(part for part in (PROVIDERS[provider]["name"], engine, style) if part)}


def voice_current(pid: str, code: str, voice: dict) -> bool:
    """A voicing made before this check knew its settings counts as current until something is voiced again."""
    if not voice_matches_text(pid,code,voice):
        return False
    if translation_check(pid, code)['state'] != 'ok' or voice_language_check(pid, code)['state'] != 'ok':
        return False
    if voice.get('identity'):
        return voice['identity']==voice_cache_context(pid,code,voice.get('provider') or 'fishaudio')[0]
    if not voice.get("voice_key"):
        return True
    return voice["voice_key"] == voice_key(pid, voice.get("provider") or "fishaudio", code) and voice.get("text_hash") == text_hash(pid, code)


def voice_matches_text(pid: str, code: str, voice: dict) -> bool:
    if voice.get('text_hash'):
        return voice['text_hash']==text_hash(pid,code)
    request=store.read_json(work_dir(pid,code)/'parts/request.json',{}) or {}
    if request.get('translations'):
        return request['translations']==line_texts(pid,code)
    return False


def completed_voice_phrases(pid: str, code: str, voice: dict) -> list[dict]:
    """Only timing belonging to the published audio, never a half-finished retry."""
    work=work_dir(pid,code)
    saved=store.read_json(work/'voice-timing.json',{}) or {}
    if (voice.get('made_at') and saved.get('made_at')==voice['made_at']
            and saved.get('text_hash')==voice.get('text_hash') and isinstance(saved.get('phrases'),list)):
        return saved['phrases']
    path=work/'parts/manifest.json'
    if not path.is_file() or path.stat().st_mtime>float(voice.get('made_at') or 0)+2:
        return []
    placed=store.read_json(path,[]) or []
    return placed if placed and all('end' in line and 'original_start' in line for line in placed) else []


def alignment_timeline(pid: str, code: str) -> dict:
    """Read-only phrase comparison in the same absolute time axis as the film."""
    check_code(code)
    project=store.load_project(pid)
    src=source(project)
    segments=synced_segments(pid,code) or segments_of(store.load_project_narration(pid) or {})
    voice=((load_state(pid).get('languages') or {}).get(code) or {}).get('voice') or {}
    current=bool(voice and final_voice(project,code) and voice_current(pid,code,voice))
    manifest=completed_voice_phrases(pid,code,voice) if current else []
    original=[{'index':n,'start':float(line['start']),'end':float(line['end']),
               'text':str(line.get('source') or line.get('text') or '')} for n,line in enumerate(segments)]
    translated=[]
    if len(manifest)==len(original):
        for n,line in enumerate(manifest):
            # Keep phrase identity exact; an incomplete or reordered manifest is
            # not the timing of the published film.
            if (int(line.get('index',n))!=n or not all(math.isfinite(float(line.get(k,-1)))
                    for k in ('start','end')) or float(line['end'])<=float(line['start'])):
                translated=[];break
            translated.append({'index':n,'start':float(line['start']),'end':float(line['end']),
                               'text':str(line.get('text') or ''),'speed':float(line.get('speed') or 1),
                               'shift':round(float(line['start'])-original[n]['start'],3)})
    status='ready' if translated else 'timing_missing' if current else 'outdated' if voice else 'missing'
    source_language=original_language(pid,project,src.get('script',''))
    comparisons=[dict(numeric_comparison.comparison(left['text'],right['text'],source_language,code),
                      index=left['index']) for left,right in zip(original,translated)]
    return {'duration':float(src.get('duration') or (original[-1]['end'] if original else 0)),
            'limit_seconds':dubbing_fit.MAX_SHIFT,'original':original,'translated':translated,
            'character_comparisons':comparisons,
            'original_audio':bool(src.get('voice')), 'translated_audio':bool(translated),
            'status':status,'alignment':dubbing_fit.alignment_report(manifest) if translated else None,
            'synchronization':dubbing_fit.synchronization_score(original,translated) if translated else None}


def files(pid: str, code: str, project: dict) -> dict:
    work = work_dir(pid, code)
    return {"samples": sorted(path.stem[len("sample-"):] for path in work.glob("sample-*.mp3")), "voice": (work / "voice.mp3").is_file() or bool(final_voice(project, code)),
            "thumbnail": bool(language_thumbnails.current_file(pid,code))}


def final_voice(project: dict, code: str) -> Path | None:
    work = work_dir(project["id"], code) / "voice.mp3"
    if work.is_file():
        return work
    folder = episode_dir(project, code)
    found = folder / f"Озвучка {LANGUAGES[code][0]}.mp3" if folder else None
    return found if found and found.is_file() else None


def cost_breakdown(pid,code):
    check_code(code)
    store.load_project(pid)
    item=load_state(pid).get('languages',{}).get(code) or {}
    return translation_costs.breakdown(work_dir(pid,code),item.get('translate_cost'))


def voice_options(pid: str) -> dict:
    """Montage switcher metadata only: no provider catalogue, prices or full scripts."""
    with store.read_snapshot(), project_reads():
        project=project_for(pid)
        data=load_state(pid)
        items=[]
        for code,item in (data.get('languages') or {}).items():
            if code not in LANGUAGES:
                continue
            voice=item.get('voice') or {}
            if voice and final_voice(project,code) and voice_current(pid,code,voice):
                items.append({'code':code,'name':LANGUAGES[code][0],'label':lang_name(code),
                              'made_at':voice.get('made_at',0)})
        return {'items':items}


def overview(pid: str, *, compact=False) -> dict:
    with project_reads():
        language_defaults.refresh_unvoiced(pid)
        with store.read_snapshot(), eleven_api.nonblocking_metadata(compact):
            return _overview(pid, compact=compact)


def _overview(pid: str, *, compact=False) -> dict:
    project = project_for(pid)
    data = load_state(pid)
    src = source(project)
    source_language=original_language(pid,project,src['script'])
    engine = fish_engine(pid)
    settings=narration_settings(pid)
    provider = settings.get("provider") if settings.get("provider") in PROVIDERS else "fishaudio"
    eleven = eleven_api.ui_catalog() if compact else eleven_api.catalog()
    items = []
    resume_segments = None
    if any((work_dir(pid, code)/'translation-draft.json').is_file()
           for code in (data.get('languages') or {}) if code in LANGUAGES):
        resume_segments = segments_of(store.load_project_narration(pid) or {})
    for code, item in (data.get("languages") or {}).items():
        if code not in LANGUAGES:
            continue
        choices=narration_choices(pid,code)
        item_provider=choices['provider']
        text = (work_dir(pid, code) / "text.txt").read_text(encoding="utf-8") if (work_dir(pid, code) / "text.txt").is_file() else ""
        estimates={key:voice_estimate(pid,code,key,text) for key in PROVIDERS} if text else {}
        samples={key:sample_options(pid,code,key,text) for key in PROVIDERS} if text else {}
        voice=dict(item.get('voice') or {})
        # Audit older completed audio too, without confusing the partial manifest
        # of a later failed attempt with the audio that is still on disk.
        if voice.get('synced') and 'alignment' not in voice:
            placed=completed_voice_phrases(pid,code,voice)
            if placed:
                voice['alignment']=dubbing_fit.alignment_report(placed)
                voice['latest']=round(max(abs(line['start']-line['original_start']) for line in placed),1)
        if voice and 'review' not in voice and not compact:
            voice['review']=dubbing_fit.review_items(completed_voice_phrases(pid,code,voice))
        if compact:
            voice.pop('review', None)
        comparison_segments=synced_segments(pid,code) or []
        item_files=files(pid,code,project)
        remote=remote_voice_ids(pid,code)
        comparison_lines=line_texts(pid,code) if comparison_segments else []
        comparison_units=([unit['source'] for unit in comparison_segments]
                          if comparison_segments and len(comparison_segments)==len(comparison_lines) else None)
        length_report=translation_budget.assessment(src['script'],text,source_language,code,
            source_units=comparison_units,translated_units=comparison_lines) if text else None
        compared=(length_report or {}).get('number_comparison') or {}
        display_letters=(compared.get('translated_chars') if compared.get('available')
                         else numeric_comparison.comparison_chars(text))
        items.append({"code": code, "name": LANGUAGES[code][0], "label": lang_name(code), "text": text, "title": item.get("title") or "",
                      "tempo_percent":dubbing_fit.language_tempo_percent(code),
                      "display_chars": display_letters, "literal_letter_chars":numeric_comparison.comparison_chars(text),
                      "translation_model": translation_model(pid, code, data),
                      "translation_resumable": translation_resumable(pid, code, src,
                          translation_model(pid, code, data), resume_segments),
                      "translated_model": item.get("translated_model") or (DEEPSEEK_TRANSLATION_MODEL if item.get("translated_at") else None),
                      "translate_cost": item.get("translate_cost"),
                      "translation_repair_model": item.get("translation_repair_model"),
                      # the tab never shows the per-phrase approval list (about 2 KB a language on every poll)
                      **({} if compact else {"translation_length_approval": item.get("translation_length_approval")
                          if (item.get('translation_length_approval') or {}).get('text_hash')==text_hash(pid,code) else None}),
                      "language_check": translation_check(pid, code, text),
                      "voice_language_check": voice_language_check(pid, code),
                      "flag_country":THUMBNAIL_FLAGS.get(code),
                      "narration": choices, "provider": item_provider,
                      "chars": display_letters, "billing_chars":len(text), "prices": {key:value["base"] for key,value in estimates.items()},
                      "translation_length":length_report,
                      "duration_check":language_mix.duration_check(item.get('voice') or {},src.get('duration')),
                      "voice_estimates": estimates,
                      "sample_prices": {key:{count:option['price'] for count,option in options.items()} for key,options in samples.items()},
                      "sample_options": samples,
                      "sample": (item.get('samples') or {}).get(voice_key(pid,item_provider,code)),
                      "files": item_files, "voice": voice,
                      "voice_current": voice_current(pid, code, item.get("voice") or {}),
                      "voice_matches_text": voice_matches_text(pid,code,item.get('voice') or {}),
                      "saved_mix": language_mix.status(project, code, item.get("saved_mix")) if item_files["voice"] else {"state": "missing"},
                      "lines": len(comparison_segments),
                      "passage": passage(text) if text else "",
                      "own_voice": ({**({"text": own["text"]} if not compact else {}), "filename": own["filename"], "duration": own["duration"], "heard": own["heard"], "stamp": own["stamp"]} if (own := own_voice(pid, code)) else None),
                      "channel_voice": ({"filename": shared["filename"], "duration": shared["duration"], "heard": shared["heard"], "stamp": shared["stamp"]}
                                        if not item.get("use_original_voice") and (shared := channel_voice(project.get("channel_id"), code)) else None),
                      "voice_key": voice_key(pid, item_provider, code),
                      "remote_voice_ids":remote,
                      "fish_model": bool(remote.get("fishaudio") or (voice_for(pid, code) or {}).get("fish_model")), "sample_provider": item.get("sample_provider"),
                      "folder": str(episode_dir(project, code) or "")})
    configured = {item["id"]: item["configured"] for item in credentials.providers()}
    source_display=numeric_comparison.source_comparison_chars(src['script'],source_language,
        [unit['source'] for unit in resume_segments] if resume_segments else None)
    return {"tempo_percent": dubbing_fit.TEMPO_PERCENT,
            "defaults": language_defaults.status(pid),"thumbnail_options":thumbnail_options(pid), "languages": [{"code": code, "name": names[0], "label": names[1]} for code, names in LANGUAGES.items()],
            "providers": [{"id": key, "name": spec["name"], "note": spec["note"], "configured": configured.get(key),
                           **({"engines": [{"id": eid, **item} for eid, item in FISH_ENGINES.items()], "engine": engine,
                               "styles": [{"id": sid, "name": item["name"]} for sid, item in FISH_STYLES.items()], "style": fish_style(pid),
                               "free": FISH_ENGINES[engine]["per_char"] == 0} if key == "fishaudio" else
                              {"engines":heygen_models(), "engine":provider_engine(pid,key)} if key=='heygen' else
                              {"engines": eleven["models"], "engine": eleven_engine(pid), "unit": "credits",
                               "price_source": eleven_api.API_PRICE_SOURCE, "price_checked": eleven_api.API_PRICE_CHECKED,
                               "verified": eleven["verified"], "connection_error": eleven.get("error"),
                               "remaining_credits": eleven.get("remaining_credits")})}
                          for key, spec in PROVIDERS.items()],
            "openrouter": configured.get("openrouter"),
            "translation_models": [{"id": model_id, "name": spec["name"]} for model_id, spec in TRANSLATION_MODELS.items()],
            "source": {"chars":source_display, "billing_chars":len(src["script"]), "display_chars":source_display, "literal_letter_chars":numeric_comparison.comparison_chars(src['script']),
                       "title": src["title"], "duration": src["duration"], "voice": bool(src["voice"]),
                       "filename": src["voice"].name if src["voice"] else None,
                       "language": source_language,
                       "estimate": {key: price(key, src["script"], provider_engine(pid, key)) for key in PROVIDERS}},
            "items": sorted(items, key=lambda item: list(LANGUAGES).index(item["code"])),
            "provider": provider, "job": data.get("job"), "jobs": list((data.get("jobs") or {}).values()),
            "channel_id": project.get("channel_id"),
            "thumbnail": bool(cover(project))}


def cover(project: dict) -> Path | None:
    import thumbnail_gen
    return thumbnail_gen.preview(project)


# ---------- keys and HTTP ----------

def key(service: str) -> str:
    if service=='heygen':return heygen_voice.key()
    try:
        # one Keychain read a service per view: the overview hashed the key for every sample and estimate
        return view_memo(("key", service), lambda: credentials.vault().read(credentials.service_name(service)))
    except RuntimeError:
        name = {"openrouter": "OpenRouter", **{k: v["name"] for k, v in PROVIDERS.items()}}[service]
        raise RuntimeError(f"Додайте ключ {name} у налаштуваннях студії («Ключі сервісів»)") from None


@job_timing.measure('service')
def request(url: str, data: bytes, headers: dict, what: str) -> bytes:
    try:
        import openrouter_http   # OpenRouter's busy providers and gateway errors are retried, unbilled
        opener = openrouter_http.urlopen if what == "OpenRouter" else urllib.request.urlopen
        with opener(urllib.request.Request(url, data=data, method="POST", headers=headers), timeout=TIMEOUT) as response:
            audio = response.read()
            return eleven_api.SpeechAudio(audio, response.headers) if what == 'ElevenLabs' else audio
    except urllib.error.HTTPError as error:
        body = error.read()[:2000].decode("utf-8", errors="replace")
        try:
            detail = json.loads(body)
            detail = detail.get("detail") or detail.get("message") or detail.get("error") or detail
            if isinstance(detail, dict):
                detail = detail.get("message") or detail.get("status") or json.dumps(detail, ensure_ascii=False)
        except ValueError:
            detail = body
        money = re.search(r"credit|balance|quota|limit|payment|subscription|plan", str(detail), re.I)
        if money and "free" in str(detail).lower() and "fish" in what.lower():
            raise RuntimeError("Цей рушій Fish платний, а на рахунку API немає коштів. Поповніть баланс API на fish.audio "
                               "(окремо від підписки на сайті) або оберіть безкоштовний рушій S2.1 Pro Free.") from None
        # Fish answers 403 «model creation limit reached (0/0). Top up API credit» to a valid key with no API balance
        hint = (" Ключ правильний, але на рахунку API цього сервісу немає коштів або тариф не дозволяє цю дію: поповніть баланс "
                "API на сайті сервісу (він окремий від звичайної підписки)." if money and error.code in (401, 402, 403, 429)
                else " Перевірте ключ." if error.code in (401, 403) else " Перевірте баланс або тариф." if error.code in (402, 429) else "")
        raise RuntimeError(f"{what}: помилка {error.code}. {str(detail)[:300]}{hint}") from None
    except OSError as error:
        raise RuntimeError(f"{what} не відповів: {error}") from None


def multipart(fields: dict, files: list[tuple[str, Path, str]]) -> tuple[bytes, str]:
    boundary = "----videokey" + uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for name, path, mime in files:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{path.name}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
                     + path.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), "multipart/form-data; boundary=" + boundary


# ---------- translation ----------

def chunks(text: str, size: int) -> list[str]:
    """Pieces of at most about `size` characters cut at paragraph ends, else at sentence ends."""
    pieces, current = [], ""
    for paragraph in re.split(r"(\n\s*\n)", text):
        units = [paragraph] if len(paragraph) <= size else re.split(r"(?<=[.!?…])\s+", paragraph)
        for unit in units:
            if current and len(current) + len(unit) + 1 > size:
                pieces.append(current.strip())
                current = ""
            current += unit if unit.startswith("\n") or not current or current.endswith("\n") else " " + unit
    if current.strip():
        pieces.append(current.strip())
    return [piece for piece in pieces if piece]


# ---------- voice ----------


def run(command: list, what: str) -> None:
    done = subprocess.run(command, capture_output=True, timeout=3600)
    if done.returncode:
        raise RuntimeError(f"Не вдалося {what}: " + done.stderr.decode(errors="replace")[-300:])


def read_text(pid: str, code: str) -> str:
    path = work_dir(pid, code) / "text.txt"
    text = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    if not text:
        raise RuntimeError("Спершу перекладіть текст")
    return text


def cached_language_check(pid, code, texts, segments):
    """Immutable language preflight keyed by exact text/timing and detector version."""
    key=hashlib.sha256(json.dumps([language_quality.VERSION,code,texts,segments],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    path=work_dir(pid,code)/'quality-cache'/f'{key}.json'
    saved=store.read_json(path,None)
    if isinstance(saved,dict) and saved.get('version')==language_quality.VERSION and saved.get('target')==code and saved.get('state') in {'ok','blocked'}:
        return saved
    report=language_quality.check(code,texts,segments)
    if report.get('state') in {'ok','blocked'}:
        store.atomic_json(path,report)
    return report


def translation_check(pid: str, code: str, text: str | None = None) -> dict:
    path = work_dir(pid, code) / 'text.txt'
    if text is None:
        text = path.read_text(encoding='utf-8') if path.is_file() else ''
    segments = segments_path(pid, code)
    return view_memo(lambda: ("text-check", pid, code, text, _stamp(segments)),
                     lambda: cached_language_check(pid, code, text, store.read_json(segments, []) or []))


def voice_language_check(pid: str, code: str) -> dict:
    """Check the actual paid-take text, even after an author corrects text.txt."""
    def key():
        parts = work_dir(pid, code) / 'parts'
        return ("voice-check", pid, code, *(_stamp(path) for path in (parts/'manifest.json', parts/'request.json',
                                                                       work_dir(pid, code)/'text.txt', segments_path(pid, code))))
    return view_memo(key, lambda: _voice_language_check(pid, code))


def _voice_language_check(pid: str, code: str) -> dict:
    parts = work_dir(pid, code) / 'parts'
    manifest = store.read_json(parts/'manifest.json', []) or []
    if isinstance(manifest, list) and manifest:
        return cached_language_check(pid, code, [str(item.get('text') or '') for item in manifest], manifest)
    request = store.read_json(parts/'request.json', {}) or {}
    if isinstance(request, dict) and request.get('translations'):
        return cached_language_check(pid, code, request['translations'], request.get('segments'))
    return translation_check(pid, code)


# ---------- thumbnail ----------


def recover_thumbnail(pid: str, code: str) -> dict:
    """Publish a completed image left by an interrupted worker, without generating again."""
    check_code(code)
    with LOCK:
        if busy(pid,code,'thumbnail'):raise store.StudioError('Генерація прев’ю ще триває.',409)
        data=load_state(pid);job=(data.get('jobs') or {}).get(f'{code}|thumbnail') or {}
        if job.get('status')!='failed':raise store.StudioError('Перерваної генерації прев’ю немає.',409)
        work=work_dir(pid,code);source=work/'thumbnail-new.png'
        if not source.is_file() or source.stat().st_mtime<float(job.get('started_at') or 0):
            raise store.StudioError('Готового результату цієї генерації не знайдено.',404)
        ACTIVE.add(job_key(pid,code,'thumbnail'))
    try:
        prompt=(work/'thumbnail-prompt.txt').read_text(encoding='utf-8') if (work/'thumbnail-prompt.txt').is_file() else ''
        result=publish_thumbnail(pid,code,source,job,prompt)
        job.update(status='done',progress=100,stage='Готово',finished_at=time.time(),recovered=True,version=result['number'])
        job.pop('error',None)
        job['slot']=f'{code}|thumbnail'
        put_job(pid,job)
    finally:
        with LOCK:ACTIVE.discard(job_key(pid,code,'thumbnail'))
    return overview(pid)


@job_timing.measure('saving')
def copy_out(project: dict, code: str, what: str) -> None:
    folder = episode_dir(project, code)
    if not folder:
        return
    name = LANGUAGES[code][0]
    source_file, target = {"text": ("text.txt", f"Текст {name}.txt"), "voice": ("voice.mp3", f"Озвучка {name}.mp3"),
                           "thumbnail": ("thumbnail.png", f"Прев'ю {name}.png")}[what]
    try:
        folder.mkdir(parents=True, exist_ok=True)
        selected=language_thumbnails.current_file(project['id'],code) if what=='thumbnail' else None
        source = selected or work_dir(project["id"], code) / source_file
        if what == 'thumbnail':
            image_delivery.copy_png(source, folder / target)
        else:
            shutil.copyfile(source, folder / target)
        if what == "text":
            title = ((load_state(project["id"]).get("languages") or {}).get(code) or {}).get("title")
            if title:
                (folder / f"Заголовок {name}.txt").write_text(title + "\n", encoding="utf-8")
    except OSError:
        pass


def guess_language(text: str) -> str | None:
    """The script's language by its letters, when the recognition did not name it."""
    sample = text[:20000].lower()
    if re.search("[іїєґ]", sample):
        return "uk"
    if re.search("[ыэъё]", sample):
        return "ru"
    if re.search("[а-я]", sample):
        return "ru"
    if re.search("[äöüß]", sample):
        return "de"
    if re.search("[ñ¿¡]", sample):
        return "es"
    # French by its own words, not by one accent («café» in English, «è» in Italian): a French channel was taken for
    # English and lost its titles' language (16 November 2026)
    french = len(re.findall(r"\b(le|la|les|des|est|une|et|pour|dans|qui|que|pas|sur|avec|du|au|ce)\b", sample))
    english = len(re.findall(r"\b(the|and|of|is|to|in|that|it|with|for|you|was)\b", sample))
    if re.search("[éèêàçœùûâîëô]", sample) and french >= 3 and french > english:
        return "fr"
    if re.search("[a-z]", sample):
        return "en"
    return None


def original_language(pid: str, project: dict, script: str) -> str | None:
    """The voice's language, found once and kept (user, 2 November 2026: «один раз має розпізнатися»): the language
    Whisper heard in the latest recognition, else a guess from the script's letters."""
    data = load_state(pid)
    if data.get("original_language") in LANGUAGES:
        return data["original_language"]
    found = None
    pointer = store.read_json(store.project_dir(pid) / "analysis-state.json", {}) or {}
    if pointer.get("job_id"):
        report = store.read_json(store.project_dir(pid) / "analysis" / pointer["job_id"] / "result.json", {}) or {}
        found = str(((report.get("engine") or {}).get("language")) or "").lower()[:2] or None
    found = found if found in LANGUAGES else guess_language(script)
    if found:
        update(pid, lambda data: data.__setitem__("original_language", found))
    return found


def original_file(pid: str) -> Path:
    """The episode's own voice, for the «Оригінал» card."""
    voice = source(store.load_project(pid))["voice"]
    if not voice or not voice.is_file():
        raise store.StudioError("Не знайдено озвучку випуску", 404)
    # at the standard level, like the translations beside it (they are made at −16 LUFS): a quiet HeyGen original
    # sounded far quieter than its translations (episode 08, 5 November 2026)
    import audio_level
    return audio_level.leveled(voice, wait=False)


def file_path(pid: str, code: str, kind: str) -> Path:
    check_code(code)
    names = {"voice": "voice.mp3", "thumbnail": "thumbnail.png", "own": "own-voice.mp3"}
    if re.fullmatch(r"sample-[a-z0-9_.\-]+", kind):
        names[kind] = kind + ".mp3"
    if kind not in names:
        raise store.StudioError("Файл не знайдено", 404)
    path = work_dir(pid, code) / names[kind]
    if kind=='thumbnail':path=language_thumbnails.current_file(pid,code) or path
    if kind == "voice" and not path.is_file():
        path = final_voice(store.load_project(pid), code) or path
    if not path.is_file():
        raise store.StudioError("Файл не знайдено", 404)
    return path


# ---------- jobs ----------

def record_automation_failure(pid: str, code: str, kind: str, message: str) -> None:
    """An automatic translation or voice that could not start (no voice example, a busy lane, a failed language check)
    shows in its language card as a failed job with the reason, not only in automation.json (16 November 2026
    stability pass: the card just stood idle). A job that runs in that lane is left alone."""
    slot = f"{code}|{group_of(kind)}"
    if job_key(pid, code, group_of(kind)) in ACTIVE:
        return
    def change(data):
        current = (data.get("jobs") or {}).get(slot) or {}
        if current.get("status") == "running":
            return
        now = time.time()
        failed = {"status": "failed", "kind": kind, "code": code, "slot": slot, "progress": 0, "automatic": True,
                  "stage": "Автоматичний запуск не вдався", "error": str(message)[:400], "started_at": now, "finished_at": now}
        data.setdefault("jobs", {})[slot] = failed
        data["job"] = failed
    update(pid, change)


def put_job(pid: str, job: dict) -> None:
    def keep(data):
        previous=(data.get('jobs') or {}).get(job['slot']) or {}
        same_run=previous.get('started_at')==job.get('started_at')
        if job.get('key') in CANCEL or (same_run and previous.get('cancel_requested')):
            job['cancel_requested']=True
            if job.get('status')=='running':
                job['stage']='Скасовуємо… зберігаємо поточну відповідь'
        data.setdefault("jobs", {})[job["slot"]] = {k: v for k, v in job.items() if k != "key"}
        data["job"] = data["jobs"][job["slot"]]
    update(pid, keep)


def progress(pid: str, job: dict, value: int, stage: str) -> None:
    if job.get("key") in CANCEL:
        raise Stop()
    job.update(progress=value, stage=stage)
    put_job(pid, job)


# Parts of this file that live in modules of their own since 4 December 2026. They import languages and reach its
# names as languages.X; they stand above WORK, which names some of them at import.
from language_translate import (  # noqa: E402,F401
    REASONING_OFF, TRANSLATION_CONTEXT, resolved_translation_model, translation_model, set_translation_model,
    translation_trace, record_translation, ask, LOCALIZATION_RULES, CONCISION_RULES, SPEECH_RULES, localization,
    target_rule, translator, UNSPOKEN, speakable, SEGMENT_GAP, SEGMENT_MAX, SYNC_SPEED, CHARS_PER_SECOND,
    TRANSLATE_LINES, segments_of, segments_path, synced_segments, TRANSLATE_AT_ONCE, translate_lines,
    translate_part, linguist_language_check, translate, translation_draft, translation_resumable,
    seed_translation_draft, before_translate, _translate, save_translation,
)
from language_examples import (  # noqa: E402,F401
    PASSAGE_CHARS, CHANNEL_VOICES, passage, channel_voice_dir, read_example, _read_example, own_voice,
    channel_voice, voice_for, REFERENCE_SECONDS, spoken_words, original_example, NO_VOICE, EXAMPLE_FILTER,
    EXAMPLE_LEVEL_VERSION, example_source_stamp, prepared_example, store_example, drop_example, save_own_voice,
    remove_own_voice, channel_voices, save_channel_voice, remove_channel_voice, channel_voice_file, heard,
)
from language_voice import (  # noqa: E402,F401
    FISH_RETRY, fish_model, announce_model, eleven_voice_metadata, remote_voice_ids, heygen_models,
    translation_heygen_voice, voice_id, speak, msgpack, sample_text_at, heygen_cache_reference, voice_key,
    voice_cache_context, drop_samples, SAMPLE_SENTENCES, sample_text, sample_pieces, sample_options, sample_prices,
    sample_sentence_count, record_voice_cost, voice_cost_metadata, sample, line_texts, archive_voice_parts,
    fixed_price, publish_synced_voice, whole_synced, refit, line_answers, shorten, whole,
)
from language_cover import (  # noqa: E402,F401
    thumbnail_options, save_thumbnail_options, thumbnail_brief, thumbnail, publish_thumbnail,
)

WORK = {"translate": translate, "sample": sample, "voice": whole, "thumbnail": thumbnail, "save-audio": language_mix.save,"refit":refit}
NAMES = {"translate": "переклад", "sample": "зразок озвучки", "voice": "озвучка", "thumbnail": "генерація прев’ю", "save-audio": "збереження аудіо","refit":"вирівнювання пауз"}


@job_timing.track(lambda values: job_timing.LANGUAGE_WORKFLOWS.get(values['kind']), project='pid', job='job')
def worker(pid: str, kind: str, code: str, provider: str | None, job: dict) -> None:
    with dubbing_fit.for_language(code):
        _worker(pid,kind,code,provider,job)


def _worker(pid: str, kind: str, code: str, provider: str | None, job: dict) -> None:
    # A stop is heard while HeyGen makes a phrase wait (its minute budget, a 429, a slow answer), not only between
    # phrases: a French voicing stayed on «Скасовуємо…» for 16 minutes (user, 16 November 2026: «чому так»)
    def stop_check():
        if job.get('key') in CANCEL:
            raise Stop()
    heygen_voice.STOP.check = stop_check
    queued = None
    try:
        if kind == "voice" and provider == "heygen" and not job.get("cache_only") and heygen_voice.queued(provider_engine(pid, provider, code)):
            # a whole HeyGen voicing waits its turn behind the other narrations, original ones too
            # (heygen_voice.queue_wait; user, 16 November 2026: «в перекладах теж»)
            queued = f"language:{pid}:{code}"
            def waiting(ahead):
                job.update(queued=True, queue_position=ahead, stage=f"HeyGen · у черзі · {ahead}")
                put_job(pid, job)
            heygen_voice.queue_wait(queued, waiting)
            if job.get("queued"):
                job.update(queued=False, queue_position=None, stage="Починаємо")
                put_job(pid, job)
        if kind in ("sample", "voice"):
            job["cost_unit"] = "credits" if provider == "elevenlabs" else "usd"
            WORK[kind](pid, code, provider, job)
        else:
            WORK[kind](pid, code, job)
        if kind in ('voice','refit'):
            voice=(load_state(pid).get('languages',{}).get(code) or {}).get('voice') or {}
            check=language_mix.duration_check(voice)
            job.update(voice_ready=True,duration_check=check)
            if check['state'] in {'too_long','too_short'}:
                job.update(audio_saved=False,timing_review=True)
            else:
                job['phase']='save-audio'
                progress(pid,job,max(job.get('progress',0),96),'Зберігаємо озвучку з музикою й ефектами')
                language_mix.save(pid,code,job)
                job['audio_saved']=True
        if job.get('key') in CANCEL:
            raise Stop()
        job.update(status="done", progress=100,
                   stage=(job.get('duration_check') or {}).get('label') or ("Озвучка готова. Перевірте позначені зміщення фраз." if job.get('timing_review') else "Готово"),
                   finished_at=time.time())
    except Stop:
        job.update(status="cancelled", stage="Скасовано", finished_at=time.time())
    except (subprocess.TimeoutExpired, OSError, RuntimeError, ValueError, store.StudioError) as error:
        if job.get('key') in CANCEL:   # an error on the way out of a stopped run is still a stop
            job.update(status="cancelled", stage="Скасовано", finished_at=time.time())
            return
        message='Не встигло за відведений час' if isinstance(error,subprocess.TimeoutExpired) else str(error)
        if job.get('voice_ready') and job.get('phase')=='save-audio':
            message='Озвучка готова, але файл із музикою й ефектами не збережено. '+message+' Повторіть збереження файлу, це не витрачає кредити.'
        job.update(status="failed", error=message, finished_at=time.time())
    except Exception:
        import traceback
        traceback.print_exc()
        job.update(status='failed', error='Обробку мови зупинено через помилку студії. Готові результати збережено.', finished_at=time.time())
    finally:
        heygen_voice.STOP.check = None
        if queued:
            heygen_voice.queue_leave(queued)
        if provider=='elevenlabs' and kind in ('sample','voice'):
            eleven_api.invalidate_balance()
        try:
            put_job(pid, job)
        finally:
            with LOCK:
                ACTIVE.discard(job["key"])
                CANCEL.discard(job["key"])
            if kind == 'translate' and job.get('status') == 'done':
                try:   # the channel's auto voice of a translation (episode_automation.after_translation)
                    import episode_automation
                    episode_automation.after_translation(pid, code, job)
                except Exception:
                    import traceback
                    traceback.print_exc()


def cancel(pid: str, slot: str | None = None) -> dict:
    """Stop a running job (the one of `slot`, «<code>|<group>», or all of the project): at the next part of a
    translation or a voice (the part being made is finished and paid), at once for the thumbnail, whose Codex is killed.
    Keep completed takes and resumable translation drafts; never publish a partial translation."""
    import os, signal
    with LOCK:
        keys = [key for key in ACTIVE if key.startswith(pid + "|") and (not slot or key == f"{pid}|{slot}")]
        CANCEL.update(keys)
        processes = [PROCS.get(key) for key in keys]
    for process in processes:
        if process and process.poll() is None:
            try:
                platform_os.killpg(process.pid, platform_os.SIGTERM)
            except OSError:
                pass
    def mark(data):
        for key in keys:
            job = (data.get("jobs") or {}).get(key.split("|", 1)[1])
            if job:
                job.update(stage="Скасовуємо… зберігаємо поточну відповідь",cancel_requested=True)
    update(pid, mark)
    return overview(pid)


def start(pid: str, kind: str, code: str, provider: str | None = None, wishes: str | None = None, sentences=None, add_flag: bool | None = None, preserve_text: bool = False, cache_only: bool = False, use_hero: bool | None = None, base: str | None = None, expected_provider: str | None = None) -> dict:
    if base is not None:
        if kind != 'thumbnail' or not isinstance(base, str) or not base:
            raise store.StudioError('Оберіть прев’ю для правок',400)
        if not str(wishes or '').strip():
            raise store.StudioError('Напишіть, що змінити в прев’ю',400)
        language_thumbnails.version_file(pid,code,base)
    if use_hero is not None and not isinstance(use_hero,bool):raise store.StudioError('Оберіть, чи використовувати головного героя',400)
    if not isinstance(preserve_text,bool):
        raise store.StudioError('Оберіть, чи зберігати перевірені формулювання.',400)
    if not isinstance(cache_only,bool) or (cache_only and kind!='voice'):
        raise store.StudioError('Локальне збирання доступне лише для готових фраз озвучки.',400)
    check_code(code)
    if kind not in WORK:
        raise store.StudioError("Невідома дія", 404)
    project = store.load_project(pid)
    if kind in ('voice','refit'):
        language_mix.destination(project,code)
    use_channel_provider=kind in ("sample","voice") and provider is None
    if kind in ("sample", "voice"):
        language_defaults.refresh_unvoiced(pid,code)
        if use_channel_provider:
            provider=narration_choices(pid,code)['provider']
            if expected_provider is not None and provider!=expected_provider:
                raise store.StudioError('Голос каналу змінився. Оновіть вкладку «Мови» перед озвученням.',409)
        if provider not in PROVIDERS:
            raise store.StudioError("Оберіть сервіс озвучки")
        try:
            key(provider)
        except RuntimeError as error:
            raise store.StudioError(str(error), 409) from None
        if provider == "elevenlabs":
            model = eleven_api.model(eleven_engine(pid,code))
            if not model:
                raise store.StudioError("Ця модель ElevenLabs зараз недоступна. Оберіть іншу модель.", 409)
            if model.get("languages") and code not in model["languages"]:
                raise store.StudioError(f"{model['name']} не підтримує цю мову. Оберіть Eleven v4 або іншу сумісну модель.", 409)
        try:
            read_text(pid,code)
        except RuntimeError as error:
            raise store.StudioError(str(error),409) from None
        src=source(project)
        if translation_resumable(pid,code,src,translation_model(pid,code),segments_of(store.load_project_narration(pid) or {})):
            raise store.StudioError('Спершу завершіть переклад сценарію. Озвучення ще недоступне.',409)
        remote=remote_voice_ids(pid,code).get(provider)
        if provider=='heygen':
            remote=narration_settings(pid,code).get('heygen_voice_id') or remote
            if not remote and provider_engine(pid,provider,code)=='starfish':
                raise store.StudioError('Введіть ID сумісного голосу Starfish',409)
        if not remote and not voice_for(pid, code):
            raise store.StudioError(NO_VOICE, 409)
        try:
            language_quality.require(code, read_text(pid, code))
        except RuntimeError as error:
            raise store.StudioError(str(error), 409) from None
    if kind == "save-audio":
        language_mix.snapshot(project, code)
    if kind == "translate":
        try:
            key("openrouter")
        except RuntimeError as error:
            raise store.StudioError(str(error), 409) from None
        if not source(project)["script"]:
            raise store.StudioError("У випуску ще немає тексту озвучки", 409)
    if kind == "thumbnail" and not base and not cover(project):
        raise store.StudioError("У випуску ще немає прев'ю: створіть його на вкладці «Прев'ю»", 409)
    if kind=='thumbnail':
        if add_flag is not None and not isinstance(add_flag,bool):raise store.StudioError('Оберіть, чи додавати прапор.',400)
        if add_flag is True and code not in THUMBNAIL_FLAGS:
            raise store.StudioError('Для цієї мови немає однозначного прапора країни.',400)
    group = group_of(kind)
    with language_defaults.LOCK,LOCK:
        if busy(pid, code, group):
            raise store.StudioError("Зачекайте, доки закінчиться попередня дія з цією мовою" if group == "voice"
                                    else "Прев'ю цієї мови вже перекладається", 409)
        if kind in ('sample','voice','refit'):
            language_defaults.refresh_unvoiced(pid,code)
            if use_channel_provider and provider!=narration_choices(pid,code)['provider']:
                raise store.StudioError('Голос каналу щойно змінився. Повторіть запуск із новим голосом.',409)
            language_defaults.pin_narration(pid,code)
        data=load_state(pid)
        selected_translation_model = translation_model(pid, code, data)
        flag=(add_flag if add_flag is not None else thumbnail_options(pid)['add_flag']) if code in THUMBNAIL_FLAGS else False
        job = {"status": "running", "kind": kind, "code": code, "provider": provider, "progress": 0, "stage": "Починаємо","owner_pid":os.getpid(),
               "translation_model": selected_translation_model,
               **({'preserve_text': True} if kind=='voice' and preserve_text else {}),
               **({'cache_only':True} if cache_only else {}),
               "slot": f"{code}|{group}", "key": job_key(pid, code, group),
               "what": NAMES[kind], "started_at": time.time(),
               **({'add_flag':flag,'use_hero':use_hero} if kind=='thumbnail' else {}),
               **({'base':base} if base else {}),
               **({"wishes": str(wishes).strip()[:1500]} if kind == "thumbnail" and str(wishes or "").strip() else {}),
               **({"sentences": int(sentences)} if kind == "sample" and str(sentences or "").isdigit() and int(sentences) in SAMPLE_SENTENCES else {})}
        if kind=='thumbnail' and code in THUMBNAIL_FLAGS and add_flag is not None:
            store.atomic_json(store.DATA_ROOT/'language-thumbnail-options'/f"{project['channel_id']}.json",{'add_flag':add_flag})
        data.setdefault("jobs", {})[job["slot"]] = {k: v for k, v in job.items() if k != "key"}
        data["job"] = data["jobs"][job["slot"]]
        item=data.setdefault("languages", {}).setdefault(code, {})
        if provider and kind in ('sample','voice'):
            item['narration']['provider']=provider
        ACTIVE.add(job['key'])
        try:
            save_state(pid, data)
        except Exception:
            ACTIVE.discard(job['key'])
            raise
    try:
        threading.Thread(target=worker, args=(pid, kind, code, provider, job), daemon=True).start()
    except Exception:
        job.update(status='failed', error='Не вдалося запустити обробку мови', finished_at=time.time())
        try:
            put_job(pid, job)
        finally:
            with LOCK:
                ACTIVE.discard(job['key'])
                CANCEL.discard(job['key'])
        raise
    return {k: v for k, v in job.items() if k != "key"}


def add(pid: str, code: str) -> dict:
    check_code(code)
    project=store.load_project(pid)
    def keep(data):
        if not data.get("languages"):
            for key,value in language_defaults.settings(project["channel_id"]).items():data.setdefault(key,value)
        items=data.setdefault("languages",{})
        if code not in items:
            saved=store.read_json(language_defaults.root(project["channel_id"])/'current.json',{}) or {}
            items[code]={}
            if saved:
                items[code].update(narration=language_defaults.settings(project["channel_id"],code),
                                   inherited_signature=saved['signature'])
    update(pid,keep)
    return overview(pid)


def remove(pid: str, code: str) -> dict:
    check_code(code)
    with LOCK:
        if busy(pid, code):
            raise store.StudioError("Зачекайте, доки закінчиться дія з цією мовою", 409)
        data = load_state(pid)
        (data.get("languages") or {}).pop(code, None)
        save_state(pid, data)
    shutil.rmtree(work_dir(pid, code), ignore_errors=True)    # the copies next to the video stay: they are the author's
    return overview(pid)


def save_text(pid: str, code: str, text: str, title: str | None = None) -> dict:
    check_code(code)
    if not isinstance(text, str) or not text.strip():
        raise store.StudioError("Текст порожній")
    if len(text) > 400_000:
        raise store.StudioError("Текст задовгий")
    with LOCK:
        if busy(pid, code, "voice"):
            raise store.StudioError("Зачекайте, доки закінчиться дія з цією мовою", 409)
    segments = synced_segments(pid, code)
    if segments:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if len(lines) != len(segments):
            raise store.StudioError(f"Кожен рядок звучить у свій час: їх має бути {len(segments)}, а зараз {len(lines)}. "
                                    "Не об'єднуйте й не розбивайте рядки")
        text = "\n".join(lines)
    work = work_dir(pid, code)
    work.mkdir(parents=True, exist_ok=True)
    (work / "text.txt").write_text(text.strip() + "\n", encoding="utf-8")
    drop_samples(work)
    project = store.load_project(pid)
    def keep(data):
        item = data.setdefault("languages", {}).setdefault(code, {})
        item["translation_length"] = translation_budget.assessment(source(project)["script"], text)
        if isinstance(title, str):
            item["title"] = title.strip()[:200]
    update(pid, keep)
    copy_out(project, code, "text")
    return overview(pid)


def set_provider(pid: str, provider: str, engine: str | None = None, style: str | None = None, code: str | None = None, voice_id: str | None = None) -> dict:
    if code is not None:
        check_code(code)
    if provider not in PROVIDERS:
        raise store.StudioError("Невідомий сервіс озвучки")
    if provider == 'heygen' and engine:engine=heygen_voice.model_id(engine)
    if engine is not None and ((provider == "fishaudio" and engine not in FISH_ENGINES)
                               or (provider == 'heygen' and engine not in heygen_voice.MODELS)
                               or (provider == "elevenlabs" and not eleven_api.model(engine))):
        raise store.StudioError("Невідомий рушій озвучення")
    if voice_id is not None and (provider!='heygen' or not isinstance(voice_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{0,128}',voice_id)):
        raise store.StudioError('Невірний ID голосу HeyGen')
    if provider != "fishaudio" and style is not None:
        raise store.StudioError("Цей перемикач подачі належить Fish Audio")
    if style is not None and style not in FISH_STYLES:
        raise store.StudioError("Невідома подача голосу")
    def change(data):
        if busy(pid,code,'voice'):
            raise store.StudioError("Дочекайтеся завершення озвучення перед зміною сервісу або моделі", 409)
        if code is not None:
            if code not in data.get('languages',{}):
                raise store.StudioError('Цю мову ще не додано до проєкту.',404)
            choices=narration_choices(pid,code)
            data['languages'][code]['custom_narration']=True
            data=data['languages'][code].setdefault('narration',choices)
        else:
            # The legacy project-wide API explicitly applies its choice to all languages.
            for item in data.get('languages',{}).values():
                item.pop('narration',None)
                item['custom_narration']=True
        data["provider"] = provider
        if provider=='heygen':
            if engine:data['heygen_model']=engine
            if voice_id is not None:data['heygen_voice_id']=voice_id
            return
        if provider == "elevenlabs":
            if engine:
                data["eleven_engine"] = engine
            return
        previous = data.get("fish_engine") or FISH_ENGINE
        styles = data.setdefault("fish_styles", {})
        if previous not in styles and data.get("fish_style") in FISH_STYLES:
            styles[previous] = data["fish_style"]
        if engine:
            data["fish_engine"] = engine
        current = engine or previous
        styles[current] = style or styles.get(current) or FISH_ENGINE_STYLES.get(current, FISH_STYLE)
        data["fish_style"] = styles[current]  # compatibility with older saved state readers
    update(pid, change)
    return overview(pid)


def thumbnail_gallery(pid: str) -> dict:
    """Small read-only gallery metadata; no voice preparation or generation."""
    data=load_state(pid);items=[]
    for code in data.get("languages",{}):
        if code not in LANGUAGES:continue
        for version in language_thumbnails.versions(pid,code):
            items.append({"code":code,"name":LANGUAGES[code][0],"label":LANGUAGES[code][1],
                          "version_name":version['name'],"number":version['number'],"stamp":version['stamp'],"current":version['current'],
                          **({'comparison':{'kind':'edit','base':version['base']}} if version.get('base') else {})})
    return {"translated_thumbnails":items,"original_language":data.get("original_language"),
            "thumbnail_jobs":[job for job in data.get("jobs",{}).values() if job.get("kind")=="thumbnail"]}


def thumbnail_status(pid: str) -> list:
    import status_views
    # Reuse the regular loader's live/interrupted ownership semantics.
    return [status_views.job(job) for job in load_state(pid).get('jobs', {}).values() if job.get('kind') == 'thumbnail']
