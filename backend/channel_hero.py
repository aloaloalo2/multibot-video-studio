"""The channel's main character: one photo kept in Studio data, used for thumbnails and, since 15 November 2026, for
the pictures and animation assets of the frames too (user: «студія має мати доступ до головного героя не тільки для
превью а і для картинок або анімацій… генерувати його в різних позах»). The photo may have any shape: it is scaled to
fit 1600 px, never cropped. Every use draws the same person anew: another pose, angle, emotion and framing, never the
photo pasted in (user: «не точ в точ такий самий герой якбудто його вирізали вставили… ракурс емоція і т д унікальні»)."""
from __future__ import annotations

import base64
import binascii
import io
import os
import uuid
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

import store


def path(cid: str) -> Path:
    return store.DATA_ROOT / 'channels' / cid / 'thumbnail-hero.png'


def info(cid: str) -> dict | None:
    file = path(cid)
    try:
        return {'url': f'/api/channels/{cid}/thumbnail-hero?v={file.stat().st_mtime_ns}'}
    except FileNotFoundError:
        return None


def save(cid: str, data: str) -> dict:
    store.get_channel_folder(cid)
    if not isinstance(data, str) or len(data) > 9 * 1024 * 1024:
        raise store.StudioError('Оберіть фото героя до 6 МБ', 400)
    try:
        raw = base64.b64decode(data.split(',', 1)[-1], validate=True)
        if not raw or len(raw) > 6 * 1024 * 1024:
            raise ValueError()
        with Image.open(io.BytesIO(raw)) as original:
            image = ImageOps.exif_transpose(original).convert('RGB')
        image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
    except (ValueError, binascii.Error, OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise store.StudioError('Оберіть фото PNG, JPG або WebP до 6 МБ', 400) from None
    target = path(cid)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f'.hero-{uuid.uuid4().hex}.png')
    try:
        image.save(temp, format='PNG', optimize=True)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return info(cid)


def remove(cid: str) -> None:
    store.get_channel_folder(cid)
    path(cid).unlink(missing_ok=True)


def prepare(project: dict, work: Path, enabled: bool | None = None) -> tuple[Path | None, str]:
    if enabled is not None and not isinstance(enabled, bool):
        raise store.StudioError('Оберіть, чи використовувати головного героя', 400)
    cid = project.get('channel_id')
    source = path(cid) if cid else None
    if not source or not source.is_file():
        return None, ''
    if enabled is False:
        return None, '\nHost choice for this image: do not include the channel host, even if visible in the style or base images. Preserve other story subjects.\n'
    # Snapshot the photo for this run, so a later channel upload cannot change its identity mid-generation.
    target = work / 'Головний герой.png'
    target.write_bytes(source.read_bytes())
    return target, '''
MAIN CHARACTER REFERENCE: the attached image "Головний герой.png" defines the channel host.
Include this recognizable person prominently in this thumbnail. Preserve their identity, facial features and age.
The photo is an identity reference only: draw the person anew for this idea, never a copy, cutout or paste of it.
Choose a fresh camera angle (for example three-quarter, profile, low or high angle, close-up or waist-up), a pose and
gesture that act out the story, and a strong emotion that fits the title (shock, fear, delight, suspicion, awe...).
Do not repeat the reference's head tilt, gaze, expression, framing, clothes or lighting; adapt clothes and light to the
scene and the channel's visual style, so every thumbnail of the channel shows the host differently.
Do not replace them with a generic person.
This host choice takes priority over instructions to preserve characters in other reference images.
'''


def production_rule(project: dict) -> str:
    """The lines a frame agent and the director get when the channel has a main character photo."""
    cid = project.get('channel_id')
    source = path(cid) if cid else None
    if not source or not source.is_file():
        return ''
    return (f"\nГоловний герой каналу: фото {source}."
            # no generated «photo» of the host standing in a scene, on any channel (user, 2 December 2026, on a frame of the
            # host beside old scales in a room: «видно, що це подделка… отакі згенеровані фото саме ведучого, вони фальшиві…
            # таке ніколи не використовуємо ні в яких проєктах»; what he wants instead: «інфографіка, візуалка… фон, і окремо
            # він там шевелиться… як листок на листку. Він надрукований і фон надрукований»)
            " Згенероване «фото» ведучого в сцені (він нібито знятий у кімнаті, на вулиці, з предметом у руках) заборонене"
            " в усіх роликах: глядач бачить підробку. Ведучий у кадрі буває лише паперовим колажем чи інфографікою, «листок"
            " на листку»: він надрукований і вирізаний, фон надрукований окремо, і з кадру одразу видно, що це оформлена"
            " графіка, а не знімок."
            " Героя малюй окремим прозорим PNG-вирізкою (повністю прозорий фон, тонкий білий паперовий край, як у вирізаної"
            f" фотографії чи наліпки): додай до codex_image.py --ref \"{source}\" і напиши в промпті, що це референс лише"
            " зовнішності. Щоразу інша поза, ракурс, емоція, жест за змістом кадру; не копія й не вирізка самого фото-зразка."
            " Фон кадру малюй окремою картинкою без героя й без інших людей у графічному вигляді: друкований папір,"
            " інфографіка, схема, карта, колаж предметів і підписів за змістом реплік; предмети, з якими герой має справу,"
            " теж окремими PNG."
            " Складай кадр шарами: у кадрі-картинці фон ставиш place, героя поверх accent image --path з рухом (enter і life:"
            " він в'їжджає, похитується, живе окремо від фону), предмети й підписи такими ж шарами; у кадрі animation і в"
            " сцені Razgon герой це окремий шар PNG зі своїм рухом. Герой і фон ніколи не зливаються в одну намальовану"
            " картинку."
            # his own face, so it is plainly him (user, 17 November 2026, on Karl: «це має бути дійсно живе фото… щоб видно
            # було, що це він»; a drawn host came out cartoon one time and photo the next)
            " Обличчя на вирізці точно його з фото-зразка, реалістичне, як надрукована фотографія: не мультяшний стиль, не 3D."
            " Інших людей і героїв сюжету цим фото не підміняй."
            # one look of the host for the whole film (user, 17 November 2026: «то нарисований, то натуральний, то інше
            # лице трохи, то й мультяшний» on Karl's Venus, where his nine pictures came in three styles)
            " Герой виглядає однаково в усьому ролику: той самий вигляд вирізки, те саме обличчя, пропорції й одяг."
            " Перший намальований PNG героя в цьому ролику стає еталоном:"
            " для кожного наступного аркуша з героєм додай його другим --ref і напиши в промпті, що героя треба намалювати"
            " точно як на другому референсі (той самий дизайн персонажа, манера, обличчя, одяг), змінюючи лише позу й жест.\n")
