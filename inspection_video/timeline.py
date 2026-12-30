"""Actual-audio-duration timeline; source evidence bounds are immutable."""
from __future__ import annotations

from .contracts import SOURCE_LABELS, STORYBOARD_SCHEMA_V2, require
from .assets import resolve

_MAX_SUBTITLE_LINE = 20


def _split_cues(text: str, start: float, end: float) -> list[dict]:
    """Split a sentence into subtitle cues of at most 20 chars, proportional timing."""
    parts = [p for p in _split_text(text) if p]
    total = sum(len(p) for p in parts)
    cues, cursor = [], start
    for part in parts:
        span = (end - start) * len(part) / max(total, 1)
        cues.append({"text": part, "start_seconds": cursor, "end_seconds": cursor + span})
        cursor += span
    return cues


def _split_text(text: str) -> list[str]:
    chunks, buf = [], ""
    for char in text:
        buf += char
        if char in "。！？；，、：,;" or len(buf) >= _MAX_SUBTITLE_LINE:
            chunks.append(buf.strip())
            buf = ""
    if buf.strip():
        chunks.append(buf.strip())
    return [c for c in chunks if not all(x in "。！？；，、：,; " for x in c)]


def finalize_v2(storyboard: dict, audio: list[dict], index: dict) -> dict:
    """Sentence-level timeline for director storyboards (schema 2.0).

    Evidence images resolve directly from the source-locked index; unity_demo
    shots pick a verified Unity clip by shot_id or degrade to the 2D fallback.
    """
    require(storyboard.get("schema_version") == STORYBOARD_SCHEMA_V2, "schema_version")
    by_eid = {a.get("evidence_id"): a for a in index["assets"] if a.get("evidence_id")}
    unity_by_shot = {a.get("shot_id"): a for a in index["assets"] if a.get("shot_id") and a.get("source_kind") == "unity_illustration"}
    durations = {a["segment_id"]: a for a in audio}
    require(set(durations) == {s["segment_id"] for s in storyboard["segments"]}, "audio_segment_mismatch")
    final = {**storyboard, "segments": [], "planner": {**storyboard["planner"], "timing_basis": "actual_audio_duration"}, "source_mismatch_policy": "reject_no_fallback"}
    cursor = 0.0
    for segment in storyboard["segments"]:
        speech = durations[segment["segment_id"]]
        duration = speech["duration_seconds"]
        require(isinstance(duration, (int, float)) and duration > 0, "invalid_audio_duration")
        shot_audio = {row["shot_id"]: row for row in speech.get("shots", [])}
        require(set(shot_audio) == {s["shot_id"] for s in segment["shots"]}, "audio_shot_mismatch", segment["segment_id"])
        shots = []
        for shot in segment["shots"]:
            timing = shot_audio[shot["shot_id"]]
            require(abs(timing["duration_seconds"] - shot["duration_seconds"]) < 2.5, "audio_shot_duration_drift", shot["shot_id"])
            resolved = {"sources": [], "start_seconds": cursor + timing["start_seconds"], "duration_seconds": timing["duration_seconds"], "subtitles": []}
            for eid in shot["evidence_ids"]:
                asset = by_eid.get(eid)
                require(asset is not None, "media_unavailable", eid)
                require(asset["source_kind"] == "inspection_image", "unsupported_asset_for_claim", eid)
                resolved["sources"].append({"asset_id": asset["asset_id"], "evidence_id": eid, "source_kind": asset["source_kind"],
                                            "source_label": asset.get("source_label") or SOURCE_LABELS[asset["source_kind"]],
                                            "sim_time": asset.get("sim_time"), "file_path": asset["file_path"], "hash": asset["hash"]})
            if shot["visual_type"] == "unity_demo":
                unity = unity_by_shot.get(shot["shot_id"])
                if unity is not None and unity.get("file_path") and unity.get("duration_seconds", 0) >= 1.0:
                    resolved["unity_asset"] = {"asset_id": unity["asset_id"], "file_path": unity["file_path"], "hash": unity["hash"],
                                               "duration_seconds": unity["duration_seconds"], "source_label": unity.get("source_label") or "示意演示"}
                else:
                    resolved["unity_asset"] = None
                    resolved["fallback"] = "2d_coverage_animation"
            for row in timing.get("sentences", []):
                cues = _split_cues(row["text"], cursor + row["start_seconds"], cursor + row["end_seconds"])
                for cue in cues:
                    cue["sync"] = "sentence_level"
                    cue["highlight"] = list((shot.get("subtitle") or {}).get("highlight", []))
                resolved["subtitles"].extend(cues)
            merged = dict(shot)
            merged.update(resolved)
            shots.append(merged)
        narration_cues = [cue for shot in shots for cue in shot["subtitles"]]
        part = {k: v for k, v in segment.items() if k != "shots"}
        part.update({"start_seconds": cursor, "end_seconds": cursor + duration, "actual_duration_seconds": duration,
                     "audio_path": speech.get("audio_path"), "audio_mode": speech["mode"], "shots": shots,
                     "subtitles": [{"start_seconds": c["start_seconds"], "end_seconds": c["end_seconds"], "text": c["text"], "sync": "sentence_level", "highlight": c["highlight"]} for c in narration_cues]})
        cursor += duration
        final["segments"].append(part)
    final["duration_seconds"] = cursor
    return final


def finalize(storyboard: dict, audio: list[dict], index: dict, choices: dict) -> dict:
    require(storyboard["assessment_revision"] == index["assessment_revision"], "revision_mismatch")
    durations = {a["segment_id"]: a for a in audio}
    require(set(durations) == {s["segment_id"] for s in storyboard["segments"]}, "audio_segment_mismatch")
    final = {**storyboard, "segments": [], "planner": {**storyboard["planner"], "timing_basis": "actual_audio_duration"}, "source_mismatch_policy": "reject_no_fallback"}
    cursor = 0.0
    for segment in storyboard["segments"]:
        speech = durations[segment["segment_id"]]
        duration = speech["duration_seconds"]
        require(isinstance(duration, (int, float)) and duration > 0, "invalid_audio_duration")
        selected = []
        for request in segment["shot_requests"]:
            selected_ids = choices.get(request["shot_id"], {}).get("selected_asset_ids", [])
            for asset_id in selected_ids:
                asset = resolve(index, asset_id=asset_id)
                request_eids = set(segment["required_evidence_ids"])
                if request.get("target"):
                    require(asset.get("defect_id") == request["target"]["defect_id"], "target_mismatch")
                if asset.get("evidence_id"):
                    require(asset["evidence_id"] in request_eids, "claim_evidence_mismatch")
                else:
                    # Unity illustration is allowed only for a resolved observed target.
                    require(asset.get("source_kind") in {"unity_illustration", "unity_reenactment", "chart", "text"}, "unsupported_asset_for_claim")
                    require(asset.get("source_kind") != "unity_illustration" or segment["claim_ids"], "unbound_illustration")
                source_range = asset.get("source_range_seconds")
                if source_range:
                    require(len(source_range) == 2 and source_range[1] > source_range[0], "invalid_source_range")
                selected.append({"asset_id": asset_id, "source_kind": asset["source_kind"], "source_label": asset.get("source_label") or SOURCE_LABELS[asset["source_kind"]], "sim_time": asset.get("sim_time"), "source_range_seconds": source_range, "file_path": asset["file_path"], "hash": asset["hash"], "duration_seconds": asset.get("duration_seconds"), "evidence_id": asset.get("evidence_id"), "render_policy": "freeze_or_combine_never_extend_recording_beyond_evidence_range"})
        if not selected:
            # A labeled text card is an explicit degradation, never an unrelated clip.
            selected = [{"asset_id": None, "source_kind": "text", "source_label": "研判结论", "source_range_seconds": None, "file_path": None, "hash": None, "render_policy": "text_card_due_to_no_eligible_media"}]
        part = dict(segment)
        part.update({"start_seconds": cursor, "end_seconds": cursor + duration, "actual_duration_seconds": duration, "audio_path": speech.get("audio_path"), "audio_mode": speech["mode"], "selected_shots": selected, "subtitles": [{"start_seconds": cursor, "end_seconds": cursor + duration, "text": segment["narration"], "sync": "segment_level"}]})
        cursor += duration
        final["segments"].append(part)
    final["duration_seconds"] = cursor
    final["avatar_status"] = "not_connected"
    return final
