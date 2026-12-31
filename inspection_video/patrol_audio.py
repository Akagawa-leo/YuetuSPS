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


def _reading_time(scenes, frames):
    """Give each view a reading beat after its last complete sentence."""
    from .broadcast_layout import screen_count

    weights = []
    for scene in scenes:
        n = len(scene["lines"])
        # Match the renderer's screen changes, explicit or evenly spaced.
        ends = scene.get("screen_lines")
        if ends:
            ends = [*ends[1:], n]
        else:
            count = min(n, screen_count(scene))
            ends = [round(i*n/count) for i in range(1, count+1)]
        weight = 3 if scene.get("photos") and scene["kind"] != "overview" else 1
        weights.extend(weight if i in ends else 0 for i in range(1, n+1))
    # Keep the sign-off short. For sparse evidence, share any excess among
    # sentence boundaries to avoid one long freeze at the end of a slide.
    if any(weights[:-1]):
        weights[-1] = 0
    needed = max(0, 180*RATE - frames)
    normal = sum(weights)
    extra = max(0, needed - normal*RATE)
    slots = len(weights) - (weights[-1] == 0)
    elapsed = previous = 0
    for i, weight in enumerate(weights, 1):
        elapsed += weight
        end = round((needed-extra)*elapsed/normal + extra*min(i, slots)/slots)
        yield end - previous
        previous = end


def _speak(scenes, folder, voice, progress):
    if voice != "system":
        from tools.assessment_voice import synthesize
    total = sum(len(scene["lines"]) for scene in scenes)
    clips = []
    for scene in scenes:
        for line in scene["lines"]:
            spoken = re.sub(r"(?<![\d.])2(?=处|次|条|份|趟|个)", "两", line)
            # Spaces mark thought groups for Kokoro's prosody within a single
            # sentence. Never synthesize words separately or add silence here.
            if voice == "system":
                data = _windows(spoken.replace(" ", ""), folder)
            else:
                data = synthesize(spoken, voice, phrase_spaces=voice == "warm")
            require(len(data) >= RATE//5 and any(data), "empty_speech")
            clips.append(data)
            progress(len(clips) / total, f"正在合成小优播报 {len(clips)}/{total}")
    return clips


def _assemble(scenes, clips):
    # Lay out the PCM and subtitle cues only once, on the final sample clock.
    breath, transition = round(.14*RATE), round(.34*RATE)
    frames = sum(len(c)//2 + breath for c in clips) + len(scenes)*transition
    holds = _reading_time(scenes, frames)
    audio = iter(clips)
    output = bytearray()
    for scene in scenes:
        scene["start"] = len(output)/(2*RATE)
        captions, starts = [], []
        for line in scene["lines"]:
            data = next(audio)
            starts.append(len(output)/(2*RATE))
            parts = list(_chunks(line))
            taken = 0
            for chunk in parts:
                first, taken = taken, taken + len(chunk)
                scale = len(data) / len(line.replace(" ", ""))
                captions.append({"text": chunk, "start": (len(output)+first*scale)/(2*RATE),
                                 "end": (len(output)+taken*scale)/(2*RATE)})
            output.extend(data)
            output.extend(bytes((breath + next(holds))*2))
        output.extend(bytes(transition*2))
        scene["captions"] = captions
        scene["end"] = len(output)/(2*RATE)
        if scene.get("screen_lines"):
            scene["screen_starts"] = [starts[i] for i in scene["screen_lines"]]
    return output, frames/RATE


def _fit(pcm, scenes):
    # Only an unusually long report needs to be sped up.
    duration = len(pcm)/(2*RATE)
    if duration <= 298:
        return pcm
    from .broadcast_render import _encoder
    tempo = duration / 294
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
            clips = _speak(scenes, Path(tmp), voice, progress)
        except Exception as exc:
            if voice == "system":
                raise
            warning = f"离线语音不可用，全文改用系统中文语音。{exc}"
            voice = "system"
            progress(0, "正在切换至系统中文语音")
            clips = _speak(scenes, Path(tmp), voice, progress)
    pcm, original = _assemble(scenes, clips)
    pcm = _fit(pcm, scenes)
    seconds = len(pcm)/(2*RATE)
    require(180 <= seconds <= 299.9, "patrol_duration_out_of_range", str(seconds))
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, RATE, 0, "NONE", ""))
        audio.writeframes(pcm)
    return {"voice": voice, "voice_warning": warning, "speech_seconds": seconds,
            "original_seconds": original}
