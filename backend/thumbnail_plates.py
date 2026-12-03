"""The channel's gallery of plates for thumbnails (user, 3 December 2026: «плашка і логотип об'єднані… галерея вже
наших логотипів… квадратик… плюсик… закинемо туди… свою плашку»). «Плашка» in a thumbnail's «⋯» menu opens it: the
channel's own logo first, then every picture the author added through «+», kept here for all the channel's episodes.
A plate laid on a picture is saved with it as before (thumbnail_logo.layer with the picture's data URL)."""
import hashlib
import io
import re

from PIL import Image

import store
import thumbnail_logo

ID = re.compile(r"[0-9a-f]{16}")
LIMIT = 60


def folder(cid: str):
    return store.DATA_ROOT / "channels" / cid / "thumbnail-plates"


def path(cid: str, identity: str):
    if not ID.fullmatch(identity or ""):
        raise store.StudioError("Невідома плашка", 404)
    return folder(cid) / f"{identity}.png"


def listing(cid: str) -> list:
    files = sorted(folder(cid).glob("*.png"), key=lambda f: f.stat().st_mtime_ns, reverse=True)
    result = []
    for file in files:
        if not ID.fullmatch(file.stem):
            continue
        try:
            with Image.open(file) as picture:
                width, height = picture.size
        except OSError:
            continue
        result.append({"id": file.stem, "width": width, "height": height,
                       "url": f"/api/channels/{cid}/thumbnail-plates/{file.stem}.png?v={file.stat().st_mtime_ns}"})
    return result


def add(cid: str, data) -> dict:
    """Keeps the picture as a PNG with its transparency; the same picture twice is kept once."""
    store.get_channel_folder(cid)
    picture = thumbnail_logo.own_mark(data)
    if len(listing(cid)) >= LIMIT:
        raise store.StudioError(f"У галереї вже {LIMIT} плашок: приберіть зайві", 409)
    buffer = io.BytesIO()
    picture.save(buffer, "PNG", optimize=True)
    raw = buffer.getvalue()
    identity = hashlib.sha256(raw).hexdigest()[:16]
    target = path(cid, identity)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.touch()
    else:
        tmp = target.with_suffix(".tmp")
        tmp.write_bytes(raw)
        tmp.replace(target)
    return {"plate": next(p for p in listing(cid) if p["id"] == identity), "plates": listing(cid)}


def remove(cid: str, identity: str) -> dict:
    path(cid, identity).unlink(missing_ok=True)
    return {"plates": listing(cid)}
