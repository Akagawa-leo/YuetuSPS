"""External avatar provider boundary. Disabled is not a fake successful API.

Two distinct integrations live here:
* legacy service submit/status boundary (kept disabled, no fabricated responses);
* local alpha avatar rendering from a WAV, verified before it enters a film.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path

from .contracts import VideoContractError, file_sha256, read_json, require


class AvatarProvider(ABC):
    @abstractmethod
    def submit(self, text: str, config: dict) -> str: ...
    @abstractmethod
    def status(self, task_id: str) -> dict: ...
    @abstractmethod
    def download(self, task_id: str, destination: Path) -> Path: ...
    @abstractmethod
    def cancel(self, task_id: str) -> None: ...


class DisabledAvatar(AvatarProvider):
    def _error(self):
        raise VideoContractError("avatar_not_connected", "数字人未接入；将使用已声明的无人物占位画面")
    def submit(self, text, config): self._error()
    def status(self, task_id): self._error()
    def download(self, task_id, destination): self._error()
    def cancel(self, task_id): self._error()


class LocalAlphaAvatarRenderer:
    """Run the explicitly configured local WAV -> transparent-frame renderer.

    The caller supplies the already-normalized narration WAV. This adapter does
    not synthesize speech and never falls back to a silent no-avatar render.
    """

    FIELDS = ("wav", "out_dir", "wav_win", "out_dir_win", "fps", "width", "height", "frames", "duration")

    def __init__(self, config_path: str | Path):
        self.config_path = str(Path(config_path).resolve())
        config = read_json(config_path)
        command = config.get("command") if isinstance(config, dict) else None
        require(isinstance(command, list) and command and all(isinstance(x, str) and x for x in command), "invalid_avatar_renderer_config", "command")
        for field in ("width", "height", "timeout_seconds"):
            require(isinstance(config.get(field), (int, float)) and config[field] > 0, "invalid_avatar_renderer_config", field)
        self.config = config
        self.name = "local-alpha-avatar"

    def render(self, wav_path: str | Path, out_dir: str | Path, *, fps: int, frames: int, duration: float) -> dict:
        from PIL import Image
        from .render import windows_path

        wav = Path(wav_path).resolve()
        out = Path(out_dir).resolve()
        require(wav.is_file(), "avatar_wav_missing", str(wav))
        require(frames > 0 and abs(duration - frames / fps) < 1e-6, "avatar_timing_mismatch", f"frames={frames} duration={duration} fps={fps}")
        require(not out.exists(), "avatar_output_exists", str(out))
        out.parent.mkdir(parents=True, exist_ok=True)
        wav_sha = file_sha256(wav)
        values = {
            "wav": str(wav), "out_dir": str(out), "wav_win": windows_path(wav), "out_dir_win": windows_path(out),
            "fps": str(fps), "width": str(int(self.config["width"])), "height": str(int(self.config["height"])),
            "frames": str(frames), "duration": f"{duration:.9f}",
        }
        command = []
        templated = False
        for token in self.config["command"]:
            has_field = any("{" + field + "}" in token for field in self.FIELDS)
            templated = templated or has_field
            command.append(token.format(**values))
        if not templated:
            command += ["--wav", values["wav"], "--out-dir", values["out_dir"], "--fps", values["fps"],
                        "--width", values["width"], "--height", values["height"], "--frames", values["frames"], "--duration", values["duration"]]
        executable = command[0]
        require(Path(executable).is_file() or shutil.which(executable), "avatar_renderer_missing", executable)
        env = os.environ.copy()
        env.update({"XIAOYOU_" + field.upper(): value for field, value in values.items()})
        env.update(self.config.get("env", {}))
        try:
            result = subprocess.run(command, cwd=self.config.get("cwd"), env=env, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=float(self.config["timeout_seconds"]))
        except subprocess.TimeoutExpired as exc:
            raise VideoContractError("avatar_renderer_timeout", str(self.config["timeout_seconds"])) from exc
        require(result.returncode == 0, "avatar_renderer_failed", (result.stderr or result.stdout)[-1200:])
        require(file_sha256(wav) == wav_sha, "avatar_modified_source_wav", str(wav))

        manifest_path = out / "manifest.json"
        renderer_manifest = read_json(manifest_path) if manifest_path.is_file() else {}
        paths = self._frame_paths(out, renderer_manifest)
        require(len(paths) == frames, "avatar_frame_count_mismatch", f"expected={frames} actual={len(paths)}")
        frame_hashes = []
        for path in paths:
            try:
                with Image.open(path) as image:
                    require(image.size == (int(self.config["width"]), int(self.config["height"])), "avatar_frame_size_mismatch", str(path))
                    require(image.mode in {"RGBA", "LA", "P"}, "avatar_frame_without_alpha", str(path))
                    rgba = image.convert("RGBA")
                    alpha_range = rgba.getchannel("A").getextrema()
                    require(alpha_range[0] == 0 and alpha_range[1] > 0, "avatar_frame_alpha_invalid", str(path))
            except OSError as exc:
                raise VideoContractError("avatar_frame_unreadable", str(path)) from exc
            frame_hashes.append(file_sha256(path))
        sequence_sha = hashlib.sha256(("\n".join(frame_hashes)).encode("ascii")).hexdigest()
        record = {
            "renderer": self.name, "config": self.config_path, "out_dir": str(out), "frames": frames,
            "fps": fps, "duration_seconds": duration, "width": int(self.config["width"]), "height": int(self.config["height"]),
            "wav_sha256": wav_sha, "frame_first_sha256": frame_hashes[0], "frame_last_sha256": frame_hashes[-1],
            "frame_sequence_sha256": sequence_sha, "is_mock": bool(self.config.get("is_mock") or renderer_manifest.get("is_mock")),
            "renderer_manifest": str(manifest_path) if manifest_path.is_file() else None,
        }
        record_path = out / "avatar_render_record.json"
        record_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        match = re.fullmatch(r"(.*?)(\d+)(\.png)", paths[0].name, flags=re.IGNORECASE)
        require(match is not None, "avatar_frame_name_invalid", paths[0].name)
        digits = match.group(2)
        record["frame_pattern"] = str(paths[0].parent / f"{match.group(1)}%0{len(digits)}d{match.group(3)}")
        record["frame_start_number"] = int(digits)
        record["first_frame_path"] = str(paths[0])
        record["record_path"] = str(record_path)
        return record

    @staticmethod
    def _frame_paths(out: Path, manifest: dict) -> list[Path]:
        listed = manifest.get("frames") if isinstance(manifest, dict) else None
        if isinstance(listed, list) and listed:
            paths = []
            for item in listed:
                relative = item.get("png") if isinstance(item, dict) else None
                require(isinstance(relative, str) and relative, "avatar_manifest_frame_invalid")
                path = (out / relative).resolve()
                require(str(path).startswith(str(out) + os.sep) and path.is_file(), "avatar_manifest_frame_invalid", relative)
                paths.append(path)
            return paths
        sequences = []
        for folder in (out, out / "frames"):
            if not folder.is_dir():
                continue
            numbered = []
            for path in folder.glob("*.png"):
                match = re.fullmatch(r"(?:frame[_-]?)?(\d+)\.png", path.name, flags=re.IGNORECASE)
                if match:
                    numbered.append((int(match.group(1)), path))
            numbered.sort()
            if numbered:
                indices = [index for index, _ in numbered]
                require(indices == list(range(indices[0], indices[0] + len(indices))), "avatar_frame_sequence_gap", str(folder))
                sequences.append([path for _, path in numbered])
        require(len(sequences) == 1, "avatar_frame_sequence_ambiguous", str(out))
        return sequences[0]


class SilentTimelineAudio:
    """Explicit no-narration fallback, deliberately not called TTS or a mock API."""
    name = "silent-no-narration"

    def synthesize(self, segments: list[dict], output_dir: Path) -> list[dict]:
        output_dir.mkdir(parents=True, exist_ok=True)
        if segments and "shots" in segments[0]:
            return [_estimate_v2_row(s) for s in segments]
        return [{"segment_id": s["segment_id"], "duration_seconds": s["estimated_duration"], "audio_path": None, "mode": self.name, "narration": s["narration"]} for s in segments]


def _estimate_v2_row(segment: dict) -> dict:
    """Planning-grade timing for v2 shots when no speech is configured.

    Shot durations stay exactly as directed; sentences split each shot window
    proportionally to their character counts.
    """
    shots, cursor = [], 0.0
    for shot in segment["shots"]:
        start = cursor
        duration = shot["duration_seconds"]
        sentences, texts = [], shot["narration_sentences"]
        weights = [max(1, len(s["text"])) for s in texts]
        total_weight = sum(weights)
        gap = 0.3 if len(texts) > 1 else 0.0
        usable = max(0.5, duration - gap * (len(texts) - 1))
        walk = 0.0
        for i, sentence in enumerate(texts):
            span = usable * weights[i] / total_weight
            sentences.append({"text": sentence["text"], "start_seconds": round(start + walk, 3), "end_seconds": round(start + walk + span, 3)})
            walk += span + gap
        shots.append({"shot_id": shot["shot_id"], "start_seconds": start, "duration_seconds": duration, "sentences": sentences})
        cursor += duration
    return {"segment_id": segment["segment_id"], "duration_seconds": round(cursor, 3), "audio_path": None, "mode": "silent-no-narration", "shots": shots}


class SystemSpeech:
    """Optional offline Windows System.Speech adapter; never uploads inspection data.

    Text and audio duration are returned for timeline generation. This is speech,
    not a digital-human avatar. Availability is verified by actual command output.
    """
    name = "offline-system-speech"

    def __init__(self, powershell: str = "powershell.exe", rate: int = 1):
        self.powershell = powershell
        self.rate = rate

    def synthesize(self, segments: list[dict], output_dir: Path) -> list[dict]:
        import json
        import subprocess
        from .assets import _probe
        output_dir.mkdir(parents=True, exist_ok=True)
        if segments and "shots" in segments[0]:
            return self._synthesize_v2(segments, output_dir)
        rows = []
        for segment in segments:
            path = (output_dir / (segment["segment_id"] + ".wav")).resolve()
            from .render import windows_path
            def quote(value):
                return value.replace("'", "''")
            script = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                      f"$s.Rate={int(self.rate)}; "
                      "$s.SetOutputToWaveFile('" + quote(windows_path(path)) + "'); $s.Speak('" + quote(segment["narration"]) + "'); $s.Dispose()")
            result = subprocess.run([self.powershell, "-NoProfile", "-Command", script], capture_output=True, text=True, encoding="gbk", errors="replace", timeout=120)
            require(result.returncode == 0, "speech_failed", result.stderr[-500:])
            import time
            for _ in range(100):
                if path.is_file() and path.stat().st_size > 44:
                    break
                time.sleep(.1)
            require(path.is_file(), "speech_failed", result.stderr[-500:])
            from .render import tools
            rows.append({"segment_id": segment["segment_id"], "duration_seconds": _probe(tools()[1], path)["duration_seconds"], "audio_path": str(path), "mode": self.name, "narration": segment["narration"]})
        return rows

    def _speak(self, text: str, path: Path) -> None:
        from .render import windows_path
        def quote(value):
            return value.replace("'", "''")
        script = ("Add-Type -AssemblyName System.Speech; $s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  f"$s.Rate={int(self.rate)}; "
                  "$s.SetOutputToWaveFile('" + quote(windows_path(path)) + "'); $s.Speak('" + quote(text) + "'); $s.Dispose()")
        result = subprocess.run([self.powershell, "-NoProfile", "-Command", script], capture_output=True, text=True, encoding="gbk", errors="replace", timeout=120)
        require(result.returncode == 0, "speech_failed", result.stderr[-500:])
        import time
        for _ in range(100):
            if path.is_file() and path.stat().st_size > 44:
                return
            time.sleep(.1)
        require(path.is_file(), "speech_failed", "wav not created")

    def _synthesize_v2(self, segments: list[dict], output_dir: Path) -> list[dict]:
        """Sentence-level synthesis: one WAV per sentence, 300ms inter-sentence pause.

        Shot and sentence windows are measured from the actual probed audio, so
        subtitles align with the spoken track; the assembled segment WAV is the
        single audio source consumed by the renderer.
        """
        import subprocess
        from .assets import _probe
        from .render import tools, _run
        ffmpeg, ffprobe = tools()
        from .render import windows_path
        arg = windows_path if str(ffmpeg).lower().endswith(".exe") else lambda p: str(Path(p).resolve())
        pause = output_dir / "pause-0.3s.wav"
        _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
              "-t", "0.3", arg(pause)])
        rows = []
        for segment in segments:
            parts: list[tuple[Path, float]] = []
            shot_layout = []
            for shot in segment["shots"]:
                sentence_meta = []
                for i, sentence in enumerate(shot["narration_sentences"]):
                    wav = (output_dir / f"{shot['shot_id']}-{i}.wav").resolve()
                    if not wav.is_file():
                        self._speak(sentence["text"], wav)
                    duration = _probe(ffprobe, wav)["duration_seconds"]
                    parts.append((wav, duration))
                    sentence_meta.append({"text": sentence["text"], "duration": duration})
                shot_layout.append((shot["shot_id"], sentence_meta))
            seg_wav = (output_dir / f"{segment['segment_id']}.wav").resolve()
            list_file = output_dir / f"{segment['segment_id']}.concat.txt"
            entries, cursor = [], 0.0
            for i, (wav, _) in enumerate(parts):
                entries.append(f"file '{arg(wav)}'")
                if i < len(parts) - 1:
                    entries.append(f"file '{arg(pause)}'")
            list_file.write_text("\n".join(entries) + "\n", encoding="utf-8")
            _run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", arg(list_file),
                  "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", arg(seg_wav)])
            total = _probe(ffprobe, seg_wav)["duration_seconds"]
            shots, walk = [], 0.0
            for shot_id, sentence_meta in shot_layout:
                start = walk
                sentences = []
                for i, meta in enumerate(sentence_meta):
                    s_start = walk
                    walk += meta["duration"] + (0.3 if i < len(sentence_meta) - 1 else 0.0)
                    sentences.append({"text": meta["text"], "start_seconds": s_start, "end_seconds": s_start + meta["duration"]})
                shots.append({"shot_id": shot_id, "start_seconds": start, "duration_seconds": walk - start, "sentences": sentences})
            rows.append({"segment_id": segment["segment_id"], "duration_seconds": total, "audio_path": str(seg_wav),
                         "mode": self.name, "shots": shots})
        return rows
