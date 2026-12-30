"""End-to-end local job pipeline and persistent start/status/cancel/result files."""
from __future__ import annotations

import threading
from pathlib import Path

from .assets import build_index
from .avatar import LocalAlphaAvatarRenderer, SilentTimelineAudio
from .contracts import VideoContractError, atomic_json, STORYBOARD_SCHEMA_V2, digest, file_sha256, read_json, require
from .handoff import export_handoff
from .llm_planner import generate_storyboard_with_log
from .render import render
from .selection import choose
from .timeline import finalize, finalize_v2


def _status(directory: Path, status: str, progress: int, **extra):
    doc = {"job_id": directory.name, "status": status, "progress": progress, **extra}
    atomic_json(directory / "status.json", doc)
    return doc


def run(report_path: str | Path, asset_root: str | Path, output_root: str | Path, *, target_duration: float = 90, speech=None, candidates_path=None, unity_capabilities=None, ffmpeg=None, ffprobe=None, planner_mode: str = "auto", video_model_preset=None, model_transport=None, env=None, avatar_renderer_config=None, qwen_ask=None) -> dict:
    report = read_json(report_path)
    avatar_renderer = LocalAlphaAvatarRenderer(avatar_renderer_config) if avatar_renderer_config else None
    job_basis = [read_json(report_path), target_duration]
    if avatar_renderer is not None:
        job_basis.append({"avatar_renderer_config_sha256": file_sha256(avatar_renderer.config_path)})
    job_id = "JOB-" + digest(job_basis)[:20]
    directory = Path(output_root) / job_id
    if avatar_renderer is not None:
        require(not directory.exists(), "avatar_output_exists", str(directory))
    directory.mkdir(parents=True, exist_ok=True)
    cancel = directory / "cancel.requested"
    try:
        _status(directory, "running", 5)
        handoff = export_handoff(report, asset_root)
        atomic_json(directory / "inspection_video_handoff.json", handoff)
        _status(directory, "running", 20)
        storyboard, planning_log = generate_storyboard_with_log(
            handoff, target_duration_seconds=target_duration, mode=planner_mode,
            preset_path=video_model_preset, env=env, capabilities=unity_capabilities,
            transport=model_transport, qwen_ask=qwen_ask,
        )
        atomic_json(directory / "planning_log.json", planning_log)
        atomic_json(directory / "storyboard_draft.json", storyboard)
        candidates = read_json(candidates_path) if candidates_path else []
        index = build_index(handoff, candidates, ffprobe=ffprobe or "ffprobe")
        atomic_json(directory / "asset_index.json", index)
        if storyboard.get("schema_version") == STORYBOARD_SCHEMA_V2:
            _status(directory, "running", 40)
        else:
            choices = {}
            selection_log = []
            for segment in storyboard["segments"]:
                for request in segment["shot_requests"]:
                    allowed = []
                    if request.get("target"):
                        allowed = [a for a in index["assets"] if a.get("defect_id") == request["target"]["defect_id"]]
                    choice = choose([a for a in allowed if a.get("quality_metrics")], request, index["assets"])
                    if choice["status"] == "unavailable":
                        # Original evidence is mandatory for an observed object when present.
                        selected = [a["asset_id"] for a in allowed if a.get("source_kind") == "inspection_image" and a.get("evidence_id") in segment["required_evidence_ids"]][:2]
                        if selected:
                            choice.update({"status": "original_evidence_fallback", "selected_asset_ids": selected, "fallback_reason": "no_qualified_unity_candidates"})
                    choices[request["shot_id"]] = choice
                    selection_log.append(choice)
            atomic_json(directory / "shot_selection.json", {"choices": choices, "captures_verified": bool(candidates)})
        if cancel.exists():
            _status(directory, "cancelled", 35, reason="cancel requested before audio")
            return read_json(directory / "status.json")
        speech = speech or SilentTimelineAudio()
        audio = speech.synthesize(storyboard["segments"], directory / "audio")
        atomic_json(directory / "audio_timing.json", audio)
        _status(directory, "running", 55)
        if storyboard.get("schema_version") == STORYBOARD_SCHEMA_V2:
            from .verifier import verify_storyboard
            report = verify_storyboard(storyboard, handoff)
            atomic_json(directory / "verifier_report.json", report)
            final = finalize_v2(storyboard, audio, index)
        else:
            final = finalize(storyboard, audio, index, choices)
        atomic_json(directory / "storyboard_final.json", final)
        result = render(final, directory, ffmpeg=ffmpeg, ffprobe=ffprobe, avatar_renderer=avatar_renderer)
        atomic_json(directory / "result.json", result)
        limitations = ["Unity 主动拍摄未验收" if not candidates else "检查候选拍摄来源与回放验证状态"]
        if avatar_renderer is None:
            limitations.insert(0, "数字人未接入")
        else:
            limitations.insert(0, "数字人逐帧校验通过；旁白质量与模型分发范围需人工确认")
        return _status(directory, "complete", 100, result_path=str(directory / "result.json"), video_path=result["video"], limitations=limitations)
    except Exception as exc:
        _status(directory, "failed", 100, error_code=getattr(exc, "code", "production_failed"), reason=str(exc))
        raise


def cancel(output_root: str | Path, job_id: str) -> dict:
    directory = Path(output_root) / job_id
    require(directory.is_dir(), "job_not_found")
    (directory / "cancel.requested").touch()
    return _status(directory, "cancellation_requested", 0)


def status(output_root: str | Path, job_id: str) -> dict:
    return read_json(Path(output_root) / job_id / "status.json")
