#!/usr/bin/env python3
"""Bridge between VideoKey Studio plans and Razgon 2D Studio renders.

The Studio owns the episode: script, plan, voiceover timings and the timeline.
Razgon owns the drawing. Razgon renders every picture from the global time of the
video, so its shots, camera moves and transitions run freely across Studio frame
boundaries: each Studio frame is just the [start, end) slice of that one continuous
film, and consecutive clips meet frame-exact. A changed shot re-renders every
Studio frame it passes through (push --shots).

  python3 "VideoKey Studio/tools/razgon_bridge.py" prepare --project-id <studio id>
  python3 "VideoKey Studio/tools/razgon_bridge.py" plan    --razgon "VideoKey Studio/razgon-2d-studio/projects/<slug>" [--dry-run]
  python3 "VideoKey Studio/tools/razgon_bridge.py" check   --razgon "VideoKey Studio/razgon-2d-studio/projects/<slug>"
  python3 "VideoKey Studio/tools/razgon_bridge.py" slots   --razgon "VideoKey Studio/razgon-2d-studio/projects/<slug>" [--frames 3,7]
  python3 "VideoKey Studio/tools/razgon_bridge.py" push    --razgon "VideoKey Studio/razgon-2d-studio/projects/<slug>" [--frames 3,7 | --shots e03s02] [--no-render]
  python3 "VideoKey Studio/tools/razgon_bridge.py" overlay --razgon "VideoKey Studio/razgon-2d-studio/projects/<slug>"
  python3 "VideoKey Studio/tools/razgon_bridge.py" sound   --razgon "VideoKey Studio/razgon-2d-studio/projects/<slug>"
  python3 "VideoKey Studio/tools/razgon_bridge.py" export  --razgon "VideoKey Studio/razgon-2d-studio/projects/<slug>" --spec <studio job.json> --out <file.mp4>
"""
from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import sys as _sys
from pathlib import Path as _Path
_sys.path.append(str(_Path(__file__).resolve().parents[1] / "backend"))  # backend/platform_os.py
import platform_os  # file locks on macOS and Windows
import functools
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

# the Razgon working copy: in the studio's own folder, or in What If before it moved (razgon_sync.home)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import razgon_sync
DEFAULT_STUDIO = razgon_sync.home()
STUDIO_BACKEND = Path(__file__).resolve().parents[1] / "backend"
FRAME_TITLE = "Razgon · кадр {:03d}"
BED_TITLE = "Razgon · музика й ефекти"
OVERLAY_TITLE = "Плашка каналу"
RESOLUTIONS = {720: "720p", 1080: "1080p", 1440: "1440p", 2160: "2160p"}
JOBS = max(1, min(8, (os.cpu_count() or 2) // 2))   # at most this many Studio frames render at the same time (render_many)
# one render.mjs worker drawing 1920x1080, counted only while it is young (RAMP): after that the RAM reading has it. 2.2 GB
# on 31 October 2026 (06 Fast Food); since the renders capture through DevTools a worker's node and Chromium hold about
# 0.5 GB (Andromeda's export, 26 November 2026: one worker at 75% of RAM while 88% was allowed, user: «рам 75 а дозволено
# 85»), so a young one is counted at 0.6 GB (1 GB still left the RAM at 81–84% with 2–3 renders; user agreed to 0.6 GB)
CHROMIUM_BYTES = 0.6e9
RAM_LIMIT = float(os.environ.get("RAZGON_RAM_LIMIT", 0.90))   # renders fill the Mac's memory up to this share (user: 80% on 31 October 2026, «експорт дозволяю до 88% рам» on 19 November 2026, «дозволяю 90» on 26 November 2026)
RAMP = 15.0              # seconds a new Chromium takes to reach its full memory


class BridgeError(Exception):
    pass


# ---------------------------------------------------------------- Studio API
class Studio:
    def __init__(self, url: str):
        self.url = url.rstrip("/")

    def call(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.url + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")
            with contextlib.suppress(ValueError):
                detail = json.loads(detail).get("error", detail)
            raise BridgeError(f"Студія відповіла {error.code} на {method} {path}: {detail}") from None
        except urllib.error.URLError as error:
            raise BridgeError(f"Студія недоступна за адресою {self.url}: {error.reason}") from None

    def project(self, pid: str) -> dict:
        result = self.call("GET", f"/api/projects/{pid}")
        return result.get("project", result)

    def plan(self, pid: str) -> dict:
        result = self.call("GET", f"/api/projects/{pid}/plan")
        plan = result.get("plan")
        if not plan:
            raise BridgeError("У проєкті немає плану")
        return plan

    def batch(self, project: dict, actions: list[dict]) -> dict:
        if not actions:
            return project
        result = self.call("POST", f"/api/projects/{project['id']}/actions",
                           {"type": "batch", "payload": {"actions": actions}, "expected_revision": project.get("revision")})
        return result["project"]

    def import_file(self, pid: str, path: Path) -> dict:
        return self.call("POST", f"/api/projects/{pid}/assets/pick", {"path": str(path)})["asset"]


# ---------------------------------------------------------------- helpers
CYRILLIC = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяіїєґ",
                    ["a", "b", "v", "g", "d", "e", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f",
                     "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya", "i", "yi", "ye", "g"]))



def clone_file(source, target) -> None:
    """The file in a second place without a second copy of its bytes: an APFS clone shares the blocks until either file
    changes (the voiceovers copied whole into the Razgon projects took 16.8 GB, 25 November 2026); a plain copy elsewhere."""
    source, target = Path(source), Path(target)
    if sys.platform == "darwin":
        try:
            import ctypes
            import os as _os
            libc = ctypes.CDLL("/usr/lib/libSystem.dylib", use_errno=True)
            temporary = target.with_name(target.name + ".clone")
            temporary.unlink(missing_ok=True)
            if libc.clonefile(_os.fsencode(source), _os.fsencode(temporary), 0) == 0:
                _os.replace(temporary, target)
                return
        except (OSError, AttributeError):
            pass
    shutil.copy2(source, target)

def slugify(name: str) -> str:
    # Cyrillic is spelled in Latin letters: dropped, «25 Сухость глаз» and «25 Головокружение» both became «25» and
    # the second episode took the first one's Razgon folder (6 November 2026)
    text = "".join(CYRILLIC.get(ch, ch) for ch in unicodedata.normalize("NFC", name).lower())
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "episode"


def episode_target(studio, project: dict, root: Path, slug: str | None) -> Path:
    """The Razgon folder of this episode: the one the Studio already links to it, else a new one named after the channel
    and the episode. A folder that belongs to another Studio project is never taken."""
    if not slug:
        linked = (studio.call("GET", f"/api/projects/{project['id']}/razgon-link") or {}).get("project")
        if linked and Path(linked).is_dir():
            return Path(linked)
        episode = Path(project["episode_path"])
        slug = f"{slugify(episode.parent.name)}-{slugify(episode.name)}"
    target = root / "projects" / slug
    owner_file = target / "story" / "studio_frames.json"
    if owner_file.is_file():
        owner = read_json(owner_file).get("project_id")
        if owner and owner != project["id"]:
            raise BridgeError(f"Папка Razgon «{slug}» належить іншому проєкту студії ({owner}). Візьміть інший --slug")
    return target


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    """Atomic; a file that already holds these bytes is left alone, so its time stays and the live preview (which
    watches config.json and shots.json) does not reload for nothing."""
    text = json.dumps(value, ensure_ascii=False, indent=1)
    with contextlib.suppress(OSError):
        if path.read_text(encoding="utf-8") == text:
            return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def frame_index(seconds: float, fps: int) -> int:
    return math.floor(seconds * fps + .5 + 1e-8)


_HASHES: dict[tuple, str] = {}
HASH_CACHE = "file-hashes.json"   # build/studio of a Razgon project: what content_hash learned, for the next process


def content_hash(path: Path) -> str:
    """The file's SHA-256, hashed once per path, size and change time (a 348 MB voice takes 0.7–4 s to read)."""
    stat = Path(path).stat()
    key = (str(path), stat.st_size, stat.st_mtime_ns)
    if key not in _HASHES:
        digest = hashlib.sha256()
        with Path(path).open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        _HASHES[key] = digest.hexdigest()
    return _HASHES[key]


sha256 = content_hash


@contextlib.contextmanager
def remembered_hashes(razgon: Path):
    """content_hash shares its results with later bridge processes of this project (export, sound, frames), keyed by
    path, size and change time; a file that changed is hashed again. A cache that cannot be read or written only costs
    time."""
    path = razgon / "build" / "studio" / HASH_CACHE
    with contextlib.suppress(OSError, ValueError, TypeError):
        for name, (size, mtime, digest) in json.loads(path.read_text(encoding="utf-8")).items():
            _HASHES.setdefault((name, int(size), int(mtime)), str(digest))
    before = dict(_HASHES)
    try:
        yield
    finally:
        if _HASHES != before:
            keep = {name: [size, mtime, digest] for (name, size, mtime), digest in _HASHES.items() if _unchanged(name, size, mtime)}
            with contextlib.suppress(OSError):
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
                tmp.write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
                tmp.replace(path)


def _unchanged(name: str, size: int, mtime: int) -> bool:
    """The file is still the one hashed: entries of files changed or gone leave the cache instead of piling up."""
    try:
        stat = os.stat(name)
    except OSError:
        return False
    return stat.st_size == size and stat.st_mtime_ns == mtime


def voice_asset(project: dict, audio: dict, analysis: dict | None = None) -> dict:
    """The narration the plan was timed against: by id, by the speech report, or by its fingerprint."""
    assets = [item for item in project.get("assets", []) if item.get("kind") == "audio"]
    for wanted in (audio.get("asset_id"), (analysis or {}).get("audio", {}).get("asset_id")):
        found = next((item for item in assets if wanted and item.get("id") == wanted), None)
        if found and (not audio.get("sha256") or sha256(Path(found["path"])) == audio["sha256"]):
            return found
    if audio.get("sha256"):
        for item in assets:
            path = Path(item["path"])
            if path.is_file() and sha256(path) == audio["sha256"]:
                return item
    raise BridgeError("Не знайшов у проєкті студії файл озвучки, за яким зроблено таймінги плану")


def all_clips(project: dict):
    for track in project.get("tracks", []):
        for clip in track.get("clips", []):
            yield track, clip


# ---------------------------------------------------------------- prepare
def channel_style(config: dict, animation: dict, override: str | None = None, styles: list | None = None,
                  typography: dict | None = None) -> dict:
    """Apply saved channel choices on preparation, also when reusing an older Razgon project."""
    result = {**config}
    selected = override or animation.get('style')
    if selected:
        result['style'] = selected
        result.pop('styleDef', None)
        result['style_approved'] = not override
        if str(selected).startswith(('custom-', 'studio-')):
            own = next((s for s in styles or [] if s['id'] == selected), None)
            if not own:
                raise BridgeError('Не знайдено визначення вибраного стилю каналу: ' + selected)
            result['styleDef'] = own['def']
    if animation.get('title_font'):
        result['fonts'] = {**result.get('fonts', {}), **dict.fromkeys(('title', 'ui', 'serif'), animation['title_font'])}
    # the channel's second and third fonts reach Razgon too (user, 29 November 2026: «чому Разгон не підтримує? Хай
    # підтримує… вторинний шрифт»): FONTS.title the main font (titles, the main lines), FONTS.ui the second (labels,
    # explanations, numbers), FONTS.serif the third (quotes, a special accent); a font the channel leaves empty is the main one
    typography = typography or {}
    main = animation.get('title_font') or typography.get('font_family')
    if main:
        result['fonts'] = {**result.get('fonts', {}), 'title': main, 'ui': typography.get('second_font_family') or main,
                           'serif': typography.get('extra_font_family') or main}
    if animation.get('accent'):
        result['ui'] = {**result.get('ui', {}), 'accent': animation['accent']}
    result['assets'] = True  # PNG props are always on; a channel's old «assets»: false no longer counts (5 December 2026)
    return result


def prepare(args) -> None:
    studio = Studio(args.studio_url)
    project = studio.project(args.project_id)
    plan = studio.plan(args.project_id)
    timing = plan.get("timing", {})
    # a plan timed from the script (backend/script_timing.py): the director works on it while the voice is made, with
    # no voice file yet and the estimated words; `direction.py retime` runs prepare again on the real voice
    estimated = timing.get("status") == "script_estimate"
    if timing.get("status") != "audio_synced" and not estimated:
        raise BridgeError("План ще чернетка. Спершу додайте озвучку в студії, щоб з'явився статус «За озвучкою»")
    audio = timing.get("audio") or {}
    duration = float(audio["duration"])
    other = sorted({frame["format"] for frame in plan["frames"] if frame["format"] != "razgon_2d"})
    if other:
        print("У плані є кадри інших форматів (" + ", ".join(other) + "): VideoKey Motion малює лише кадри «2D-анімація VideoKey Motion», "
              "шоти проєкту все одно покривають усю озвучку.")

    if estimated:
        voice_record, voice = {"id": None}, None
        words, word_source = timing.get("words") or [], "script_estimate"
    else:
        analysis = studio.call("GET", f"/api/projects/{args.project_id}/analysis").get("report") or {}
        voice_record = voice_asset(project, audio, analysis)
        voice = Path(voice_record["path"])
        # Script words with the recogniser's time; raw ASR words only for older reports without them.
        words = analysis.get("aligned_words") or analysis.get("words") or []
        word_source = "script" if analysis.get("aligned_words") else "asr"
        if analysis.get("audio", {}).get("sha256") not in {None, audio.get("sha256")} and audio.get("sha256"):
            words = []

    root = Path(args.studio_dir).resolve()
    if not (root / "render.mjs").is_file():
        raise BridgeError(f"Razgon 2D Studio не встановлено в {root}")
    target = episode_target(studio, project, root, args.slug)
    for name in ("input", "timeline", "story", "scenes/sets", "scenes/shots", "build", "out"):
        (target / name).mkdir(parents=True, exist_ok=True)
    voice_dst = target / "input" / ("voiceover" + voice.suffix.lower()) if voice else None
    if voice:
        clone_file(voice, voice_dst)
    (target / "input" / "script.txt").write_text(plan.get("spoken_script") or plan["script"], encoding="utf-8")

    fps = int(project.get("fps") or 30)
    height = int(project.get("height") or 1080)
    width = int(project.get("width") or 1920)
    config_path = target / "config.json"
    # Drawing uses the channel style; Studio alone owns the channel branding layer.
    channel = next((c for c in studio.call("GET", "/api/channels").get("channels", []) if c["id"] == project.get("channel_id")), {})
    animation = (channel.get("settings") or {}).get("animation") or {}
    fresh = not config_path.is_file()
    # No letterbox bars: with "bars": None the engine falls back to wide bars on 16:9, and the channel wants the full frame.
    config = read_json(config_path) if not fresh else {
        "title": project["name"], "style": args.style or animation.get("style") or "dusk", "captions": False, "bars": "none",
        "fadeIn": 0.5, "fadeOut": 0.8, "music": {"enabled": True, "gainDb": -17},
        "sfx": {"enabled": True, "gainDb": -6}, "loudness": -14}
    if fresh and channel.get("id"):
        # a new project takes props from and gives props to its own channel's library (tools/library.py); projects made
        # before keep the shared one (user, 16 November 2026: «розкладати не треба… в дальнішому… треба розподіляти»)
        config["channel"] = channel["id"]
        own = root / "library" / "channels" / channel["id"]
        own.mkdir(parents=True, exist_ok=True)
        (own / "channel.txt").write_text(f"{channel.get('name') or channel['id']}\n", encoding="utf-8")
    sys.path.insert(0, str(STUDIO_BACKEND))
    import sound_settings
    config = sound_settings.apply_config(config, (channel.get("settings") or {}).get("sound"), animated=project.get("project_kind", (channel.get("settings") or {}).get("channel_kind")) == "animated")
    selected = args.style or animation.get('style')
    styles = studio.call('GET', f"/api/channels/{channel['id']}/custom-styles").get('styles', []) if channel and str(selected).startswith(('custom-', 'studio-')) else []
    config = channel_style(config, animation, args.style, styles, (channel.get("settings") or {}).get("typography"))
    if ((channel.get("settings") or {}).get("typography") or {}).get("unified") is True:
        config["studioFonts"] = True
    config.update({"aspect": "9:16" if height > width else "16:9", "resolution": RESOLUTIONS.get(min(width, height), "1080p"),
                   "fps": fps, "script": "input/script.txt", "duration": round(duration, 3)})
    if voice_dst:
        config["voiceover"] = "input/" + voice_dst.name
    else:
        config.pop("voiceover", None)
    # Reused workspaces can still contain the former copied channel plate.
    # It must not become part of animation drawing or be imported onto the timeline.
    config.pop("overlay", None)
    write_json(config_path, config)

    sentences = [{"i": i, "start": item["start"], "end": item["end"], "text": item["text"]} for i, item in enumerate(timing["sentences"])]
    write_json(target / "timeline" / "sentences.json", sentences)
    if words:
        write_json(target / "timeline" / "words.json", {"source": "multibot-video-studio", "text": word_source,
                                                         "words": [{"word": w["text"], "start": w["start"], "end": w["end"]} for w in words]})
        (target / "timeline" / "transcript.txt").write_text("\n".join(f"[{s['start']:.2f} -> {s['end']:.2f}] {s['text']}" for s in sentences), encoding="utf-8")
    frames = [{"number": f["number"], "start": f["start"], "end": f["end"], "sentences": f["sentences"], "format": f["format"]} for f in plan["frames"]]
    link = {"studio_url": studio.url, "project_id": project["id"], "episode_path": project["episode_path"], "voice_asset_id": voice_record["id"],
            "script_sha256": plan["script_sha256"], "audio_sha256": audio.get("sha256"), "duration": duration, "fps": fps, "frames": frames,
            "estimated": estimated}
    write_json(target / "story" / "studio_frames.json", link)
    # tells the Studio where the Razgon project of this episode lives (for its live preview tab)
    studio.call("POST", f"/api/projects/{project['id']}/razgon-link", {"razgon_root": str(root), "project": str(target)})

    shots_path = target / "story" / "shots.json"
    # the default shots (one per studio frame, nothing drawn yet) follow the frames again: after the real voice they
    # must not keep times estimated from the script; a shot table anyone wrote stays as it is
    existing = read_json(shots_path) if shots_path.is_file() else None
    default = isinstance(existing, dict) and existing.get("shots") and all(
        str(s.get("notes", "")).startswith("studio frame ") and not s.get("scene") for s in existing["shots"])
    if not shots_path.is_file() or default:
        # inside the film each default shot starts and ends on the whole video frame the Studio's block does, so the
        # block's first video frame is its own shot; the film's first and last edges stay where the voice puts them
        edge = lambda t: t if t <= 0 or t >= duration else round(video_edge(t, fps), 6)
        shots = [{"id": f"f{f['number']:03d}s01", "start": edge(f["start"]), "end": edge(f["end"]), "line": " ".join(f["sentences"]),
                  "scene": "", "set": "", "bars": None, "in": {"type": "cut"}, "sfx": [], "amb": None, "notes": "studio frame %d" % f["number"]}
                 for f in frames]
        write_json(shots_path, {"title": project["name"], "duration": duration, "shots": shots, "music": [], "sfx": []})
    print(f"Проєкт Razgon: {target}")
    print(f"Кадрів плану: {len(frames)}, озвучка {duration:.2f} с, {fps} fps, {config['resolution']} {config['aspect']}")
    print("Таймінги слів: " + ("приблизні за сценарієм, точні підставить озвучка" if estimated else
                               "зі студії, Whisper повторно не потрібен" if words else "немає. Запустіть tools/transcribe.py у Razgon"))


# ---------------------------------------------------------------- check
def load_link(razgon: Path) -> tuple[dict, dict, dict]:
    link = read_json(razgon / "story" / "studio_frames.json")
    shots = read_json(razgon / "story" / "shots.json")
    config = read_json(razgon / "config.json")
    return link, shots, config


def check_project(razgon: Path) -> list[str]:
    link, story, config = load_link(razgon)
    fps = int(config["fps"])
    problems = []
    if int(link["fps"]) != fps:
        problems.append(f"fps Razgon ({fps}) не збігається з fps студії ({link['fps']})")
    shots = story["shots"]
    duration = float(link["duration"])
    if abs(float(story.get("duration", 0)) - duration) > 1 / fps:
        problems.append(f"Тривалість shots.json {story.get('duration')} не дорівнює озвучці {duration}")
    if shots and abs(shots[0]["start"]) > 1e-3:
        problems.append("Перший шот має починатися з 0")
    if shots and abs(shots[-1]["end"] - duration) > 1 / fps:
        problems.append("Останній шот має закінчуватися разом з озвучкою")
    for a, b in zip(shots, shots[1:]):
        if abs(a["end"] - b["start"]) > 1e-3:
            problems.append(f"Розрив або перекриття між {a['id']} і {b['id']}")
    return problems


def frames_of_shots(link: dict, story: dict, ids: list[str]) -> set[int]:
    """Studio frames that show any part of these shots, including a transition into the next shot."""
    shots = {shot["id"]: shot for shot in story["shots"]}
    missing = [item for item in ids if item not in shots]
    if missing:
        raise BridgeError("Немає таких шотів: " + ", ".join(missing))
    order = [shot["id"] for shot in story["shots"]]
    result = set()
    for item in ids:
        shot = shots[item]
        end = shot["end"]
        following = order.index(item) + 1
        if following < len(order):
            nxt = shots[order[following]]
            end = max(end, nxt["start"] + float((nxt.get("in") or {}).get("dur", 0.6) or 0))
        result |= {f["number"] for f in link["frames"] if f["start"] < end and f["end"] > shot["start"]}
    return result


def video_edge(seconds: float, fps: int) -> float:
    """The time of the video frame the Studio starts or ends a frame on (its blocks sit on frame_index)."""
    return frame_index(seconds, fps) / fps


def seam_drift(link: dict, story: dict) -> list[tuple[str, float, float]]:
    """(shot id, its start, the Studio's video edge) for each cut between shots that falls on a Studio frame's edge but
    not on the whole video frame the Studio's block starts on: Andromeda's f080s01 starts at 835.29, the block of frame
    80 at 835.28, so the block's first video frame belongs to the shot before. render.mjs treats such a sliver as
    foreign inside --within, so the export is right; this only reports it. The film's own start and end stay."""
    fps = int(link["fps"])
    edges = sorted({float(t) for f in link["frames"] for t in (f["start"], f["end"])})
    found = []
    for shot in story.get("shots", [])[1:]:
        at = float(shot["start"])
        edge = min(edges, key=lambda e: abs(e - at), default=None)
        if edge is not None and abs(edge - at) < .5 / fps and abs(video_edge(edge, fps) - at) > 1e-6:
            found.append((shot.get("id", ""), at, video_edge(edge, fps)))
    return found


def check(args) -> None:
    razgon = Path(args.razgon).resolve()
    problems = check_project(razgon)
    if problems:
        raise BridgeError("Проєкт Razgon не готовий:\n- " + "\n- ".join(problems))
    print("Шоти суцільні й покривають усю озвучку.")
    link, story, _ = load_link(razgon)
    drift = seam_drift(link, story)
    if drift:
        print(f"Межі шотів поза цілим кадром відео на межах кадрів студії: {len(drift)} (рендер їх враховує), "
              "наприклад " + ", ".join(f"{shot} {at:.3f} → {want:.3f}" for shot, at, want in drift[:3]))


# ---------------------------------------------------------------- push
_COUNTS: dict[tuple, int] = {}


def video_frame_count(path: Path) -> int:
    """Frames in a clip, counted once per path, size and change time: ffprobe reads the whole file (about 80 ms a clip),
    and an export asked it twice for every frame of the film."""
    try:
        stat = Path(path).stat()
        key = (str(path), stat.st_size, stat.st_mtime_ns)
    except OSError:
        key = None
    if key in _COUNTS:
        return _COUNTS[key]
    count = _probe_frames(path)
    if key and count:
        _COUNTS[key] = count
    return count


def _probe_frames(path: Path) -> int:
    result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets",
                             "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return int(result.stdout.strip().strip(",") or 0)


LOCK_WAIT = 1800   # seconds a render, export or bed waits for the one before it on the same project


@contextlib.contextmanager
def project_lock(razgon: Path):
    """One render or assembly of a Razgon project at a time: push, final and the Studio export write the same build files."""
    path = razgon / "build" / "studio" / ".bridge.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        # the next one waits its turn: «Експорт MP4» pressed while the music was laid after the frames failed at once, and
        # a bed asked for during an export failed until the next restart (17 November 2026 audit)
        until, told = time.monotonic() + LOCK_WAIT, False
        while True:
            try:
                platform_os.flock(handle, platform_os.LOCK_EX | platform_os.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    raise BridgeError("Цей проєкт Razgon уже рендерить або збирає інший процес (push, final чи експорт студії)") from None
                if not told:
                    print("Чекаю, поки закінчиться інша робота з цим роликом (музика, експорт чи рендер)", flush=True)
                    told = True
                time.sleep(2)
        yield


def studio_timeline(args):
    """The Studio project's timeline lock for commands that change it (tools/timeline_lock.py)."""
    if args.command not in {"slots", "plan", "push", "sound"} or not getattr(args, "razgon", None):
        return contextlib.nullcontext()
    link = Path(args.razgon).resolve() / "story" / "studio_frames.json"
    try:
        project = json.loads(link.read_text(encoding="utf-8")).get("project_id")
    except (OSError, ValueError):
        project = None
    if not project:
        return contextlib.nullcontext()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from timeline_lock import timeline_lock
    return timeline_lock(project)


def frame_clip(razgon: Path, number: int) -> Path:
    return razgon / "build" / "studio" / f"frame_{number:03d}.mp4"


TAKE = re.compile(r"take\(\s*['\"]([\w-]+)['\"]")
TAKE_LOOP = re.compile(r"for\s*\(\s*const\s+(\w+)\s+of\s+\[([^\]]*)\]\s*\)\s*take\(\s*\1\b")


def taken_ids(text: str) -> set[str]:
    """The shot ids a scene file registers with take(), written out or in a loop (as backend/frame_progress.py reads)."""
    ids = set(TAKE.findall(text))
    for _, items in TAKE_LOOP.findall(text):
        ids |= set(re.findall(r"['\"]([\w-]+)['\"]", items))
    return ids


def picture_fingerprints(razgon: Path, frames: list[dict]) -> dict[int, str]:
    """For each Studio frame, everything its picture is drawn from. Shared by all frames: the project's config, the
    story's settings, the assets, the scene files that register no shot (helpers) and the Razgon engine. Its own: the
    shots it shows (with the one before and after it, for transitions), the scene files that register them and the
    words spoken in it. Editing one scene therefore re-renders only the frames that show it, not the whole film
    (31 October 2026: one changed scene re-rendered every frame, about an hour on a 40-minute film). Files are read by
    content and named relative to the project, so moving the YOUTUBE folder does not make clips stale. Sound-only
    settings (music, SFX, ambience, loudness, overlay) are left out."""
    root = razgon.parents[1]
    config = {k: v for k, v in read_json(razgon / "config.json").items() if k not in {"music", "sfx", "loudness", "voiceover", "script", "overlay"}}
    story = read_json(razgon / "story" / "shots.json")
    shots = [{k: v for k, v in shot.items() if k not in {"sfx", "amb"}} for shot in story["shots"]]
    settings = {k: v for k, v in story.items() if k not in {"shots", "music", "sfx"}}
    shared = hashlib.sha256(json.dumps([config, settings], sort_keys=True, ensure_ascii=False).encode())
    for base, anchor in ((razgon / "assets", razgon), (root / "engine", root), (root / "player.html", root), (root / "render.mjs", root)):
        for path in sorted(base.rglob("*")) if base.is_dir() else [base]:
            if path.is_file():
                shared.update(f"{path.relative_to(anchor)}\0{content_hash(path)}\n".encode())
    scenes_by_shot: dict[str, list[Path]] = {}
    scene_dir = razgon / "scenes"
    for path in sorted(scene_dir.rglob("*.js")) if scene_dir.is_dir() else []:
        ids = taken_ids(path.read_text(encoding="utf-8", errors="replace"))
        if not ids:   # a helper the scenes import: part of every frame
            shared.update(f"{path.relative_to(razgon)}\0{content_hash(path)}\n".encode())
        for item in ids:
            scenes_by_shot.setdefault(item, []).append(path)
    words_file = razgon / "timeline" / "words.json"
    words = (read_json(words_file) or {}).get("words", []) if words_file.is_file() else []
    spoken_in = words_between(words)
    base = shared.hexdigest()
    result = {}
    for frame in frames:
        start, end = float(frame["start"]), float(frame["end"])
        inside = [i for i, shot in enumerate(shots) if shot["start"] < end and shot["end"] > start]
        near = sorted({j for i in inside for j in (i - 1, i, i + 1) if 0 <= j < len(shots)})
        own = [shots[j] for j in near]
        files = sorted({path for shot in own for path in scenes_by_shot.get(shot.get("id"), [])})
        spoken = spoken_in(start, end)
        digest = hashlib.sha256(base.encode())
        digest.update(json.dumps([own, spoken], sort_keys=True, ensure_ascii=False).encode())
        for path in files:
            digest.update(f"{path.relative_to(razgon)}\0{content_hash(path)}\n".encode())
        result[int(frame["number"])] = digest.hexdigest()
    return result


def words_between(words: list[dict]):
    """words_between(words)(start, end): the words spoken in (start, end), in their order: those that end after start
    and begin before end. Words in time order are found by bisection (134 frames × 2600 words of Andromeda took 0.23 s
    by scanning); any other order is scanned, with the same answer."""
    starts = [float(w.get("start", 0)) for w in words]
    ends = [float(w.get("end", 0)) for w in words]
    if all(a <= b for a, b in zip(starts, starts[1:])) and all(a <= b for a, b in zip(ends, ends[1:])):
        import bisect
        return lambda start, end: words[bisect.bisect_right(ends, start):bisect.bisect_left(starts, end)]
    return lambda start, end: [w for w, a, b in zip(words, starts, ends) if b > start and a < end]


def frame_stamp(fps: int, frame: dict, picture: str) -> dict:
    return {"fps": fps, "first": frame_index(frame["start"], fps), "last": frame_index(frame["end"], fps), "picture": picture}


def fresh_clip(razgon: Path, frame: dict, fps: int, picture: str) -> Path | None:
    """The frame's clip in build/studio, if it was rendered for these frame times from the current picture sources."""
    path = frame_clip(razgon, frame["number"])
    stamp = path.with_suffix(".json")
    if not (path.is_file() and stamp.is_file()):
        return None
    with contextlib.suppress(ValueError, OSError, TypeError):
        want = frame_stamp(fps, frame, picture)
        saved = read_json(stamp)
        if {k: v for k, v in saved.items() if k != "clip"} != want:
            return None
        stat, frames = path.stat(), want["last"] - want["first"]
        if saved.get("clip") == [stat.st_size, stat.st_mtime_ns, frames]:
            _COUNTS[(str(path), stat.st_size, stat.st_mtime_ns)] = frames   # glue counts it again: no second ffprobe
            return path
        if video_frame_count(path) == frames:
            write_json(stamp, {**want, "clip": [stat.st_size, stat.st_mtime_ns, frames]})   # an older stamp learns its clip
            return path
    return None


def stamp_clip(path: Path, fps: int, frame: dict, picture: str, frames: int) -> None:
    stat = path.stat()
    write_json(path.with_suffix(".json"), {**frame_stamp(fps, frame, picture), "clip": [stat.st_size, stat.st_mtime_ns, frames]})


def render_frame(razgon: Path, frame: dict, fps: int, workers: str | None, picture: str | None = None) -> Path:
    path = frame_clip(razgon, frame["number"])
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = path.with_suffix(".json")
    stamp.unlink(missing_ok=True)
    picture = picture or picture_fingerprints(razgon, [frame])[frame["number"]]
    # The Studio slot is [frame_index(start), frame_index(end)). Python rounds .5 to even and render.mjs rounds it up,
    # so the renderer gets times that are already whole frames; otherwise a clip can come out one frame short.
    first, last = frame_index(frame["start"], fps), frame_index(frame["end"], fps)
    want = last - first
    command = ["node", "render.mjs", "--project", str(razgon), "--from", repr(first / fps), "--to", repr(last / fps),
               "--format", "jpeg", "--out", str(path)]
    # the frame keeps to its own shots and words: a neighbouring host or text frame's empty slot never shows
    command += ["--within", f"{first / fps!r},{last / fps!r}"]
    # on a Mac the frames are drawn on the GPU: 4–7 times faster than Chromium's software drawing, the same picture
    # (PSNR 43–45 dB on 05 Frozen Body, 30 October 2026). render.mjs itself stays as it is: it is part of the picture
    # fingerprint, and a change to it would make every rendered clip stale
    if sys.platform == "darwin":
        command += ["--gl", "gpu"]
    if workers:
        command += ["--workers", workers]
    print(f"Рендер кадру {frame['number']} ({frame['start']:.2f}–{frame['end']:.2f} с)", flush=True)
    for attempt in (1, 2):   # a renderer hiccup can leave a short file: check the length and retry once
        subprocess.run(command, cwd=razgon.parents[1], check=True)
        got = video_frame_count(path)
        if got == want:
            break
        print(f"Кліп {frame['number']} вийшов {got} кадрів замість {want}" + (", рендерю ще раз" if attempt == 1 else ""), flush=True)
    else:
        raise BridgeError(f"Кліп кадру {frame['number']} двічі вийшов неповним")
    # the stamp lets the Studio export reuse this clip while nothing it is drawn from has changed
    stamp_clip(path, fps, frame, picture, want)
    return path


def describe(error: Exception) -> str:
    if isinstance(error, subprocess.CalledProcessError):
        step = next((Path(str(part)).name for part in error.cmd if str(part).endswith((".mjs", ".py"))), Path(str(error.cmd[0])).name)
        return f"{step} завершився з кодом {error.returncode}"
    return str(error)


def memory() -> tuple[int, int] | None:
    """(bytes in use, total bytes) of the machine's RAM, as Activity Monitor counts it on a Mac; None when unknown."""
    try:
        if sys.platform == "darwin":
            total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, check=True).stdout)
            stat = subprocess.run(["vm_stat"], capture_output=True, text=True, check=True).stdout
            page = int(re.search(r"page size of (\d+) bytes", stat).group(1))
            pages = {k.strip().strip('"'): int(v.strip().rstrip(".")) for k, v in (line.split(":", 1) for line in stat.splitlines()[1:] if ":" in line)}
            # Activity Monitor's «Memory Used»: app memory + wired + compressed. The file cache a render fills while it
            # writes video is given back on demand and stays out, as it does there.
            used = pages["Anonymous pages"] - pages.get("Pages purgeable", 0) + pages["Pages wired down"] + pages["Pages occupied by compressor"]
            return used * page, total
        info = {k: int(v.split()[0]) * 1024 for k, v in (line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line)}
        return info["MemTotal"] - info["MemAvailable"], info["MemTotal"]
    except (OSError, ValueError, AttributeError, KeyError, subprocess.CalledProcessError):
        return None


def cover_frames(seconds: float, fps: int) -> int:
    """Whole video frames that cover `seconds`, rounded up: round() made a 0.58 s tail 14 frames (14.5 to even) while the
    engine counts the transition's end as frame 15, and the export stopped with «Timeline video ends before clip»
    (Andromeda frame 25, 26 November 2026)."""
    return max(0, math.ceil(seconds * fps - 1e-6))


def room(chromiums: int) -> bool:
    """True when `chromiums` more render.mjs workers fit under RAM_LIMIT with everything else that runs now."""
    use = memory()
    return use is None or use[0] + chromiums * CHROMIUM_BYTES <= RAM_LIMIT * use[1]


def render_many(razgon: Path, frames: list[dict], fps: int, workers: str | None, jobs: int, done=None, *, pictures=None) -> None:
    """Render Studio frames side by side, the longest first, at most `jobs` at a time and only as many as the memory
    holds. Each Chromium of render.mjs takes about 2 GB at 1080p; the export ran 6 of them on a 16 GB Mac, the system went
    to disk and no other program would open (31 October 2026). So a frame starts only while the RAM in use stays under
    RAM_LIMIT with it; a render younger than RAMP has not grown yet and is counted in full on top of the reading. The
    first frame always starts. One worker per frame keeps every Chromium busy: several workers on one frame wait idle
    for its slowest chunk. `pictures` are the frames' fingerprints when the caller has them: each frame computing its
    own read every asset, helper and engine file again (77 ms a frame on Andromeda)."""
    per, jobs = int(workers or 1), max(1, jobs or JOBS)
    queue, running = sorted(frames, key=lambda f: f["start"] - f["end"]), {}
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        while queue or running:
            young = sum(1 for _, at in running.values() if time.monotonic() - at < RAMP)
            if queue and len(running) < jobs and (not running or room(per * (1 + young))):
                frame = queue.pop(0)
                extra = {"picture": pictures[frame["number"]]} if pictures and frame["number"] in pictures else {}
                running[pool.submit(render_frame, razgon, frame, fps, str(per), **extra)] = (frame, time.monotonic())
                continue
            finished, _ = concurrent.futures.wait(running, timeout=5, return_when=concurrent.futures.FIRST_COMPLETED)
            for future in finished:
                frame, _ = running.pop(future)
                try:
                    future.result()
                except Exception as error:
                    queue.clear()   # the frames already rendering finish, no new one starts
                    raise BridgeError(f"Кадр {frame['number']}: {describe(error)}") from error
                if done:
                    done(frame)


def render_frames(razgon: Path, link: dict, numbers: set[int], workers: str | None, jobs: int = JOBS) -> dict[int, Path]:
    fps = int(link["fps"])
    todo = [frame for frame in link["frames"] if frame["number"] in numbers or not frame_clip(razgon, frame["number"]).is_file()]
    render_many(razgon, todo, fps, workers, jobs, pictures=picture_fingerprints(razgon, todo) if todo else None)
    return {frame["number"]: frame_clip(razgon, frame["number"]) for frame in link["frames"]}


def sound_inputs(razgon: Path, policy: dict | None = None) -> tuple[dict, dict]:
    """Apply current channel permissions even when an agent left a stale or permissive config."""
    sys.path.insert(0, str(STUDIO_BACKEND))
    import sound_settings
    config, story = read_json(razgon / 'config.json'), read_json(razgon / 'story/shots.json')
    if policy is not None:
        config = sound_settings.apply_config(config, policy.get('sound'), animated=policy.get('animated', False))
    elif (razgon / 'story/studio_frames.json').is_file():
        link, _, _ = load_link(razgon)
        # Legacy standalone links predate the Studio URL. API exports supply policy explicitly.
        if link.get('studio_url'):
            studio = Studio(link['studio_url'])
            project = studio.project(link['project_id'])
            channel = next(c for c in studio.call('GET', '/api/channels')['channels'] if c['id'] == project['channel_id'])
            config = sound_settings.apply_config(config, channel.get('settings', {}).get('sound'),
                    animated=project.get('project_kind', channel.get('settings', {}).get('channel_kind')) == 'animated')
    story = sound_settings.filter_story(story, config)
    # Older mixers do not understand generate=false; enforce it before invoking them.
    if not (config.get('music') or {}).get('generate', True) and not (config.get('music') or {}).get('file'):
        config['music']['enabled'] = False
    return config, story


@contextlib.contextmanager
def sound_workspace(razgon: Path, config: dict, story: dict):
    """Give CLI/legacy mixers filtered inputs without rewriting the agent's source files."""
    root = razgon / 'build/studio'
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sound-inputs-', dir=root) as temp:
        target = Path(temp)
        (target / 'story').mkdir()
        (target / 'build').mkdir()
        # the film's own name for its music (kit audio/mix.py): the temporary folder's name gave the export different
        # music from the bed in «Наживо» and from the export before (17 November 2026)
        config = {**config, 'voiceover': str((razgon / config['voiceover']).resolve()), 'film': config.get('film') or razgon.name}
        if (config.get('music') or {}).get('file'):
            config['music'] = {**config['music'], 'file': str((razgon / config['music']['file']).resolve())}
        write_json(target / 'config.json', config)
        write_json(target / 'story/shots.json', story)
        yield target


def render_bed(razgon: Path, inputs: tuple[dict, dict] | None = None) -> Path | None:
    """Music, SFX and ambience exactly as Razgon mixes them under the voice, but without the voice
    (build/studio/music_sfx.wav). The kit's audio/mix.py gives its parts one at a time (beds), they are summed and get
    the master's high-pass, block by block: the voice is read only for its level and the ducking. A working copy whose
    mix.py is older (until razgon_sync brings the kit at the next start) has its whole mix captured before the master
    and the voice taken back out of it."""
    root = razgon.parents[1]
    sys.path[:0] = [str(root / "audio"), str(root / "tools")]
    import numpy as np
    import mix as MIX
    if not hasattr(MIX, "fit"):   # beds() yielding (part, gain, at) came with fit()
        return _bed_from_whole_mix(razgon, MIX)
    config, story = inputs or sound_inputs(razgon)
    # the Studio's one sound standard (backend/audio_level.py): music and effects at its levels in every episode, made
    # against the voice as the Studio plays it (brought to −16 LUFS), not against the file the voice service delivered
    sys.path.insert(0, str(STUDIO_BACKEND))
    import audio_level
    config = {**config, "music": {**(config.get("music") or {}), "gainDb": audio_level.MUSIC_DB},
              "sfx": {**(config.get("sfx") or {}), "gainDb": audio_level.SFX_DB}}
    import sfx_library
    story = sfx_library.without_library(story)
    level = audio_level.measure(razgon / config["voiceover"])
    voice_gain = 10 ** (audio_level.standard_db(level) / 20) if level else 1.0
    n = MIX.secs(story.get("duration") or story["shots"][-1]["end"])
    voice = MIX.fit(MIX.load_any(str(razgon / config["voiceover"])), n)
    level, envelope = MIX.voice_level(voice)
    del voice
    bed = None
    with contextlib.redirect_stdout(io.StringIO()):
        for part, gain, at in MIX.beds(str(razgon), config, story, n, level, envelope):
            if bed is None and gain == 1.0 and at == 0 and len(part) == n:
                bed = part   # the music, the whole film: the effects are added onto it
            else:
                bed = np.zeros((n, 2), np.float32) if bed is None else bed
                MIX.add(bed[at:at + len(part)], part, gain)
            del part
    if bed is None:
        return None
    MIX.minus_lp(bed, 25)
    bed *= voice_gain   # the bed rises and falls with the voice the Studio levels
    if max(float(np.abs(bed[i:i + MIX.BLOCK]).max(initial=0)) for i in range(0, n, MIX.BLOCK)) < 1e-5:
        return None
    path = razgon / "build" / "studio" / "music_sfx.wav"
    path.parent.mkdir(parents=True, exist_ok=True)
    MIX.write_wav(str(path), bed)
    return path


def _bed_from_whole_mix(razgon: Path, MIX) -> Path | None:
    """render_bed with a kit whose mix.py has no beds(): its whole mix, captured before the master, less the voice."""
    import numpy as np
    import dsp as DSP
    config, story = sound_inputs(razgon)
    import sfx_library
    story = sfx_library.without_library(story)
    captured = {}
    original_write, original_run = MIX.write_wav, MIX.subprocess.run

    def capture(path, data, *rest, **kw):
        if str(path).endswith("mix_raw.wav"):
            captured["mix"] = np.array(data, copy=True)
        return original_write(path, data, *rest, **kw)

    def skip_master(command, *rest, **kw):
        # mix.py's own loudnorm/mux steps are not needed: the bed is taken pre-master.
        if isinstance(command, list) and any("loudnorm" in str(part) for part in command) or "__no_video__" in str(command):
            return None
        return original_run(command, *rest, **kw)

    MIX.write_wav = capture
    MIX.subprocess.run = skip_master
    argv = sys.argv
    try:
        with sound_workspace(razgon, config, story) as prepared:
            sys.argv = ["mix.py", "--project", str(prepared), "--video", str(prepared / "build" / "__no_video__.mp4")]
            with contextlib.redirect_stdout(io.StringIO()):
                MIX.main()
    finally:
        MIX.write_wav, MIX.subprocess.run, sys.argv = original_write, original_run, argv
    if "mix" not in captured:
        return None
    voice = MIX.load_any(str(razgon / config["voiceover"]))
    n = len(captured["mix"])
    voice = np.concatenate([voice, np.zeros((max(0, n - len(voice)), 2), np.float32)])[:n]
    bed = captured["mix"] - (voice - DSP.lp(voice, 25))
    if np.abs(captured["mix"]).max() >= 0.949:
        print("Увага: Razgon м'яко обрізав піки суміші, доріжка музики може містити слабкий слід голосу")
    if np.abs(bed).max() < 1e-5:
        return None
    path = razgon / "build" / "studio" / "music_sfx.wav"
    path.parent.mkdir(parents=True, exist_ok=True)
    MIX.write_wav(str(path), bed.astype(np.float32))
    return path


def ensure_overlay(studio: "Studio", razgon: Path, project: dict, duration: float) -> dict:
    """Compatibility hook. Branding is resolved by Studio, never by the animation bridge."""
    return project


def overlay(args) -> None:
    razgon = Path(args.razgon).resolve()
    link = read_json(razgon / "story" / "studio_frames.json")
    studio = Studio(args.studio_url or link["studio_url"])
    project = ensure_overlay(studio, razgon, studio.project(link["project_id"]), float(link["duration"]))
    print("Оформлення каналу додає студія: " + ("увімкнено" if any(c.get("channel_logo") or c.get("title") == LOGO_TITLE for _, c in all_clips(project)) else "вимкнено"))


def push(args) -> None:
    razgon = Path(args.razgon).resolve()
    problems = check_project(razgon)
    if problems:
        raise BridgeError("Проєкт Razgon не готовий:\n- " + "\n- ".join(problems))
    link, story, config = load_link(razgon)
    studio = Studio(args.studio_url or link["studio_url"])
    pid = link["project_id"]
    plan = studio.plan(pid)
    if args.frames and args.shots:
        raise BridgeError("Передайте --frames або --shots")
    if args.shots:
        wanted = frames_of_shots(link, story, [item.strip() for item in args.shots.split(",") if item.strip()])
        print("Кадри студії для цих шотів: " + ", ".join(map(str, sorted(wanted))))
    else:
        wanted = {int(item) for item in args.frames.split(",")} if args.frames else {f["number"] for f in link["frames"]}
    clips = render_frames(razgon, link, set() if args.no_render else wanted, args.workers, args.jobs)
    bed = None if args.no_audio else render_bed(razgon)

    project = studio.project(pid)
    existing = {clip.get("title"): clip for _, clip in all_clips(project)}
    fps = int(link["fps"])
    actions, removals, imported = [], [], 0
    base_layer = project["tracks"][0]["id"]
    for frame in link["frames"]:
        if frame["number"] not in wanted:
            continue
        asset = studio.import_file(pid, clips[frame["number"]])
        imported += 1
        title = FRAME_TITLE.format(frame["number"])
        start = frame_index(frame["start"], fps) / fps
        duration = (frame_index(frame["end"], fps) - frame_index(frame["start"], fps)) / fps
        old = existing.get(title)
        if old and old.get("kind") != "video":   # the frame block put by slots: swap it for the rendered clip
            removals.append({"type": "delete_clip", "payload": {"clip_id": old["id"]}}); old = None
        if old and abs(old["start"] - start) < 1e-3 and abs(old["duration"] - duration) < 1e-3:
            actions.append({"type": "replace_clip_asset", "payload": {"clip_id": old["id"], "asset_id": asset["id"]}})
            actions.append({"type": "update_clip", "payload": {"clip_id": old["id"], "patch": {"title": title}}})
            continue
        if old:
            removals.append({"type": "delete_clip", "payload": {"clip_id": old["id"]}})
        actions.append({"type": "add_clip", "payload": {"layer_id": base_layer, "kind": "video", "asset_id": asset["id"],
                                                        "start": start, "duration": duration, "title": title, "volume": 0}})
    if bed:
        asset = studio.import_file(pid, bed)
        old = existing.get(BED_TITLE)
        if old:
            removals.append({"type": "delete_clip", "payload": {"clip_id": old["id"]}})
        actions.append({"type": "add_clip", "payload": {"layer_id": base_layer, "kind": "audio", "asset_id": asset["id"],
                                                        "start": 0, "duration": float(link["duration"]), "title": BED_TITLE, "volume": 1}})
    voice_id = link.get("voice_asset_id")
    if voice_id and not any(clip.get("kind") == "audio" and clip.get("asset_id") == voice_id for _, clip in all_clips(project)):
        actions.append({"type": "add_clip", "payload": {"layer_id": base_layer, "kind": "audio", "asset_id": voice_id,
                                                        "start": 0, "duration": float(link["duration"]), "title": "Озвучка", "volume": 1}})
    # Removals go last: in item-layer mode deleting a clip also deletes its layer,
    # and the additions above refer to an existing layer.
    actions += removals
    if actions:
        project = studio.project(pid)
        project = studio.batch(project, actions)

    grouped = {cid for group in project.get("scene_groups", []) for cid in group["clip_ids"]}
    groups = []
    for _, clip in all_clips(project):
        match = re.fullmatch(r"Razgon · кадр (\d{3})", clip.get("title", ""))
        if match and clip["id"] not in grouped:
            groups.append({"type": "group_clips", "payload": {"clip_ids": [clip["id"]], "title": f"Кадр {int(match.group(1))}"}})
    if groups:
        project = studio.batch(project, groups)
    print(f"У студію передано кліпів: {imported}" + (", музика й ефекти окремою доріжкою" if bed else ""))
    print(f"Проєкт: {studio.url}/channels/{project['channel_id']}/projects/{pid}")
    # Replaced clips and render leftovers are removed by the Studio in the background; an older Studio without it is fine.
    with contextlib.suppress(BridgeError):
        studio.call("POST", f"/api/projects/{pid}/tidy", {})


# ---------------------------------------------------------------- plan
# ---------------------------------------------------------------- frames for review without a render
def drawn_frames(link: dict) -> list[dict]:
    """The Studio frames Razgon draws: all of an animated film, only the «2D-анімація Razgon» ones of a mixed episode
    (photos, stock and text around them stay the Studio's). An older link without formats is all Razgon."""
    return [f for f in link["frames"] if f.get("format", "razgon_2d") == "razgon_2d"]


def ensure_frame_slots(studio: "Studio", razgon: Path, link: dict, project: dict, reset: frozenset = frozenset(),
                       before: list | None = None) -> dict:
    """Put every Studio frame on the timeline as a numbered "Кадр N" block before any render. The block is a Studio code
    clip (a black full-frame shape, no media file): live mode draws the Razgon film
    over it; the Studio export renders the blocks. The frames in `reset` go back from a rendered clip to a block, so a
    changed scene is drawn live and rendered again by the export (a clip it rendered before stays in build/studio and
    is reused while the scene is unchanged). Stale blocks go and new ones come in one batch (`before`, e.g. the voice,
    rides along), then one more groups them: two Studio revisions instead of up to four."""
    fps = int(link["fps"])
    # the blocks follow the plan: a block whose frame is gone (the director joined takes) or whose frame moved is removed
    # and put back at the frame's place below
    # a block only on the frames Razgon draws: a mixed episode's photo, stock and text frames get none
    drawn = drawn_frames(link)
    if reset:
        unknown = reset - {f['number'] for f in link['frames']}
        if unknown:
            raise BridgeError('Кадри відсутні у плані: ' + ','.join(map(str, sorted(unknown))))
        drawn = [f for f in drawn if f['number'] in reset]
    want = {FRAME_TITLE.format(f["number"]): (frame_index(f["start"], fps), frame_index(f["end"], fps)) for f in drawn}
    stale = [clip for _, clip in all_clips(project) if re.fullmatch(r"Razgon · кадр \d{3}", clip.get("title", ""))
             and (not reset or int(clip['title'][-3:]) in reset)
             and (clip["title"] not in want or (frame_index(clip["start"], fps), frame_index(clip["start"] + clip["duration"], fps)) != want[clip["title"]]
                  or (int(clip["title"][-3:]) in reset and clip.get("kind") != "animation"))]
    gone = {clip["id"] for clip in stale}
    have = {clip.get("title") for _, clip in all_clips(project) if clip["id"] not in gone}
    frames = [f for f in drawn if FRAME_TITLE.format(f["number"]) not in have]
    actions = list(before or [])
    base_layer = project["tracks"][0]["id"]
    for f in frames:
        first, last = frame_index(f["start"], fps), frame_index(f["end"], fps)
        actions.append({"type": "add_clip", "payload": {"layer_id": base_layer, "kind": "animation", "content_type": "shape", "start": first / fps,
                                                        "duration": (last - first) / fps, "title": FRAME_TITLE.format(f["number"]), "opacity": 1, "color": "#000000"}})
    # removals last: deleting a clip deletes its own layer, and the additions name an existing layer (as in push)
    actions += [{"type": "delete_clip", "payload": {"clip_id": clip["id"]}} for clip in stale]
    if actions:
        project = studio.batch(project, actions)
    if not frames:
        return project
    grouped = {cid for group in project.get("scene_groups", []) for cid in group["clip_ids"]}
    groups = [{"type": "group_clips", "payload": {"clip_ids": [clip["id"]], "title": f"Кадр {int(m.group(1))}"}}
              for _, clip in all_clips(project) for m in [re.fullmatch(r"Razgon · кадр (\d{3})", clip.get("title", ""))]
              if m and (not reset or int(m.group(1)) in reset) and clip["id"] not in grouped]
    if groups:
        project = studio.batch(project, groups)
    return project


def slots(args) -> None:
    razgon = Path(args.razgon).resolve()
    link = read_json(razgon / "story" / "studio_frames.json")
    studio = Studio(args.studio_url or link["studio_url"])
    project = studio.project(link["project_id"])
    voice_id = link.get("voice_asset_id")
    voice = []
    if voice_id and not any(c.get("kind") == "audio" and c.get("asset_id") == voice_id for _, c in all_clips(project)):
        voice = [{"type": "add_clip", "payload": {"layer_id": project["tracks"][0]["id"], "kind": "audio", "asset_id": voice_id,
                                                  "start": 0, "duration": float(link["duration"]), "title": "Озвучка", "volume": 1}}]
    reset = frozenset(int(item) for item in args.frames.split(",") if item.strip()) if args.frames else frozenset()
    project = ensure_frame_slots(studio, razgon, link, project, reset, before=voice)
    n = sum(1 for _, c in all_clips(project) if re.fullmatch(r"Razgon · кадр \d{3}", c.get("title", "")))
    print(f"Кадри на таймлайні: {n} (блоки-код без медіа, наживо малює Razgon)")


# ---------------------------------------------------------------- music and effects without a render
LOGO_TITLE = "Логотип каналу"


def plate_layer(project: dict, track: dict) -> bool:
    """A layer of the channel plate or logo: the ones that stay on top of the timeline."""
    overlay = {cid for group in project.get("scene_groups", []) if group.get("role") == "overlay" for cid in group.get("clip_ids", [])}
    clips = track.get("clips") or []
    return bool(clips) and all(c["id"] in overlay or c.get("title") in {OVERLAY_TITLE, LOGO_TITLE} or c.get("channel_logo") for c in clips)


# The mix no longer waits for Razgon renders (user, 23 November 2026: «не варто чекати… для чого чекати?»): it runs
# at once, beside an export, for the minute or two it takes, even when the Mac goes into swap for that time.


def encode_bed(wav: Path, duration: float) -> Path:
    """The bed as AAC 192 kbit/s in M4A, exactly `duration` seconds: a 54-minute film's WAV is about 600 MB, the M4A 75 MB."""
    out = wav.with_suffix(".m4a")
    staged = out.with_name(".music_sfx-staged.m4a")
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-threads", "2", "-i", str(wav),
                    "-af", f"apad=whole_dur={duration:.3f}", "-t", f"{duration:.3f}", "-c:a", "aac", "-b:a", "192k",
                    "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(staged)], check=True)
    staged.replace(out)
    return out


BED_INPUTS = "music_sfx.inputs.json"   # beside the bed: what it was made from and the clip it went into


def bed_inputs(razgon: Path, duration: float, inputs: tuple[dict, dict] | None = None) -> str:
    """A digest of everything the bed is made from: the sound config and story as the mix reads them, the film's length,
    the Studio's music and effect levels, the voice (the ducking follows it), a chosen music file and the kit's mixer
    code. The same digest makes the same bed, so it is not made again (user, 17 November 2026: the music was rebuilt
    for ten minutes after the frames, with nothing in it changed, and the film waited for it)."""
    config, story = inputs or sound_inputs(razgon)
    sys.path.insert(0, str(STUDIO_BACKEND))
    import audio_level
    digest = hashlib.sha256(json.dumps({"config": config, "story": story, "duration": round(float(duration), 3),
                                        "music_db": audio_level.MUSIC_DB, "sfx_db": audio_level.SFX_DB},
                                       sort_keys=True, ensure_ascii=False, default=str).encode())
    root = razgon.parents[1]
    music = (config.get("music") or {}).get("file")
    files = [razgon / str(config.get("voiceover") or "input/voiceover.flac"), *([razgon / music] if music else []),
             *sorted((root / "audio").glob("*.py"))]
    for path in files:
        digest.update(path.name.encode())
        digest.update(sha256(path).encode() if path.is_file() else b"-")
    return digest.hexdigest()


def bed_in_place(project: dict, duration: float, fps: int) -> dict | None:
    """The one music-and-effects clip as the bridge lays it (the whole film, volume 1, on its own layer under the plate),
    or None when there is none, several, or it was moved."""
    found = [(track, clip) for track, clip in all_clips(project) if clip.get("title") == BED_TITLE]
    if len(found) != 1:
        return None
    track, clip = found[0]
    tracks = project["tracks"]
    under_plate = all(plate_layer(project, above) for above in tracks[tracks.index(track) + 1:])
    whole = abs(float(clip.get("start", 0))) < 1e-3 and abs(float(clip["duration"]) - duration) <= 1 / fps
    return clip if whole and float(clip.get("volume", 1)) == 1 and len(track.get("clips", [])) == 1 and under_plate else None


def bed_layer(studio: "Studio", project: dict) -> tuple[dict, dict]:
    """The empty layer the new bed goes on, right under the channel plate and logo; one left by an interrupted run is
    taken again. Made before the new bed is imported: an edit between the import and the clip let the Studio prune the
    new bed as a replaced render («Матеріал не знайдено», ÓRBITA X, 28 November 2026)."""
    layer = next((track for track in project["tracks"] if track.get("name") == BED_TITLE and not track.get("clips")), None)
    if layer is None:
        top = len(project["tracks"])
        while top > 1 and plate_layer(project, project["tracks"][top - 1]):
            top -= 1
        project = studio.batch(project, [{"type": "add_layer", "payload": {"name": BED_TITLE, "to_index": top}}])
        layer = [track for track in project["tracks"] if track.get("name") == BED_TITLE and not track.get("clips")][-1]
    return project, layer


def lay_bed(studio: "Studio", project: dict, asset_id: str, duration: float) -> dict:
    """Put the bed on its own layer and remove the clip it replaces (its layer goes with it), in one edit."""
    old = [clip for _, clip in all_clips(project) if clip.get("title") == BED_TITLE]
    project, layer = bed_layer(studio, project)
    actions = [{"type": "add_clip", "payload": {"layer_id": layer["id"], "kind": "audio", "asset_id": asset_id, "start": 0,
                                                "duration": duration, "title": BED_TITLE, "volume": 1}}]
    return studio.batch(project, actions + [{"type": "delete_clip", "payload": {"clip_id": clip["id"]}} for clip in old])


def sound(args) -> None:
    """The film's music, SFX and ambience on the Studio timeline, with no picture rendered. Since the render moved to
    «Експорт MP4» only push laid the bed, and the agents may not push, so «Наживо» and the language soundtracks had the
    voice alone (episode 07, 5 November 2026). Razgon's bed (render_bed) goes to M4A, into the Studio's media and onto
    the «Razgon · музика й ефекти» clip on its own layer under the channel plate, in place of the one before; a bed equal
    to the one on the timeline is left as it is. The Studio runs this itself after the director and the frame agent
    (backend/razgon_sound.py). Only for a film Razgon draws whole: a mixed episode's sound is the Studio's."""
    razgon = Path(args.razgon).resolve()
    problems = check_project(razgon)
    if problems:
        raise BridgeError("Проєкт Razgon не готовий:\n- " + "\n- ".join(problems))
    link, story, _ = load_link(razgon)
    if len(drawn_frames(link)) != len(link["frames"]):
        raise BridgeError("Razgon малює лише частину кадрів цього ролика: музику й ефекти змішаного ролика веде студія")
    studio = Studio(args.studio_url or link["studio_url"])
    pid, fps, duration = link["project_id"], int(link["fps"]), float(link["duration"])
    sys.path.insert(0, str(STUDIO_BACKEND))
    import sfx_library
    sfx_library.place(studio, pid, story)
    # the channel's sound choices once (two Studio requests): the digest and the bed read the same inputs
    sound = sound_inputs(razgon)
    inputs = bed_inputs(razgon, duration, sound)
    receipt = razgon / "build" / "studio" / BED_INPUTS
    made = read_json(receipt) if receipt.is_file() else {}
    current = bed_in_place(studio.project(pid), duration, fps)
    if made.get("digest") == inputs and current and current.get("asset_id") == made.get("asset_id"):
        print("Музика й ефекти не змінилися: доріжка на таймлайні та сама")
        return
    wav = render_bed(razgon, sound)
    if wav is None:
        project = studio.project(pid)
        old = [clip for _, clip in all_clips(project) if clip.get("title") == BED_TITLE]
        if old:
            studio.batch(project, [{"type": "delete_clip", "payload": {"clip_id": clip["id"]}} for clip in old])
        print("Музику й ефекти вимкнено або події відсутні. Створена студією звукова доріжка відсутня; озвучку збережено")
        return
    bed = encode_bed(wav, duration)
    project = studio.project(pid)
    current = bed_in_place(project, duration, fps)
    asset = next((item for item in project.get("assets", []) if current and item.get("id") == current.get("asset_id")), None)
    if asset and Path(asset.get("path", "")).is_file() and sha256(Path(asset["path"])) == sha256(bed):
        write_json(receipt, {"digest": inputs, "asset_id": asset["id"]})
        print("Музика й ефекти не змінилися: доріжка на таймлайні та сама")
        return
    asset = None
    for attempt in range(3):
        try:
            # an author may edit meanwhile, and importing bumps the revision: each try starts from the project as it is.
            # The layer comes first, the import after it (bed_layer)
            if asset is None:
                bed_layer(studio, project if attempt == 0 else studio.project(pid))
                asset = studio.import_file(pid, bed)
            project = lay_bed(studio, studio.project(pid), asset["id"], duration)
            break
        except BridgeError as error:
            if " 409 " not in str(error) or attempt == 2:
                raise
    write_json(receipt, {"digest": inputs, "asset_id": asset["id"]})
    print(f"Музика й ефекти на таймлайні: «{BED_TITLE}», {duration / 60:.1f} хв, окремим шаром під плашкою каналу")
    with contextlib.suppress(BridgeError):
        studio.call("POST", f"/api/projects/{pid}/tidy", {})   # the replaced bed's file goes (store.prune_razgon_renders)


def plan_from_direction(args) -> None:
    """Rewrite the Studio frame plan from the Razgon direction.

    A Studio frame is a whole number of sentences (the Studio's rule) and the Studio computes its times from the
    voiceover. A frame boundary is placed at every sentence boundary where the film really cuts (a shot starts within
    0.45 s of it) and always where an episode starts, so the clips in the Studio follow the film's own scenes.
    """
    razgon = Path(args.razgon).resolve()
    link, story, config = load_link(razgon)
    studio = Studio(args.studio_url or link["studio_url"])
    pid = link["project_id"]
    plan = studio.plan(pid)
    estimated = plan.get("timing", {}).get("status") == "script_estimate"
    if plan.get("timing", {}).get("status") != "audio_synced" and not estimated:
        raise BridgeError("План у студії ще чернетка")
    if plan["script_sha256"] != link["script_sha256"]:
        raise BridgeError("Сценарій у студії змінився після prepare. Запустіть prepare ще раз")
    sys.path.insert(0, str(STUDIO_BACKEND))
    import planner
    sentences = [text for frame in plan["frames"] for text in frame["sentences"]]
    timings = [item for frame in plan["frames"] for item in frame["sentence_timings"]]
    duration = float(plan["timing"]["audio"]["duration"])
    shots = story["shots"]
    episode_starts = [s["start"] for i, s in enumerate(shots) if i and s.get("episode") != shots[i - 1].get("episode")]
    cut_times = [s["start"] for s in shots[1:]]
    cuts, unaligned = set(), []
    beats_path = razgon / "story" / "beats.json"
    if beats_path.is_file():
        # the director's meaning beats decide the frames; shot cuts don't matter then
        beats = read_json(beats_path)["beats"]
        cuts = {int(b["first_sentence"]) for b in beats if int(b["first_sentence"]) > 0}
        if max(cuts, default=0) >= len(timings):
            raise BridgeError("beats.json посилається на речення, яких немає в плані")
        print(f"Кадри за смисловими блоками режисера: {len(beats)}")
        timings_range = range(0)
    else:
        timings_range = range(1, len(timings))
    for j in timings_range:
        gap_from, gap_to = timings[j - 1]["end"], timings[j]["start"]
        if any(gap_from - 0.45 <= c <= gap_to + 0.45 for c in cut_times):
            cuts.add(j)
    for e in ([] if beats_path.is_file() else episode_starts):
        j = min(range(1, len(timings)), key=lambda j: abs(timings[j]["start"] - e))
        if abs(timings[j]["start"] - e) > 0.6:
            unaligned.append(round(e, 2))
        cuts.add(j)
    groups, current = [], []
    for j, text in enumerate(sentences):
        if j in cuts and current:
            groups.append(current); current = []
        current.append(text)
    groups.append(current)
    times = planner.aligned_times(groups, timings, duration, None)
    shot_at = lambda t: next((s for s in shots if s["start"] <= t < s["end"]), shots[-1])
    frames, offset = [], 0
    for n, (group, (a, b)) in enumerate(zip(groups, times), 1):
        first = shot_at((a + b) / 2 if len(group) == 1 else timings[offset]["start"] + 0.01)
        frames.append({"number": n, "start": round(a, 3), "end": round(b, 3), "sentences": group, "format": "razgon_2d",
                       "sentence_timings": timings[offset:offset + len(group)], "episode": first.get("episode"), "scene": first.get("scene", "")})
        offset += len(group)
    new_plan = dict(plan, frames=frames, frame_source="razgon-direction")
    new_plan.pop("director_stale", None)   # the director's fresh frames answer the changed text
    # the frames come from the direction, not from the channel's planner settings: bind the plan to the settings saved
    # now, so the Studio doesn't flag it as stale after an unrelated settings change
    channel = next((c for c in studio.call("GET", "/api/channels")["channels"] if c["id"] == plan.get("channel_id")), None)
    if channel:
        snapshot = planner.effective_settings(channel["settings"])
        new_plan.update(settings_snapshot=snapshot, settings_signature=planner.settings_signature(snapshot))
    new_plan["report"] = dict(plan.get("report", {}), frames=len(frames), format_seconds={"razgon_2d": round(times[-1][1], 3)})
    lengths = [f["end"] - f["start"] for f in frames]
    print(f"Кадрів студії: {len(plan['frames'])} → {len(frames)}; тривалість кадру від {min(lengths):.1f} до {max(lengths):.1f} с")
    if unaligned:
        print("Увага: початок епізоду не на межі речення (кадр студії почнеться на найближчій межі): " + ", ".join(map(str, unaligned)))
    if args.dry_run:
        for f in frames[:12]:
            print(f"  {f['number']:3d} {f['start']:7.2f}-{f['end']:7.2f} {f.get('episode') or '':4} {' '.join(f['sentences'])[:70]}")
        return
    studio.call("POST", f"/api/projects/{pid}/plan", {"plan": new_plan})
    if estimated:
        # no voice yet: the frames wait for it (direction.py retime), nothing goes on the timeline
        link["frames"] = [{k: f[k] for k in ("number", "start", "end", "sentences", "format")} for f in frames]
        write_json(razgon / "story" / "studio_frames.json", link)
        print("План записано в студію з приблизним часом за сценарієм. Після озвучки студія підставить точний час.")
        return
    check = studio.call("GET", f"/api/projects/{pid}")
    production = check.get("production") or check.get("project", {}).get("production") or {}
    if not production.get("plan_ready"):
        raise BridgeError("Студія не прийняла план: " + str(production.get("reason")))
    link["frames"] = [{k: f[k] for k in ("number", "start", "end", "sentences", "format")} for f in frames]
    write_json(razgon / "story" / "studio_frames.json", link)
    for old in (razgon / "build" / "studio").glob("frame_*.mp4"):
        old.unlink()
    print("План записано в студію, кадри Razgon оновлено. Старі кліпи видалено, наступний push відрендерить нові.")
    slots(argparse.Namespace(razgon=str(razgon), studio_url=args.studio_url, frames=None))


# ---------------------------------------------------------------- the glued final MP4
def final(args) -> None:
    """The finished video for the channel: the rendered Studio frames back to back, the channel plashka on top for the
    whole film, and Razgon's own mix of the original voiceover with music and SFX, loudness-normalised (config.loudness,
    −14 LUFS). Nothing is re-rendered: run push first."""
    razgon = Path(args.razgon).resolve()
    link, story, config = load_link(razgon)
    clips = [frame_clip(razgon, f["number"]) for f in link["frames"]]
    missing = [c.name for c in clips if not c.is_file()]
    if missing:
        raise BridgeError("Немає відрендерених кадрів (спершу push): " + ", ".join(missing[:10]))
    out = Path(args.out).resolve()
    glue(razgon, link, config, clips, (razgon / config["overlay"]) if config.get("overlay") else None, out)
    print(f"Фінал: {out}")


@functools.lru_cache(maxsize=1)
def video_encoder() -> tuple[str, ...]:
    """Apple's hardware H.264 encoder when this ffmpeg has it, x264 otherwise. Gluing the whole film with the plate on top
    re-encodes every frame: on a Mac busy with renders VideoToolbox did 89 fps against x264's 25 fps, at the same look
    (SSIM 0.989 against the source for both, 29 October 2026). 14 Mbit/s is well above YouTube's 8 Mbit/s for 1080p."""
    found = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    if re.search(r"\bh264_videotoolbox\b", found):
        return ("-c:v", "h264_videotoolbox", "-b:v", "14M", "-maxrate", "20M", "-bufsize", "28M", "-profile:v", "high")
    return ("-c:v", "libx264", "-preset", "faster", "-crf", "18")


def glue(razgon: Path, link: dict, config: dict, clips: list[Path], overlay: Path | None, out: Path, progress=None, *, sound_policy=None) -> None:
    """The frame clips back to back with the plashka on top, encoded once, then Razgon's mix of the voice with music and
    SFX at config.loudness muxed in without touching the picture. progress(phase, 0..1) hears about both steps."""
    fps = int(link["fps"])
    want = sum(frame_index(f["end"], fps) - frame_index(f["start"], fps) for f in link["frames"])
    got = sum(video_frame_count(c) for c in clips)
    if got != want:
        raise BridgeError(f"Кадри разом дають {got} кадрів замість {want}")
    listing = razgon / "build" / "final_concat.txt"
    listing.write_text("".join("file '{}'\n".format(str(c).replace("'", "'\\''")) for c in clips))
    silent = razgon / "build" / "video_silent.mp4"
    command = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing)]
    if overlay and overlay.is_file():
        command += ["-i", str(overlay), "-filter_complex", "[1:v]scale={w}:{h}[o];[0:v][o]overlay=0:0:format=auto".format(w=RESOLUTION_W(config), h=RESOLUTION_H(config))]
    command += ["-r", str(fps), *video_encoder(), "-pix_fmt", "yuv420p", "-an", str(silent)]
    print(f"Склеюю {len(clips)} кадрів ({got} кадрів відео)" + (" з плашкою каналу" if overlay else ""), flush=True)
    if progress is None:
        subprocess.run(command, check=True)
    else:
        encoder = subprocess.Popen(command[:-1] + ["-progress", "pipe:1", "-nostats", str(silent)], stdout=subprocess.PIPE, text=True)
        for line in encoder.stdout:
            if line.startswith("frame="):
                with contextlib.suppress(ValueError):
                    progress("composing", min(1.0, int(line[6:]) / max(1, want)))
        if encoder.wait():
            raise BridgeError(f"ffmpeg не склеїв кадри (код {encoder.returncode})")
        progress("razgon_sound", 0.0)
    out.parent.mkdir(parents=True, exist_ok=True)
    sound_config, story = sound_inputs(razgon, sound_policy)
    with sound_workspace(razgon, sound_config, story) as prepared:
        subprocess.run([sys.executable, "audio/mix.py", "--project", str(prepared), "--video", str(silent), "--out", str(out)], cwd=razgon.parents[1], check=True)


# ---------------------------------------------------------------- the Studio's «Експорт MP4»
def studio_export(args) -> None:
    """The Studio's own export of a Razgon episode, the same film as push + final. The spec (written by the Studio's
    backend/razgon_export.py) gives, per frame, the rendered clip the Studio timeline holds, or null for a frame that is
    still a code block. Those frames are rendered here, unless build/studio already has them rendered for the same times
    from the same picture sources. Progress goes to stdout as JSON lines for the Studio export job."""
    def report(**event):
        print(json.dumps(event, ensure_ascii=False), flush=True)
    try:
        razgon = Path(args.razgon).resolve()
        spec = read_json(Path(args.spec))
        problems = check_project(razgon)
        if problems:
            raise BridgeError("Проєкт Razgon не готовий: " + "; ".join(problems))
        link, story, config = load_link(razgon)
        fps = int(link["fps"])
        sources = {int(number): Path(path) for number, path in (spec.get("clips") or {}).items() if path}
        pictures = picture_fingerprints(razgon, link["frames"])
        todo = [f for f in link["frames"] if f["number"] not in sources and not fresh_clip(razgon, f, fps, pictures[f["number"]])]
        length = lambda f: frame_index(f["end"], fps) - frame_index(f["start"], fps)
        # rough weights from the 1080p renders: Razgon draws ~1.4 s per second of film, gluing and mixing take ~0.2 s
        film_frames = sum(length(f) for f in link["frames"])
        render_share = 1.4 / (1.4 + 0.2)
        glue_progress = lambda phase, p: report(stage="razgon", phase=phase, progress=round(render_share + (1 - render_share) * (0.8 * p if phase == "composing" else 0.8 + 0.2 * p), 4))
        # the count and the share are of the whole film: frames already rendered from the same code read as done from the
        # start, so a restarted export goes on from where the last one stopped instead of from 0%
        total, ready = len(link["frames"]), len(link["frames"]) - len(todo)
        ready_frames = film_frames - sum(length(f) for f in todo)
        report(stage="razgon", phase="razgon_frames", progress=round(render_share * ready_frames / film_frames, 4), completed=ready, total=total)
        finished = []
        def rendered(frame):
            finished.append(frame)
            report(stage="razgon", phase="razgon_frames", progress=round(render_share * (ready_frames + sum(map(length, finished))) / film_frames, 4),
                   completed=ready + len(finished), total=total)
        render_many(razgon, todo, fps, args.workers, args.jobs, rendered, pictures=pictures)
        clips = [sources.get(f["number"]) or frame_clip(razgon, f["number"]) for f in link["frames"]]
        glue(razgon, link, config, clips, Path(spec["overlay"]) if spec.get("overlay") else None, Path(args.out).resolve(), glue_progress, sound_policy=spec.get('sound_policy'))
        glue_progress("razgon_sound", 1.0)
    except (BridgeError, subprocess.CalledProcessError, OSError, ValueError, KeyError) as error:
        report(stage="error", message=describe(error))
        raise SystemExit(1)


TAIL_JOBS = 2      # held copies encoded at once, beside the renders
MIXED_TAIL = 0.5   # at least this much of a mixed episode's frame drawn on after its end, alive, for the Studio's transition out


def studio_frames(args) -> None:
    """The Studio's export of a mixed episode: photos, stock, text frames and some Razgon frames (Alexey Gorbunov's
    channel, 31 October 2026). Only the listed frames are Razgon code blocks. They are rendered here, or taken from
    build/studio while nothing they are drawn from has changed, and each gets a copy with MIXED_TAIL seconds of its last
    picture held, so a Studio transition out of the frame has pictures to fade. The Studio engine then exports the whole
    timeline. Progress goes to stdout as JSON lines; the last one lists the clips by frame number."""
    def report(**event):
        print(json.dumps(event, ensure_ascii=False), flush=True)
    try:
        razgon = Path(args.razgon).resolve()
        problems = check_project(razgon)
        if problems:
            raise BridgeError("Проєкт Razgon не готовий: " + "; ".join(problems))
        link, _, _ = load_link(razgon)
        fps = int(link["fps"])
        numbers = {int(item) for item in args.numbers.split(",") if item.strip()}
        frames = [f for f in link["frames"] if f["number"] in numbers]
        missing = sorted(numbers - {f["number"] for f in frames})
        if missing:
            raise BridgeError("У плані Razgon немає кадрів " + ", ".join(map(str, missing)))
        pictures = picture_fingerprints(razgon, frames)
        todo = [f for f in frames if not fresh_clip(razgon, f, fps, pictures[f["number"]])]
        length = lambda f: frame_index(f["end"], fps) - frame_index(f["start"], fps)
        whole, finished = sum(map(length, frames)), []
        encoder = video_encoder()
        leads = {int(n): float(v) for n, v in (item.split(":") for item in (getattr(args, "leads", None) or "").split(",") if ":" in item)}
        extra = {int(n): float(v) for n, v in (item.split(":") for item in (getattr(args, "tails", None) or "").split(",") if ":" in item)}
        def hold(frame):
            # the frame's own edge shot drawn on past its edges, alive: a transition's tail after it (MIXED_TAIL) and,
            # for a frame that comes in early under a transition out of a video with no tail, a head before it (user,
            # 25 November 2026: «стоп-кадри в переходах не допускаю… це брак»); a held picture only where the film ends
            clip = frame_clip(razgon, frame["number"])
            lead = leads.get(frame["number"], 0.0)
            after = max(MIXED_TAIL, extra.get(frame["number"], 0.0))
            frames_after = cover_frames(after, fps)
            held = clip.with_name(f"{clip.stem}_tail.mp4" if not lead and frames_after == cover_frames(MIXED_TAIL, fps)
                                  else f"{clip.stem}_lead{round(lead * fps)}_tail{frames_after}.mp4")
            if held.is_file() and held.stat().st_mtime >= clip.stat().st_mtime:
                return held
            first, last = frame_index(frame["start"], fps), frame_index(frame["end"], fps)
            within = f"{first / fps!r},{last / fps!r}"
            parts = []
            def living(name, a, b):
                if b <= a:
                    return None
                part = clip.with_name(f"{clip.stem}_{name}.mp4")
                command = ["node", "render.mjs", "--project", str(razgon), "--from", repr(a / fps), "--to", repr(b / fps),
                           "--within", within, "--format", "jpeg", "--out", str(part)] + (["--gl", "gpu"] if sys.platform == "darwin" else [])
                subprocess.run(command, cwd=razgon.parents[1], check=True, stdout=subprocess.DEVNULL)
                return part
            try:
                # the head and the tail are drawn side by side, each by its own short render (two Chromium starts one
                # after the other were most of a held copy's time)
                with concurrent.futures.ThreadPoolExecutor(2) as pair:
                    head = pair.submit(living, "head", max(0, first - round(lead * fps)), first) if lead else None
                    tail = pair.submit(living, "tailpart", last, last + frames_after)
                    head, tail = head.result() if head else None, tail.result()
                parts = [p for p in (head, clip, tail) if p]
                listing = clip.with_name(f"{clip.stem}_parts.txt")
                listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
                drawn = (video_frame_count(head) if head else 0) + video_frame_count(clip) + (video_frame_count(tail) if tail else 0)
                pad = max(0.0, (round(lead * fps) + (last - first) + frames_after - drawn) / fps)   # past the film's end only
                joined = False
                if pad <= 1e-6:
                    # the parts come from the same renderer and encoder: joined as they are, without encoding the whole
                    # frame again (about 0.05 s instead of seconds; user, 26 November 2026: «роби все можливе щоб
                    # експорт був швидким»); a join that does not hold every frame is encoded as before
                    trial = held.with_name(held.stem + ".join.mp4")
                    try:
                        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                                        "-c", "copy", "-an", "-movflags", "+faststart", str(trial)], check=True, capture_output=True)
                        joined = video_frame_count(trial) == drawn
                        if joined:
                            trial.replace(held)
                    except (subprocess.CalledProcessError, OSError, ValueError):
                        joined = False
                    finally:
                        trial.unlink(missing_ok=True)
                if not joined:
                    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                                    *(["-vf", f"tpad=stop_mode=clone:stop_duration={pad:.3f}"] if pad > 1e-6 else []),
                                    *encoder, "-pix_fmt", "yuv420p", "-an", str(held)], check=True)
            except Exception as error:   # noqa: BLE001
                # a renderer that cannot draw past the edge: the old held picture rather than no export at all
                sys.stderr.write(f"Кадр {frame['number']}: живий хвіст не вийшов ({describe(error)}), тримаю останній кадр\n")
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip), "-vf",
                                (f"tpad=start_mode=clone:start_duration={lead:.3f}:" if lead else "tpad=") + f"stop_mode=clone:stop_duration={after:.3f}",
                                *encoder, "-pix_fmt", "yuv420p", "-an", str(held)], check=True)
            finally:
                for part in parts:
                    if part != clip:
                        part.unlink(missing_ok=True)
            return held
        # each held copy is made as soon as its frame is drawn, beside the renders of the others: made one by one after
        # all of them they took 84 s of a 17-minute export (Николай Ветров, 17 November 2026)
        tails, held = concurrent.futures.ThreadPoolExecutor(TAIL_JOBS), {}
        def progress(frame=None):
            if frame:
                finished.append(frame)
                held[frame["number"]] = tails.submit(hold, frame)
            ready = whole - sum(map(length, todo)) + sum(map(length, finished))
            report(stage="razgon", phase="razgon_frames", progress=round(ready / whole, 4), completed=len(frames) - len(todo) + len(finished), total=len(frames))
        try:
            drawing = {f["number"] for f in todo}
            for f in frames:
                if f["number"] not in drawing:
                    held[f["number"]] = tails.submit(hold, f)
            progress()
            render_many(razgon, todo, fps, args.workers, args.jobs, progress, pictures=pictures)
            clips = {str(f["number"]): str(held[f["number"]].result()) for f in frames}
        finally:
            tails.shutdown(wait=True, cancel_futures=True)
        report(stage="razgon_frames_done", clips=clips, heads={str(n): v for n, v in leads.items()})
    except (BridgeError, subprocess.CalledProcessError, OSError, ValueError, KeyError) as error:
        report(stage="error", message=describe(error))
        raise SystemExit(1)


def RESOLUTION_W(config: dict) -> int:
    short = int(str(config.get("resolution", "1080p")).rstrip("p"))
    return short * 16 // 9 if config.get("aspect", "16:9") == "16:9" else short


def RESOLUTION_H(config: dict) -> int:
    short = int(str(config.get("resolution", "1080p")).rstrip("p"))
    return short if config.get("aspect", "16:9") == "16:9" else short * 16 // 9


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="створити проєкт Razgon з плану студії")
    p.add_argument("--project-id", required=True)
    p.add_argument("--studio-url", default="http://127.0.0.1:8770")
    p.add_argument("--studio-dir", default=str(DEFAULT_STUDIO))
    p.add_argument("--slug")
    p.add_argument("--style", help="стиль Razgon; без нього береться стиль каналу зі студії, інакше dusk")
    p.set_defaults(run=prepare)
    pl = sub.add_parser("plan", help="записати в студію план кадрів за режисурою Razgon")
    pl.add_argument("--razgon", required=True)
    pl.add_argument("--studio-url")
    pl.add_argument("--dry-run", action="store_true")
    pl.set_defaults(run=plan_from_direction)
    c = sub.add_parser("check", help="перевірити, що шоти суцільні й покривають озвучку")
    c.add_argument("--razgon", required=True)
    c.set_defaults(run=check)
    u = sub.add_parser("push", help="відрендерити кадри й покласти їх на таймлайн студії")
    u.add_argument("--razgon", required=True)
    u.add_argument("--studio-url")
    u.add_argument("--frames", help="номери кадрів через кому; без них оновлюються всі")
    u.add_argument("--shots", help="id змінених шотів Razgon через кому; оновлюються всі кадри, через які вони проходять")
    u.add_argument("--no-render", action="store_true", help="не рендерити, взяти вже готові кліпи")
    u.add_argument("--no-audio", action="store_true", help="не передавати музику й ефекти")
    u.add_argument("--workers", help="воркерів Chromium на один кадр (типово 1)")
    u.add_argument("--jobs", type=int, default=JOBS, help=f"найбільше кадрів одночасно, поки вистачає пам'яті (типово {JOBS})")
    u.set_defaults(run=push)
    k = sub.add_parser("slots", help="покласти кадри «Кадр N» на таймлайн без рендеру (для перегляду наживо)")
    k.add_argument("--razgon", required=True)
    k.add_argument("--studio-url")
    k.add_argument("--frames", help="номери кадрів через кому, які з відрендереного кліпу знову стають блоком-кодом")
    k.set_defaults(run=slots)
    f = sub.add_parser("final", help="склеїти фінальний MP4: кадри підряд, плашка, озвучка + музика й ефекти, −14 LUFS")
    f.add_argument("--razgon", required=True)
    f.add_argument("--out", required=True)
    f.set_defaults(run=final)
    w = sub.add_parser("sound", help="покласти музику й ефекти Razgon на таймлайн студії без рендеру відео")
    w.add_argument("--razgon", required=True)
    w.add_argument("--studio-url")
    w.set_defaults(run=sound)
    o = sub.add_parser("overlay", help="перевірити оформлення каналу, яким керує студія")
    o.add_argument("--razgon", required=True)
    o.add_argument("--studio-url")
    o.set_defaults(run=overlay)
    e = sub.add_parser("export", help="«Експорт MP4» студії: дорендерити кадри-блоки й склеїти фільм, як push + final")
    e.add_argument("--razgon", required=True)
    e.add_argument("--spec", required=True, help="JSON студії: кліпи кадрів з таймлайну й плашка")
    e.add_argument("--out", required=True)
    e.add_argument("--workers", help="воркерів Chromium на один кадр (типово 1)")
    e.add_argument("--jobs", type=int, default=JOBS, help=f"найбільше кадрів одночасно, поки вистачає пам'яті (типово {JOBS})")
    e.set_defaults(run=studio_export)
    m = sub.add_parser("frames", help="«Експорт MP4» змішаного ролика: дорендерити лише кадри-блоки Razgon, решту збирає студія")
    m.add_argument("--razgon", required=True)
    m.add_argument("--numbers", required=True, help="номери кадрів студії через кому")
    m.add_argument("--leads", help="кадри, що заходять раніше під перехід: N:секунди через кому")
    m.add_argument("--tails", help="скільки кадр триває після свого кінця під переходом: N:секунди через кому")
    m.add_argument("--workers", help="воркерів Chromium на один кадр (типово 1)")
    m.add_argument("--jobs", type=int, default=JOBS, help=f"найбільше кадрів одночасно, поки вистачає пам'яті (типово {JOBS})")
    m.set_defaults(run=studio_frames)
    args = parser.parse_args()
    # an agent the Studio started draws frames as code blocks: the frames are rendered by the Studio's «Експорт MP4» only
    if args.command in {"push", "final"} and os.environ.get("MULTIBOT_RENDER_ON_EXPORT"):
        sys.exit("Кадри рендерить тільки «Експорт MP4» студії, коли автор його натисне. "
                 "Поклади кадри на таймлайн блоками-кодом: python3 'VideoKey Studio/tools/razgon_bridge.py' slots --razgon <проєкт> --frames <номери>")
    try:
        razgon = Path(args.razgon).resolve() if getattr(args, "razgon", None) else None
        with project_lock(razgon) if args.command in {"push", "final", "export", "frames", "sound"} else contextlib.nullcontext(), \
                studio_timeline(args), \
                remembered_hashes(razgon) if razgon and args.command in {"push", "export", "frames", "sound"} else contextlib.nullcontext():
            args.run(args)
    except BridgeError as error:
        if args.command in {"export", "frames"}:
            print(json.dumps({"stage": "error", "message": str(error)}, ensure_ascii=False), flush=True)
        sys.exit(str(error))


if __name__ == "__main__":
    main()
