"""The app's icon from the studio's own mark (frontend/favicon.svg): the mark on a dark rounded square, the way Mac icons
are drawn, saved as build/icon.icns (and build/icon.png for Windows later). Uses macOS's own tools (Quick Look renders
the SVG, iconutil packs the sizes) and Pillow."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
MARK = HERE.parents[1] / "frontend" / "favicon.svg"
SIZE = 1024


def render_mark(folder: Path) -> Image.Image:
    subprocess.run(["qlmanage", "-t", "-s", str(SIZE), "-o", str(folder), str(MARK)], check=True, capture_output=True)
    picture = Image.open(folder / (MARK.name + ".png")).convert("RGBA")
    # Quick Look puts the drawing on white: the white is taken out of every pixel, the soft edge included, so no white
    # rim stays round the mark (its lightest colour, the green #6bf2ae, has 107 as its lowest channel)
    pixels = picture.load()
    for y in range(picture.height):
        for x in range(picture.width):
            r, g, b, _ = pixels[x, y]
            alpha = min(1.0, (255 - min(r, g, b)) / (255 - 107))
            if alpha <= 0.01:
                pixels[x, y] = (0, 0, 0, 0)
                continue
            un = lambda c: max(0, min(255, round((c - 255 * (1 - alpha)) / alpha)))
            pixels[x, y] = (un(r), un(g), un(b), round(alpha * 255))
    return picture.crop(picture.getbbox())


def icon(mark: Image.Image) -> Image.Image:
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    # Apple's grid: the rounded square takes 824 of 1024 with a soft shadow under it
    box, radius = 824, 185
    left = (SIZE - box) // 2
    shadow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((left, left + 12, left + box, left + box + 12), radius, fill=(0, 0, 0, 120))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(18)))
    tile = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(tile).rounded_rectangle((left, left, left + box, left + box), radius, fill=(17, 18, 21, 255),
                                          outline=(42, 44, 50, 255), width=3)
    canvas.alpha_composite(tile)
    width = int(box * 0.66)
    mark = mark.resize((width, round(mark.height * width / mark.width)), Image.LANCZOS)
    canvas.alpha_composite(mark, ((SIZE - mark.width) // 2, (SIZE - mark.height) // 2))
    return canvas


def main():
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        picture = icon(render_mark(folder))
        picture.save(HERE / "icon.png")
        iconset = folder / "icon.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            picture.resize((size, size), Image.LANCZOS).save(iconset / f"icon_{size}x{size}.png")
            picture.resize((size * 2, size * 2), Image.LANCZOS).save(iconset / f"icon_{size}x{size}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(HERE / "icon.icns")], check=True)
    print(HERE / "icon.icns")


if __name__ == "__main__":
    main()
