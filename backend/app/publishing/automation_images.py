"""Deterministic cover and explainer images for scheduled publishing.

Images are generated locally with Pillow so scheduled jobs can publish rich
articles without calling external image services or using Git as an image host.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import identity

_FONT_DIRS = [
    Path("/opt/harbor/backend/.fonts"),
    Path("/usr/share/fonts/opentype/noto"),
    Path("/usr/share/fonts/truetype/noto"),
]
_FONT_FILES = {
    "bold": ("NotoSansCJK-Bold.ttc", "NotoSansCJK-Black.ttc", "NotoSansCJK-Medium.ttc"),
    "regular": ("NotoSansCJK-Regular.ttc", "NotoSansCJK-Medium.ttc"),
}


def _font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    env_dir = os.environ.get("HARBOR_CJK_FONT_DIR", "").strip()
    dirs = ([Path(env_dir)] if env_dir else []) + _FONT_DIRS
    names = _FONT_FILES["bold" if bold else "regular"]
    for directory in dirs:
        for name in names:
            for candidate in (directory / name, directory / f"NotoSansCJKsc-{name.split('-', 1)[-1]}"):
                if candidate.is_file():
                    try:
                        return ImageFont.truetype(str(candidate), size, index=0)
                    except OSError:
                        continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _text_width(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> int:
    box = draw.textbbox((0, 0), text, font=font)
    return int(box[2] - box[0])


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9_.:+/#-]*|[\u4e00-\u9fff]|[^\u4e00-\u9fffA-Za-z0-9]", text.strip())
    lines: list[str] = []
    current = ""
    for token in tokens:
        if token == "\n":
            lines.append(current.rstrip())
            current = ""
            continue
        trial = current + token
        if _text_width(draw, trial, font) <= max_width or not current:
            current = trial
        else:
            lines.append(current.rstrip())
            current = "" if token.isspace() else token
    if current.strip():
        lines.append(current.rstrip())
    return [line for line in lines if line]


def _draw_wrapped(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.ImageFont,
    xy: tuple[int, int],
    max_width: int,
    *,
    max_lines: int,
    fill: tuple[int, int, int],
    line_height: int,
) -> int:
    lines = _wrap(draw, text, font, max_width)[:max_lines]
    x, y = xy
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += line_height
    return y


def _palette(theme: str) -> dict[str, tuple[int, int, int]]:
    if theme == "juejin":
        return {
            "bg": (14, 13, 21),
            "bg2": (24, 22, 34),
            "text": (255, 255, 255),
            "accent": (255, 142, 64),
            "accent_soft": (52, 28, 20),
            "muted": (176, 173, 184),
            "line": (255, 122, 26),
        }
    if theme == "csdn":
        return {
            "bg": (11, 27, 32),
            "bg2": (16, 45, 48),
            "text": (250, 252, 248),
            "accent": (111, 224, 177),
            "accent_soft": (20, 66, 55),
            "muted": (168, 198, 190),
            "line": (77, 199, 154),
        }
    return {
        "bg": (243, 239, 227),
        "bg2": (230, 238, 224),
        "text": (25, 38, 30),
        "accent": (22, 93, 68),
        "accent_soft": (214, 232, 218),
        "muted": (92, 112, 99),
        "line": (22, 93, 68),
    }


def generate_cover(
    title: str,
    subtitle: str,
    out_path: Path | str,
    *,
    width: int = 1200,
    height: int = 675,
    theme: str = "cnblogs",
    badge: str | None = None,
    brand: str | None = None,
) -> Path:
    """Render a clean branded article cover and return its path."""
    badge = badge or f"{identity.author()} · 技术实战"
    brand = brand or f"{identity.author()} · Harbor 发布工作台"
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    palette = _palette(theme)
    image = Image.new("RGB", (width, height), palette["bg"])
    draw = ImageDraw.Draw(image)

    # Soft gradient panel and dot grid.
    panel = Image.new("RGBA", (width, height), (*palette["bg2"], 0))
    pdraw = ImageDraw.Draw(panel)
    pdraw.ellipse([-width * 0.35, -height * 0.45, width * 0.55, height * 0.75], fill=(*palette["accent"], 42))
    panel = panel.filter(ImageFilter.GaussianBlur(100))
    image = Image.alpha_composite(image.convert("RGBA"), panel)
    draw = ImageDraw.Draw(image)
    dot_color = (*palette["text"], 18) if theme != "cnblogs" else (*palette["muted"], 26)
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for x in range(0, width, 38):
        for y in range(0, height, 38):
            odraw.ellipse([x, y, x + 2, y + 2], fill=dot_color)
    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, 10, height], fill=palette["line"])

    margin = 68
    badge_font = _font(24, bold=True)
    badge_width = _text_width(draw, badge, badge_font)
    draw.rounded_rectangle(
        [margin, 58, margin + badge_width + 40, 58 + 54],
        radius=14,
        fill=palette["accent_soft"],
        outline=palette["accent"],
        width=2,
    )
    draw.text((margin + 20, 72), badge, font=badge_font, fill=palette["accent"])

    max_width = width - margin * 2
    title_size = 76 if len(title) <= 20 else 64 if len(title) <= 32 else 54
    title_font = _font(title_size, bold=True)
    lines = _wrap(draw, title, title_font, max_width)
    if len(lines) > 3:
        title_size = 48
        title_font = _font(title_size, bold=True)
        lines = _wrap(draw, title, title_font, max_width)[:3]
    y = max(170, int(height * 0.30))
    line_height = int(title_size * 1.32)
    for index, line in enumerate(lines):
        color = palette["text"] if index < len(lines) - 1 else palette["accent"]
        draw.text((margin, y), line, font=title_font, fill=color)
        y += line_height

    if subtitle:
        sub_font = _font(27)
        _draw_wrapped(
            draw,
            subtitle,
            sub_font,
            (margin, y + 22),
            max_width - 40,
            max_lines=2,
            fill=palette["muted"],
            line_height=40,
        )

    brand_font = _font(22)
    draw.text((margin, height - 58), brand, font=brand_font, fill=palette["muted"])
    seed = hashlib.md5(title.encode("utf-8"), usedforsecurity=False).hexdigest()[:4].upper()
    code_font = _font(20, bold=True)
    code = f"NO.{seed}"
    draw.text((width - margin - _text_width(draw, code, code_font), height - 56), code, font=code_font, fill=palette["muted"])
    image.save(out, format="PNG", optimize=True)
    return out


def generate_explainer_image(
    title: str,
    items: list[str],
    out_path: Path | str,
    *,
    width: int = 1200,
    height: int = 640,
    theme: str = "cnblogs",
    footer: str | None = None,
) -> Path:
    """Render a numbered explainer/checklist image for article body use."""
    footer = footer or f"{identity.author()} · Harbor 技术实战"
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    palette = _palette(theme)
    image = Image.new("RGB", (width, height), palette["bg"])
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, width, 116], fill=palette["accent"])
    title_font = _font(42, bold=True)
    draw.text((56, 32), " ".join(title.split())[:24], font=title_font, fill=(250, 252, 248))

    cleaned = [" ".join(str(item).split()).strip() for item in items if str(item).strip()][:4]
    if not cleaned:
        cleaned = ["明确问题与场景", "给出可复制步骤", "记录验证结果与限制"]
    card_top = 154
    available = height - card_top - 80
    gap = 18
    card_h = max(84, min(114, (available - gap * (len(cleaned) - 1)) // len(cleaned)))
    for index, item in enumerate(cleaned):
        top = card_top + index * (card_h + gap)
        draw.rounded_rectangle(
            [56, top, width - 56, top + card_h],
            radius=20,
            fill=(255, 255, 255) if theme == "cnblogs" else palette["bg2"],
            outline=palette["muted"] if theme == "cnblogs" else palette["accent_soft"],
            width=2,
        )
        circle_x = 96
        circle_y = top + card_h // 2
        draw.ellipse([circle_x - 24, circle_y - 24, circle_x + 24, circle_y + 24], fill=palette["accent"])
        num_font = _font(24, bold=True)
        num = str(index + 1)
        draw.text((circle_x - _text_width(draw, num, num_font) // 2, circle_y - 17), num, font=num_font, fill=(250, 252, 248))
        item_font = _font(29, bold=True)
        _draw_wrapped(
            draw,
            item,
            item_font,
            (146, top + 20),
            width - 146 - 80,
            max_lines=2,
            fill=palette["text"],
            line_height=38,
        )
    footer_font = _font(20)
    footer_text = footer.strip()
    if len(footer_text) > 38:
        footer_text = footer_text[:37] + "…"
    draw.text((56, height - 48), footer_text, font=footer_font, fill=palette["muted"])
    image.save(out, format="PNG", optimize=True)
    return out
