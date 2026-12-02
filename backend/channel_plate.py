"""The magic button of «Плашка» in a channel's settings: Codex draws the channel's name plate from what the Studio
already knows about the channel (user, 2 December 2026: «додай тут магічну кнопку яка згенерує плашку… на основі тих
даних, яка у неї є»): its name and language, what its films are about (the title ledger), the author's wishes for its
look, its typeface and palette, the host's photo when the channel has one and its avatar.

One drawing a channel at a time, on the Codex subscription only: no paid service draws a plate. The picture must come
with a real transparent background; it is cut to its own edges and becomes the channel's logo, and the plate it
replaces is kept beside it, so «Повернути попередню» puts it back.
"""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from PIL import Image, UnidentifiedImageError

import channel_branding
import channel_hero
import store

ACTIVE: set[str] = set()
LOCK = threading.Lock()
TIMEOUT = 15 * 60
NAME = "plate.png"
KEPT = 6   # earlier plates kept beside the current one
PADDING = .03   # transparent margin left around the cut plate, as a share of its longer side


def folder(cid: str) -> Path:
    return store.DATA_ROOT / "channels" / cid / "plate"


def job_path(cid: str) -> Path:
    return folder(cid) / "job.json"


def previous(cid: str) -> list[Path]:
    """The plates this channel had before, newest first."""
    return sorted(folder(cid).glob("previous-*.png"), reverse=True)


def state(cid: str) -> dict:
    """The drawing's state for the page. A run this server does not hold (a restart cut it) reads as failed."""
    data = store.read_json(job_path(cid), {}) or {}
    if data.get("status") == "running" and cid not in ACTIVE:
        data = {**data, "status": "failed", "error": "Малювання плашки перервав перезапуск студії. Запустіть його ще раз."}
    return {"status": data.get("status") or "idle", "error": data.get("error"), "started_at": data.get("started_at"),
            "finished_at": data.get("finished_at"), "can_restore": bool(previous(cid))}


def _channel(cid: str) -> dict:
    return next((item for item in store.list_channels() if item.get("id") == cid), {})


def _titles(channel_folder: Path, limit: int = 12) -> list[str]:
    try:
        import topics
        found = topics.history(channel_folder)
    except Exception:
        return []
    import re
    clean = []   # the ledger keeps a title once plain and once numbered («1. …»): each theme goes to Codex once
    for title in found:
        text = re.sub(r"^\s*\d+[.)]\s*", "", title).strip() if isinstance(title, str) else ""
        if text and text not in clean:
            clean.append(text)
    return clean[-limit:]


def _language(cid: str) -> str:
    try:
        import episode_ideas
        return str(episode_ideas.channel_language(cid) or "")
    except Exception:
        return ""


def _palette(cid: str) -> list[str]:
    """The channel's own colours, read from its design kit when it has one (never made here)."""
    kit = store.read_json(store.DATA_ROOT / "channels" / cid / "design-kit.json", {}) or {}
    palette = kit.get("palette") if isinstance(kit.get("palette"), dict) else {}
    return [palette[key] for key in ("accent", "accent2", "ink") if isinstance(palette.get(key), str)]


def brief(cid: str, work: Path) -> tuple[str, list[Path]]:
    """What Codex is asked to draw and the pictures it gets, all from the channel's saved data."""
    channel_folder = store.get_channel_folder(cid)
    settings = store.read_channel_settings(channel_folder, {}) or {}
    name = str(_channel(cid).get("name") or settings.get("display_name") or channel_folder.name).strip()
    refs, people = [], ""
    hero = channel_hero.path(cid)
    icon = channel_branding.icon_path(cid)
    if hero.is_file():
        target = work / "host.png"
        shutil.copyfile(hero, target)
        refs.append(target)
        people = ('The attached image "host.png" is the channel\'s host. Put his or her portrait into the plate, in a round or '
                  "rounded frame at its left edge, as a real photograph: the same face, age and hair, looking at the viewer, "
                  "calm and friendly, head and shoulders. The name stands to the right of the portrait.\n")
    elif icon.is_file():
        target = work / "avatar.png"
        shutil.copyfile(icon, target)
        refs.append(target)
        people = ('The attached image "avatar.png" is the channel\'s avatar: build the plate on its emblem, colours and mood, '
                  "so the two read as one brand. No portrait of a person unless the avatar is one.\n")
    else:
        people = "The plate is a wordmark: the name as a designed logotype, with one small emblem of the channel's subject if it helps.\n"
    lines = [
        "Design one channel name plate: the small logo that sits in a corner of every video of a YouTube channel.",
        f'The channel\'s name, written exactly, letter for letter, in this spelling and alphabet: "{name}"',
        people.rstrip("\n")]
    language = _language(cid)
    if language:
        lines.append(f"The channel's language: {language}.")
    titles = _titles(channel_folder)
    if titles:
        lines.append("What the channel is about, from its latest video titles (the theme only, never text on the plate):\n"
                     + "\n".join("- " + title for title in titles))
    wishes = str(settings.get("thumbnail_wishes") or "").strip()
    if wishes:
        lines.append("The author's wishes for the channel's look (in the author's words): " + wishes[:900])
    typography = settings.get("typography") if isinstance(settings.get("typography"), dict) else {}
    font = str(typography.get("font_family") or (settings.get("animation") or {}).get("title_font") or "").strip()
    if font:
        lines.append(f'The channel\'s typeface is "{font}": draw the lettering in the character of this typeface.')
    palette = _palette(cid)
    if palette:
        lines.append("The channel's colours, to lean on: " + ", ".join(palette) + ".")
    lines.append(
        "Rules:\n"
        "- Only the plate itself on a FULLY TRANSPARENT background with a real alpha channel: no backdrop, no white, grey, "
        "black or checkerboard background, no scene, no mockup of a video frame, no shadow spreading far around it.\n"
        "- A wide horizontal shape, between 2:1 and 4:1, filling the picture from edge to edge with a narrow transparent margin.\n"
        "- It is shown small, 7 to 12 percent of a 1920-pixel frame: few large elements, bold lettering, nothing thin or tiny.\n"
        "- It must read over dark and over light footage alike: give the lettering its own backing shape or a clear outline.\n"
        "- No words other than the channel's name: no slogan, no «subscribe», no address, no year, no numbers.\n"
        "- A professional, modern mark made for this channel alone, never a stock template.")
    lines.append(f'Use the built-in image generation tool and make exactly one image. Save it in the current working directory as "{NAME}" '
                 "and reply only with the saved path.")
    return "\n\n".join(lines) + "\n", refs


def cut(source: Path) -> Image.Image:
    """The drawn plate cut to its own edges. A picture without real transparency is refused: the Studio never cuts a
    background out by itself."""
    try:
        with Image.open(source) as original:
            image = original.convert("RGBA") if "A" in original.getbands() or "transparency" in original.info else None
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise store.StudioError("Codex не зберіг картинку плашки. Запустіть малювання ще раз.", 502) from None
    if image is None:
        raise store.StudioError("Codex намалював плашку без прозорого фону. Запустіть малювання ще раз.", 502)
    alpha = image.getchannel("A")
    box = alpha.point(lambda value: 255 if value > 10 else 0).getbbox()
    if box is None or alpha.getextrema()[0] > 10:
        raise store.StudioError("Codex намалював плашку без прозорого фону. Запустіть малювання ще раз.", 502)
    pad = round(max(box[2] - box[0], box[3] - box[1]) * PADDING)
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(image.width, box[2] + pad), min(image.height, box[3] + pad))
    return image.crop(box)


def keep_current(cid: str) -> Path | None:
    """The plate the channel has now goes beside the new one before it is replaced."""
    current = channel_branding.logo_path(cid)
    if not current.is_file():
        return None
    target = folder(cid) / f"previous-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(current, target)
    for old in previous(cid)[KEPT:]:
        old.unlink(missing_ok=True)
    return target


def _publish(cid: str, image: Image.Image) -> dict:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    logo = channel_branding.save_logo(cid, base64.b64encode(buffer.getvalue()).decode("ascii"))
    # the films of the channel take the new plate: shown, and a new version for the open editors
    settings = store.read_channel_settings(store.get_channel_folder(cid), {}) or {}
    saved = {**channel_branding.LOGO_DEFAULTS, **(settings.get("logo") if isinstance(settings.get("logo"), dict) else {})}
    store.update_channel_settings(cid, {"logo": {**saved, "enabled": True, "version": int(time.time() * 1000)}})
    return logo


def restore(cid: str) -> dict:
    """The plate the channel had before the last drawing comes back; the one it replaces takes its place in the history."""
    store.get_channel_folder(cid)
    with LOCK:
        if cid in ACTIVE:
            raise store.StudioError("Плашка зараз малюється. Дочекайтеся її.", 409)
        earlier = previous(cid)
        if not earlier:
            raise store.StudioError("Попередньої плашки немає.", 404)
        with Image.open(earlier[0]) as original:
            image = original.convert("RGBA")
        keep_current(cid)
        earlier[0].unlink(missing_ok=True)
        logo = _publish(cid, image)
    return {"logo": logo, "plate": state(cid)}


def codex() -> Path:
    import thumbnail_gen
    return thumbnail_gen.CODEX


def draw(prompt: str, refs: list[Path], work: Path) -> subprocess.CompletedProcess:
    # --ephemeral: no session rollout with the picture inside in ~/.codex/sessions
    command = [str(codex()), "exec", "--ephemeral", "-s", "workspace-write", "--skip-git-repo-check", "-C", str(work)]
    for ref in refs:
        command += ["-i", str(ref)]
    return subprocess.run(command + ["-"], input=prompt, cwd=work, text=True, capture_output=True, timeout=TIMEOUT)


def run(cid: str, work: Path, data: dict) -> None:
    try:
        prompt, refs = brief(cid, work)
        (work / "prompt.txt").write_text(prompt, encoding="utf-8")
        try:
            result = draw(prompt, refs, work)
        except subprocess.TimeoutExpired:
            raise store.StudioError("Codex не намалював плашку за 15 хвилин. Запустіть малювання ще раз.", 504) from None
        except OSError as error:
            raise store.StudioError(f"Codex не запустився: {error}", 503) from None
        (work / "codex.log").write_text((result.stdout or "") + (result.stderr or ""), encoding="utf-8")
        made = work / NAME
        if not made.is_file():
            import re
            log = (result.stdout or "") + (result.stderr or "")
            limit = re.search(r"usage limit|hit your \w* ?limit|rate limit|too many requests", log, re.I)
            raise store.StudioError("Ліміт Codex вичерпано. Спробуйте, коли він відновиться." if limit
                                    else "Codex не намалював плашку: " + (log.strip()[-240:] or "порожня відповідь"), 502)
        image = cut(made)
        with LOCK:
            keep_current(cid)
            _publish(cid, image)
        data.update(status="done", error=None)
    except Exception as error:
        data.update(status="failed", error=str(error) or type(error).__name__)
    finally:
        data["finished_at"] = time.time()
        with LOCK:
            store.atomic_json(job_path(cid), data)   # the result first: a reader between the two must not see a cut run
            ACTIVE.discard(cid)
        shutil.rmtree(work, ignore_errors=True) if data.get("status") == "done" else None


def start(cid: str) -> dict:
    """Start one drawing for the channel; a second request while it runs joins the first."""
    store.get_channel_folder(cid)
    if not codex().is_file():
        raise store.StudioError("Codex не знайдено на цьому комп’ютері: плашку малює саме він.", 503)
    with LOCK:
        if cid in ACTIVE:
            return state(cid)
        root = folder(cid)
        root.mkdir(parents=True, exist_ok=True)
        for stale in root.glob("work-*"):   # what a failed or cut run left
            shutil.rmtree(stale, ignore_errors=True)
        work = root / f"work-{uuid.uuid4().hex[:8]}"
        work.mkdir()
        data = {"status": "running", "error": None, "started_at": time.time(), "owner_pid": os.getpid()}
        store.atomic_json(job_path(cid), data)
        ACTIVE.add(cid)
    threading.Thread(target=run, args=(cid, work, data), daemon=True, name=f"channel-plate-{cid}").start()
    return state(cid)


def activities() -> list[str]:
    """The channels whose plate is being drawn now, for the Studio's busy list."""
    return sorted(ACTIVE.copy())
