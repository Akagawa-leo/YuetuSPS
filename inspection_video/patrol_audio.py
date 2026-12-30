"""Build a single speech master. Caption, presenter and camera share this clock."""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
import tempfile
import wave

from .contracts import require

RATE = 22050
ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _windows(text, folder):
    src, dest = folder / "line.txt", folder / "line.wav"
    src.write_text(text, encoding="utf-8")
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-File", str(ROOT / "tools/assessment_voice.ps1"), "-InputPath", str(src),
                    "-OutputPath", str(dest)], capture_output=True, check=True, timeout=60,
                   creationflags=NO_WINDOW)
    with wave.open(str(dest), "rb") as audio:
        require((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, RATE),
                "invalid_system_voice")
        return audio.readframes(audio.getnframes())


def _chunks(text):
    """Break long captions at punctuation, without splitting common decimal values."""
    text = text.replace(" ", "")
    while len(text) > 28:
        cut = max(text.rfind(c, 7, 27) for c in "，、。") + 1
        if not cut:
            cut = next((k for k in range(25, 7, -1)
                        if not re.match(r"[\d.]", text[k-1]) or not re.match(r"[\d.]", text[k])), 24)
        yield text[:cut]
        text = text[cut:]
    yield text


def _speak(scenes, folder, voice, progress):
    if voice != "system":
        from tools.assessment_voice import synthesize
    total = sum(len(scene["lines"]) for scene in scenes)
    output = bytearray()
    n = 0
    for scene in scenes:
        scene["start"] = len(output)/(2*RATE)
        captions, starts = [], []
        for line in scene["lines"]:
            spoken = re.sub(r"(?<![\d.])2(?=处|次|条|份|趟|个)", "两", line)
            data = _windows(spoken, folder) if voice == "system" else synthesize(spoken, voice)
            require(len(data) >= RATE//5 and any(data), "empty_speech")
            starts.append(len(output)/(2*RATE))
            parts = list(_chunks(line))
            taken = 0
            for chunk in parts:
                first, taken = taken, taken + len(chunk)
                scale = len(data) / len(line.replace(" ", ""))
                captions.append({"text": chunk, "start": (len(output)+first*scale)/(2*RATE),
                                 "end": (len(output)+taken*scale)/(2*RATE)})
            output.extend(data)
            output.extend(bytes(round(.14*RATE)*2))
            n += 1
            progress(n / total, f"正在合成小优播报 {n}/{total}")
        output.extend(bytes(round(.34*RATE)*2))
        scene["captions"] = captions
        scene["end"] = len(output)/(2*RATE)
        if scene.get("screen_lines"):
            scene["screen_starts"] = [starts[i] for i in scene["screen_lines"]]
    return output


def _fit(pcm, scenes):
    # Keep the warm voice's original delivery in range. For unusually short or
    # long tasks change tempo without transposition, never truncate the report.
    duration = len(pcm)/(2*RATE)
    if 181 <= duration <= 298:
        return pcm
    from .broadcast_render import _encoder
    target = 185 if duration < 181 else 294
    tempo = duration / target
    cmd = [_encoder(), "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", str(RATE),
           "-ac", "1", "-i", "pipe:0", "-af", f"atempo={tempo:.9f}", "-f", "s16le", "pipe:1"]
    adjusted = subprocess.run(cmd, input=pcm, capture_output=True, check=True, timeout=90,
                              creationflags=NO_WINDOW).stdout
    ratio = len(adjusted) / len(pcm)
    for scene in scenes:
        for segment in [scene, *scene["captions"]]:
            for key in ("start", "end"):
                segment[key] *= ratio
        if "screen_starts" in scene:
            scene["screen_starts"] = [s*ratio for s in scene["screen_starts"]]
    return adjusted


def narrate(scenes, path, voice="warm", progress=None):
    progress = progress or (lambda fraction, message: None)
    warning = ""
    with tempfile.TemporaryDirectory(dir=Path(path).parent) as tmp:
        try:
            pcm = _speak(scenes, Path(tmp), voice, progress)
        except Exception as exc:
            if voice == "system":
                raise
            warning = f"离线语音不可用，全文改用系统中文语音。{exc}"
            voice = "system"
            progress(0, "正在切换至系统中文语音")
            pcm = _speak(scenes, Path(tmp), voice, progress)
    original = len(pcm)/(2*RATE)
    pcm = _fit(pcm, scenes)
    seconds = len(pcm)/(2*RATE)
    require(180 <= seconds <= 299.9, "patrol_duration_out_of_range", str(seconds))
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, RATE, 0, "NONE", ""))
        audio.writeframes(pcm)
    return {"voice": voice, "voice_warning": warning, "speech_seconds": seconds,
            "original_seconds": original}
