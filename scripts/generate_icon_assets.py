from __future__ import annotations

import math
import shutil
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter


PROJECT_DIR = Path(__file__).resolve().parents[1]
ASSETS_DIR = PROJECT_DIR / "assets"
ICONSET_DIR = ASSETS_DIR / "PRRelink.iconset"
ICON_1024_PATH = ASSETS_DIR / "PRRelink-1024.png"
ICNS_PATH = ASSETS_DIR / "PRRelink.icns"
BASE_BG = (30, 60, 114, 255)


def rounded_rect_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def build_background(size: int) -> Image.Image:
    image = Image.new("RGBA", (size, size), BASE_BG)

    radial = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    radial_px = radial.load()
    cx = size * 0.28
    cy = size * 0.12
    max_radius = size * 1.15
    for y in range(size):
        for x in range(size):
            distance = math.dist((x, y), (cx, cy)) / max_radius
            alpha = max(0, int(34 * (1 - distance)))
            radial_px[x, y] = (168, 200, 255, alpha)
    image = Image.alpha_composite(image, radial)

    vignette = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    vignette_px = vignette.load()
    cx = size / 2
    cy = size / 2
    max_radius = size * 0.78
    for y in range(size):
        for x in range(size):
            distance = math.dist((x, y), (cx, cy)) / max_radius
            alpha = min(40, max(0, int(90 * (distance - 0.52))))
            vignette_px[x, y] = (15, 28, 58, alpha)
    image = Image.alpha_composite(image, vignette)

    return image


def draw_ring(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], fill: tuple[int, int, int, int], inner_fill=(0, 0, 0, 0), radius=90, inset=48) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill)
    inner = (box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset)
    draw.rounded_rectangle(inner, radius=max(12, radius - inset), fill=inner_fill)


def build_symbol(size: int) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    symbol_draw = ImageDraw.Draw(image)

    outer_fill = (255, 185, 94, 255)
    inner_fill = (0, 0, 0, 0)
    bar_fill = (255, 161, 56, 255)

    left = (110, 286, 474, 650)
    right = (550, 286, 914, 650)
    bar = (336, 404, 688, 532)

    shadow_color = (87, 37, 5, 135)
    for dx, dy in [(0, 28), (0, 18)]:
        draw_ring(shadow_draw, (left[0], left[1] + dy, left[2], left[3] + dy), shadow_color, radius=118, inset=78)
        draw_ring(shadow_draw, (right[0], right[1] + dy, right[2], right[3] + dy), shadow_color, radius=118, inset=78)
        shadow_draw.rounded_rectangle((bar[0], bar[1] + dy, bar[2], bar[3] + dy), radius=68, fill=shadow_color)
    shadow = shadow.filter(ImageFilter.GaussianBlur(20))

    draw_ring(symbol_draw, left, outer_fill, inner_fill=inner_fill, radius=118, inset=78)
    draw_ring(symbol_draw, right, outer_fill, inner_fill=inner_fill, radius=118, inset=78)
    symbol_draw.rounded_rectangle(bar, radius=68, fill=bar_fill)

    cutout = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(cutout)
    cdraw.rounded_rectangle((356, 420, 662, 516), radius=48, fill=(0, 0, 0, 0))

    highlight = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    hdraw = ImageDraw.Draw(highlight)
    hdraw.rounded_rectangle((140, 310, 444, 418), radius=54, fill=(255, 236, 206, 62))
    hdraw.rounded_rectangle((580, 310, 884, 418), radius=54, fill=(255, 236, 206, 62))
    hdraw.rounded_rectangle((360, 416, 664, 462), radius=24, fill=(255, 230, 198, 48))
    highlight = highlight.filter(ImageFilter.GaussianBlur(10))

    inner_shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    idraw = ImageDraw.Draw(inner_shadow)
    idraw.rounded_rectangle((176, 348, 408, 576), radius=84, fill=(126, 56, 0, 50))
    idraw.rounded_rectangle((616, 348, 848, 576), radius=84, fill=(126, 56, 0, 50))
    idraw.rounded_rectangle((374, 444, 650, 510), radius=30, fill=(126, 56, 0, 30))
    inner_shadow = inner_shadow.filter(ImageFilter.GaussianBlur(12))

    combined = Image.alpha_composite(shadow, image)
    combined = Image.alpha_composite(combined, inner_shadow)
    combined = Image.alpha_composite(combined, highlight)
    return combined


def add_surface_effects(base: Image.Image, size: int) -> Image.Image:
    gloss = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(gloss)
    gdraw.rounded_rectangle((84, 74, size - 84, size * 0.42), radius=180, fill=(244, 248, 255, 22))
    gloss = gloss.filter(ImageFilter.GaussianBlur(26))
    base = Image.alpha_composite(base, gloss)

    grain = Image.new("L", (size, size), 0)
    gpix = grain.load()
    for y in range(size):
        for x in range(size):
            gpix[x, y] = 126 + ((x * 17 + y * 11) % 7)
    grain_rgba = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    grain_rgba.putalpha(grain.point(lambda p: max(0, min(12, p - 122))))
    base = Image.alpha_composite(base, grain_rgba)
    return base


def render_master_icon() -> Image.Image:
    size = 1024
    mask = rounded_rect_mask(size, 224)

    bg = build_background(size)
    symbol = build_symbol(size)
    merged = Image.alpha_composite(bg, symbol)
    merged = add_surface_effects(merged, size)

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow_box = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    shadow_box.paste((9, 18, 41, 160), (0, 0, size, size), mask)
    shadow = shadow_box.filter(ImageFilter.GaussianBlur(32))
    canvas.alpha_composite(shadow, (0, 20))

    rounded = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    rounded.paste(merged, (0, 0), mask)
    canvas.alpha_composite(rounded)

    outline = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(outline)
    odraw.rounded_rectangle((1, 1, size - 2, size - 2), radius=224, outline=(228, 240, 255, 44), width=3)
    canvas = Image.alpha_composite(canvas, outline)
    return canvas


def save_iconset(master: Image.Image) -> None:
    if ICONSET_DIR.exists():
        shutil.rmtree(ICONSET_DIR)
    ICONSET_DIR.mkdir(parents=True, exist_ok=True)

    sizes = {
        "icon_16x16.png": 16,
        "icon_16x16@2x.png": 32,
        "icon_32x32.png": 32,
        "icon_32x32@2x.png": 64,
        "icon_128x128.png": 128,
        "icon_128x128@2x.png": 256,
        "icon_256x256.png": 256,
        "icon_256x256@2x.png": 512,
        "icon_512x512.png": 512,
        "icon_512x512@2x.png": 1024,
    }
    for name, size in sizes.items():
        resized = master.resize((size, size), Image.Resampling.LANCZOS)
        resized.save(ICONSET_DIR / name)


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    master = render_master_icon()
    master.save(ICON_1024_PATH)
    save_iconset(master)
    master.save(ICNS_PATH)
    print(ICNS_PATH)


if __name__ == "__main__":
    main()
