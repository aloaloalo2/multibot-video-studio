"""Avatar uniqualization: Codex redraws a channel's HeyGen avatar photo with the same face in a new pose
(user, 4 December 2026: «лице ми не міняємо, але ракурс міняємо… щоб ніхто прямо не сидів ніколи… дуже правдива
фотографія»). The pictures go into the channel's own folder, «Аватар», named by date; nothing goes to HeyGen."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import uuid
from pathlib import Path

from PIL import Image, UnidentifiedImageError

import store

FOLDER = "Аватар"
NAME = "avatar.png"
TIMEOUT = 15 * 60
# the looks the author likes, shown to Codex beside the identity: the Космос PRO host for the pose (user: «сидить так
# під наклоном чуть-чуть, в камеру дивиться») and Karl for how close he is (user, 4 December 2026: «як він близько до
# екрану»)
POSE_CHANNEL = "2ddc1e61e4d6108e"
FRAMING_CHANNEL = "4430949dcd32288d"
STYLE_REFS = (
    (POSE_CHANNEL, "pose.jpg", "the reference ONLY for the pose: relaxed, the body turned a little, the head slightly tilted, leaning in, eyes on the lens"),
    (FRAMING_CHANNEL, "framing.jpg", "the reference ONLY for the framing: very close to the camera, the face large in the upper middle of the frame, head and shoulders, a microphone on an arm in the near foreground"),
)
ACTIVE: set[str] = set()
LOCK = threading.Lock()
WISHES_MAX = 1500

RULES = """Make a new, true-to-life photo of the SAME person as in the first image (the identity reference).

Identity, never change it: the same face, the same facial features and proportions, eyes, nose, mouth, skin, age, hair
and beard. Anyone who knows this person must recognise him or her at once.

Change everything else a little, so the photo is clearly a different shot of the same person:
- A new camera angle and a new pose. The person NEVER sits straight and square to the camera. The body and shoulders are
  turned a little to one side, the head is slightly tilted, and the person leans a little towards the camera while
  looking straight into the lens, calm and attentive, like a host talking to the viewer from a home studio.
- The framing is close, like a host sitting near the camera: head and shoulders, the face large in the frame, a
  microphone on an arm in the near foreground.
{references}- This shot's own setting, light, clothes and camera (follow them, they are picked so that the channels' avatars do not
  look alike):
{look}
- Never a black T-shirt and never all-black clothes: wear exactly the clothes named above, a believable fit and fabric.
- Avoid the stock "YouTuber in a dark room" look: no dark room with shelves of books, candles, warm table lamps and a
  black gaming chair, unless the setting above asks for it. The background stays softly out of focus.

The result is a real photograph, not a render or an illustration: natural skin texture with pores and small
imperfections, real hair, believable soft light from one side, natural shadows, slight depth of field, the look of a
good camera in a real room. No text, no logo, no watermark, no frame, no extra people. Landscape 16:9."""


def channel_dir(cid: str) -> Path:
    return store.get_channel_folder(cid) / FOLDER


def job_path() -> Path:
    return store.DATA_ROOT / "avatar-unique" / "job.json"


def _look(avatar: dict) -> str | None:
    """The look starred in the channel's settings, else the avatar's own id."""
    look = avatar.get("look") if isinstance(avatar.get("look"), dict) else {}
    return look.get("id") or None


def _photo(cid: str, avatar: dict) -> Path:
    import heygen_avatars
    look = _look(avatar)
    return heygen_avatars.look_photo(cid, look) if look else heygen_avatars.cached_photo(cid, avatar["id"])


def _avatar(cid: str) -> dict | None:
    try:
        avatar = store.read_channel_settings(store.get_channel_folder(cid), {}).get("heygen_avatar")
    except store.StudioError:
        return None
    return avatar if isinstance(avatar, dict) and avatar.get("id") else None


def _made(cid: str) -> list[dict]:
    try:
        root = channel_dir(cid)
    except store.StudioError:
        return []
    files = sorted((p for p in root.glob("*.png") if p.is_file()), key=lambda p: p.stat().st_mtime, reverse=True) if root.is_dir() else []
    return [{"name": unicodedata.normalize("NFC", p.name), "url": f"/api/avatar-unique/{cid}/file?name={_quote(p.name)}&v={p.stat().st_mtime_ns}"} for p in files]


def _quote(text: str) -> str:
    from urllib.parse import quote
    return quote(unicodedata.normalize("NFC", text))


def state() -> dict:
    data = store.read_json(job_path(), {}) or {}
    if data.get("status") == "running" and not ACTIVE:
        data.update(status="failed", error="Студію перезапустили під час унікалізації. Запустіть ще раз.")
    return data


def listing() -> dict:
    avatars = []
    for channel in store.list_channels():
        avatar = _avatar(channel["id"])
        if not avatar:
            continue
        avatars.append({"channel_id": channel["id"], "channel_name": channel["name"], "avatar_name": avatar.get("name") or "",
                        "photo_url": f"/api/channels/{channel['id']}/heygen-avatar-photo?" + (f"look={_look(avatar)}" if _look(avatar) else f"id={avatar['id']}"),
                        "made": _made(channel["id"])})
    return {"avatars": avatars, "job": state()}


def file(cid: str, name: str | None) -> Path:
    if not name or "/" in name or name.startswith(".") or not name.lower().endswith(".png"):
        raise store.StudioError("Невірна назва файлу", 400)
    root = channel_dir(cid)
    want = unicodedata.normalize("NFC", name)
    for path in root.glob("*.png") if root.is_dir() else []:
        if unicodedata.normalize("NFC", path.name) == want:
            return path
    raise store.StudioError("Файл не знайдено", 404)


# Each avatar of a run gets its own setting, light, clothes and camera (user, 4 December 2026: «дуже шаблонно»: six
# hosts came out in the same dark room with shelves and a warm lamp, all in black, posed alike)
SETTINGS = (
    "a bright living room in the daytime, a big window behind to one side, light walls and a plant",
    "a modern kitchen with a light worktop, daylight from a window",
    "a home office with a light wall, a whiteboard or a map on it",
    "a clean garage workshop with tools on a pegboard, cool daylight from the open door",
    "a glassed balcony or winter garden with green plants and soft daylight",
    "a small recording room with acoustic panels in a muted colour (sage green, terracotta or slate blue)",
    "an attic room with a sloped wooden ceiling and a skylight",
    "a loft with a brick wall and large industrial windows",
    "a minimal study with a plain painted wall in a calm colour and one framed picture",
    "a reading corner in a library with daylight, the shelves far behind and blurred",
)
LIGHTS = (
    "soft overcast daylight from a window at the side",
    "late afternoon sun, warm and low, a little rim light on the hair",
    "even cool daylight, bright and airy",
    "a large soft key light from one side and a gentle fill, natural and clean",
    "morning light, fresh and slightly cool",
)
CLOTHES = (   # T-shirts, shirts and more, never a black T-shirt (user, 4 December 2026)
    "a heather grey T-shirt", "a white T-shirt", "a sand-coloured T-shirt", "a faded navy T-shirt",
    "a muted olive T-shirt", "a dusty blue T-shirt", "a light grey crew-neck sweater", "a navy denim shirt",
    "an olive green overshirt over a white T-shirt", "a beige knit sweater", "a burgundy henley", "a blue chambray shirt",
    "a white T-shirt under an open flannel shirt", "a camel quarter-zip pullover", "a mustard crew-neck sweatshirt",
    "a light blue oxford shirt with the top button open", "a dark green polo shirt", "a cream linen shirt",
    "a grey zip hoodie over a white T-shirt", "a rust-coloured cardigan over a light T-shirt",
)
CAMERAS = (
    "the body turned to the left of the frame, the head tilted a little to the right",
    "the body turned to the right of the frame, the head tilted a little to the left",
    "the camera a little higher than the eyes, the person leaning in with the forearms on the desk",
    "the camera a little lower than the eyes, the person sitting back slightly, one shoulder nearer the lens",
    "the person a little off centre to the left, the shoulders at an angle",
    "the person a little off centre to the right, the shoulders at an angle",
)


def looks(count: int, rng=None) -> list[str]:
    """Different settings, lights, clothes and cameras for the avatars of one run, none repeated while the lists last."""
    import random
    rng = rng or random.Random()
    pools = [rng.sample(pool, len(pool)) for pool in (SETTINGS, LIGHTS, CLOTHES, CAMERAS)]
    return ["\n".join((f"  Setting: {s[i % len(s)]}.", f"  Light: {l[i % len(l)]}.", f"  Clothes: {c[i % len(c)]}.",
                       f"  Camera: {k[i % len(k)]}."))
            for i, (s, l, c, k) in ((i, pools) for i in range(count))]


def brief(wishes: str, roles: list[str] | None = None, look: str | None = None) -> str:
    lines = [f"- Image {n} is {role}. Do not copy that person's face, hair, clothes or room." for n, role in enumerate(roles or [], 2)]
    text = RULES.replace("{references}", "\n".join(lines) + "\n" if lines else "").replace("{look}", look or looks(1)[0])
    if wishes:
        text += "\n\nThe author's wishes for this photo (follow them unless they ask to change the face):\n" + wishes
    return text + f'\n\nUse the built-in image generation tool and make exactly one image. Save it in the current working directory as "{NAME}" and reply only with the saved path.'


def refs(cid: str, work: Path) -> tuple[list[Path], list[str]]:
    """The identity photo first, then the liked pose and framing (not for their own channel); the prompt names each."""
    identity = work / "identity.jpg"
    shutil.copyfile(_photo(cid, _avatar(cid)), identity)
    images, roles = [identity], []
    for other, name, role in STYLE_REFS:
        avatar = _avatar(other)
        if not avatar or other == cid:
            continue
        try:
            shutil.copyfile(_photo(other, avatar), work / name)
        except Exception:
            continue   # the pose and framing are also told in words
        images.append(work / name)
        roles.append(role)
    return images, roles


def draw(prompt: str, images: list[Path], work: Path) -> subprocess.CompletedProcess:
    import channel_plate
    command = [str(channel_plate.codex()), "exec", "--ephemeral", "-s", "workspace-write", "--skip-git-repo-check", "-C", str(work)]
    for image in images:
        command += ["-i", str(image)]
    return subprocess.run(command + ["-"], input=prompt, cwd=work, text=True, capture_output=True, timeout=TIMEOUT)


def target(cid: str, avatar_name: str) -> Path:
    root = channel_dir(cid)
    root.mkdir(parents=True, exist_ok=True)
    label = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", avatar_name or "").strip()[:40]
    stem = time.strftime("%Y-%m-%d %H-%M") + (f" {label}" if label else "")
    path, n = root / f"{stem}.png", 2
    while path.exists():
        path, n = root / f"{stem} ({n}).png", n + 1
    return path


def one(cid: str, wishes: str, work: Path, look: str | None = None) -> Path:
    avatar = _avatar(cid)
    if not avatar:
        raise store.StudioError("У каналу немає аватара HeyGen", 404)
    images, roles = refs(cid, work)
    prompt = brief(wishes, roles, look)
    (work / "prompt.txt").write_text(prompt, encoding="utf-8")
    try:
        result = draw(prompt, images, work)
    except subprocess.TimeoutExpired:
        raise store.StudioError("Codex не намалював аватар за 15 хвилин", 504) from None
    except OSError as error:
        raise store.StudioError(f"Codex не запустився: {error}", 503) from None
    log = (result.stdout or "") + (result.stderr or "")
    made = work / NAME
    if not made.is_file():
        limit = re.search(r"usage limit|hit your \w* ?limit|rate limit|too many requests", log, re.I)
        raise store.StudioError("Ліміт Codex вичерпано" if limit else "Codex не намалював аватар: " + (log.strip()[-240:] or "порожня відповідь"), 502)
    try:
        with Image.open(made) as picture:
            image = picture.convert("RGB")
    except (UnidentifiedImageError, OSError):
        raise store.StudioError("Codex зберіг не картинку", 502) from None
    try:   # the channel's name says whose avatar it is; HeyGen's names are often a bare number
        label = store.channel_record(store.get_channel_folder(cid))["name"]
    except Exception:
        label = avatar.get("name") or ""
    path = target(cid, label)
    part = path.with_name(path.name + ".part")
    image.save(part, "PNG")
    part.replace(path)
    return path


def run(channels: list[str], wishes: str, data: dict) -> None:
    root = job_path().parent
    try:
        for cid, look in zip(channels, looks(len(channels))):
            data["current"] = cid
            store.atomic_json(job_path(), data)
            work = root / f"work-{uuid.uuid4().hex[:8]}"
            work.mkdir(parents=True)
            try:
                path = one(cid, wishes, work, look)
                data["done"].append({"channel_id": cid, "name": unicodedata.normalize("NFC", path.name)})
                shutil.rmtree(work, ignore_errors=True)
            except Exception as error:
                data["errors"].append({"channel_id": cid, "error": str(error) or type(error).__name__})
                if "Ліміт Codex" in str(error):
                    break   # the next ones would hit the same limit
        data.update(status="failed" if data["errors"] and not data["done"] else "done", current=None)
    finally:
        data["finished_at"] = time.time()
        with LOCK:
            store.atomic_json(job_path(), data)
            ACTIVE.clear()


def start(channels, wishes) -> dict:
    if not isinstance(channels, list) or not channels or not all(isinstance(c, str) and re.fullmatch(r"[0-9a-f]{16}", c) for c in channels):
        raise store.StudioError("Виберіть аватари", 400)
    wishes = (wishes or "").strip() if isinstance(wishes, str) else ""
    if len(wishes) > WISHES_MAX:
        raise store.StudioError(f"Побажання довші за {WISHES_MAX} знаків", 400)
    channels = list(dict.fromkeys(channels))
    for cid in channels:
        if not _avatar(cid):
            raise store.StudioError("У вибраного каналу немає аватара HeyGen", 400)
    import channel_plate
    if not channel_plate.codex().is_file():
        raise store.StudioError("Codex не знайдено на цьому комп’ютері: аватари малює саме він.", 503)
    with LOCK:
        if ACTIVE:
            raise store.StudioError("Унікалізація вже йде. Дочекайтеся її.", 409)
        root = job_path().parent
        root.mkdir(parents=True, exist_ok=True)
        for stale in root.glob("work-*"):
            shutil.rmtree(stale, ignore_errors=True)
        data = {"status": "running", "channels": channels, "done": [], "errors": [], "current": None,
                "started_at": time.time(), "owner_pid": os.getpid()}
        store.atomic_json(job_path(), data)
        ACTIVE.update(channels)
    threading.Thread(target=run, args=(channels, wishes, data), daemon=True, name="avatar-unique").start()
    return state()


def activities() -> list[str]:
    return sorted(ACTIVE.copy())
