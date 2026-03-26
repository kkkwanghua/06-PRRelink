from __future__ import annotations

from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont


PROJECT_DIR = Path(__file__).resolve().parents[1]
OUTPUT_PATH = PROJECT_DIR / "docs" / "PRRelink-使用教程.pdf"
FONT_PATH = Path("/System/Library/Fonts/Hiragino Sans GB.ttc")

PAGE_WIDTH = 1240
PAGE_HEIGHT = 1754
MARGIN_X = 92
MARGIN_Y = 88
CONTENT_WIDTH = PAGE_WIDTH - MARGIN_X * 2

BG_COLOR = "#F3F6FB"
CARD_COLOR = "#FFFFFF"
TEXT_COLOR = "#1F2937"
MUTED_COLOR = "#5B6472"
ACCENT_COLOR = "#1E3C72"
LINE_COLOR = "#D7DDE7"
WARN_BG = "#FFF6DF"
WARN_TEXT = "#8A5A00"


TITLE = "PRRelink 使用教程"
SUBTITLE = "适用于 Premiere .prproj 工程的路径切换、跨平台重连、项目迁移与版本修改。"

SECTIONS = [
    (
        "适合场景",
        [
            "Mac 和 Windows 共用同一个工程",
            "项目整体迁移到新的 NAS 或存储服务器",
            "批量重连工程中的素材路径",
            "将工程修改为较低版本的 Premiere 工程号",
        ],
    ),
    (
        "界面说明",
        [
            "工程文件：选择或拖放要处理的 .prproj 文件，可批量处理。",
            "路径切换：选择 不切换、预设切换 或 手动切换。",
            "新素材路径：仅在手动切换时使用，对应 01_Data。",
            "新工程路径：仅在手动切换时使用，对应 02_剪辑目录。",
            "路径对照：展示 01_Data / 02_剪辑目录 的 修改前路径 / 修改后路径 / 数量 / 状态，用于确认本次会怎么改。",
            "修改版本：可选是否修改工程版本号。",
            "日志 / 报告：显示处理进度、完成结果、未处理路径和 warning。",
        ],
    ),
    (
        "常用操作 1：预设切换",
        [
            "1. 把一个或多个 .prproj 加入工程文件列表。",
            "2. 在 路径切换 中选择 预设切换。",
            "3. 在 预设切换 中选择目标平台：切换到 Windows 或 切换到 macOS。",
            "4. 如果目标是 Windows，可在旁边选择输出风格：UNC / IP 或 盘符。",
            "5. 点击 执行。",
            "适合 Mac / Windows 共用同一个 NAS、只是路径写法不同的场景。",
        ],
    ),
    (
        "常用操作 2：手动切换",
        [
            "1. 加入一个或多个 .prproj 工程。",
            "2. 在 路径切换 中选择 手动切换。",
            "3. 在 新素材路径 中填写或选择迁移后的 01_Data 目录。",
            "4. 在 新工程路径 中填写或选择迁移后的 02_剪辑目录。",
            "5. 工具会自动分析 01_Data 和 02_剪辑目录 的路径对照表。",
            "6. 确认左侧 修改前路径 和右侧 修改后路径 是否符合预期。",
            "7. 保留需要改的行，取消不需要改的行。",
            "8. 点击 执行。",
            "手动切换只会改写 01_Data 和 02_剪辑目录 两类路径；其他路径不会被动到。",
        ],
    ),
    (
        "常用操作 3：修改版本",
        [
            "1. 在 修改版本 中选择目标版本。",
            "2. 可以单独执行，也可以和路径切换一起执行。",
            "3. 点击 执行 后，工具会在路径切换完成后再修改版本。",
            "PR2020 等功能本质上是工程版本门槛改写，不保证所有高版本特性都能无损打开。",
        ],
    ),
    (
        "批量处理与停止",
        [
            "可一次加入多个 .prproj 文件，按列表顺序依次处理。",
            "执行中按钮会从 执行 切换为 停止。",
            "点击 停止 后，会停止剩余队列，并尽量在当前步骤结束后退出。",
        ],
    ),
]


def load_font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_PATH), size=size)


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    paragraphs = text.splitlines() or [text]
    lines: list[str] = []
    for paragraph in paragraphs:
        if not paragraph:
            lines.append("")
            continue
        current = ""
        for char in paragraph:
            trial = current + char
            width = draw.textbbox((0, 0), trial, font=font)[2]
            if current and width > max_width:
                lines.append(current)
                current = char
            else:
                current = trial
        if current:
            lines.append(current)
    return lines


def line_height(font: ImageFont.FreeTypeFont, extra: int = 10) -> int:
    box = font.getbbox("中文Ag")
    return (box[3] - box[1]) + extra


def draw_wrapped_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: str,
    max_width: int,
    extra: int = 10,
) -> int:
    x, y = xy
    lh = line_height(font, extra)
    for line in wrap_text(draw, text, font, max_width):
        draw.text((x, y), line, font=font, fill=fill)
        y += lh
    return y


def new_page() -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
    image = Image.new("RGB", (PAGE_WIDTH, PAGE_HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (42, 36, PAGE_WIDTH - 42, PAGE_HEIGHT - 36),
        radius=34,
        fill=CARD_COLOR,
        outline=LINE_COLOR,
        width=2,
    )
    return image, draw, MARGIN_Y


def ensure_room(
    pages: list[Image.Image],
    draw: ImageDraw.ImageDraw,
    current_y: int,
    needed_height: int,
) -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
    if current_y + needed_height <= PAGE_HEIGHT - MARGIN_Y:
        return pages[-1], draw, current_y
    image, next_draw, next_y = new_page()
    pages.append(image)
    return image, next_draw, next_y


def draw_intro(draw: ImageDraw.ImageDraw, y: int) -> int:
    title_font = load_font(36)
    subtitle_font = load_font(18)
    draw.rounded_rectangle(
        (MARGIN_X, y, PAGE_WIDTH - MARGIN_X, y + 140),
        radius=26,
        fill=ACCENT_COLOR,
    )
    draw.text((MARGIN_X + 28, y + 26), TITLE, font=title_font, fill="#FFFFFF")
    y = draw_wrapped_text(
        draw,
        (MARGIN_X + 28, y + 78),
        SUBTITLE,
        subtitle_font,
        "#EAF0FF",
        CONTENT_WIDTH - 56,
        extra=8,
    )
    return y + 16


def section_height_estimate(title: str, bullets: Iterable[str]) -> int:
    dummy_img = Image.new("RGB", (20, 20), "#fff")
    draw = ImageDraw.Draw(dummy_img)
    title_font = load_font(24)
    body_font = load_font(18)
    height = 40 + line_height(title_font, 10)
    for bullet in bullets:
        lines = wrap_text(draw, bullet, body_font, CONTENT_WIDTH - 70)
        height += max(1, len(lines)) * line_height(body_font, 8)
    return height + 40


def draw_section(draw: ImageDraw.ImageDraw, y: int, title: str, bullets: list[str]) -> int:
    title_font = load_font(24)
    body_font = load_font(18)
    box_height = section_height_estimate(title, bullets)
    draw.rounded_rectangle(
        (MARGIN_X, y, PAGE_WIDTH - MARGIN_X, y + box_height),
        radius=20,
        fill=CARD_COLOR,
        outline=LINE_COLOR,
        width=2,
    )
    draw.text((MARGIN_X + 24, y + 20), title, font=title_font, fill=TEXT_COLOR)
    current_y = y + 62
    for bullet in bullets:
        bullet_x = MARGIN_X + 28
        draw.text((bullet_x, current_y), "•", font=body_font, fill=ACCENT_COLOR)
        current_y = draw_wrapped_text(
            draw,
            (bullet_x + 24, current_y),
            bullet,
            body_font,
            TEXT_COLOR,
            CONTENT_WIDTH - 70,
            extra=8,
        )
    return y + box_height + 18


def build_pdf() -> Path:
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    pages: list[Image.Image] = []
    image, draw, current_y = new_page()
    pages.append(image)
    current_y = draw_intro(draw, current_y)

    for title, bullets in SECTIONS:
        needed = section_height_estimate(title, bullets)
        image, draw, current_y = ensure_room(pages, draw, current_y, needed)
        current_y = draw_section(draw, current_y, title, bullets)

    rgb_pages = [page.convert("RGB") for page in pages]
    rgb_pages[0].save(
        OUTPUT_PATH,
        "PDF",
        resolution=144.0,
        save_all=True,
        append_images=rgb_pages[1:],
    )
    return OUTPUT_PATH


if __name__ == "__main__":
    output = build_pdf()
    print(output)
