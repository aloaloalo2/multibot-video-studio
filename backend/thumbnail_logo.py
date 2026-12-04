"""The channel's logo on its thumbnails (user, 15 November 2026: «прикріпляти до прев'ю логотип… в якому углі я хочу…
або сам Codex має одразу генерувати картинку разом з цим логотипом… галочку, якщо я ставлю, то прев'юшка буде з
логотипом»).

The logo is the channel's own file (channel_branding.logo_path, the one the films carry). The setting lives in the channel
settings as `thumbnail_logo`:
- a corner: Codex keeps that corner free and the studio lays the file on the finished picture itself, so the logo is
  exact. The picture without the logo stays in «Без логотипа», and an edit of that version starts from it, so a
  remark never ends with two logos;
- «auto»: the file goes to Codex with the prompt, and Codex places it where the composition has room.
"""
from __future__ import annotations

import math
import shutil
from pathlib import Path

from PIL import Image, UnidentifiedImageError

import channel_branding

# YouTube shows the video's length in the bottom-right corner: nothing goes there, neither a logo nor text (user,
# 15 November 2026: «правий нижній кут не нада там нічого розміщати… там ютуб показує довжину відео»). A setting saved
# with it before that day still loads, and the logo goes to the bottom left instead.
CORNERS = ("top-left", "top-right", "bottom-left")
POSITIONS = ("auto", *CORNERS)
LEGACY = {"bottom-right": "bottom-left"}
DEFAULTS = {"enabled": False, "position": "auto", "size": 14}
ENABLED = False
SIZE = (5, 30)          # percent of the thumbnail's width
MARGIN = 3              # percent of the width, as for the films' logo
RAW = "Без логотипа"
REFERENCE = "Логотип каналу.png"


def validate(value) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        raise channel_branding.BrandingError("Невірні налаштування логотипа на прев’ю")
    if "enabled" in value and not isinstance(value["enabled"], bool):
        raise channel_branding.BrandingError("Невірний перемикач логотипа на прев’ю")
    if value.get("position", DEFAULTS["position"]) not in (*POSITIONS, *LEGACY):
        raise channel_branding.BrandingError("Невідоме місце логотипа на прев’ю")
    size = value.get("size", DEFAULTS["size"])
    if type(size) not in (int, float) or not math.isfinite(size) or not SIZE[0] <= size <= SIZE[1]:
        raise channel_branding.BrandingError("Невірний розмір логотипа на прев’ю")


def spec(project: dict, settings: dict) -> dict | None:
    """The setting with its logo file, or None when the box is off or the channel has no logo.
    Switched off for good (user, 16 November 2026: «логотип не розміщаю автоматично, я передумав… цю функцію варто
    прибрати»): no logo goes on a thumbnail and no corner is kept for it. Older pictures made with one still edit cleanly."""
    if not ENABLED:
        return None
    value = {**DEFAULTS, **(settings.get("thumbnail_logo") or {})}
    value["position"] = LEGACY.get(value["position"], value["position"])
    cid = project.get("channel_id")
    if not value["enabled"] or not cid:
        return None
    path = channel_branding.logo_path(cid)
    return {**value, "path": path} if path.is_file() else None


def prepare(logo: dict | None, work: Path) -> tuple[Path | None, str]:
    """The image to attach for Codex (auto only) and the lines added to the drawing prompt."""
    if not logo:
        return None, ""
    if logo["position"] in CORNERS:
        corner = logo["position"].replace("-", " ")
        return None, (f"\nCHANNEL LOGO SPACE: keep the {corner} corner of the image (about {round(logo['size']) + 4}% of "
                      "the width) calm and free of faces, the main subject and lettering: the studio puts the channel "
                      "logo there afterwards. Do not draw any logo, watermark or channel name yourself.\n")
    target = work / REFERENCE
    shutil.copyfile(logo["path"], target)
    return target, (f'\nCHANNEL LOGO: the attached image "{REFERENCE}" is the channel\'s logo. Put it on this thumbnail '
                    f"once, about {round(logo['size'])}% of the image width, where the composition has room: near an "
                    "edge or a corner, never over a face, the main subject or the headline, and never in the bottom-right "
                    "corner, where YouTube shows the video's length. Reproduce the logo exactly as "
                    "attached: the same shapes, colours, letters and proportions, not redrawn, restyled or translated, "
                    "fully readable. It is not a reference for the scene's style.\n")


def clean(work: Path, name: str) -> Path | None:
    """The version's picture before the studio laid the logo on it, if it has one."""
    path = work / RAW / name
    return path if path.is_file() else None


def stamp(picture: Path, logo: dict | None, work: Path) -> bool:
    """Lay the logo in its corner on the finished picture; keep the picture without it. False when nothing was laid."""
    if not logo or logo["position"] not in CORNERS:
        return False
    try:
        with Image.open(logo["path"]) as source:
            mark = source.convert("RGBA")
        with Image.open(picture) as made:
            image = made.convert("RGBA")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        return False
    (work / RAW).mkdir(exist_ok=True)
    shutil.copyfile(picture, work / RAW / picture.name)
    x, y, width, height = channel_branding.box({"position": logo["position"], "size": logo["size"], "margin": MARGIN},
                                               mark.size, image.size)
    mark = mark.resize((width, height), Image.Resampling.LANCZOS)
    image.alpha_composite(mark, (x, y))
    staged = picture.with_name(".logo-" + picture.name)
    image.convert("RGB").save(staged, format="PNG", optimize=True)
    staged.replace(picture)
    return True


OWN_BYTES = 12 * 1024 * 1024   # an own logo dropped on a thumbnail: a PNG of up to 12 MB


def own_mark(value) -> Image.Image:
    """The author's own picture for «Логотип +» (user, 3 December 2026: «додаємо… свою картинку якусь, PNG-шку»): a
    data URL of a PNG, WebP or JPEG, read with its transparency."""
    import base64
    import io
    import re
    import store
    match = re.fullmatch(r"data:image/(png|webp|jpeg);base64,([A-Za-z0-9+/=\s]+)", value or "")
    if not match:
        raise store.StudioError("Оберіть картинку PNG", 400)
    try:
        raw = base64.b64decode(match.group(2), validate=False)
    except ValueError:
        raise store.StudioError("Не вдалося прочитати картинку", 400) from None
    if len(raw) > OWN_BYTES:
        raise store.StudioError("Картинка завелика: до 12 МБ", 413)
    try:
        with Image.open(io.BytesIO(raw)) as picture:
            return picture.convert("RGBA")
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
        raise store.StudioError("Не вдалося відкрити картинку", 400) from None


def new_version(pid: str, base: str, change, note: str) -> dict:
    """A new thumbnail version made from `base` by `change(image) -> image`, made the cover; `base` stays as it was and
    nothing is drawn by a model."""
    import store
    import thumbnail_compare
    import thumbnail_gen
    source = thumbnail_gen.version_file(pid, base)
    work = thumbnail_gen.keep_dir(pid)
    with thumbnail_gen.LOCK:
        if pid in thumbnail_gen.ACTIVE:
            raise store.StudioError("Зачекайте, доки домалюється нове прев'ю", 409)
        try:
            with Image.open(source) as picture:
                image = picture.convert("RGBA")
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
            raise store.StudioError("Не вдалося відкрити прев'ю", 409) from None
        image = change(image)
        number = 1 + max([int(m.group(1)) for p in work.glob("Превью *.png") if (m := thumbnail_gen.VERSION.fullmatch(p.name))] or [0])
        name = f"Превью v{number}.png"
        staged = work / (".logo-" + name)
        image.convert("RGB").save(staged, format="PNG", optimize=True)
        staged.replace(work / name)
        (work / f"Промпт прев'ю v{number}.txt").write_text(f"[Правка {base}] {note}\n", encoding="utf-8")
        try:
            thumbnail_compare.record(pid, name, base=base)
        except (OSError, ValueError, store.StudioError):
            pass   # the comparison is a help; the picture is made
    thumbnail_gen.choose(pid, name)
    return {"name": name, "versions": thumbnail_gen.versions(pid)}


def layer(pid: str, x, y, width, image: str | None = None):
    """(lay, note) for a logo laid by hand on one thumbnail version (user, 17 November 2026: «кнопку… логотип… вона зразу
    додає логотип на картинку, яку я можу пересовувати… видалити… зменшити, збільшити»): the channel's own file
    («Плашка»), or a picture the author picks (`image`, «Логотип +», 3 December 2026). `x`, `y` are its top-left corner
    and `width` its width, all as fractions of the picture."""
    import store
    values = (x, y, width)
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in values) or not 0.02 <= width <= 0.8:
        raise store.StudioError("Невірне місце чи розмір логотипа", 400)
    if image:
        mark = own_mark(image)
        note = f"Свій логотип ({round(width * 100)}% ширини)"
    else:
        project = store.load_project(pid)
        logo = channel_branding.logo_path(project["channel_id"])
        if not logo.is_file():
            raise store.StudioError("У каналу ще немає логотипа. Додайте його в налаштуваннях каналу.", 409)
        try:
            with Image.open(logo) as mark_file:
                mark = mark_file.convert("RGBA")
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError):
            raise store.StudioError("Не вдалося відкрити логотип", 409) from None
        note = f"Логотип каналу ({round(width * 100)}% ширини)"

    def lay(picture: Image.Image) -> Image.Image:
        w = max(1, round(picture.width * width))
        h = max(1, round(w * mark.height / mark.width))
        left = round(min(max(x, 0.0), 1.0) * picture.width)
        top = round(min(max(y, 0.0), 1.0) * picture.height)
        left, top = min(left, picture.width - w), min(top, picture.height - h)   # the whole logo stays on the picture
        picture.alpha_composite(mark.resize((w, h), Image.Resampling.LANCZOS), (max(0, left), max(0, top)))
        return picture
    return lay, note


def place(pid: str, base: str, x, y, width, image: str | None = None) -> dict:
    """One logo on a new version (the former «Зберегти» of the logo alone; the page now saves through `edit`)."""
    lay, note = layer(pid, x, y, width, image)
    return new_version(pid, base, lay, note)


ADJUST = (-100, 100)   # contrast, brightness, shadows and highlights, percent either way
SHARPEN = (0, 100)   # sharpness, percent up
SHARP_RADIUS = 2   # the unsharp mask's blur, pixels of the picture
SHARP_GAIN = 3   # 100 on the slider adds the detail three times over
TONE_KEYS = ("contrast", "brightness", "shadows", "highlights", "saturation", "sharpness")


def tone_curve(brightness=0, shadows=0, highlights=0):
    """The tone curve of «Корекція», value 0..1 in, 0..1 out; frontend/thumbnail-menu.js draws the same with an SVG
    feComponentTransfer table (user, 4 December 2026: «яркість… не можу… темніше прям… професійніше»). Brightness is
    exposure in stops, ±2 at ±100 (a quarter of the light to four times), so the picture goes properly dark; shadows and
    highlights lift or press only the dark or the light part, leaving black, white and the other end in place."""
    gain = 2 ** (brightness / 50)
    s, h = shadows / 100, highlights / 100

    def curve(x):
        y = min(1.0, x * gain)
        y = min(1.0, max(0.0, y + s * 1.6 * y * (1 - y) ** 2))
        return min(1.0, max(0.0, y + h * 1.6 * y * y * (1 - y)))
    return curve


def corrector(contrast=0, brightness=0, sharpness=0, shadows=0, highlights=0, saturation=0):
    """«Корекція» of one thumbnail version (user, 3 December 2026: «контраст, яскравість і різкість… в одну кнопку»;
    4 December 2026: «професійніше»): a tone curve (brightness as exposure, shadows, highlights, `tone_curve`), then
    contrast on the lightness only, then an unsharp mask; the page draws all three with the same SVG filters."""
    import store
    from PIL import ImageFilter
    checks = ((contrast, ADJUST), (brightness, ADJUST), (shadows, ADJUST), (highlights, ADJUST), (saturation, ADJUST), (sharpness, SHARPEN))
    if any(type(v) not in (int, float) or not math.isfinite(v) or not low <= v <= high for v, (low, high) in checks):
        raise store.StudioError("Невірні значення корекції", 400)
    if not any((contrast, brightness, sharpness, shadows, highlights, saturation)):
        raise store.StudioError("Змініть яскравість, тіні, світло, контраст, насиченість чи різкість", 400)

    def change(picture: Image.Image) -> Image.Image:
        alpha = picture.getchannel("A")
        rgb = picture.convert("RGB")
        if brightness or shadows or highlights:
            curve = tone_curve(brightness, shadows, highlights)
            lut = [round(255 * curve(i / 255)) for i in range(256)]
            rgb = rgb.point(lut * 3)
        if contrast:
            # on the lightness alone, colours keep their saturation (user, 3 December 2026: «контраст… насиченості
            # додає»): every channel moves by (factor − 1)·(Y − middle grey), Y = 0.299 R + 0.587 G + 0.114 B, the
            # same matrix the page's SVG feColorMatrix draws
            k = contrast / 100
            rgb = rgb.convert("RGB", (1 + k * .299, k * .587, k * .114, -k * 127.5,
                                      k * .299, 1 + k * .587, k * .114, -k * 127.5,
                                      k * .299, k * .587, 1 + k * .114, -k * 127.5))
        if saturation:
            # colour moves away from or towards its own grey, Y = 0.299 R + 0.587 G + 0.114 B (user, 4 December 2026:
            # «насыщенность»); the page draws the same feColorMatrix
            f = 1 + saturation / 100
            w = (.299, .587, .114)
            rgb = rgb.convert("RGB", tuple(v for i in range(3) for v in ([(1 - f) * w[j] + (f if i == j else 0) for j in range(3)] + [0])))
        if sharpness:
            # an unsharp mask, up to three times the detail at 100 (user, 4 December 2026: «резкость… слабло»: Pillow's
            # Sharpness at 2× barely showed); the page draws the same with an SVG blur and an arithmetic composite
            rgb = rgb.filter(ImageFilter.UnsharpMask(radius=SHARP_RADIUS, percent=round(sharpness * SHARP_GAIN), threshold=0))
        rgb.putalpha(alpha)
        return rgb
    parts = [f"яскравість {brightness:+g}" if brightness else "", f"тіні {shadows:+g}" if shadows else "",
             f"світло {highlights:+g}" if highlights else "", f"контраст {contrast:+g}%" if contrast else "",
             f"насиченість {saturation:+g}" if saturation else "",
             f"різкість {sharpness:+g}%" if sharpness else ""]
    return change, "Корекція: " + ", ".join(p for p in parts if p)


def adjust(pid: str, base: str, contrast=0, brightness=0, sharpness=0, shadows=0, highlights=0, saturation=0) -> dict:
    change, note = corrector(contrast, brightness, sharpness, shadows, highlights, saturation)
    return new_version(pid, base, change, note)


def edit(pid: str, base: str, adjust=None, layers=()) -> dict:
    """Everything the author did on the picture saved at once by the one «Зберегти» at its bottom left (user,
    3 December 2026: «додаю… контрастність, різкість, потім і логотипчик… і плашку, тільки тоді… зберегти… все
    збережеться»): the correction first, then each logo on top of it, untouched by it, as the page shows them."""
    import store
    steps = []
    if adjust:
        if not isinstance(adjust, dict):
            raise store.StudioError("Невірні значення корекції", 400)
        values = {k: adjust.get(k, 0) for k in TONE_KEYS}
        if any(values.values()):
            steps.append(corrector(**values))
    if not isinstance(layers, list) or len(layers) > 8:
        raise store.StudioError("Невірні логотипи", 400)
    for item in layers:
        if not isinstance(item, dict):
            raise store.StudioError("Невірні логотипи", 400)
        steps.append(layer(pid, item.get("x"), item.get("y"), item.get("width"), item.get("image")))
    if not steps:
        raise store.StudioError("Немає змін для збереження", 400)

    def change(picture):
        for step, _ in steps:
            picture = step(picture)
        return picture
    return new_version(pid, base, change, "; ".join(note for _, note in steps))
