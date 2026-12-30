"""Non-interactive, process-safe generation after a completed Unity round trip."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import re
import tempfile
import time

from .contracts import atomic_json, contained_path, digest, file_sha256, read_json, require
from .patrol_audio import narrate
from .patrol_evidence import build_patrol_evidence
from .patrol_page import write_page
from .patrol_script import plan_patrol

ROOT = Path(__file__).resolve().parents[1]
VIDEO = "inspection_report.mp4"


@contextmanager
def _lock(path):
    """OS locks are released on worker exit, including a crash or force quit."""
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if not handle.tell():
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    time.sleep(.5)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield


def _publish(job, task_id, state, progress, message, **details):
    doc = dict(task_id=task_id, pid=os.getpid(), status=state, progress=progress, message=message,
               **details)
    # A player may be polling the old file while the new status is published.
    for attempt in range(6):
        try:
            atomic_json(job / "status.json", doc)
            return doc
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(.05)


def _generate(root, task_id, job, voice, sample, force, update):
    from .broadcast_render import render_broadcast
    update(2, "正在核对本趟巡检档案")
    with tempfile.TemporaryDirectory(prefix="build-", dir=job) as directory:
        tmp = Path(directory)
        brief = build_patrol_evidence(root, task_id, report_dir=tmp/"reports",
                                      assessment_root=ROOT/"LocalData/Assessment")
        for case in brief["cases"]:
            if case["report"]:
                case["report"] = str(job/"reports"/Path(case["report"]).name)
        brief["sample"] = sample
        scenes = plan_patrol(brief, sample=sample)
        signature = digest([brief, scenes, voice, "patrol-video-v1"])
        final = job / VIDEO
        if not force and final.is_file() and (job/"manifest.json").is_file():
            try:
                previous = read_json(job/"manifest.json")
                if (previous.get("signature") == signature and file_sha256(final) == previous["sha256"]
                        and all((job/name).is_file() for name in ("storyboard.json", "evidence.json", "narration.wav"))):
                    write_page(tmp/"index.html", brief, read_json(job/"storyboard.json"), previous)
                    (tmp/"index.html").replace(job/"index.html")
                    return previous
            except (OSError, KeyError, TypeError, ValueError, AttributeError):
                pass
        atomic_json(tmp/"evidence.json", brief)
        update(5, "正在准备巡检播报")
        wav = tmp / "narration.wav"
        speech = narrate(scenes, wav, voice, lambda f, msg: update(5 + round(f*43), msg))
        atomic_json(tmp/"storyboard.json", scenes)
        rendered = render_broadcast(scenes, wav, tmp/VIDEO,
                                    progress=lambda f, msg: update(49 + round(f*49), msg))
        # Do not silently publish different images if an archive was edited
        # while the narration and frames were being made.
        hashes = {r["photo"]: r["photo_sha256"] for case in brief["cases"] for r in case["history"]}
        hashes.update({r["photo"]: r["photo_sha256"] for r in brief["pending"]})
        for path, sha256 in hashes.items():
            if path:
                require(file_sha256(path) == sha256, "patrol_photo_changed", path)
        require(180 <= rendered["duration_seconds"] <= 300, "invalid_patrol_video_duration")
        manifest = {**speech, **rendered, "output": str(final), "task_id": task_id, "sample": sample,
                    "experiment": brief["experiment"], "signature": signature, "counts": brief["counts"],
                    "warnings": brief["warnings"], "sha256": file_sha256(tmp/VIDEO)}
        atomic_json(tmp/"manifest.json", manifest)
        write_page(tmp/"index.html", brief, scenes, manifest)
        for report in (tmp/"reports").glob("*.json"):
            (job/"reports").mkdir(exist_ok=True)
            report.replace(job/"reports"/report.name)
        for name in (VIDEO, "evidence.json", "storyboard.json", "narration.wav", "index.html", "manifest.json"):
            (tmp/name).replace(job/name)
        return manifest


def generate_patrol(root, task_id, out, *, voice=None, sample=False, force=False):
    require(isinstance(task_id, str) and re.fullmatch(r"T[a-zA-Z0-9_-]{0,79}", task_id),
            "invalid_task_id")
    if voice is None:
        voice = os.environ.get("YUETU_VOICE", "warm")
        if voice not in ("steady", "system"):
            voice = "warm"
    require(voice in ("warm", "steady", "system"), "invalid_voice")
    job = contained_path(out, task_id, must_exist=False)
    job.mkdir(parents=True, exist_ok=True)

    def update(percent, message):
        _publish(job, task_id, "running", percent, message)

    # One owner per task, one compositor at a time across all patrols.
    with _lock(job/"worker.lock"):
        _publish(job, task_id, "queued", 0, "等待生成巡检视频")
        try:
            with _lock(job.parent/"queue.lock"):
                result = _generate(root, task_id, job, voice, sample, force, update)
            return _publish(job, task_id, "completed", 100, "巡检视频已生成", **{
                k: result[k] for k in ("output", "duration_seconds", "voice", "avatar_status", "counts")})
        except Exception as exc:
            _publish(job, task_id, "failed", 0, f"视频生成失败，{str(exc)[:360]}",
                     error=getattr(exc, "code", type(exc).__name__))
            raise
