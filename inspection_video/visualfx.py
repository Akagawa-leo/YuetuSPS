"""Evidence dynamics and 2D fallback animations for director shots (schema 2.0).

Every shot moves: still evidence gets brighten + push-in (Ken Burns), overlays are
burnt after motion so labels stay readable, and Unity-absent demo shots degrade to
deterministic 2D animations. Nothing here invents measurements; the center marker
is an illustration device only and is labelled as such.
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

from .contracts import VideoContractError, require

DISCLOSURE = "仿真巡检档案 · 非现场安全评估"
SIM_LABEL = "仿真示意｜非历史重现"


def _font_path():
    from .render import _font
    path = _font()
    require(path is not None, "chinese_font_missing")
    return path


def brighten_image(src: str | Path, out: str | Path, factor: float = 1.35, contrast: float = 1.08) -> Path:
    from PIL import Image, ImageEnhance
    with Image.open(src) as image:
        image = image.convert("RGB")
        image = ImageEnhance.Brightness(image).enhance(factor)
        image = ImageEnhance.Contrast(image).enhance(contrast)
        image.save(out)
    return Path(out)


def outline_overlay_image(src: str | Path, out: str | Path) -> Path:
    """Brighten + amber edge-enhancement overlay. Illustration only, not a measurement."""
    from PIL import Image, ImageEnhance, ImageFilter
    with Image.open(src) as image:
        base = ImageEnhance.Brightness(image.convert("RGB")).enhance(1.3)
        edges = base.convert("L").filter(ImageFilter.FIND_EDGES).filter(ImageFilter.MaxFilter(3))
        edges = ImageEnhance.Contrast(edges).enhance(2.2)
        amber = Image.merge("RGB", (edges, edges.point(lambda v: int(v * 0.72)), edges.point(lambda v: int(v * 0.25))))
        from PIL import ImageChops
        combined = ImageChops.screen(base, amber)
        combined.save(out)
    return Path(out)


def compare_split_image(pairs: list[tuple[str | Path, str]], out: str | Path, annotation: str | None = None) -> Path:
    """Two evidence photos side by side with day captions and an optional bottom bar.

    Layout leaves the bottom 200px clear for the burnt subtitle strip.
    """
    from PIL import Image, ImageDraw, ImageFont
    width, height = 1920, 1080
    image = Image.new("RGB", (width, height), "#101820")
    draw = ImageDraw.Draw(image)
    font_path = _font_path()
    caption_font = ImageFont.truetype(font_path, 36)
    bar_font = ImageFont.truetype(font_path, 42)
    gap, margin, top = 28, 64, 118
    panel_w = (width - margin * 2 - gap) // 2
    panel_h = 560 if annotation else 640
    for i, (path, caption) in enumerate(pairs[:2]):
        with Image.open(path) as src:
            src = src.convert("RGB")
            src.thumbnail((panel_w, panel_h))
            x = margin + i * (panel_w + gap) + (panel_w - src.width) // 2
            y = top + (panel_h - src.height) // 2
            image.paste(src, (x, y))
        box = (margin + i * (panel_w + gap), top, margin + i * (panel_w + gap) + panel_w, top + panel_h)
        draw.rectangle(box, outline="#40545c", width=3)
        tw = draw.textlength(caption, font=caption_font)
        draw.text((box[0] + (panel_w - tw) / 2, top + panel_h + 14), caption, font=caption_font, fill="#8bd6cb")
    if annotation:
        bar = (margin, top + panel_h + 76, width - margin, top + panel_h + 142)
        draw.rounded_rectangle(bar, radius=14, outline="#765a40", width=2, fill="#172630")
        tw = draw.textlength(annotation, font=bar_font)
        draw.text(((width - tw) / 2, bar[1] + 10), annotation, font=bar_font, fill="#ffc66d")
    image.save(out)
    return Path(out)


def text_card(out: str | Path, *, value: str | None = None, subtitle: str | None = None,
              lines: list[str] | None = None, title: str | None = None, statement: str | None = None) -> Path:
    """Value card / statement card / appendix card. Keeps the bottom 200px clear for subtitles."""
    from PIL import Image, ImageDraw, ImageFont
    width, height = 1920, 1080
    image = Image.new("RGB", (width, height), "#101820")
    draw = ImageDraw.Draw(image)
    font_path = _font_path()
    if title:
        font = ImageFont.truetype(font_path, 48)
        draw.text((96, 60), title, font=font, fill="#8bd6cb")
    if value:
        value_font = ImageFont.truetype(font_path, 170)
        delta = value.startswith("+") or value.startswith("-")
        fill = "#ff9d5c" if delta else "#e9f2f5"
        tw = draw.textlength(value, font=value_font)
        draw.text(((width - tw) / 2, 250 if (subtitle or statement) else 380), value, font=value_font, fill=fill)
    if statement:
        state_font = ImageFont.truetype(font_path, 62)
        wrapped = _wrap(draw, statement, state_font, width - 320)
        total = len(wrapped) * 86
        y = (height - 200 - total) // 2 - 40
        for row in wrapped:
            tw = draw.textlength(row, font=state_font)
            draw.text(((width - tw) / 2, y), row, font=state_font, fill="#e9f2f5")
            y += 86
    if subtitle:
        sub_font = ImageFont.truetype(font_path, 50)
        tw = draw.textlength(subtitle, font=sub_font)
        y = 560 if value else (170 if statement else 430)
        if value and statement:
            y = 520
        draw.text(((width - tw) / 2, y), subtitle, font=sub_font, fill="#8bd6cb")
    if lines:
        line_font = ImageFont.truetype(font_path, 34)
        y = 150 if not (value or subtitle) else 700
        for line in lines:
            wrapped = _wrap(draw, line, line_font, width - 260)
            for part in wrapped:
                if y > height - 210:
                    break
                draw.text((130, y), part, font=line_font, fill="#e9f2f5")
                y += 52
            y += 10
    image.save(out)
    return Path(out)


def _wrap(draw, text, font, max_width):
    lines, line = [], ""
    for char in text:
        if char == "\n" or draw.textlength(line + char, font=font) > max_width:
            if line:
                lines.append(line)
            line = "" if char == "\n" else char
        else:
            line += char
    if line:
        lines.append(line)
    return lines


def subtitle_overlay(text: str, highlight: list[str], out: str | Path, *, max_chars: int = 20) -> Path:
    """Transparent bottom-strip subtitle cue, ≤20 chars per line, keywords amber."""
    from PIL import Image, ImageDraw, ImageFont
    width, height = 1920, 1080
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    font_path = _font_path()
    font = ImageFont.truetype(font_path, 44)
    lines = _wrap(draw, text, font, max_chars * 46)
    strip_h = len(lines) * 62 + 34
    y0 = height - 120 - strip_h
    draw.rounded_rectangle((width // 2 - 860, y0, width // 2 + 860, y0 + strip_h), radius=12, fill=(8, 14, 18, 175))
    for row, line in enumerate(lines):
        tokens = _highlight_tokens(line, highlight)
        total = sum(draw.textlength(t, font=font) for t, _ in tokens) + 8 * (len(tokens) - 1)
        x = (width - total) / 2
        y = y0 + 18 + row * 62
        for token, hot in tokens:
            draw.text((x, y), token, font=font, fill="#ffc66d" if hot else "#f2f7f9")
            x += draw.textlength(token, font=font) + 8
    image.save(out)
    return Path(out)


def _highlight_tokens(line: str, highlight: list[str]) -> list[tuple[str, bool]]:
    if not highlight:
        return [(line, False)]
    hot = [h for h in highlight if h and h in line]
    if not hot:
        return [(line, False)]
    # Greedy leftmost-longest highlighting of the first matched keyword span set.
    spans = []
    for word in hot:
        start = 0
        while True:
            i = line.find(word, start)
            if i < 0:
                break
            spans.append((i, i + len(word)))
            start = i + len(word)
    spans.sort()
    merged = []
    for span in spans:
        if merged and span[0] <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], span[1]))
        else:
            merged.append(span)
    tokens, cursor = [], 0
    for start, end in merged:
        if start > cursor:
            tokens.append((line[cursor:start], False))
        tokens.append((line[start:end], True))
        cursor = end
    if cursor < len(line):
        tokens.append((line[cursor:], False))
    return tokens


def labels_overlay(labels: list[str], out: str | Path, *, extra: list[str] | None = None) -> Path:
    """Persistent disclosure corner + shot-specific labels, drawn over motion."""
    from PIL import Image, ImageDraw, ImageFont
    width, height = 1920, 1080
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    font_path = _font_path()
    small = ImageFont.truetype(font_path, 28)
    rows = [DISCLOSURE, *(extra or []), *labels]
    seen = []
    for row in rows:
        if row and row not in seen:
            seen.append(row)
    x, y = 40, 30
    draw.text((x, y), seen[0], font=small, fill=(255, 198, 109, 235))
    y += 44
    for row in seen[1:]:
        draw.text((x, y), row, font=small, fill=(180, 210, 216, 220))
        y += 40
    image.save(out)
    return Path(out)


def _center_marker(draw, cx, cy, size, color, width=5):
    half = size // 2
    draw.rectangle((cx - half, cy - half, cx + half, cy + half), outline=color, width=width)


def _frame_iter_2d(src: str | Path, *, variant: str, frames: int, size: tuple[int, int]):
    """Yield RGB frames (bytes) for 2D fallback animation at reduced illustration size."""
    from PIL import Image, ImageDraw, ImageEnhance
    width, height = size
    with Image.open(src) as raw:
        base = ImageEnhance.Brightness(raw.convert("RGB")).enhance(1.25)
        base.thumbnail((width, height))
        canvas = Image.new("RGB", (width, height), "#0c1114")
        canvas.paste(base, ((width - base.width) // 2, (height - base.height) // 2))
    cx, cy = width // 2, height // 2
    for f in range(frames):
        t = f / max(1, frames - 1)
        frame = canvas.copy()
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        if variant == "coverage":
            phase = 1 - abs(1 - 2 * t)
            win_w = int(width * (0.92 - 0.58 * phase))
            win_h = int(height * (0.90 - 0.56 * phase))
            odraw.rectangle((0, 0, width, height), fill=(5, 8, 10, 150))
            odraw.rectangle((cx - win_w // 2, cy - win_h // 2, cx + win_w // 2, cy + win_h // 2), fill=(0, 0, 0, 0))
            frame = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
            draw = ImageDraw.Draw(frame)
            draw.rectangle((cx - win_w // 2, cy - win_h // 2, cx + win_w // 2, cy + win_h // 2), outline=(255, 198, 109), width=4)
            _center_marker(draw, cx, cy, 34, (255, 157, 92), 4)
        else:
            if variant == "static":
                frame = ImageEnhance.Brightness(frame).enhance(1.0 + 0.05 * math.sin(t * math.pi))
            draw = ImageDraw.Draw(frame, "RGBA")
            if variant == "load":
                pulse = int(120 + 100 * math.sin(t * math.pi))
                _center_marker(draw, cx, cy, 52, (255, 90, 60, pulse), 8)
                _center_marker(draw, cx, cy, 88, (255, 90, 60, max(40, pulse - 60)), 5)
            elif variant == "reshoot":
                block = (int(width * 0.66), int(height * 0.16), int(width * 0.94), int(height * 0.46))
                draw.rectangle(block, fill=(120, 130, 140, 110), outline=(200, 210, 220, 200), width=3)
                steps = 14
                lit = int(steps * t) + 1
                for i in range(lit):
                    px = int(width * 0.12 + (block[0] - width * 0.12) * (i / (steps - 1)))
                    py = int(height * 0.82 - (height * 0.82 - (block[3] + 30)) * (i / (steps - 1)))
                    draw.ellipse((px - 7, py - 7, px + 7, py + 7), fill=(255, 198, 109, 220))
            elif variant != "coverage":
                _center_marker(draw, cx, cy, 40, (139, 214, 203, 200), 4)
        yield frame.convert("RGB").tobytes()


def render_2d_animation(ffmpeg: str, src: str | Path, out_mp4: str | Path, *, variant: str, duration: float,
                        fps: int, width: int, height: int, src_size: tuple[int, int] = (960, 540)) -> Path:
    """Pipe generated illustration frames straight into ffmpeg (no PNG round-trip)."""
    import subprocess
    from .render import windows_path, require
    arg = windows_path if str(ffmpeg).lower().endswith(".exe") else lambda p: str(Path(p).resolve())
    frames = max(2, round(duration * fps))
    w, h = src_size
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-r", str(fps), "-i", "pipe:0", "-vf", f"scale={width}:{height}:flags=bicubic,format=yuv420p",
           "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(fps), arg(out_mp4)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for chunk in _frame_iter_2d(src, variant=variant, frames=frames, size=src_size):
            proc.stdin.write(chunk)
    finally:
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", "replace")
        code = proc.wait()
    require(code == 0, "ffmpeg_failed", stderr[-800:])
    return Path(out_mp4)


def push_in_clip(ffmpeg: str, src_png: str | Path, out_mp4: str | Path, *, duration: float, fps: int,
                 width: int, height: int, zoom_from: float = 1.0, zoom_to: float = 1.08) -> Path:
    """Ken Burns push-in on a still; labels are burnt later so they do not zoom."""
    from .render import _run, windows_path
    frames = max(1, round(duration * fps))
    arg = windows_path if str(ffmpeg).lower().endswith(".exe") else lambda p: str(Path(p).resolve())
    growth = zoom_to - zoom_from
    zoom = f"{zoom_from:.4f}+{growth:.4f}*on/{frames}"
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-loop", "1", "-framerate", str(fps), "-i", arg(src_png),
          "-vf", f"zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={width}x{height}:fps={fps},format=yuv420p",
          "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", arg(out_mp4)])
    return Path(out_mp4)
