"""Source-locked media index. Invalid identifiers never fall back to another clip."""
from __future__ import annotations

from pathlib import Path

from .contracts import SOURCE_LABELS, VideoContractError, file_sha256, identifier, require, validate_handoff


def _probe(ffprobe: str, path: Path) -> dict:
    import json
    import subprocess
    media_arg = str(path)
    if str(ffprobe).lower().endswith(".exe"):
        from .render import windows_path
        media_arg = windows_path(path)
    result = subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", media_arg], capture_output=True, text=True, timeout=30)
    require(result.returncode == 0, "media_probe_failed", result.stderr[-500:])
    data = json.loads(result.stdout)
    duration = data.get("format", {}).get("duration")
    return {"duration_seconds": float(duration) if duration is not None else None, "streams": data.get("streams", [])}


def build_index(handoff: dict, candidates: list[dict] | None = None, *, ffprobe: str = "ffprobe") -> dict:
    validate_handoff(handoff)
    entries = []
    for e in handoff["evidence"]:
        path = e.get("media_ref")
        if not path:
            continue
        item = dict(e)
        item["file_path"] = path
        item["hash"] = file_sha256(path)
        if e.get("media_sha256"):
            require(item["hash"] == e["media_sha256"], "media_hash_mismatch", e["evidence_id"])
        item["source_kind"] = e["kind"]
        item["playability"] = "not_video" if e["kind"] == "inspection_image" else "unchecked"
        entries.append(item)
    for candidate in candidates or []:
        path = candidate.get("file_path")
        require(isinstance(path, str) and Path(path).is_file(), "media_unavailable", str(path))
        identifier(candidate.get("asset_id"), "asset_id")
        kind = candidate.get("source_kind")
        require(kind in SOURCE_LABELS, "invalid_source_kind")
        target_ref = candidate.get("target_ref") or candidate.get("defect_id")
        require(target_ref in {e["defect_id"] for e in handoff["evidence"]}, "target_mismatch")
        item = dict(candidate)
        item["defect_id"] = target_ref
        item["target_ref"] = target_ref
        item["hash"] = file_sha256(path)
        if candidate.get("hash"):
            require(candidate["hash"] == item["hash"], "media_hash_mismatch", candidate["asset_id"])
        item["labels"] = list(dict.fromkeys(candidate.get("labels", []) + [SOURCE_LABELS[kind]]))
        item["duration_seconds"] = candidate.get("recording_duration")
        if Path(path).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            probed = _probe(ffprobe, Path(path))
            item["duration_seconds"] = probed["duration_seconds"]
            item["probe"] = probed
            require(item["duration_seconds"] and item["duration_seconds"] > 0, "invalid_duration", path)
        item["playability"] = "readable"
        entries.append(item)
    ids = [e["asset_id"] for e in entries]
    require(len(ids) == len(set(ids)), "duplicate_asset_id")
    return {"schema_version": "1.0", "inspection_id": handoff["inspection_id"], "assessment_revision": handoff["assessment_revision"], "assets": entries}


def resolve(index: dict, *, evidence_id: str | None = None, asset_id: str | None = None) -> dict:
    if evidence_id is None and asset_id is None:
        raise VideoContractError("source_required", "必须指定证据或素材 ID，禁止默认使用首段视频")
    matches = [a for a in index["assets"] if (evidence_id is None or a.get("evidence_id") == evidence_id) and (asset_id is None or a.get("asset_id") == asset_id)]
    require(len(matches) == 1, "source_unavailable_or_ambiguous", f"evidence={evidence_id},asset={asset_id}")
    return matches[0]
