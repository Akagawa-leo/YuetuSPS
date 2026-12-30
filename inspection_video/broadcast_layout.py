"""1920×1080 editorial layout. All claims, dates and measurements come from the caller."""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .contracts import VideoContractError, require

WIDTH, HEIGHT, STAGE = 1920, 1080, 874
HOST = (1246, 166, 1852, STAGE)
PORTRAIT_SIZE = (HOST[2] - HOST[0], HOST[3] - HOST[1])
LEFT, RIGHT = 74, 1198
WHITE, MUTED, MINT, AMBER = "#f5fbff", "#b5cbd7", "#64e8d9", "#ffc26f"
INK, RULE = "#082034", "#335166"


@lru_cache(maxsize=2)
def _typeface(bold):
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    name = "msyhbd.ttc" if bold else "msyh.ttc"
    weight = "Bold" if bold else "Regular"
    paths = [
        os.environ.get("YUETU_CJK_FONT", ""), fonts / name, fonts / "msyh.ttc",
        fonts / "simhei.ttf", fonts / "simsun.ttc", Path("/mnt/c/Windows/Fonts") / name,
        f"/usr/share/fonts/opentype/noto/NotoSansCJK-{weight}.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/System/Library/Fonts/PingFang.ttc",
    ]
    for path in paths:
        if Path(path).is_file():
            return str(path)
    raise VideoContractError("chinese_font_missing", "找不到中文字体，请将 YUETU_CJK_FONT 指向本地中文字体文件")


@lru_cache(maxsize=128)
def _font(size, bold):
    path = _typeface(bold)
    return ImageFont.truetype(path, size, index=2 if "NotoSansCJK-" in path else 0)


def _wrap(text, font, width):
    # Keep each measurement with its unit and break at the clause boundary
    # where possible, e.g. 可见长度 … 毫米， / 宽度 … 毫米.
    if text.count("，") == 1:
        a, b = text.split("，")
        if a and b and max(font.getlength(a+"，"), font.getlength(b)) <= width:
            return [a+"，", b]
    # Split a long ID only if it cannot fit on one line.
    lines, row = [], ""
    for token in re.findall(r"[A-Za-z0-9_+./%-]+(?: (?:平方厘米|毫米|厘米|米)[，。]?)?|.", text):
        for part in ([token] if font.getlength(token) <= width else token):
            if row and font.getlength(row + part) > width:
                if part in "。，、；：！？）】”" and len(row) > 1:
                    lines.append(row[:-1])
                    row = row[-1]
                else:
                    lines.append(row)
                    row = ""
            row += part
    return lines + [row]


def _text(draw, value, x, y, width, size, color=WHITE, *, bold=False, align="l",
          rows=1, minimum=18):
    """Center on y. Never truncate an evidence qualifier to make text fit."""
    text = " ".join(str(value if value is not None else "").split())
    if not text:
        return
    for pt in range(size, minimum - 1, -1):
        face = _font(pt, bold)
        if face.getlength(text) <= width:
            lines = [text]
        elif rows > 1 and face.getlength(text) <= width * rows:
            lines = _wrap(text, face, width)
            if len(lines) > rows:
                continue
        else:
            continue
        step = round(pt * 1.35)
        for i, line in enumerate(lines):
            dy = round((i - (len(lines) - 1) / 2) * step)
            draw.text((x, y + dy), line, font=face, fill=color, anchor=align + "m")
        return
    raise VideoContractError("broadcast_text_overflow", f"请缩短画面字段（{len(text)} 个字符）")


@lru_cache(maxsize=1)
def studio():
    """Build a quiet curved studio backdrop; the portrait patch is invariant across scenes."""
    base = Image.new("RGB", (WIDTH, STAGE), "#071a2d")
    shade = Image.radial_gradient("L").point(lambda v: min(255, round(v * 1.46))).resize((2064, 1950))
    glow = ImageOps.colorize(shade, "#1c6172", "#071a2d")
    base.paste(glow, (517, -442))
    d = ImageDraw.Draw(base, "RGBA")
    # A tunnel portal, softly lit behind the presenter.
    for r, color, stroke in [(289, (100, 232, 217, 64), 2), (307, (91, 203, 211, 42), 1),
                             (340, (91, 203, 211, 32), 1), (379, (91, 203, 211, 16), 1)]:
        x, y = 1549, 507
        d.arc((x-r, y-r, x+r, y+r), 180, 360, fill=color, width=stroke)
        for edge in (x-r, x+r):
            d.line((edge, y, edge, STAGE), fill=color, width=stroke)
    d.line((LEFT, 111, WIDTH-LEFT, 111), fill=RULE, width=2)
    # Small geometric metro mark in the masthead.
    for r in (24, 14):
        d.arc((100-r, 55-r, 100+r, 55+r), 180, 360, fill=MINT, width=4)
        for edge in (100-r+1, 100+r-1):
            d.line((edge, 55, edge, 71), fill=MINT, width=4)
    d.line((91, 80, 98, 65, 102, 65, 109, 80), fill=MINT, width=4)
    _text(d, "隧道巡检", 148, 55, 172, 36, bold=True)
    d.line((324, 38, 324, 74), fill=RULE, width=2)
    _text(d, "AI 研判简报", 354, 56, 260, 30, MUTED)
    return base


def _heading(draw, scene):
    active = {"overview": 0, "gallery": 0, "case": 1, "timeline": 1, "verdict": 2, "advice": 2}
    chapter = active[scene["kind"]]
    for i, title in enumerate(("巡检概况", "重点案例", "研判建议")):
        x = 670 + 249 * i
        if i:
            draw.line((x-73, 57, x-18, 57), fill=RULE, width=2)
        color = MINT if chapter == i else MUTED
        _text(draw, f"0{i+1}", x, 56, 40, 23, color, bold=True)
        _text(draw, title, x+47, 55, 125, 27, color, bold=(i == chapter))
        if i == chapter:
            draw.rectangle((x, 108, x+157, 113), fill=MINT)
    _text(draw, scene.get("day", ""), WIDTH-LEFT, 55, 346, 30, align="r", bold=True)
    draw.rectangle((LEFT, 157, LEFT+42, 161), fill=MINT)
    _text(draw, scene.get("kicker"), LEFT+62, 158, 1000, 25, MINT, bold=True)
    _text(draw, scene.get("title"), LEFT, 217, RIGHT-LEFT, 50, bold=True, minimum=29)
    _text(draw, scene.get("detail"), LEFT, 286, RIGHT-LEFT, 27, MUTED, rows=2)


def _stats(draw, stats):
    if not stats:
        return
    for i, item in enumerate(stats):
        width = (RIGHT-LEFT) // len(stats)
        x = LEFT + width * i
        if i:
            draw.line((x, 352, x, 502), fill=RULE, width=2)
            x += 28
        _text(draw, item["label"], x, 362, width-38, 26, MUTED)
        _text(draw, item["value"], x, 426, width-38, 66, (WHITE, MINT, AMBER, WHITE)[i % 4], bold=True)
        _text(draw, item.get("note"), x, 490, width-38, 22, MUTED, minimum=16)


def _photo(image, photo, box):
    """Display the entire referenced file, letterboxed if necessary and without enhancements."""
    x, y, right, bottom = box
    w, h = right-x, bottom-y
    canvas = Image.new("RGB", (w, h), "#0f2c40")
    path = photo.get("path")
    present = False
    if path:
        try:
            with Image.open(path) as src:
                fitted = ImageOps.contain(ImageOps.exif_transpose(src).convert("RGB"), (w, h),
                                          method=Image.Resampling.LANCZOS)
            canvas.paste(fitted, ((w-fitted.width)//2, (h-fitted.height)//2))
            present = True
        except (OSError, ValueError, Image.DecompressionBombError):
            pass
    d = ImageDraw.Draw(canvas)
    if not present:
        cx, cy = w//2, h//2-24
        d.rectangle((cx-29, cy-21, cx+29, cy+21), outline=MUTED, width=2)
        d.line((cx-24, cy+15, cx-10, cy, cx+6, cy+15, cx+23, cy-2), fill=MUTED, width=2)
        d.ellipse((cx+7, cy-14, cx+14, cy-7), fill=MUTED)
        _text(d, "本期原图不可用", cx, cy+61, w-12, 23, MUTED, align="m")
    d.rectangle((0, 0, w-1, h-1), outline=RULE)
    image.paste(canvas, (x, y))
    return present


def _photo_pair(image, photos, *, compact=False):
    d = ImageDraw.Draw(image)
    width = (RIGHT-LEFT-28) // 2
    unavailable = []
    for i, item in enumerate(photos):
        x = LEFT + i * (width+28)
        top, bottom = (541, 762) if compact else (354, 664)
        if not _photo(image, item, (x, top, x+width, bottom)):
            unavailable.append(i)
        _text(d, item.get("date"), x, bottom+32, 168, 23, MINT, bold=True)
        label = item.get("label") or ""
        long_label = _font(17, True).getlength(label) > width-175
        _text(d, label, x+width, bottom+32, width-175, 20 if long_label else 25, WHITE,
              align="r", rows=2 if long_label else 1, minimum=15, bold=True)
        _text(d, item.get("note"), x, bottom+76, width, 22, MUTED,
              rows=1 if compact else 2, minimum=16)
    return unavailable


def _points(draw, points, active, top, bottom):
    if not points:
        return
    row = min(157, (bottom-top) // len(points))
    for index, point in enumerate(points):
        y = top + index * row
        color = MINT if index == active else MUTED
        if index == active:
            draw.rectangle((LEFT, y+1, RIGHT, y+row-2), fill="#123545")
            draw.rectangle((LEFT, y+1, LEFT+5, y+row-2), fill=MINT)
        draw.line((LEFT, y, RIGHT, y), fill=RULE, width=1)
        _text(draw, f"{index+1:02}", LEFT+28, y+row//2, 76, min(38, row//2), color, bold=True)
        _text(draw, point, LEFT+120, y+row//2, RIGHT-LEFT-146, min(33, row//3), WHITE, rows=2)
    draw.line((LEFT, top+len(points)*row, RIGHT, top+len(points)*row), fill=RULE)


def _timeline(image, photos, index):
    d = ImageDraw.Draw(image)
    available = _photo(image, photos[index], (LEFT, 354, 784, 754))
    count, shown = len(photos), min(len(photos), 4)
    first = min(max(0, index-1), count-shown)
    x = 824
    # Long labels (e.g. simultaneous length and width) get two lines without
    # losing the unit, observation date or comparability note.
    text_width = RIGHT-x-40
    expanded = any(_font(17, True).getlength(p.get("label") or "") > text_width or
                   _font(16, False).getlength(p.get("note") or "") > text_width
                   for p in photos[first:first+shown])
    if expanded:
        shown = min(len(photos), 2)
        first = max(0, index-1)
    step = 400 // shown
    d.line((x, 354, x, 754), fill=RULE, width=3)
    for i in range(first, first+shown):
        entry = photos[i]
        color = MINT if i == index else MUTED
        y = 354 + (i-first)*step + step//2
        if i == index:
            extent = 96 if expanded else 49
            d.rectangle((x+19, y-extent, RIGHT, y+extent-1), fill="#123545")
        d.ellipse((x-8, y-8, x+8, y+8), fill=color, outline=INK, width=2)
        date_y, label_y, note_y = (-72, -18, 54) if expanded else (-29, 1, 32)
        rows = 2 if expanded else 1
        _text(d, entry.get("date"), x+32, y+date_y, 224, 22, color, bold=True)
        _text(d, f"{i+1} / {count}", RIGHT-10, y+date_y, 107, 19, color, align="r", minimum=15)
        _text(d, entry.get("label"), x+32, y+label_y, text_width, 24, WHITE,
              bold=True, minimum=15, rows=rows)
        _text(d, entry.get("note"), x+32, y+note_y, text_width, 20, MUTED, minimum=15, rows=rows)
    return [] if available else [index]


def _spotlight(draw, text):
    if text:
        draw.line((LEFT, 778, RIGHT, 778), fill=RULE, width=2)
        draw.rectangle((LEFT, 800, LEFT+6, 837), fill=AMBER)
        _text(draw, text, LEFT+30, 818, RIGHT-LEFT-34, 26, WHITE, rows=2)


def screen_count(scene):
    """Give every recorded state a screen, including states lacking a usable photo."""
    kind = scene["kind"]
    photos = scene.get("photos") or []
    if kind == "timeline" and photos:
        return len(photos)
    if kind in ("gallery", "case") and photos:
        return (len(photos)+1)//2
    if kind == "overview" and photos:
        return 1
    return max(1, len(scene.get("points") or []))


def draw_screen(scene, index):
    """Return background and the indices of unavailable source images on this screen."""
    image = studio().copy()
    d = ImageDraw.Draw(image)
    kind = scene["kind"]
    photos, points = scene.get("photos") or [], scene.get("points") or []
    _heading(d, scene)
    missing = []
    if kind == "overview":
        _stats(d, scene.get("stats"))
        if len(photos) >= 2:
            missing = _photo_pair(image, photos[:2], compact=True)
        elif photos:
            item = photos[0]
            if not _photo(image, item, (LEFT, 541, 600, 837)):
                missing.append(0)
            for key, y, pt in (("date", 598, 25), ("label", 672, 31), ("note", 761, 24)):
                _text(d, item.get(key), 654, y, RIGHT-666, pt, MINT if key == "date" else WHITE, rows=2)
        else:
            _points(d, points, index, 538, 841)
    elif kind in ("gallery", "case", "timeline") and photos:
        group = photos[index*2:index*2+2]
        if kind == "timeline" or len(group) == 1:
            missing = _timeline(image, photos, index if kind == "timeline" else index*2)
        else:
            missing = [index*2+i for i in _photo_pair(image, group)]
        _spotlight(d, points[0] if points else None)
    elif points:
        _points(d, points, index, 351, 842)
    else:
        _photo(image, {}, (LEFT, 354, RIGHT, 760))
    return image, missing


def lower_third(text, disclosure, number, total):
    image = Image.new("RGB", (WIDTH, HEIGHT-STAGE), "#051422")
    d = ImageDraw.Draw(image)
    d.rectangle((0, 0, WIDTH, 108), fill="#edf6f6")
    d.rectangle((0, 0, 16, 108), fill=MINT)
    _text(d, text, WIDTH//2, 52, WIDTH-160, 43, INK, align="m", bold=True, minimum=23)
    d.polygon([(0, 109), (339, 109), (312, 198), (0, 198)], fill="#12665f")
    _text(d, "小优", LEFT, 151, 95, 31, bold=True)
    _text(d, "数字巡检员", 170, 152, 143, 23)
    _text(d, disclosure, 376, 152, 1230, 24, MUTED)
    _text(d, f"{number:02}   /   {total:02}", WIDTH-LEFT, 151, 224, 26, WHITE, align="r", bold=True)
    d.rectangle((0, 198, WIDTH, 205), fill=RULE)
    return image
