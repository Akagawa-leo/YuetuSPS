"""Hard evidence gates plus explainable multi-shot soft scoring."""
from __future__ import annotations

from .contracts import SOURCE_LABELS, require

WEIGHTS = {"visibility": .35, "semantic_match": .25, "composition": .20, "stability": .10, "sharpness": .10}
AREA_RANGES = {"wide_location": (.02, .35), "observation_detail": (.08, .75), "historical_comparison": (.08, .75), "close_up": (.20, .85)}


def qualify(candidate: dict, request: dict, allowed_assets: list[dict]) -> list[str]:
    reasons = []
    asset = next((a for a in allowed_assets if a["asset_id"] == candidate.get("asset_id")), None)
    if asset is None:
        return ["unregistered_asset"]
    metrics = candidate.get("quality_metrics", {})
    target = request.get("target")
    if target and (candidate.get("target_ref") or candidate.get("defect_id")) != target.get("defect_id"):
        reasons.append("target_mismatch")
    if request.get("scene_time") and candidate.get("sim_time") != request["scene_time"]:
        reasons.append("scene_time_mismatch")
    if candidate.get("source_kind") not in SOURCE_LABELS:
        reasons.append("unknown_source")
    if candidate.get("playability", asset.get("playability")) not in {"readable", "not_video", "passed"}:
        reasons.append("not_playable")
    if metrics.get("collision", False):
        reasons.append("camera_collision")
    if target and metrics.get("target_visible") is False:
        reasons.append("target_not_visible")
    if request.get("view_constraints", {}).get("same_pose_for_comparison") and not candidate.get("comparison_pose_id"):
        reasons.append("comparison_pose_missing")
    return reasons


def score(candidate: dict, request: dict) -> float | None:
    metrics = candidate.get("quality_metrics", {})
    try:
        values = {key: float(metrics[key]) for key in WEIGHTS}
    except (KeyError, TypeError, ValueError):
        return None
    if not all(0 <= value <= 1 for value in values.values()):
        return None
    area = metrics.get("visible_area_ratio")
    if isinstance(area, (float, int)):
        low, high = AREA_RANGES.get(request.get("semantic_role"), (.03, .85))
        area_fit = 1.0 if low <= area <= high else max(0.0, 1 - min(abs(area - low), abs(area - high)) / max(high, .01))
        values["composition"] = .6 * values["composition"] + .4 * area_fit
    return round(sum(WEIGHTS[key] * values[key] for key in WEIGHTS), 6)


def choose(candidates: list[dict], request: dict, allowed_assets: list[dict], *, max_shots: int = 2) -> dict:
    reviewed = []
    for candidate in candidates:
        reasons = qualify(candidate, request, allowed_assets)
        item = {**candidate, "rejection_reasons": reasons, "score": None if reasons else score(candidate, request)}
        if not reasons and item["score"] is None:
            item["rejection_reasons"] = ["quality_metrics_missing_or_invalid"]
        reviewed.append(item)
    eligible = [c for c in reviewed if not c["rejection_reasons"]]
    eligible.sort(key=lambda c: (-c["score"], c["asset_id"]))
    chosen = []
    for candidate in eligible:
        if len(chosen) >= max_shots:
            break
        # Prefer complementary poses, but never trade away source/target validity.
        if chosen and candidate.get("camera_pose_id") in {c.get("camera_pose_id") for c in chosen}:
            continue
        chosen.append(candidate)
    return {"shot_id": request["shot_id"], "status": "selected" if chosen else "unavailable", "selected_asset_ids": [c["asset_id"] for c in chosen], "candidates": reviewed, "weights": WEIGHTS, "weights_status": "initial_unvalidated_configuration"}


def reshoot_action(rejection_reasons: list[str]) -> str:
    if "camera_collision" in rejection_reasons:
        return "increase_wall_clearance"
    if "target_not_visible" in rejection_reasons:
        return "change_azimuth_and_check_occlusion"
    if "scene_time_mismatch" in rejection_reasons or "target_mismatch" in rejection_reasons:
        return "reject_do_not_substitute"
    if "comparison_pose_missing" in rejection_reasons:
        return "cancel_unverified_historical_reenactment"
    return "use_original_image_chart_or_text"
