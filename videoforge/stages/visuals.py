"""Stage 3: scene cards + thumbnail rendering (Pillow).

v1 visuals are palette-consistent typographic cards; the ImageProvider seam
(stock photos, AI images) replaces the same image_path slot in M2.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080

# dark gradient pairs + accent — keeps white captions readable
PALETTES = [
    ((13, 17, 23), (32, 58, 67), (94, 234, 212)),    # navy -> teal, mint
    ((24, 18, 43), (77, 30, 82), (240, 171, 252)),   # ink -> plum, orchid
    ((12, 22, 16), (30, 70, 52), (163, 230, 53)),    # pine -> moss, lime
    ((28, 17, 10), (105, 58, 20), (251, 191, 36)),   # espresso -> amber, gold
    ((15, 15, 19), (55, 60, 74), (125, 211, 252)),   # graphite -> slate, sky
]

FONT_BOLD = [
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/impact.ttf",
]
FONT_REG = [
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
]


def pick_palette(seed_text: str):
    h = int(hashlib.sha256(seed_text.encode("utf-8")).hexdigest(), 16)
    return PALETTES[h % len(PALETTES)]


def _font(candidates, size):
    for c in candidates:
        try:
            return ImageFont.truetype(c, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _gradient(size, top, bottom):
    w, h = size
    strip = Image.new("RGB", (1, h))
    px = strip.load()
    for y in range(h):
        t = y / max(h - 1, 1)
        px[0, y] = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return strip.resize((w, h))


def _wrap(draw, text, font, max_width):
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= max_width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _fitted_text(draw, text, candidates, max_width, max_height, start_size):
    size = start_size
    while size > 24:
        font = _font(candidates, size)
        lines = _wrap(draw, text, font, max_width)
        line_h = round(size * 1.18)
        if (len(lines) * line_h <= max_height
                and all(draw.textlength(ln, font=font) <= max_width for ln in lines)):
            return font, lines, line_h
        size -= 6
    font = _font(candidates, 24)
    return font, _wrap(draw, text, font, max_width), 30


def render_scene_card(title, visual_hint, index, total, palette, out_path: Path):
    top, bottom, accent = palette
    img = _gradient((W, H), top, bottom).convert("RGBA")

    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    r = 620
    gd.ellipse((W - r - 140, -r // 2, W + r - 140, H - r // 3), fill=(*accent, 26))
    img = Image.alpha_composite(img, glow)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)

    chip_font = _font(FONT_BOLD, 34)
    chip_text = f"PART {index} / {total}"
    tw = d.textlength(chip_text, font=chip_font)
    d.rounded_rectangle((96, 88, 96 + tw + 56, 152), radius=32, fill=(*accent, 46))
    d.text((96 + 28, 96), chip_text, font=chip_font, fill=(*accent, 255))

    font, lines, line_h = _fitted_text(d, title.upper(), FONT_BOLD,
                                       max_width=W - 380, max_height=460, start_size=118)
    y = H // 2 - (len(lines) * line_h) // 2 - 40
    for line in lines:
        d.text((104, y + 4), line, font=font, fill=(0, 0, 0, 140))
        d.text((100, y), line, font=font, fill=(245, 246, 250, 255))
        y += line_h

    if visual_hint:
        sub_font = _font(FONT_REG, 40)
        for line in _wrap(d, visual_hint, sub_font, W - 420)[:2]:
            d.text((104, y + 18), line, font=sub_font, fill=(226, 229, 235, 210))
            y += 52

    d.rectangle((100, H - 170, 100 + 260, H - 158), fill=(*accent, 255))

    Image.alpha_composite(img, overlay).convert("RGB").save(out_path, "PNG")


def render_thumbnail(text, palette, out_path: Path):
    tw_, th_ = 1280, 720
    top, bottom, accent = palette
    img = _gradient((tw_, th_), top, bottom).convert("RGBA")

    glow = Image.new("RGBA", (tw_, th_), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((tw_ - 560, -220, tw_ + 240, 600), fill=(*accent, 34))
    img = Image.alpha_composite(img, glow)

    overlay = Image.new("RGBA", (tw_, th_), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    font, lines, line_h = _fitted_text(d, text.upper(), FONT_BOLD,
                                       max_width=tw_ - 170, max_height=460, start_size=150)
    y = th_ // 2 - (len(lines) * line_h) // 2
    for line in lines:
        d.text((86, y), line, font=font, fill=(250, 250, 252, 255),
               stroke_width=8, stroke_fill=(8, 8, 10, 255))
        y += line_h
    d.rectangle((86, th_ - 120, 86 + 220, th_ - 106), fill=(*accent, 255))

    Image.alpha_composite(img, overlay).convert("RGB").save(out_path, "PNG")


def run(project, ctx) -> None:
    img_dir = ctx.project_dir / "images"
    img_dir.mkdir(exist_ok=True)
    palette = pick_palette(project.brief.topic)
    total = len(project.scenes)
    for scene in project.scenes:
        out = img_dir / f"scene_{scene.id:02d}.png"
        render_scene_card(scene.title, scene.visual, scene.id, total, palette, out)
        scene.image_path = out.relative_to(ctx.project_dir).as_posix()
    ctx.log(f"visuals: rendered {total} scene cards (1920x1080)")
