"""Small FFmpeg compositor for a source-locked, reviewable V1 deliverable.

The static-image path is intentionally conservative: still frames and text are
legal alternatives when no eligible moving footage exists. Video source ranges
are clipped, never extended. This is not a full NarratoAI UI deployment.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .contracts import SOURCE_LABELS, VideoContractError, atomic_json, file_sha256, require


def windows_path(path: str | Path) -> str:
    path = str(Path(path).resolve())
    if path.startswith("/mnt/") and len(path) > 6:
        return path[5].upper() + ":\\" + path[7:].replace("/", "\\")
    return path


def tools(ffmpeg: str | None = None, ffprobe: str | None = None) -> tuple[str, str]:
    local = Path(__file__).resolve().parents[1] / "LocalData" / "VideoBin"
    ffmpeg = ffmpeg or os.environ.get("YUETU_FFMPEG") or shutil.which("ffmpeg") or str(local / "ffmpeg.exe")
    ffprobe = ffprobe or os.environ.get("YUETU_FFPROBE") or shutil.which("ffprobe") or str(local / "ffprobe.exe")
    return ffmpeg, ffprobe


def _font():
    paths = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/mnt/c/Windows/Fonts/msyh.ttc", "/mnt/c/Windows/Fonts/simsun.ttc"]
    return next((p for p in paths if Path(p).is_file()), None)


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


def _report_card(draw, segment, font_path, width, height):
    from PIL import ImageFont
    card = segment["report_card"]
    scale = min(width / 1920, height / 1080)
    def px(n):
        return max(1, round(n * scale))
    def font(n):
        return ImageFont.truetype(font_path, px(n))
    left, right = px(56), width - px(56)
    draw.text((left, px(36)), "总体分析" if card["section"] == "overall" else "未来风险 · 条件分析", font=font(46), fill="#8bd6cb")
    if card["section"] == "risk":
        draw.text((left, px(106)), card["title"], font=font(35), fill="white")
    y = px(180)
    marks = []
    rows = card["rows"]
    for i, (label, text) in enumerate(rows):
        normal = font(32)
        lines = _wrap(draw, text, normal, right - left - px(60))
        row_h = px(78) + len(lines) * px(40)
        require(y + row_h <= height - px(140), "report_card_overflow", segment["segment_id"])
        draw.rounded_rectangle((left, y, right, y + row_h), radius=px(14), outline="#40545c", width=px(2), fill="#172630")
        draw.text((left + px(25), y + px(12)), label, font=font(26), fill="#8bd6cb")
        for j, line in enumerate(lines):
            draw.text((left + px(25), y + px(48) + j * px(40)), line, font=normal, fill="white")
        if card["section"] == "risk" and i in (0, len(rows) - 1):
            marks.append((left, y, right - left, row_h, .08 if i == 0 else .66, .28 if i == 0 else .89))
        elif card["section"] == "overall" and i == len(rows) - 1:
            marks.append((left, y, right - left, row_h, .54, .84))
        y += row_h + px(12)
    boundary = segment.get("report_boundary", "")
    boundary_lines = _wrap(draw, boundary, font(24), right - left)[:2]
    draw.multiline_text((left, height - px(94)), "\n".join(boundary_lines), font=font(24), fill="#ffc66d", spacing=px(6))
    return marks


def _card(path: Path, segment: dict, shots: list[dict], width: int, height: int, *, motion_panel=False, avatar_active=False):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise VideoContractError("pillow_required", "文字降级画面需要 Pillow") from exc
    font_path = _font()
    require(font_path is not None, "chinese_font_missing")
    image = Image.new("RGB", (width, height), "#101820")
    draw = ImageDraw.Draw(image)
    if segment.get("report_card"):
        marks = _report_card(draw, segment, font_path, width, height)
        image.save(path)
        return marks
    title = ImageFont.truetype(font_path, 42)
    normal = ImageFont.truetype(font_path, 32)
    small = ImageFont.truetype(font_path, 25)
    draw.text((56, 35), "隧道巡检 · 证据简报", font=title, fill="#e9f2f5")
    speech_note = "无声讲解占位" if segment.get("audio_mode") == "silent-no-narration" else "离线语音"
    speaker = "小优数字人 · 同一音轨" if avatar_active else "数字人未接入 · " + speech_note
    draw.text((width - 660, 48), speaker, font=small, fill="#ffc66d")
    content_bottom = height - 310
    if shots and shots[0].get("file_path"):
        gap = 24
        count = 2 if motion_panel else min(2, len(shots))
        panel_width = (width - 112 - gap * (count - 1)) // count
        for i, shot in enumerate(shots[:1 if motion_panel else 2]):
            with Image.open(shot["file_path"]) as src:
                src = src.convert("RGB")
                src.thumbnail((panel_width, content_bottom - 155))
                x = 56 + i * (panel_width + gap) + (panel_width - src.width) // 2
                y = 115 + (content_bottom - 155 - src.height) // 2
                image.paste(src, (x, y))
            caption = " · ".join(x for x in (shot.get("sim_time"), shot["source_label"]) if x)
            draw.text((56 + i * (panel_width + gap), content_bottom - 35), caption, font=small, fill="#8bd6cb")
    else:
        draw.rectangle((56, 125, width - 56, content_bottom), outline="#40545c", width=3)
        draw.text((100, 240), "暂无合格动态素材\n显示原始结论与证据缺口", font=title, fill="#b4c6cc", spacing=28)
    if motion_panel:
        draw.text((width//2 + 12, content_bottom - 35), 'Unity 示意演示 · 非历史重现 / 非测量证据', font=small, fill='#ffc66d')
    labels = " · ".join(dict.fromkeys(segment.get("on_screen_labels", [])))
    lines = _wrap(draw, labels, small, width - 112)[:2]
    draw.multiline_text((56, height - 295), "\n".join(lines), font=small, fill="#ffc66d", spacing=9)
    detail = segment.get("detail_highlight")
    lines = _wrap(draw, detail or segment["narration"], normal, width - 144)
    marks = []
    if detail:
        require(len(lines) <= 3, "comparison_card_overflow", segment["segment_id"])
        box = (52, height - 202, width - 104, 24 + len(lines) * 47, .25, .56)
        marks.append(box)
        draw.rounded_rectangle((box[0], box[1], box[0]+box[2], box[1]+box[3]), radius=10, outline="#765a40", width=2)
    draw.multiline_text((68, height - 190), "\n".join(lines[:3]), font=normal, fill="white", spacing=15)
    image.save(path)
    return marks


def _run(command: list[str], timeout: int = 300):
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    require(result.returncode == 0, "ffmpeg_failed", result.stderr[-1800:])


def render(timeline: dict, output_dir: str | Path, *, ffmpeg: str | None = None, ffprobe: str | None = None,
           width: int = 1920, height: int = 1080, fps: int = 30, avatar_renderer=None) -> dict:
    if timeline.get("schema_version") == "2.0":
        return render_v2(timeline, output_dir, ffmpeg=ffmpeg, ffprobe=ffprobe, width=width, height=height, fps=fps, avatar_renderer=avatar_renderer)
    import math
    require(width % 2 == 0 and height % 2 == 0 and fps > 0, "invalid_render_settings")
    require(avatar_renderer is None or (width == 1920 and height == 1080), "avatar_layout_requires_1920x1080", f"{width}x{height}")
    ffmpeg, ffprobe = tools(ffmpeg, ffprobe)
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = out / "work"
    work.mkdir(exist_ok=True)
    clips, audio, trace, avatar_records = [], [], [], []
    arg = windows_path if str(ffmpeg).lower().endswith('.exe') else lambda p: str(Path(p).resolve())
    cursor = 0.0
    for segment in timeline["segments"]:
        sid = segment["segment_id"]
        source_duration = segment["actual_duration_seconds"]
        frames = None
        if avatar_renderer is not None:
            require(segment.get("audio_path"), "avatar_requires_narration_wav", sid)
            frames = max(1, math.ceil(source_duration * fps - 1e-7))
            duration = frames / fps
        else:
            duration = source_duration
        card = work / f"{sid}.png"
        stills = [s for s in segment['selected_shots'] if not s.get('motion')]
        movies = [s for s in segment['selected_shots'] if s.get('motion')]
        require(len(movies) <= 1, 'multiple_motion_shots_unsupported')
        for shot in stills:
            if shot.get('file_path'):
                require(file_sha256(shot['file_path']) == shot['hash'], 'media_hash_mismatch')
        marks = _card(card, segment, stills, width, height, motion_panel=bool(movies), avatar_active=avatar_renderer is not None)
        filters = ''.join(f",drawbox=x={x}:y={y}:w={w}:h={h}:t=4:color=0xffc166:enable='gte(t,{start*duration:.3f})*lt(t,{end*duration:.3f})'"
                          for x, y, w, h, start, end in marks)
        clip = work / f"{sid}.mp4"
        command = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-loop', '1', '-framerate', str(fps), '-i', arg(card)]
        if movies:
            motion = movies[0]
            require(motion['source_kind'] == 'unity_illustration', 'unsupported_motion_source')
            require(file_sha256(motion['file_path']) == motion['hash'], 'media_hash_mismatch')
            start, end = motion['source_range_seconds']
            play = min(end-start, duration/2)
            offset = duration-play
            require(start >= 0 and play >= 1 and end <= motion['duration_seconds'] + .001, 'invalid_motion_bounds')
            w, h = ((width-136)//4)*2, ((height-490)//2)*2
            command += ['-ss',str(start),'-t',f'{play:.6f}','-i',arg(motion['file_path']), '-filter_complex_threads','1','-filter_complex',
                        f"[1:v]trim=duration={play:.6f},setpts=PTS-STARTPTS+{offset:.6f}/TB,scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black[shot];[0:v][shot]overlay={width//2+12}:115:eof_action=pass:repeatlast=0:enable='gte(t,{offset:.6f})',format=yuv420p[v]",'-map','[v]']
            motion['rendered_source_range_seconds'] = [start,start+play]
            motion['output_range_seconds'] = [cursor+offset,cursor+duration]
        else:
            command += ['-vf','format=yuv420p' + filters]
        _run(command + ['-an','-t',f'{duration:.6f}','-c:v','libx264','-preset','fast','-r',str(fps),arg(clip)])
        if segment.get("audio_path"):
            wav = work / f"{sid}-audio.wav"
            wav_command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", arg(segment["audio_path"])]
            if avatar_renderer is not None:
                wav_command += ["-af", "apad"]
            _run(wav_command + ["-t", f"{duration:.6f}", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", arg(wav)])
        else:
            wav = work / f"{sid}-audio.wav"
            _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{duration:.6f}", arg(wav)])
        audio.append(wav)
        avatar_record = None
        if avatar_renderer is not None:
            avatar_dir = work / f"{sid}-avatar"
            avatar_record = avatar_renderer.render(wav, avatar_dir, fps=fps, frames=frames, duration=duration)
            avatar_records.append({"segment_id": sid, **{k: avatar_record[k] for k in ("renderer", "frames", "fps", "duration_seconds", "width", "height", "wav_sha256", "frame_sequence_sha256", "is_mock", "record_path")}})
            composed = work / f"{sid}-avatar-scene.mp4"
            _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", arg(clip),
                  "-framerate", str(fps), "-start_number", str(avatar_record["frame_start_number"]), "-i", arg(avatar_record["frame_pattern"]),
                  "-filter_complex_threads", "1", "-filter_complex",
                  "[0:v]scale=1536:864,pad=1920:1080:24:108:color=0x101820[card];[1:v]format=rgba,setpts=PTS-STARTPTS[av];[card][av]overlay=x=1586:y=250:format=auto:eof_action=endall,format=yuv420p[v]",
                  "-map", "[v]", "-an", "-frames:v", str(frames), "-c:v", "libx264", "-preset", "fast", "-r", str(fps), arg(composed)])
            clips.append(composed)
        else:
            clips.append(clip)
        trace.append({"segment_id": sid, "claim_ids": segment["claim_ids"], "output_range_seconds": [cursor, cursor + duration],
                      "sources": [{"asset_id": s["asset_id"], "hash": s["hash"], "source_kind": s["source_kind"], "source_label": s["source_label"], "source_range_seconds": s.get("rendered_source_range_seconds", s["source_range_seconds"]), "output_range_seconds": s.get("output_range_seconds")} for s in segment["selected_shots"]],
                      "avatar": ({k: avatar_record[k] for k in ("renderer", "frames", "wav_sha256", "frame_sequence_sha256", "is_mock")} if avatar_record else None)})
        cursor += duration
    concat = work / "concat.txt"
    concat.write_text("".join(f"file '{arg(p)}'\n" for p in clips), encoding="utf-8")
    video = work / "picture.mp4"
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", arg(concat), "-c", "copy", arg(video)])
    audio_list = work / "audio.txt"
    audio_list.write_text("".join(f"file '{arg(p)}'\n" for p in audio), encoding="utf-8")
    sound = work / "narration.wav"
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", arg(audio_list), "-c:a", "pcm_s16le", arg(sound)])
    final = out / "inspection_report.mp4"
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", arg(video), "-i", arg(sound), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", arg(final)])
    result = {"video": str(final), "video_sha256": file_sha256(final), "duration_seconds": cursor, "resolution": [width, height], "fps": fps,
              "avatar_status": "connected_local_alpha" if avatar_renderer is not None else "not_connected",
              "avatar_renderer_config": getattr(avatar_renderer, "config_path", None), "avatar_segments": avatar_records,
              "narration_wav_sha256": file_sha256(sound), "audio_mode": sorted({s["audio_mode"] for s in timeline["segments"]}),
              "source_policy": "source_locked_no_fallback", "segments": trace}
    atomic_json(out / "evidence_manifest.json", result)
    return result


# ---------- Director v2: shot-level rendering (storyboard schema 2.0) ----------

def _compose_avatar_scene(ffmpeg: str, clip: Path, avatar_record: dict, out_path: Path, fps: int, frames: int) -> None:
    arg = windows_path if str(ffmpeg).lower().endswith('.exe') else lambda p: str(Path(p).resolve())
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", arg(clip),
          "-framerate", str(fps), "-start_number", str(avatar_record["frame_start_number"]), "-i", arg(avatar_record["frame_pattern"]),
          "-filter_complex_threads", "1", "-filter_complex",
          "[0:v]scale=1536:864,pad=1920:1080:24:108:color=0x101820[card];[1:v]format=rgba,setpts=PTS-STARTPTS[av];[card][av]overlay=x=1586:y=250:format=auto:eof_action=endall,format=yuv420p[v]",
          "-map", "[v]", "-an", "-frames:v", str(frames), "-c:v", "libx264", "-preset", "fast", "-r", str(fps), arg(out_path)])


def _shot_base(shot: dict, segment: dict, work: Path, ffmpeg: str, fps: int, width: int, height: int) -> Path:
    """Build the moving base visual for one director shot."""
    from . import visualfx
    shot_id = shot["shot_id"]
    duration = shot["duration_seconds"]
    frames = max(1, round(duration * fps))
    visual = shot["visual_type"]
    sources = shot.get("sources", [])
    for source in sources:
        require(file_sha256(source["file_path"]) == source["hash"], 'media_hash_mismatch', shot_id)
    temp = work / shot_id
    temp.mkdir(parents=True, exist_ok=True)

    def push(png: Path, z0: float, z1: float) -> Path:
        return visualfx.push_in_clip(ffmpeg, png, temp / "base.mp4", duration=duration, fps=fps,
                                     width=width, height=height, zoom_from=z0, zoom_to=z1)

    if visual == "evidence_full":
        require(sources, 'evidence_required', shot_id)
        png = visualfx.brighten_image(sources[0]["file_path"], temp / "full.png")
        return push(png, 1.0, 1.08)
    if visual == "evidence_zoom":
        require(sources, 'evidence_required', shot_id)
        from PIL import Image
        bright = visualfx.brighten_image(sources[0]["file_path"], temp / "bright.png")
        with Image.open(bright) as image:
            w, h = image.size
            crop = image.crop((int(w * 0.19), int(h * 0.19), int(w * 0.81), int(h * 0.81)))
            crop.save(temp / "zoom.png")
        return push(temp / "zoom.png", 1.0, 1.18)
    if visual == "outline_overlay":
        require(sources, 'evidence_required', shot_id)
        png = visualfx.outline_overlay_image(sources[0]["file_path"], temp / "outline.png")
        return push(png, 1.02, 1.10)
    if visual == "compare_split":
        require(len(sources) >= 2, 'evidence_required', shot_id)
        captions = [f"第一次巡检 · {sources[0].get('sim_time')}", f"第二次巡检 · {sources[1].get('sim_time')}"]
        annotation = (shot.get("on_screen_value") or {}).get("text") or next((l for l in shot.get("labels", []) if "不可比" in l), None)
        png = visualfx.compare_split_image([(sources[0]["file_path"], captions[0]), (sources[1]["file_path"], captions[1])],
                                           temp / "split.png", annotation=annotation)
        return push(png, 1.0, 1.06)
    if visual == "text_conclusion":
        if segment.get("chapter") == "appendix":
            png = visualfx.text_card(temp / "card.png", title="片尾附录 · 分析边界与待补清单", lines=list(segment.get("appendix_rows", [])))
        else:
            value = (shot.get("on_screen_value") or {}).get("text")
            label = (shot.get("subtitle") or {}).get("text") or None
            statement = None
            if value is None:
                statement = shot["narration_sentences"][0]["text"]
                if label == statement:
                    label = None
            png = visualfx.text_card(temp / "card.png", value=value, subtitle=label, statement=statement)
        return push(png, 1.0, 1.04)
    if visual == "unity_demo":
        unity = shot.get("unity_asset")
        if unity is not None:
            require(file_sha256(unity["file_path"]) == unity["hash"], 'media_hash_mismatch', shot_id)
            arg = windows_path if str(ffmpeg).lower().endswith('.exe') else lambda p: str(Path(p).resolve())
            out = temp / "base.mp4"
            _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-stream_loop", "-1", "-i", arg(unity["file_path"]),
                  "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,format=yuv420p",
                  "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", arg(out)])
            return out
        count = visualfx.render_2d_animation(ffmpeg, sources[0]["file_path"] if sources else _fallback_canvas(temp),
                                             temp / "base.mp4", variant="coverage", duration=duration, fps=fps,
                                             width=width, height=height)
        return count
    if visual == "scenario_demo":
        require(sources, 'evidence_required', shot_id)
        variant = shot.get("scenario") or "static"
        return visualfx.render_2d_animation(ffmpeg, sources[0]["file_path"], temp / "base.mp4", variant=variant,
                                            duration=duration, fps=fps, width=width, height=height)
    raise VideoContractError("invalid_visual_type", visual)


def _fallback_canvas(work: Path) -> str:
    from PIL import Image
    path = work / "fallback.png"
    if not path.is_file():
        Image.new("RGB", (960, 540), (24, 30, 34)).save(path)
    return str(path)


def render_v2(timeline: dict, output_dir: str | Path, *, ffmpeg: str | None = None, ffprobe: str | None = None,
              width: int = 1920, height: int = 1080, fps: int = 30, avatar_renderer=None) -> dict:
    """Shot-level renderer: every shot moves, labels/subtitles burn over motion."""
    import math
    from . import visualfx
    require(width % 2 == 0 and height % 2 == 0 and fps > 0, "invalid_render_settings")
    require(avatar_renderer is None or (width == 1920 and height == 1080), "avatar_layout_requires_1920x1080", f"{width}x{height}")
    ffmpeg, ffprobe = tools(ffmpeg, ffprobe)
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    work = out / "work"
    work.mkdir(exist_ok=True)
    clips, audio, trace, avatar_records = [], [], [], []
    shot_count = 0
    text_seconds = 0.0
    arg = windows_path if str(ffmpeg).lower().endswith('.exe') else lambda p: str(Path(p).resolve())
    cursor = 0.0
    for segment in timeline["segments"]:
        sid = segment["segment_id"]
        seg_source_duration = segment["actual_duration_seconds"]
        shot_clips = []
        for shot in segment["shots"]:
            shot_id = shot["shot_id"]
            shot_count += 1
            duration = shot["duration_seconds"]
            frames = max(1, round(duration * fps))
            if shot["visual_type"] == "text_conclusion":
                text_seconds += duration
            base = _shot_base(shot, segment, work, ffmpeg, fps, width, height)
            overlays = []
            demo = shot["visual_type"] in {"unity_demo", "scenario_demo"}
            labels_png = work / f"{shot_id}-labels.png"
            visualfx.labels_overlay(shot.get("labels", []), labels_png, extra=[visualfx.SIM_LABEL] if demo else None)
            overlays.append((labels_png, 0.0, duration))
            for cue in shot.get("subtitles", []):
                relative_start = max(0.0, cue["start_seconds"] - shot["start_seconds"])
                relative_end = min(duration, max(relative_start + 0.2, cue["end_seconds"] - shot["start_seconds"]))
                cue_png = work / f"{shot_id}-cue-{int(relative_start * 1000)}-{int(relative_end * 1000)}.png"
                visualfx.subtitle_overlay(cue["text"], cue.get("highlight", []), cue_png)
                overlays.append((cue_png, relative_start, relative_end))
            command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", arg(base)]
            for png, _, _ in overlays:
                command += ["-i", arg(png)]
            chain_parts, last = [], "[0:v]"
            for i, (_, start, end) in enumerate(overlays, start=1):
                out_label = "[vout]" if i == len(overlays) else f"[v{i}]"
                chain_parts.append(f"{last}[{i}:v]overlay=0:0:enable='between(t,{start:.3f},{end:.3f})'{out_label}")
                last = out_label
            chain = ";".join(chain_parts)
            command += ["-filter_complex_threads", "1", "-filter_complex", chain, "-map", "[vout]",
                        "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(fps), arg(work / f"{shot_id}.mp4")]
            _run(command)
            shot_clips.append(work / f"{shot_id}.mp4")
        seg_clip = work / f"{sid}-shots.mp4"
        seg_list = work / f"{sid}-shots.txt"
        seg_list.write_text("".join(f"file '{arg(p)}'\n" for p in shot_clips), encoding="utf-8")
        _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", arg(seg_list), "-c", "copy", arg(seg_clip)])
        frames = None
        if avatar_renderer is not None:
            require(segment.get("audio_path"), "avatar_requires_narration_wav", sid)
            frames = max(1, math.ceil(seg_source_duration * fps - 1e-7))
        if segment.get("audio_path"):
            wav = work / f"{sid}-audio.wav"
            wav_command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", arg(segment["audio_path"])]
            if avatar_renderer is not None:
                wav_command += ["-af", "apad"]
            _run(wav_command + ["-t", f"{seg_source_duration:.6f}", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", arg(wav)])
        else:
            wav = work / f"{sid}-audio.wav"
            _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{seg_source_duration:.6f}", arg(wav)])
        audio.append(wav)
        avatar_record = None
        if avatar_renderer is not None:
            avatar_dir = work / f"{sid}-avatar"
            avatar_record = avatar_renderer.render(wav, avatar_dir, fps=fps, frames=frames, duration=frames / fps)
            avatar_records.append({"segment_id": sid, **{k: avatar_record[k] for k in ("renderer", "frames", "fps", "duration_seconds", "width", "height", "wav_sha256", "frame_sequence_sha256", "is_mock", "record_path")}})
            composed = work / f"{sid}-avatar-scene.mp4"
            _compose_avatar_scene(ffmpeg, seg_clip, avatar_record, composed, fps, frames)
            clips.append(composed)
        else:
            clips.append(seg_clip)
        trace.append({"segment_id": sid, "chapter": segment.get("chapter"), "claim_ids": segment["claim_ids"],
                      "output_range_seconds": [cursor, cursor + seg_source_duration],
                      "shots": [{"shot_id": s["shot_id"], "visual_type": s["visual_type"], "fallback": s.get("fallback"),
                                 "output_range_seconds": [cursor + s["start_seconds"] - segment["start_seconds"], cursor + s["start_seconds"] - segment["start_seconds"] + s["duration_seconds"]],
                                 "sources": [{"asset_id": x["asset_id"], "hash": x["hash"], "source_kind": x["source_kind"], "source_label": x["source_label"]} for x in s.get("sources", [])]} for s in segment["shots"]]})
        cursor += seg_source_duration
    concat = work / "concat.txt"
    concat.write_text("".join(f"file '{arg(p)}'\n" for p in clips), encoding="utf-8")
    video = work / "picture.mp4"
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", arg(concat), "-c", "copy", arg(video)])
    audio_list = work / "audio.txt"
    audio_list.write_text("".join(f"file '{arg(p)}'\n" for p in audio), encoding="utf-8")
    sound = work / "narration.wav"
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", arg(audio_list), "-c:a", "pcm_s16le", arg(sound)])
    final = out / "inspection_report.mp4"
    _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", arg(video), "-i", arg(sound), "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", arg(final)])
    require(cursor <= 95.0, "runtime_over_budget", f"{cursor:.1f}s > 95s (target 72-90s)")
    result = {"video": str(final), "video_sha256": file_sha256(final), "duration_seconds": cursor, "resolution": [width, height], "fps": fps,
              "schema_version": "2.0", "shots_total": shot_count, "text_only_seconds": round(text_seconds, 3),
              "avatar_status": "connected_local_alpha" if avatar_renderer is not None else "not_connected",
              "avatar_renderer_config": getattr(avatar_renderer, "config_path", None), "avatar_segments": avatar_records,
              "narration_wav_sha256": file_sha256(sound), "audio_mode": sorted({s["audio_mode"] for s in timeline["segments"]}),
              "source_policy": "source_locked_no_fallback", "segments": trace}
    atomic_json(out / "evidence_manifest.json", result)
    return result
