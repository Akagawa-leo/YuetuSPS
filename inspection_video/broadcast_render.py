"""Render a narrated patrol programme using its exact PCM master and a single video clock."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import wave

import numpy as np
from PIL import Image

from .broadcast_layout import HOST, PORTRAIT_SIZE, WIDTH, draw_screen, lower_third, screen_count, studio
from .contracts import VideoContractError, file_sha256, require
from .render import tools

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DISCLOSURE = "仿真巡检档案 · 非现场安全评估"


def _encoder():
    ffmpeg, _ = tools()
    if Path(ffmpeg).is_file() or shutil.which(ffmpeg):
        return ffmpeg
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
        return get_ffmpeg_exe()
    except (ImportError, RuntimeError) as exc:
        raise VideoContractError("ffmpeg_missing", "请安装 FFmpeg 或 imageio-ffmpeg") from exc


def _fallback(wav, frames, fps, folder, warning):
    """The shipped patrol portrait still lip-syncs if the offline browser is absent."""
    atlas = ROOT / "tools/avatar/runtime/xiaoyou-patrol.png"
    require(atlas.is_file(), "patrol_portrait_missing")
    width, height = PORTRAIT_SIZE
    folder.mkdir()
    with Image.open(atlas) as sheet:
        require(sheet.size == (1280, 640), "invalid_patrol_portrait")
        for key in range(8):
            x, y = key % 4 * 320, key // 4 * 320
            cell = sheet.crop((x, y, x+320, y+320)).convert("RGBA")
            offset = (height-width)//2
            cell = cell.resize((height, height), Image.Resampling.LANCZOS)
            cell.crop((offset, 0, offset+width, height)).save(folder / f"{key}.png")
    files = []
    with wave.open(str(wav), "rb") as src:
        rate = src.getframerate()
        for i in range(frames):
            raw = src.readframes((i+1)*rate//fps - i*rate//fps)
            samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
            rms = np.sqrt(np.mean(samples*samples)) if samples.size else 0
            level = sum(rms >= step for step in (.008, .035, .10))
            blink = 4 if (i/fps + 1.8) % 3.93 < .13 else 0
            files.append(folder / f"{level+blink}.png")
    return files, {"avatar_status": "patrol_atlas", "avatar_warning": warning}


def _host_frames(wav, frames, fps, tmp, digest):
    node = shutil.which("node")
    script = ROOT / "tools/avatar/render-alpha.cjs"
    if not node or not script.is_file():
        return _fallback(wav, frames, fps, tmp/"sprite", "未找到 Node.js 或渲染脚本，使用巡检员工装口型图集")
    folder = tmp / "host"
    width, height = PORTRAIT_SIZE
    args = [node, str(script), "--wav", str(wav), "--width", str(width), "--height", str(height),
            "--fps", str(fps), "--frames", str(frames), "--duration", str(frames/fps),
            "--out-dir", str(folder), "--atlas-only"]
    try:
        process = subprocess.run(args, capture_output=True, timeout=180, encoding="utf-8",
                                 errors="replace", creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return _fallback(wav, frames, fps, tmp/"sprite", "浏览器启动失败或超时，使用巡检员工装口型图集")
    if process.returncode:
        warning = (process.stderr.strip() or "WebGL 渲染失败").splitlines()[0][:180]
        return _fallback(wav, frames, fps, tmp/"sprite", "使用巡检员工装口型图集 · " + warning)
    manifest = json.loads((folder/"manifest.json").read_text(encoding="utf-8"))
    require(manifest["wav_sha256"] == digest and not manifest["is_mock"], "avatar_audio_mismatch")
    require(len(manifest["frames"]) == frames and manifest["fps"] == fps, "avatar_frame_count")
    files = [folder / row["png"] for row in manifest["frames"]]
    for file in set(files):
        require(file.resolve().is_relative_to(folder) and file.is_file(), "invalid_avatar_frame")
    return files, {"avatar_status": "connected_local_alpha", "avatar_warning": "",
                   "renderer": manifest["renderer"]}


def _track(folder, name, rows, frames, fps):
    # ffconcat measures duration in microseconds. Use absolute boundaries so
    # fractional frame periods cannot accumulate over many cuts.
    out = folder / (name + ".ffconcat")
    lines = ["ffconcat version 1.0"]
    require(rows and rows[0][0] == 0, "missing_first_screen")
    for (start, filename), (end, _) in zip(rows, rows[1:] + [(frames, "")]):
        require(0 <= start < end <= frames, "invalid_cut_times")
        micros = round(end*1e6/fps) - round(start*1e6/fps)
        lines.extend([f"file '{filename}'", f"option framerate {fps}", f"duration {micros}us"])
    lines.extend([f"file '{rows[-1][1]}'", f"option framerate {fps}"])
    out.write_text("\n".join(lines) + "\n", encoding="ascii")
    return out


def _cuts(scene, available, fps):
    """Full timeline at normal density. Preserve both endpoints under time pressure."""
    count = screen_count(scene)
    limit = count
    if scene["kind"] in ("timeline", "gallery") and scene.get("photos"):
        # Keep a normal 30-day series intact given at least 12 s. A longer series
        # gets at least 0.8 s per sampled image, up to 60 screens per scene.
        minimum = .4 if count <= 30 else .8
        limit = min(count, max(2, int(available / (fps*minimum))), 60)
    require(available >= limit, "scene_too_short")
    if limit == count:
        return range(count)
    return [round(i*(count-1)/(limit-1)) for i in range(limit)]


def _caption_changes(scene, first, end, fps):
    """Follow speech cue timestamps. Hold the caption over brief inter-phrase breaths."""
    labels, last = {first: ""}, first
    for cue in scene.get("captions") or []:
        start = max(first, round(cue["start"]*fps))
        stop = min(end, round(cue["end"]*fps))
        if start < stop:
            if start-last > .55*fps:
                labels[last] = ""
            labels[start] = cue["text"]
            last = stop
    if end-last > .55*fps:
        labels[last] = ""
    return labels


def _screens(scenes, frames, fps, tmp):
    visual, captions, missing, photos, sampling = [], [], [], set(), []
    for i, scene in enumerate(scenes):
        first = round(scene["start"]*fps)
        end = round(scenes[i+1]["start"]*fps) if i+1 < len(scenes) else frames
        cuts = _cuts(scene, end-first, fps)
        starts = scene.get("screen_starts")
        if len(cuts) < screen_count(scene):
            sampling.append({"scene": i+1, "screens": screen_count(scene), "indices": cuts})
            suffix = f"按时间抽帧 · {len(cuts)} / {screen_count(scene)}"
            scene = dict(scene, kicker=f"{scene.get('kicker', '')}    {suffix}")
            starts = None
        if starts is not None:
            # These are absolute times in the final narration, not offsets
            # from the start of this scene. Quantize once on the output clock.
            boundaries = [round(t*fps) for t in starts]
            require(len(boundaries) == len(cuts) and boundaries[0] == first
                    and all(a < b for a, b in zip(boundaries, boundaries[1:] + [end])),
                    "invalid_screen_starts")
        else:
            boundaries = [first + (end-first)*j//len(cuts) for j in range(len(cuts))]
        for j, index in enumerate(cuts):
            image, absent = draw_screen(scene, index)
            filename = f"screen-{i}-{j}.png"
            image.save(tmp/filename, compress_level=1)
            visual.append((boundaries[j], filename))
            missing.extend({"scene": i+1, "photo": k+1} for k in absent)
            entries = scene.get("photos") or []
            if scene["kind"] in ("overview", "gallery", "case", "timeline"):
                shown = [index] if scene["kind"] == "timeline" else [index*2, index*2+1]
                photos.update(entries[k]["path"] for k in shown if k < len(entries) and k not in absent)
        for cut, text in sorted(_caption_changes(scene, first, end, fps).items()):
            filename = f"caption-{len(captions)}.png"
            layer = lower_third(text, scene.get("disclosure") or DISCLOSURE, i+1, len(scenes))
            layer.save(tmp/filename, compress_level=1)
            captions.append((cut, filename))
    return (_track(tmp, "studio", visual, frames, fps), _track(tmp, "captions", captions, frames, fps),
            {"visual_count": len(visual), "missing_photos": missing, "photo_count": len(photos),
             "sampled_scenes": sampling})


def _encode(ffmpeg, stage, captions, files, wav, tmp, fps, progress):
    # Only the small animated patch is streamed. The station and lower third
    # are held between their exact cut points inside FFmpeg.
    frames = len(files)
    width, height = PORTRAIT_SIZE
    video, log, summary = tmp/"programme.mp4", tmp/"encode.log", tmp/"encode.progress"
    graph = (
        f"[0:v]fps={fps},format=yuv420p[bg];"
        f"[1:v]fps={fps},format=yuv420p[cc];"
        "[bg][cc]vstack=inputs=2[station];"
        f"[station][2:v]overlay={HOST[0]}:{HOST[1]}[talk];"
        f"color=c=0x64e8d9:s={WIDTH}x8:r={fps}[rail];"
        f"[talk][rail]overlay=x='-W+W*n/{frames}':y=H-h[final]"
    )
    args = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-xerror", "-progress", "pipe:1",
            "-f", "concat", "-safe", "0", "-i", str(stage),
            "-f", "concat", "-safe", "0", "-i", str(captions),
            "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{width}x{height}",
            "-framerate", str(fps), "-i", "pipe:0", "-i", str(wav),
            "-filter_complex_threads", "3", "-filter_complex", graph, "-map", "[final]", "-map", "3:a",
            "-c:v", "libx264", "-threads", "6", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
            "-movflags", "+faststart", "-frames:v", str(frames), str(video)]
    patch = studio().crop(HOST)
    poses = {}
    with log.open("wb") as stderr, summary.open("wb") as stdout:
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=stdout,
                                stderr=stderr, creationflags=NO_WINDOW)
        try:
            for i, file in enumerate(files):
                if file not in poses:
                    with Image.open(file) as pose:
                        require(pose.size == PORTRAIT_SIZE and pose.mode == "RGBA", "invalid_avatar_pose")
                        require(pose.getextrema()[3] == (0, 255), "invalid_avatar_alpha")
                        plate = patch.copy()
                        plate.paste(pose, (0, 0), pose)
                        poses[file] = plate.tobytes()
                proc.stdin.write(poses[file])
                if i % (fps*3) == 0:
                    progress(.15+.83*i/frames, "正在合成数字人巡检视频")
            proc.stdin.close()
            proc.wait(timeout=90)
        except BrokenPipeError:
            proc.wait(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if not proc.stdin.closed:
                proc.stdin.close()
    if proc.returncode or not video.is_file():
        raise VideoContractError("broadcast_encode_failed", log.read_text(encoding="utf-8", errors="replace")[-750:])
    final = dict(row.split("=", 1) for row in summary.read_text(encoding="utf-8").splitlines() if "=" in row)
    require(final.get("progress") == "end" and int(final.get("frame", -1)) == frames,
            "broadcast_frame_count_mismatch")
    return video


def render_broadcast(scenes, wav, output, *, fps=30, progress=None):
    """Render one programme atomically. Caller owns the timeline and evidence selection."""
    require(scenes and isinstance(fps, int) and 1 <= fps <= 60, "invalid_broadcast_timeline")
    wav, output = Path(wav).resolve(), Path(output).resolve()
    require(not output.exists(), "broadcast_output_exists")
    ffmpeg = _encoder()
    with wave.open(str(wav), "rb") as src:
        require(src.getsampwidth() == 2 and src.getnchannels() in (1, 2), "pcm16_narration_required")
        frames = math.ceil(src.getnframes()*fps/src.getframerate())
        duration = src.getnframes()/src.getframerate()
    require(abs(scenes[-1]["end"] - duration) <= .10, "broadcast_audio_duration_mismatch")
    digest = file_sha256(wav)
    progress = progress or (lambda fraction, message: None)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="studio-", dir=output.parent) as staging:
        tmp = Path(staging)
        progress(.02, "正在排版档案照片与字幕")
        stage, captions, visuals = _screens(scenes, frames, fps, tmp)
        progress(.06, "正在同步小优的口型和动作")
        files, avatar = _host_frames(wav, frames, fps, tmp, digest)
        video = _encode(ffmpeg, stage, captions, files, wav, tmp, fps, progress)
        require(file_sha256(wav) == digest, "narration_changed")
        require(not output.exists(), "broadcast_output_exists")
        video.replace(output)
    progress(1., "巡检视频已生成")
    return {"output": str(output), "fps": fps, "frames": frames, "duration_seconds": frames/fps,
            "narration_wav_sha256": digest, "pose_count": len(set(files)), **avatar, **visuals}
