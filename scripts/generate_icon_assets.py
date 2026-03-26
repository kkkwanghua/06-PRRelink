from __future__ import annotations

import math
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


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
    return Image.new("RGBA", (size, size), BASE_BG)


def vertical_gradient(size: int, top: tuple[int, int, int, int], bottom: tuple[int, int, int, int]) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = image.load()
    for y in range(size):
        t = y / max(1, size - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(4))
        for x in range(size):
            px[x, y] = color
    return image


def ring_mask(size: int, box: tuple[int, int, int, int], radius: int, inset: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle(box, radius=radius, fill=255)
    inner = (box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset)
    draw.rounded_rectangle(inner, radius=max(12, radius - inset), fill=0)
    return mask


def apply_mask(image: Image.Image, mask: Image.Image) -> Image.Image:
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    layer.paste(image, (0, 0), mask)
    return layer


def build_link_layer(size: int, box: tuple[int, int, int, int], *, rotation: float, shadow_alpha: int) -> tuple[Image.Image, Image.Image]:
    radius = 112
    inset = 72
    mask = ring_mask(size, box, radius, inset)

    gradient = vertical_gradient(size, (255, 214, 132, 255), (204, 109, 24, 255))
    base = apply_mask(gradient, mask)

    top_gloss = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(top_gloss)
    gdraw.rounded_rectangle((box[0] + 20, box[1] + 16, box[2] - 20, box[1] + 118), radius=64, fill=(255, 246, 210, 88))
    gdraw.rounded_rectangle((box[0] + 40, box[1] + 116, box[2] - 40, box[1] + 176), radius=38, fill=(255, 241, 196, 40))
    top_gloss = top_gloss.filter(ImageFilter.GaussianBlur(16))

    bottom_shade = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(bottom_shade)
    bdraw.rounded_rectangle((box[0] + 24, box[3] - 140, box[2] - 24, box[3] - 18), radius=70, fill=(112, 44, 4, 70))
    bottom_shade = bottom_shade.filter(ImageFilter.GaussianBlur(18))

    inner_shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    idraw = ImageDraw.Draw(inner_shadow)
    inner = (box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset)
    idraw.rounded_rectangle((inner[0] - 4, inner[1] - 4, inner[2] + 4, inner[3] + 26), radius=54, outline=(120, 54, 8, 110), width=18)
    inner_shadow = inner_shadow.filter(ImageFilter.GaussianBlur(6))

    outer_rim = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(outer_rim)
    odraw.rounded_rectangle(box, radius=radius, outline=(255, 239, 193, 92), width=14)
    outer_rim = outer_rim.filter(ImageFilter.GaussianBlur(2))

    link = Image.alpha_composite(base, apply_mask(top_gloss, mask))
    link = Image.alpha_composite(link, apply_mask(bottom_shade, mask))
    link = Image.alpha_composite(link, apply_mask(inner_shadow, mask))
    link = Image.alpha_composite(link, apply_mask(outer_rim, mask))

    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(shadow)
    shadow_box = (box[0] + 6, box[1] + 34, box[2] + 6, box[3] + 34)
    sdraw.rounded_rectangle(shadow_box, radius=radius, fill=(55, 24, 4, shadow_alpha))
    inner = (shadow_box[0] + inset, shadow_box[1] + inset, shadow_box[2] - inset, shadow_box[3] - inset)
    sdraw.rounded_rectangle(inner, radius=max(12, radius - inset), fill=(0, 0, 0, 0))
    shadow = shadow.filter(ImageFilter.GaussianBlur(24))

    if rotation:
        resample = Image.Resampling.BICUBIC
        link = link.rotate(rotation, resample=resample)
        shadow = shadow.rotate(rotation, resample=resample)
    return shadow, link


def build_symbol(size: int) -> Image.Image:
    left_box = (172, 372, 472, 624)
    right_box = (552, 372, 852, 624)
    left_shadow, left_link = build_link_layer(size, left_box, rotation=0, shadow_alpha=120)
    right_shadow, right_link = build_link_layer(size, right_box, rotation=0, shadow_alpha=104)

    connector_shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    csdraw = ImageDraw.Draw(connector_shadow)
    csdraw.rounded_rectangle((430, 446, 594, 550), radius=38, fill=(60, 26, 4, 108))
    connector_shadow = connector_shadow.filter(ImageFilter.GaussianBlur(20))

    connector = vertical_gradient(size, (255, 208, 124, 255), (216, 118, 30, 255))
    cmask = Image.new("L", (size, size), 0)
    cmdraw = ImageDraw.Draw(cmask)
    cmdraw.rounded_rectangle((426, 430, 590, 534), radius=36, fill=255)
    connector = apply_mask(connector, cmask)

    cgloss = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cgdraw = ImageDraw.Draw(cgloss)
    cgdraw.rounded_rectangle((438, 438, 582, 470), radius=16, fill=(255, 246, 210, 72))
    cgloss = cgloss.filter(ImageFilter.GaussianBlur(8))
    connector = Image.alpha_composite(connector, apply_mask(cgloss, cmask))

    combined = Image.alpha_composite(left_shadow, right_shadow)
    combined = Image.alpha_composite(combined, connector_shadow)
    combined = Image.alpha_composite(combined, left_link)
    combined = Image.alpha_composite(combined, right_link)
    combined = Image.alpha_composite(combined, connector)
    return combined


def add_surface_effects(base: Image.Image, size: int) -> Image.Image:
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
