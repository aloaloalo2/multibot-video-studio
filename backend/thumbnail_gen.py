"""A YouTube thumbnail for a project: Claude Opus 5.5 writes the picture's prompt, Codex (ChatGPT image generation) draws it.

The settings of a run are the project's title and script, which the author may edit first, and free wishes. Claude Code
(on the claude.ai subscription, Read only) picks the one moment from the script and writes the prompt the way the
channel's approved ones are written («Еталон стилю/Еталон промпт прев'ю*.txt», with the approved thumbnails and the
style frames to look at), as the thumbnails of the first episodes were made. Codex then draws exactly that prompt with
the style frames attached and saves one picture next to the prompt («Превью vN.png», «Промпт прев'ю vN.txt»).

The studio keeps the thumbnails in the project's own folder (data/projects/<id>/preview), so they outlive the episode
folder: the new picture becomes «Превью.png» there and the project card's cover, and an earlier one that has no version
copy is kept as «Превью до vN.png». While the episode folder exists it gets a copy as well: «Превью.png» next to the
video, with the version archive in «Превью» once there is more than one image.
"""
from __future__ import annotations

import filecmp, json, re, shutil, subprocess, tempfile, threading, time
from pathlib import Path

from PIL import Image, UnidentifiedImageError

import director
import frame_progress
import store
import job_timing
import channel_branding
import channel_hero
import image_delivery
import thumbnail_compare
import thumbnail_logo

CODEX = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex")
PREVIEW = "Превью.png"
FOLDER = "Превью"
TIMEOUT = 20 * 60
PROMPT_TIMEOUT = 10 * 60
TRENDING_RULES = Path(__file__).parent / "prompts" / "trending_thumbnail.md"
# the prompt is the creative half of the thumbnail (user, 30 October 2026: «краще, щоб Claude Code писав промпт, як і
# раніше було... получались дуже круті результати»)
PROMPT_EFFORT = "high"
# Animated projects take their look from made frames; regular projects can start from their script and title.
# «Claude + OpenRouter»: Claude writes the prompt, OpenRouter's detail model draws it (beta, 18 November 2026)
PROMPT_WRITERS = ("claude", "trending", "claude_openrouter")
# the one way since 18 November 2026 (user: «прев'юшки по дефолту… Claude плюс Open Router… не будемо нічого
# вибирати… поле можемо скрити»): Claude writes, OpenRouter draws; every new thumbnail and every edit goes this way
OFFERED_WRITERS = ("claude_openrouter",)
MIN_FRAMES = 2
STILLS = 3
# YouTube puts the video's length in the bottom-right corner, so every thumbnail keeps it empty (user, 15 November 2026:
# «правий нижній кут не нада там нічого розміщати запомни не лого ні текст… там ютуб показує довжину відео»).
DURATION_CORNER = ("\nYOUTUBE DURATION CORNER: keep the bottom-right corner (about 18% of the width and 15% of the height) "
                   "free of any lettering, logo, badge, face or key object; only calm background may continue there, "
                   "because YouTube shows the video's length in that spot.\n")
# The image tool refuses prompts that name or describe a real public figure (16 November 2026: «Kim Jong Un» in a North
# Korea clone came back «moderation_blocked… public-figure», no picture). Every prompt writer gets this rule.
PUBLIC_FIGURES = ("\nREAL PEOPLE: the image generator rejects any prompt that names or describes a real, recognizable public "
                  "figure (politicians, leaders, celebrities, athletes, influencers, the source's presenter). Never name a real "
                  "person and never ask for a likeness or a lookalike. Show the role through an unnamed fictional character "
                  "instead, for example «a stern official in a dark state uniform», with an original face. The channel's own "
                  "host from an attached identity photo is allowed.\n")
ACTIVE: set[str] = set()
LOCK = threading.Lock()


def keep_dir(pid: str) -> Path:
    """The studio's own folder for the project's thumbnails: versions, prompts, logs and the current «Превью.png».
    It lives with the project, so the thumbnail outlives the episode folder (user, 30 October 2026)."""
    return store.project_dir(pid) / "preview"


def episode_preview(project: dict) -> Path | None:
    folder = Path(project.get("episode_path") or "")
    if not project.get("episode_path") or not folder.is_dir():
        return None
    return next((path for path in (folder / PREVIEW, folder / "Превью.jpg", folder / "Превью.jpeg") if path.is_file()), None)


def preview(project: dict) -> Path | None:
    """The project's thumbnail as the studio keeps it. One that so far lies only in the episode folder, or was replaced
    there by hand, is copied in on first sight."""
    source = episode_preview(project)
    try:
        kept = keep_dir(project["id"]) / PREVIEW
    except store.StudioError:            # a project the studio does not hold has only the episode's own
        return source
    if source and (not kept.is_file() or source.stat().st_mtime > kept.stat().st_mtime
                   and not (source.suffix == ".png" and filecmp.cmp(source, kept, shallow=False))):
        kept.parent.mkdir(exist_ok=True)
        with Image.open(source) as image:
            image.convert("RGB").save(kept)
    return kept if kept.is_file() else None


def first_title(folder: Path) -> str | None:
    """The first A/B title in the episode's «Метаданные.txt», if there is one."""
    return store.episode_title(folder)


VERSION = re.compile(r"Превью (?:до )?v(\d+)\.png")


def versions(pid: str) -> list[dict]:
    """Every thumbnail made for the project, newest first: «Превью vN.png» and the earlier «Превью до vN.png» (the one
    that stood before vN), with who wrote the prompt and which one is the cover now (user, 1 November 2026: «немає
    бібліотеки моїх прев'юшок»)."""
    work = keep_dir(pid)
    if not work.is_dir():
        return []
    kept = work / PREVIEW
    items = []
    try:comparisons = store.read_json(work / 'comparisons.json', {}) or {}
    except (OSError, ValueError):comparisons = {}
    for path in work.glob("Превью*.png"):
        match = VERSION.fullmatch(path.name)
        if not match:
            continue
        number = int(match.group(1))
        prompt = work / f"Промпт прев'ю v{number}.txt"
        head = ''
        if " до " not in path.name and prompt.is_file():
            with prompt.open(encoding='utf-8', errors='replace') as source:head = source.read(200)
        writer = "deepseek" if head.startswith("[DeepSeek]") else "trending" if head.startswith(("[Трендове прев’ю", "[Клонування · Codex]")) else "edit" if head.startswith("[Правка") else None
        edit = re.match(r"\[Правка Превью (?:до )?v(\d+)\.png\] (.*)", head)
        comparison = thumbnail_compare.describe(pid, path.name, comparisons)
        legacy = re.match(r'\[Правка (Превью (?:до )?v[1-9][0-9]*\.png)\]', head)
        if not comparison and legacy:comparison = {'kind':'edit','base':legacy.group(1)}
        if LOGO_EDIT.match(head):comparison = None   # only the channel's logo laid on: nothing to compare (19 November 2026)
        try:drawn = json.loads((work / (path.stem + ".json")).read_text())
        except (OSError, ValueError):drawn = {}
        items.append({"name": path.name, "number": number, "earlier": " до " in path.name, "writer": writer,
                      **({"drawer": "openrouter", "cost": drawn.get("cost")} if drawn.get("drawer") == "openrouter" else {}),
                      **({'comparison': comparison} if comparison else {}),
                      **({"from": int(edit.group(1)), "notes": edit.group(2).strip()} if edit else {}),
                      "current": kept.is_file() and filecmp.cmp(path, kept, shallow=False), "time": path.stat().st_mtime})
    return sorted(items, key=lambda item: (item["number"], not item["earlier"]), reverse=True)


SMALL = ".small.png"   # «Превью v3.small.png»: the gallery card of «Превью v3.png»
SMALL_WIDTH = 480


def version_file(pid: str, name: str) -> Path:
    small = name.endswith(SMALL)
    if small:
        name = name[:-len(SMALL)] + ".png"
    path = keep_dir(pid) / name
    if not VERSION.fullmatch(name) or not path.is_file():
        raise store.StudioError("Прев'ю не знайдено", 404)
    return small_file(path) if small else path


def small_file(path: Path) -> Path:
    """A 480 px JPEG of a thumbnail for the gallery's cards (the originals are 1920×1080 PNG of about 2 MB: a gallery
    of 14 versions downloaded some 27 MB), made once per version of the file in «.small» beside it. The served
    path's suffix gives the browser image/jpeg. The original stays as it is; a failure serves the original."""
    stat = path.stat()
    target = path.parent / ".small" / f"{path.stem}-{stat.st_mtime_ns}-{stat.st_size}.jpg"
    if target.is_file():
        return target
    try:
        target.parent.mkdir(exist_ok=True)
        with Image.open(path) as source:
            image = source.convert("RGB")
        image.thumbnail((SMALL_WIDTH, SMALL_WIDTH), Image.LANCZOS)
        partial = target.with_name(f".{target.name}.{threading.get_ident()}.part")
        image.save(partial, "JPEG", quality=84, optimize=True)
        partial.replace(target)
        for old in target.parent.glob(f"{path.stem}-*.jpg"):   # earlier versions of the same file
            if old != target:
                old.unlink(missing_ok=True)
    except (OSError, ValueError, UnidentifiedImageError):
        return path
    return target


def choose(pid: str, name: str) -> dict:
    """Make one of the made thumbnails the cover again: the studio's «Превью.png» and, while the episode folder is
    there, the one next to the video."""
    source = version_file(pid, name)
    with LOCK:
        if pid in ACTIVE:
            raise store.StudioError("Зачекайте, доки домалюється нове прев'ю", 409)
        shutil.copyfile(source, keep_dir(pid) / PREVIEW)
        project = store.load_project(pid)
        folder = Path(project.get("episode_path") or "")
        if project.get("episode_path") and folder.is_dir():
            image_delivery.copy_png(source, folder / PREVIEW)
    return {"versions": versions(pid)}


def creation_min_frames(project: dict) -> int:
    return MIN_FRAMES if store.project_animated(project) else 0


def defaults(pid: str) -> dict:
    project = store.load_project(pid)
    import idea_reference
    clone, _ = idea_reference.for_project(pid)
    folder = Path(project.get("episode_path") or "")
    plan = store.load_project_narration(pid) or {}
    script = plan.get("spoken_script") or plan.get("script") or (project.get("voice_script") or {}).get("text") or ""
    if not script and project.get("episode_path") and (folder / "Сценарий.txt").is_file():
        script = (folder / "Сценарий.txt").read_text(encoding="utf-8", errors="replace")
    return {"title": (first_title(folder) if folder.is_dir() and project.get("episode_path") else None) or project["name"], "script": script.strip(), "job": state(pid),
            "preview": bool(preview(project)), "pictures": store.picture_count(project), "min_frames": 0 if clone else creation_min_frames(project),
            "creation_min_frames": creation_min_frames(project), "reference_selection": True, "clone_reference": clone,
            "versions": versions(pid), "writers": list(OFFERED_WRITERS), "image_editing": True,
            "hero_reference": channel_hero.info(project['channel_id']) if project.get('channel_id') else None,
            # the four of our thumbnails «Адаптувати під мій стиль» copies, small beside the box
            "style_thumbnails": [f"/api/projects/{other}/cover" for other in style_sources(project['channel_id'], project['id'])] if project.get('channel_id') else [],
            # the channel's logo for the gallery's «Логотип» button (thumbnail_logo.place); None when the channel has none
            "channel_logo": channel_branding.logo_info(project['channel_id']) if project.get('channel_id') else None,
            # the clone window offers the channel's own thumbnail wishes only when the channel has some (user, 15 November 2026)
            "channel_wishes": bool(str((store.read_channel_settings(store.get_channel_folder(project['channel_id'], include_disabled=True), {}) or {}).get('thumbnail_wishes') or '').strip()) if project.get('channel_id') else False}


def job_path(pid: str) -> Path:
    return store.project_dir(pid) / "thumbnail-job.json"


def state(pid: str) -> dict | None:
    data = store.read_json(job_path(pid), None)
    if isinstance(data, dict) and data.get("status") == "running" and pid not in ACTIVE:
        data.update(status="failed", error="Студію перезапустили під час генерації. Спробуйте ще раз.")
    return data


def examples(folder: Path) -> tuple[list[Path], list[Path]]:
    """The channel's approved thumbnail prompts and pictures in «Еталон стилю», the bar a new prompt is written to."""
    style = store.channel_extra(folder.parent, "Еталон стилю")
    if not style.is_dir():
        return [], []
    return sorted(style.glob("Еталон промпт прев'ю*.txt"))[:3], sorted(style.glob("Еталон прев'ю*.png"))[:3]


LOGO_EDIT = re.compile(r"\[Правка (Превью (?:до )?v[1-9][0-9]*\.png)\] Логотип каналу")


def without_logo(pid: str, cover: Path) -> Path:
    """The cover as it was before the channel's logo was laid on it by hand (thumbnail_logo.place), so a style example
    does not teach the next thumbnail to copy our logo (user, 18 November 2026: «воно бере мій логотип… використовує
    прев'юшки мої як референс»). The cover itself when it never had one laid."""
    work = keep_dir(pid)
    current = next((path for path in sorted(work.glob("Превью v*.png")) if VERSION.fullmatch(path.name)
                    and filecmp.cmp(path, cover, shallow=False)), None)
    for _ in range(10):   # a logo laid on a logo version: back to the first picture without one
        number = VERSION.fullmatch(current.name).group(1) if current else None
        prompt = work / f"Промпт прев'ю v{number}.txt" if number else None
        try:
            head = prompt.read_text(encoding="utf-8", errors="replace")[:200] if prompt else ""
        except OSError:
            head = ""
        edit = LOGO_EDIT.match(head)
        if not edit or not (work / edit.group(1)).is_file():
            break
        current = work / edit.group(1)
    return current or cover


STYLE_COUNT = 4   # the window shows these four small, the prompt writer sees the same four (user, 22 November 2026)


def style_sources(cid: str, exclude: str | None = None, limit: int = STYLE_COUNT) -> list[str]:
    """The ids of the channel's newest other episodes that have a thumbnail: «Адаптувати під мій стиль» copies their look."""
    try:
        others = sorted((p for p in store.list_projects(cid) if p.get("id") != exclude),
                        key=lambda p: float(p.get("updated_at") or p.get("created_at") or 0), reverse=True)
    except (store.StudioError, KeyError, OSError):
        return []
    return [other["id"] for other in others if (keep_dir(other["id"]) / PREVIEW).is_file()][:limit]


def own_thumbnails(project: dict, limit: int = STYLE_COUNT) -> list[Path]:
    """The channel's own recent thumbnails (the cover of its newest other episodes), then its approved ones in
    «Еталон стилю»: what «Адаптувати під мій стиль» shows the prompt writer as our look."""
    found = [without_logo(pid, keep_dir(pid) / PREVIEW) for pid in style_sources(project["channel_id"], project["id"], limit)]
    if len(found) >= limit:
        return found
    return (found + examples(Path(project["episode_path"]))[1])[:limit]


MY_STYLE = ("ADAPT TO OUR CHANNEL'S OWN STYLE (the author's choice «Адаптувати під мій стиль»). From the competitor's thumbnail take "
            "only the idea: the concept, the situation, the emotion, what the viewer is promised and the meaning of its lettering. "
            "Everything visual follows our channel instead: drawing style, how characters look, palette, lighting, typography, "
            "text treatment and composition, as in the attached examples of our own thumbnails ({files}) and the channel's "
            "standing wishes below; the competitor's layout is not kept. The image generator sees only your text, so describe "
            "our style fully and concretely.")


def pictures(project: dict) -> list[dict]:
    """The video's made frames: pictures on the timeline, apart from the channel's logo and plate, in time order."""
    clips = [clip for track in project.get("tracks", []) for clip in track.get("clips", [])
             if clip.get("kind") in {"video", "image"} and not re.search("Логотип|Плашка", clip.get("title") or "")]
    return sorted(clips, key=lambda clip: float(clip.get("start") or 0))


def frame_stills(project: dict, work: Path) -> list[Path]:
    """Stills of up to three made frames spread over the video («Кадр ролику N.png»), the style reference of the thumbnail."""
    clips, assets = pictures(project), {asset.get("id"): asset for asset in project.get("assets", [])}
    if not clips:
        return []
    count = min(STILLS, len(clips))
    chosen = [clips[round(i * (len(clips) - 1) / max(1, count - 1))] for i in range(count)]
    stills = []
    for number, clip in enumerate(chosen, 1):
        source, target = Path((assets.get(clip.get("asset_id")) or {}).get("path") or ""), work / f"Кадр ролику {number}.png"
        if not source.is_file():
            continue
        if clip["kind"] == "image":
            with Image.open(source) as image:
                image.convert("RGB").save(target)
        else:
            moment = float(clip.get("trim_start") or 0) + float(clip.get("duration") or 0) / 2
            done = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-ss", f"{moment:.3f}", "-i", str(source), "-frames:v", "1", str(target)],
                                  capture_output=True, timeout=60)
            if done.returncode or not target.is_file():
                continue
        stills.append(target)
    return stills


def code_stills(project: dict, work: Path) -> list[Path]:
    """Stills of up to three frames a Razgon episode holds as code, not rendered («Кадр ролику N.png»): the Razgon player
    draws each at the middle of its frame (render.mjs --stills); the video itself stays unrendered."""
    razgon = frame_progress.razgon_project(project)
    drawn = set(frame_progress.drawn(project["id"], project)) if razgon else set()
    frames = [frame for frame in (store.read_json(razgon / "story" / "studio_frames.json", {}) if razgon else {}).get("frames") or []
              if frame["number"] in drawn]
    if not frames:
        return []
    count = min(STILLS, len(frames))
    moments = [(frame["start"] + frame["end"]) / 2 for frame in (frames[round(i * (len(frames) - 1) / max(1, count - 1))] for i in range(count))]
    out = razgon / "build" / "thumbnail-stills"
    node = shutil.which("node") or "/opt/homebrew/bin/node"
    done = subprocess.run([node, "render.mjs", "--project", str(razgon), "--stills", ",".join(f"{t:.2f}" for t in moments), "--dir", str(out)],
                          cwd=razgon.parents[1], capture_output=True, timeout=600)
    if done.returncode:
        return []
    # render.mjs names a still «<t>s_<t>.png» and adds contact sheets: the stills in time order
    found = sorted((path for path in out.glob("*.png") if not path.name.startswith("sheet_")),
                   key=lambda path: float(path.stem.rsplit("_", 1)[-1]))
    stills = []
    for number, source in enumerate(found[:count], 1):
        target = work / f"Кадр ролику {number}.png"
        shutil.copyfile(source, target)
        stills.append(target)
    return stills


def episode_link(folder: Path) -> dict | None:
    project = store.project_for_episode(store.channel_id(folder.parent), folder)
    if project:
        return store.razgon_link(project)
    return store.read_json(folder / 'razgon.json', None)


def references(folder: Path) -> list[Path]:
    """The channel's style frames («Еталон стилю/Референс кадру*.png»), so the thumbnail is drawn in the video's look."""
    style = store.channel_extra(folder.parent, "Еталон стилю")
    # the numbered frames show the channel's current look; named ones («(сон)») belong to one older episode
    return sorted(style.glob("Референс кадру*.png"), key=lambda path: ("(" in path.name, path.name))[:2] if style.is_dir() else []


RECENT_COUNT = 4   # the channel's newest other covers the prompt writer must not repeat
LAYOUT = "КОМПОЗИЦІЯ:"   # the writer's last line: one sentence on how its picture is built, kept and not drawn


def layout_path(pid: str, number: int) -> Path:
    return keep_dir(pid) / f"Композиція прев'ю v{number}.txt"


def split_layout(written: str) -> tuple[str, str]:
    """The prompt without the writer's closing «КОМПОЗИЦІЯ: …» line, and that line's sentence."""
    lines = written.rstrip().splitlines()
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index].strip().strip("*").strip()
        if line.upper().startswith(LAYOUT):
            return "\n".join(lines[:index] + lines[index + 1:]).rstrip(), line[len(LAYOUT):].strip()[:400]
        if line:
            break
    return written, ""


def cover_layout(pid: str) -> str:
    """One line on how the episode's cover is built: the writer's own sentence, or for a cover made before it was asked
    for (28 November 2026) the start of its saved prompt."""
    cover = next((item for item in versions(pid) if item.get("current") and not item.get("earlier")), None)
    if not cover:
        return ""
    for source, size in ((layout_path(pid, cover["number"]), 400), (keep_dir(pid) / f"Промпт прев'ю v{cover['number']}.txt", 600)):
        try:
            return " ".join(source.read_text(encoding="utf-8", errors="replace")[:size].split())
        except OSError:
            continue
    return ""


def recent_layouts(project: dict, limit: int = RECENT_COUNT) -> list[str]:
    """How the channel's newest other covers are built, a short line each: each prompt used to be written alone and came
    out the same picture (user, 28 November 2026, Antropov: the host on the right pointing left, a big caption top left,
    on every card: «студія робить шаблонні прев'юшки»). Text, not the pictures: «це ж дуже багато токенів»."""
    if not project.get("channel_id"):
        return []
    found = []
    for pid in style_sources(project["channel_id"], project["id"], limit):
        try:
            line = cover_layout(pid)
        except (OSError, ValueError, store.StudioError):
            continue   # one unreadable cover never stops the thumbnail
        if line:
            found.append(line)
    return found


def unlike(recent: list[str]) -> str:
    asked = (f"\nОстаннім рядком після промпту напиши «{LAYOUT} …» одним реченням українською: тип сцени, де ведучий і що він "
             "робить, де й якого кольору напис. Студія збереже цей рядок, щоб наступне прев'ю каналу не повторило твоє, і "
             "прибере його з промпту.\n")
    if not recent:
        return asked
    listed = "\n".join(f"- {line}" for line in recent)
    return f"""
Так побудовані останні прев'ю цього каналу:
{listed}
Це не зразок, а те, чого не повторювати: глядач бачить їх поруч, тож твоє прев'ю має одразу відрізнятися від кожного
іншою будовою кадру (порівняння, один предмет на весь кадр, людина в ситуації, схема чи орган, до і після, крупне обличчя з
емоцією), іншим місцем і крупністю ведучого (інша сторона, ближче чи далі, або без нього, коли він не потрібен), іншим
жестом і емоцією (не той самий палець, що вказує), іншим місцем, формою й кольором напису, іншим фоном і світлом. Постійні
побажання каналу виконуй, але кожного разу по-новому.
""" + asked


def brief(title: str, script: str, wishes: str, folder: Path, refs: list[Path], recent: list[str] | None = None) -> str:
    """What Claude gets: the channel's bar, the video, the author's wishes, the channel's recent covers to differ from;
    it answers with the prompt alone."""
    prompts, pictures = examples(folder)
    attached = ", ".join(path.name for path in refs) or "немає"
    wished = f"\nПобажання автора, вони головні:\n{wishes.strip()}\n" if wishes.strip() else ""
    approved = "\n\n".join(f"--- {path.name}\n{path.read_text(encoding='utf-8', errors='replace').strip()[:3000]}" for path in prompts)
    approved = f"\nТак писалися схвалені прев'ю каналу. Тримай їхній тон і рівень деталей, але не їхню композицію:\n\n{approved}\n" if approved else ""
    look = "; ".join(str(path) for path in [*refs, *pictures])
    look = f"\nПеред тим як писати, подивись інструментом Read ці картинки, щоб знати стиль і героя: {look}\n" if look else ""
    # a Razgon episode describes its heroes and world in the story bible: the thumbnail's hero must be the video's
    link = episode_link(folder)
    bible = Path(link["project"]) / "story" / "bible.md" if isinstance(link, dict) and link.get("project") else None
    if bible and bible.is_file():
        look += f"Герої, їхній вигляд і світ ролику описані тут, прочитай перед тим як писати: {bible}\n"
    return f"""Ти пишеш промпт для прев'ю YouTube-ролика. Картинку за ним намалює Codex вбудованим генератором зображень, до нього
будуть прикріплені кадри цього ролику як референс стилю й героя: {attached}. Прев'ю має виглядати як цей ролик.

Ролик: "{title}".
{wished}
Правила каналу для прев'ю: один кадр у стилі ролику, як у топових каналів; сильна емоція; один фокус, без нагромадження;
текст великий, на 2–5 слів, або без тексту; жодних дрібних звукових написів;
напис конкретний і влучний: несподіваний факт, число чи протиріччя з ролику, яке зрозуміє будь-яка людина з самої картинки,
навіть не знаючи ролику й без контексту («47 РОКІВ У ДОРОЗІ», а не загадковий висновок «ЛИШЕ НАПОЛОВИНУ», який зрозуміє лише
той, хто вже подивився; автор, 23 листопада 2026); цифри й факти тільки зі сценарію;
правий нижній кут вільний під тривалість відео; без рамок і водяних знаків.
Візьми зі сценарію один момент, на який глядач клікне, і опиши його точно: герой, поза, вираз обличчя, предмети, фон,
світло, кольори, де стоїть текст.
{approved}{look}{unlike(recent or []) if recent is not None else ""}
Сценарій ролику:
{script.strip()[:12000]}

{PUBLIC_FIGURES}
Відповідай тільки самим промптом англійською, без вступу, пояснень і лапок навколо. Не пиши, куди зберегти файл: це додасть студія."""


OWN_STYLE_OVERRIDE = (
    "\nOUR STYLE OVERRIDES THE SOURCE'S LOOK AND LAYOUT (the author chose «Адаптувати під мій стиль»; user, 23 November 2026: "
    "«склонувало один в один майже прев'ю… адаптувати під мій стиль мається на увазі використовувати кольори такі самі і дизайн, "
    "але не повністю композицію»). This takes priority over the rules above about keeping the source's central visual: "
    "from the competitor keep only the idea, the subject and the meaning of its lettering. Do NOT reproduce its composition: "
    "build a new layout the way our own thumbnails are built (where the title sits, how big it is, where the subject and the "
    "host stand, how the background is used), with a different camera angle, framing and placement of every element. "
    "Colours, palette, lighting, typography, lettering treatment, badges, rendering style and overall design come from our "
    "thumbnails and the channel's wishes, never from the competitor. A viewer who saw both pictures side by side must not "
    "take ours for a copy: only the topic and the promise are shared. Our own thumbnails show the style, not a layout to "
    "repeat: make this one unique, with a scene and arrangement different from each of our examples as well (user, "
    "23 November 2026: «старатися, щоб кожна прев'ю була унікальна»).\n")


# Every clone comes out a little better designed than its source while staying recognisably close to it (user, 26 November
# 2026: «якщо ми копіюємо чийсь стиль… ми робимо його краще… сучасніше… гарніший, делікатніший, приємніший, професійніший…
# але і залишатися як в оригінала має бути схоже… по даних, по тексту, по орієнтовній композиції або ж по кольорам»).
DESIGN_UPGRADE = (
    "\nDESIGN UPGRADE, ALWAYS: the new thumbnail must look clearly more modern, polished and professional than the source, "
    "while a viewer still recognises it as the same idea. Keep close to the source: the same facts and lettering, roughly the "
    "same composition (where the subject, the main object and the text sit) and a related colour palette. Improve the craft: "
    "cleaner and more confident typography with a clear hierarchy and generous spacing, crisp edges and good kerning; refined "
    "colour harmony with controlled saturation and contrast instead of garish or muddy colours; deliberate cinematic lighting "
    "and depth; one clear focal point with breathing room; no clutter, cheap effects, heavy bevels, crude outlines, low-resolution "
    "stock look or dated clip-art. If the source is badly designed, fix what is weak and keep what works. The improvement is "
    "in execution, not in a different idea, story or layout.\n")


def clone_brief(title: str, wishes: str, name: str, refs: list[Path], own_style: bool = False) -> str:
    """One isolated reference-adaptation contract for all prompt writers, without new-idea rules."""
    import idea_reference
    images = '\n'.join(str(path) for path in refs)
    return ("Write the English image-generation prompt for an original image built from the reference idea. "
            "Inspect the attached images (use Read for these local image files if available):\n" + images + "\n\n"
            + idea_reference.thumbnail_rules(title, name)
            + DESIGN_UPGRADE
            + (OWN_STYLE_OVERRIDE if own_style else "")
            + "\nAUTHOR'S EXPLICIT CHANGES FOR THIS CLONE ONLY:\n" + (wishes.strip() or 'None. Keep its idea and wording; create original visuals.')
            # the lettering speaks the new video's language: a French channel cloning a Russian thumbnail kept «МЛРД СОЛНЦ»
            # (user, 15 November 2026: «створював для французького каналу і превью на ру вийшло»)
            + PUBLIC_FIGURES
            + "\nReturn only the image prompt. Read the exact lettering of the source image. The new thumbnail's lettering must be in "
            "the language of this new video title: " + json.dumps(title, ensure_ascii=False) + ". If the source lettering is in another "
            "language, translate it into the title's language with the same meaning, the same numbers and proper names, and about "
            "the same length, then quote that translated lettering exactly. If it is already in the title's language, quote it unchanged. "
            "The separate image generator cannot see the source: fully describe the new image, with no source filenames or reference-relative instructions. "
            "Your role at this step is to write the prompt; the Studio runs image generation afterward.")


@job_timing.measure('service')
def write_prompt_codex(text: str, work: Path, refs: list[Path], name: str) -> tuple[str, dict]:
    """A fresh text-only authoring session; its visual context never reaches the drawing session."""
    output = work / ('codex-prompt-' + Path(name).stem + '.txt')
    output.unlink(missing_ok=True)
    command = [str(CODEX), "exec", "--ephemeral", "-s", "read-only", "--skip-git-repo-check",
               "-C", str(work), "--output-last-message", str(output)]
    for ref in refs: command += ["-i", str(ref)]
    result = subprocess.run(command + ["-"], input=text + "\nWrite the prompt only. Do not generate any image or invoke image generation in this session.",
                            cwd=work, text=True, capture_output=True, timeout=PROMPT_TIMEOUT)
    written = output.read_text(encoding='utf-8').strip() if output.is_file() else ''
    (work / ('Лог промпту ' + Path(name).stem + '.txt')).write_text(result.stdout + result.stderr, encoding='utf-8')
    if result.returncode or len(written) < 200:
        raise RuntimeError('Codex не написав промпт прев’ю. ' + (result.stderr or result.stdout)[-300:])
    return written, {}


def prompt_with_fallback(text, folder, work, refs, name, effort, data, pid):
    try:
        written, answer = write_prompt(text, folder, work, effort=effort)
        return written, answer, 'claude'
    except RuntimeError as error:
        reason = str(error)
        unavailable = ('ліміт підписки Claude' in reason or reason == director.AUTH_NOTE or 'Не знайдено Claude Code' in reason)
        if not unavailable or not CODEX.is_file():
            raise
        data.update(writer='trending', fallback_reason=reason, stage='prompt')
        store.atomic_json(job_path(pid), data)
        written, answer = write_prompt_codex(text, work, refs, name)
        return written, answer, 'trending'


@job_timing.measure('service')
def draw_clone_from_text(prompt: str, name: str, work: Path, hero: Path | None, logo: Path | None = None):
    """An isolated fresh session receives text and optional host identity, with no competitor pixels/files/history."""
    with tempfile.TemporaryDirectory(prefix='videokey-new-thumbnail-') as temp:
        clean = Path(temp)
        command = [str(CODEX), "exec", "--ephemeral", "-s", "workspace-write", "--skip-git-repo-check", "-C", str(clean)]
        if hero:
            portrait = clean / 'Головний герой.png'
            shutil.copyfile(hero, portrait)
            command += ['-i', str(portrait)]
        if logo:
            mark = clean / logo.name
            shutil.copyfile(logo, mark)
            command += ['-i', str(mark)]
        instructions = drawing(prompt, name) + """
Create the image from scratch from the written description above. This is a new image-generation session.
The competitor thumbnail is not an input to this session. Do not open, retrieve, trace or edit it.
Use only the written scene description and exact lettering. An attached channel portrait, if any, supplies host identity only.
Follow the explicit host inclusion choice in the written prompt. When the host is requested, keep the attached portrait's identity, face and age, drawn anew in a fresh angle, pose and emotion, never pasted in. Keep neutral subjects distinct.
Generate original scene pixels, typography and composition. Save one new PNG in this working directory.
"""
        result = subprocess.run(command + ['-'], input=instructions, cwd=clean, text=True, capture_output=True, timeout=TIMEOUT)
        made = clean / name
        if made.is_file(): shutil.copyfile(made, work / name)
        return result


def drawing(prompt_text: str, name: str) -> str:
    """What Codex gets: Claude's prompt, word for word, and where the one picture goes."""
    return f"""{prompt_text.strip()}

Use the built-in image generation tool with exactly this prompt and make exactly one image. Save it in the current working
directory as "{name}" and reply only with the saved path."""


def trending(title: str, script: str, wishes: str, name: str) -> str:
    """Codex owns both the creative concept and drawing, using the author's English rules."""
    rules = TRENDING_RULES.read_text(encoding="utf-8").strip()
    return f"""{rules}

VIDEO TITLE (preserve its language):
{title}

AUTHOR'S WISHES (take priority when choosing the concept):
{wishes.strip() or 'Choose the strongest concept yourself.'}

VIDEO NARRATION:
{script.strip()[:12000]}

Save the finished image in the current working directory as "{name}".
This creates a new thumbnail version. Use the attached frames for style and character reference.
{PUBLIC_FIGURES}
"""


@job_timing.measure('service')
def write_prompt(text: str, cwd: Path, work: Path, effort: str = PROMPT_EFFORT) -> tuple[str, dict]:
    """Claude Code writes the picture's prompt; returns it with the run's answer (cost, session)."""
    try:
        cli = director.executable()
    except RuntimeError as error:
        raise RuntimeError(str(error)) from None
    # only the Read tool and no settings or memory files: the prompt brings everything the writer needs; loading the
    # session's settings and tool list cost 57 000–84 000 cache-written tokens a prompt (17 November 2026 audit)
    command = [str(cli), "--model", director.MODEL, "--effort", effort, "--strict-mcp-config", "--tools", "Read",
               "--allowedTools", "Read", "--setting-sources", "", "--add-dir", str(work), "--output-format", "json", "-p"]
    import model_json
    import project_costs

    def keep(stdout, answer):
        try:   # the paid answer is kept whatever happens next (it was lost when its reading failed)
            (work / "Відповідь Claude на промпт.txt").write_text(stdout, encoding="utf-8")
        except OSError:
            pass
        project_costs.record_at(work.parent, 'claude_code', answer.get('total_cost_usd'))
    # a dropped connection asks again (director.run_json)
    result, answer = director.run_json(command, text, cwd, PROMPT_TIMEOUT, keep)
    if director.limit_stop(answer):
        stop = director.limit_stop(answer)
        raise RuntimeError(stop if stop == director.AUTH_NOTE else stop + " Прев'ю можна згенерувати, коли ліміт оновиться.")
    written = model_json.strip_fences(str(answer.get("result") or ""))
    if result.returncode or answer.get("is_error") or len(written) < 200:
        raise RuntimeError("Claude не написав промпт прев'ю. " + (written or result.stderr or result.stdout)[-300:].strip())
    return written, answer


def editing(notes: str, name: str) -> str:
    """What Codex gets for an author's remark on a thumbnail already made: the picture itself is attached."""
    return f"""Edit the attached YouTube thumbnail. Change only this, as the author asks (in Ukrainian or Russian):
{notes.strip()}

Keep everything else as it is: the composition, the characters and their look, the style, the colours, the text that is not
asked to change. Preserve the image dimensions and all existing branding.
Use the built-in image generation tool and make exactly one image. Save it in the current working directory as "{name}"
and reply only with the saved path."""


DRAWERS = ("codex", "openrouter")


def drawn_by_openrouter(pid: str, prompt: str, name: str, work: Path, refs) -> subprocess.CompletedProcess:
    """The picture from OpenRouter instead of Codex, with the same prompt and references; its price beside it."""
    import openrouter_images
    # the lines that tell Codex to use its tool and where to save mean nothing to OpenRouter
    prompt = re.sub(r"\n?Use the built-in image generation tool[^\n]*(\n[^\n]*reply only with the saved path\.?)?", "", prompt)
    result = openrouter_images.draw_thumbnail(pid, prompt, [str(ref) for ref in refs if ref])
    (work / name).write_bytes(result["png"])
    (work / (Path(name).stem + ".json")).write_text(json.dumps({"drawer": "openrouter", "model": result["model"], "cost": result["cost"]}), encoding="utf-8")
    return subprocess.CompletedProcess([], 0, f"OpenRouter {result['model']}: ${result['cost']}\n", "")


# A 24/7 stream's thumbnail is the picture itself, with no lettering (user, 2 December 2026: «превью не аке надпа для транси
# там має бути просто гарна картинка без тексту… на заставку… на телевізорі ставлять… щоб люди хотіли дивитися на цю картинку»;
# «ультрареалістично… не як згенеровано», like the photo-like Cozy Christmas Fireplace cover Codex drew)
STREAM_LOOK = (
    "\n24/7 AMBIENCE LIVESTREAM THUMBNAIL, THIS RULE WINS OVER ANY OTHER: NO TEXT AT ALL. No words, letters, numbers, \"24/7\", "
    "\"LIVE\", hours, titles, captions, badges, stickers, arrows or frames drawn on the picture. Make one breathtaking, calm, premium "
    "image that people want to keep on their TV as a screensaver: a single scene filling the whole frame, beautiful soft light, "
    "rich but natural colour, real depth, fine detail and a quiet balanced composition. ULTRA-REALISTIC: it must look like a real "
    "photograph taken on a full-frame camera with a good lens, never like a generated or rendered image: true materials and "
    "textures (wood grain, brick, stone, fabric, real flame and embers), natural imperfections, physically correct light and "
    "shadow, gentle depth of field, no plastic CGI sheen, no glowing halos, no oversaturation, no painterly or cartoon look. "
    "No collage, no split screen, no people looking at the camera, nothing loud or clickbait.\n")


@job_timing.track('thumbnail', project='pid', job=lambda values: state(values['pid']))
def run(pid: str, title: str, script: str, wishes: str, writer: str = "claude", base: str | None = None, use_hero: bool | None = None, reference_id: str | None = None, channel_wishes_on: bool = False, drawer: str = "codex") -> None:
    data = {}
    try:
        data = state(pid) or {}
        project = store.load_project(pid)
        # the episode folder may be gone: its parent is still the channel with its approved samples and style frames
        folder = Path(project["episode_path"])
        work = keep_dir(pid)
        work.mkdir(exist_ok=True)
        number = 1 + max([int(m.group(1)) for p in work.glob("Превью *.png") if (m := VERSION.fullmatch(p.name))] or [0])
        name = f"Превью v{number}.png"
        import idea_reference
        clone, clone_image = idea_reference.thumbnail_reference(project, reference_id)
        hero, hero_rules = channel_hero.prepare(project, work, use_hero) if not base or use_hero is not None else (None, '')
        if use_hero is True:
            if not hero:raise store.StudioError('Не знайдено фото ведучого каналу для цього прев’ю.',409)
            hero_rules += '\nEXPLICIT HOST CHOICE FOR THIS IMAGE: include the attached channel host prominently, preserving identity, facial features and age, drawn anew in a fresh angle, pose and emotion (never a pasted copy of the photo). This overrides earlier optional-host or people-free suggestions. Never substitute a generic person or the source presenter.\n'
        if clone and not base and use_hero is None:
            # The attached hero is conditional here: extras stay extras, object-only references stay people-free.
            hero_rules = '\nГоловний герой.png is our host identity reference ONLY when replacing a source presenter. Do not add this host to neutral story-subject or object-only concepts.\n' if hero else ''
        settings = director.channel_settings(project)
        stream_look = STREAM_LOOK if settings.get("stream_24_7") is True and not base else ""
        if stream_look:   # the prompt writer hears it first, the drawer last
            wishes = (wishes.strip() + "\n" if wishes.strip() else "") + stream_look
        channel_wishes = str(settings.get("thumbnail_wishes") or "").strip()
        logo = thumbnail_logo.spec(project, settings)
        logo_ref, logo_rules = thumbnail_logo.prepare(logo, work)
        # The channel Agent's memory holds frame-plan and montage rules; it never goes into a thumbnail (user,
        # 20 November 2026: «побажання до плану кадрів і монтажу не попадала до прев'ю»). Thumbnail preferences come
        # only from the channel's own «Побажання до прев’ю».
        if base:
            # an author's remark on a picture already made: Codex redraws that picture, the remark is the prompt
            refs, answer = [thumbnail_logo.clean(work, base) or without_logo(pid, version_file(pid, base))], {}
            written, note = editing(wishes, name), f"[Правка {base}] {wishes.strip()}"
        else:
            if channel_wishes and not clone:
                wishes = "Постійні побажання каналу до прев’ю:\n" + channel_wishes + "\n\nПобажання до цього прев’ю, пріоритетні:\n" + wishes
            elif clone and channel_wishes_on:
                # «Адаптувати під мій стиль» (user, 16 November 2026: «превью стиль якого наш канал наші побажання наші
                # превьюшкі але ідея просто взята з конкурента»): the idea from the source, the look from our thumbnails
                # and the channel's wishes.
                style_refs = own_thumbnails(project)
                wishes = (MY_STYLE.format(files=", ".join(f"Наше прев'ю {n}.png" for n in range(1, len(style_refs) + 1)) or "none saved yet")
                          + ("\n\nChannel's standing thumbnail wishes:\n" + channel_wishes if channel_wishes else "")
                          + ("\n\nSpecific wishes for this thumbnail, priority:\n" + wishes if wishes.strip() else ""))
            # the video's own frames are the reference; the channel's style frames only stand in when they cannot be read
            if clone:
                snapshot = work / 'idea-reference.jpg'
                shutil.copyfile(clone_image, snapshot)
                refs = [snapshot]
                if channel_wishes_on:
                    # our thumbnails go to the prompt writer only, as copies named for what they are
                    # «index», not «number»: that name holds the new version's number used below for its files
                    for index, path in enumerate(own_thumbnails(project), 1):
                        copy = work / f"Наше прев'ю {index}.png"
                        shutil.copyfile(path, copy)
                        refs.append(copy)
            else:
                refs = frame_stills(project, work) or code_stills(project, work) or references(folder)
            # Each writer sees the same clone-only rules and source image. New ideas retain their own brief.
            prompt_refs = ([*refs, hero] if clone and hero else ([hero] if hero else []) + refs)
            if clone:
                text = clone_brief(title, wishes, name, prompt_refs, own_style=channel_wishes_on) + hero_rules
                if channel_wishes and not channel_wishes_on:
                    # the channel's thumbnail wishes hold for every clone too, not only with «мій стиль» (user,
                    # 22 November 2026: «в будь-якому випадку ми маємо враховувати побажання канала для прев'ю»)
                    text += "\nCHANNEL'S STANDING THUMBNAIL WISHES (always apply them to the new thumbnail):\n" + channel_wishes + "\n"
                if writer == "trending":
                    written, answer = write_prompt_codex(text, work, prompt_refs, name)
                else:
                    written, answer, writer = prompt_with_fallback(text, folder.parent, work, prompt_refs, name, store.channel_effort(project), data, pid)
            elif writer == "trending":
                written, answer = trending(title, script, wishes, name), {"total_cost_usd": 0}
            else:
                text = brief(title, script, wishes, folder, prompt_refs, recent_layouts(project)) + hero_rules
                written, answer, writer = prompt_with_fallback(text, folder.parent, work, prompt_refs, name, store.channel_effort(project), data, pid)
                written, layout = split_layout(written)
                if layout:
                    layout_path(pid, number).write_text(layout + "\n", encoding="utf-8")
            note = (("[Клонування · Codex] " if clone else "[Трендове прев’ю · Codex] ") if writer == "trending" else "") + written
        if hero:
            refs = [*refs, hero] if clone and not base else [hero, *refs]
        if clone and not base:
            # The reference belongs only to prompt analysis. The drawing session is intentionally source-free.
            note += "\n[Нова генерація з текстового промпту; картинка конкурента не передається генератору]\n"
        if not base and channel_wishes and channel_wishes not in written:
            preferences = "\nChannel thumbnail preferences (apply these; specific wishes for this thumbnail take priority):\n" + channel_wishes + "\n"
            written += preferences
            note += preferences
        if not clone or base or use_hero is not None:
            written += hero_rules
            note += hero_rules
        written += logo_rules + DURATION_CORNER + stream_look
        note += logo_rules + DURATION_CORNER + stream_look
        if logo_ref:
            refs = [*refs, logo_ref]
        (work / f"Промпт прев'ю v{number}.txt").write_text(note + "\n", encoding="utf-8")
        data.update(stage="drawing", prompt_cost_usd=answer.get("total_cost_usd"))
        store.atomic_json(job_path(pid), data)
        # Clone drawings run in a fresh, clean workspace with text and optional host identity only.
        with job_timing.span('service'):
            # Codex draws first, OpenRouter only when Codex gives no picture (its limit or a failure) (user, 22 November
            # 2026: «превью и асети зараз через кодекс в першу чергу… якшо не то опен роутер на замене»)
            result = None
            if CODEX.is_file():
                try:
                    if clone and not base:
                        result = draw_clone_from_text(written, name, work, hero, logo_ref)
                    else:
                        # --ephemeral: no session rollout with the picture inside in ~/.codex/sessions (27 November 2026)
                        command = [str(CODEX), "exec", "--ephemeral", "-s", "workspace-write", "--skip-git-repo-check", "-C", str(work)]
                        for ref in refs: command += ["-i", str(ref)]
                        result = subprocess.run(command + ["-"], input=written if base or (writer == "trending" and not data.get("fallback_reason")) else drawing(written, name), cwd=work, text=True,
                                                capture_output=True, timeout=TIMEOUT)
                except (OSError, subprocess.SubprocessError, RuntimeError) as error:
                    result = subprocess.CompletedProcess([], 1, "", f"Codex: {error}")
            if not _saved_picture(work / name):
                codex_log = (result.stdout + result.stderr) if result else "Codex не знайдено"
                if writer == 'trending' and settings.get('stream_24_7') is True:
                    raise RuntimeError('Codex не створив зображення: ' + codex_log[-400:].strip())
                data.update(drawer="openrouter");store.atomic_json(job_path(pid), data)
                # a clone keeps the competitor's picture out of the drawing, as with Codex: the host and logo only
                try:
                    result = drawn_by_openrouter(pid, written, name, work, [hero, logo_ref] if clone and not base else refs)
                except Exception as error:
                    raise RuntimeError("Codex не намалював прев’ю (" + codex_log[-200:].strip() + "), OpenRouter теж: " + str(error)) from error
                result = subprocess.CompletedProcess([], 0, "Codex:\n" + codex_log + "\n\nOpenRouter:\n" + (result.stdout or ""), result.stderr or "")
                drawer = "openrouter"
            else:
                drawer = "codex"
        (work / f"Лог генерації v{number}.txt").write_text(result.stdout + result.stderr, encoding="utf-8")
        made = work / name
        try:
            with Image.open(made) as image:
                image.verify()
        except (OSError, UnidentifiedImageError):
            raise RuntimeError(("OpenRouter" if drawer == "openrouter" else "Codex") + " не зберіг картинку. " + (result.stderr or result.stdout)[-300:].strip())
        with job_timing.span('saving'):
            thumbnail_logo.stamp(made, logo, work)
            try:thumbnail_compare.record(pid, name, base=base, reference=clone, image=clone_image)
            except (OSError, ValueError):pass  # Optional comparison cannot discard a completed image.
            kept = work / PREVIEW
            preview(project)                        # a thumbnail put into the episode folder by hand is kept first
            if kept.is_file() and not any(filecmp.cmp(kept, other, shallow=False) for other in work.glob("Превью *.png")):
                shutil.copy2(kept, work / f"Превью до v{number}.png")
            shutil.copyfile(made, kept)
            if folder.is_dir():
                image_delivery.copy_png(made, folder / PREVIEW)
                archived = [path for path in work.glob("Превью *.png") if VERSION.fullmatch(path.name)]
                if len(archived) > 1:
                    archive = folder / FOLDER
                    archive.mkdir(exist_ok=True)
                    for path in archived:
                        if path == made or not (archive / path.name).exists():
                            image_delivery.copy_png(path, archive / path.name)
                        match = VERSION.fullmatch(path.name)
                        if " до " not in path.name:
                            prompt_file = work / f"Промпт прев'ю v{match.group(1)}.txt"
                            if prompt_file.is_file() and not (archive / prompt_file.name).exists():
                                shutil.copyfile(prompt_file, archive / prompt_file.name)
            data.update(status="done", file=name, finished_at=time.time(), error=None)
    except subprocess.TimeoutExpired as error:
        late = ("Codex" if writer == "trending" else "Claude") + " не написав промпт за 10 хвилин" if error.timeout == PROMPT_TIMEOUT else "Codex не встиг за 20 хвилин"
        data.update(status="failed", error=late, finished_at=time.time())
    except (OSError, RuntimeError, store.StudioError) as error:
        data.update(status="failed", error=str(error), finished_at=time.time())
    except Exception:
        import traceback
        traceback.print_exc()
        data.update(status='failed', error='Не вдалося завершити прев’ю. Збережені версії доступні.', finished_at=time.time())
    finally:
        try:
            store.atomic_json(job_path(pid), data)
        finally:   # a full disk must not leave the project «drawing» until a restart
            with LOCK:
                ACTIVE.discard(pid)


def _saved_picture(path: Path) -> bool:
    try:
        with Image.open(path) as image:
            image.verify()
        return True
    except (OSError, UnidentifiedImageError):
        return False


def start(pid: str, title: str, script: str, wishes: str = "", writer: str = "claude", base: str | None = None, use_hero: bool | None = None, reference_id: str | None = None, channel_wishes: bool = False, drawer: str = "openrouter") -> dict:
    if writer == 'claude_openrouter':
        writer, drawer = "claude", "openrouter"
    if drawer not in DRAWERS:
        raise store.StudioError("Оберіть, хто малює прев’ю: Codex або OpenRouter", 400)
    if use_hero is not None and not isinstance(use_hero, bool):
        raise store.StudioError('Оберіть, чи використовувати головного героя', 400)
    if writer not in PROMPT_WRITERS:
        raise store.StudioError("Для промпту прев’ю оберіть Codex або Claude", 400)
    if writer == "trending" and base:
        raise store.StudioError("Трендове прев’ю створюється як нова версія, без бази для редагування", 400)
    if base is not None and (not isinstance(base, str) or not base):
        raise store.StudioError("Оберіть прев’ю для правок", 400)
    if base:
        if base != "current":
            version_file(pid, base)
        if not str(wishes or "").strip():
            raise store.StudioError("Напишіть, що змінити в прев'ю")
    project = store.load_project(pid)
    import idea_reference
    if base and reference_id is not None:
        raise store.StudioError('Референс клонування не використовується для правок готового прев’ю', 400)
    clone, _ = idea_reference.thumbnail_reference(project, reference_id)
    title, script, wishes = (str(value or "").strip() for value in (title, script, wishes))
    if not title:
        raise store.StudioError("Вкажіть заголовок")
    required = creation_min_frames(project)
    if not base and not clone and required and store.picture_count(project) < required:
        raise store.StudioError(f"Прев'ю можна створити, коли готові хоча б {required} кадри ролику: з них береться стиль", 409)
    if writer == "trending" and not CODEX.is_file():
        raise store.StudioError("Не знайдено Codex у ChatGPT.app", 503)
    with LOCK:
        if pid in ACTIVE:
            return state(pid)
        if base == "current":
            source = preview(project)
            if not source:
                raise store.StudioError("Прев’ю не знайдено", 404)
            existing = next((item['name'] for item in versions(pid) if item['current']), None)
            if existing:
                base = existing
            else:
                number = 1 + max((item['number'] for item in versions(pid)), default=0)
                base = f"Превью до v{number}.png"
                shutil.copy2(source, keep_dir(pid) / base)
        data = {"status": "running", "stage": "drawing" if base or writer == "trending" and not clone else "prompt", "started_at": time.time(), "title": title, "wishes": wishes,
                "writer": writer, "drawer": "codex", "use_hero": use_hero, "reference_id": reference_id, **({"base": base} if base else {}),
                **({"channel_wishes": True} if channel_wishes is True else {})}
        ACTIVE.add(pid)
        try:
            store.atomic_json(job_path(pid), data)
        except Exception:
            ACTIVE.discard(pid)
            raise
    try:
        threading.Thread(target=run, args=(pid, title, script, wishes, writer, base, use_hero, reference_id, channel_wishes is True, drawer), daemon=True).start()
    except Exception:
        data.update(status='failed', error='Не вдалося запустити створення прев’ю', finished_at=time.time())
        try:
            store.atomic_json(job_path(pid), data)
        finally:
            with LOCK:
                ACTIVE.discard(pid)
        raise
    return data
