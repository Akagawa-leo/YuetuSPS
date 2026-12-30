"""Archive-history checks, coverage, comparability and guarded change reading.

P1 interpretation policy
------------------------
1. Association: the caller selects one experiment + archive. Observations are
   linked by that archive key only; task ids never link defects across days.
   Cross-archive rows are rejected by contracts, review observations go to the
   pending-review list, and category / wall / camera / gross-position conflicts
   pause automatic comparison (``needs_review``).
2. Coverage: a missing/unknown coverage marker fails closed. ``partial`` or a
   changed coverage marker does not give a comparable change.
3. Raw delta guard (documented): a raw arithmetic difference is shown only when
   the association is confirmed, both values are recorded non-negative numbers
   of the same fixed unit, camera and wall are compatible, camera status is not
   invalid, and both coverage markers are known (not ``unknown``). Partial or
   differing known coverage may still show a raw delta but is explicitly marked
   ``comparable: false`` / ``raw_only_not_comparable`` and never gets a trend.
4. Definitive trend: only when association is confirmed, both values exist,
   coverage is complete and identical, calibration version is recorded and
   identical, and ``request.fixture`` is true with a configured non-negative
   tolerance + matching comparison calibration id. Without that configuration
   the report only shows the raw delta and ``trend: null``. A visible length or
   area decrease is never interpreted as repair.
"""

from __future__ import annotations

import re

POSITION_TOLERANCE_M = 0.75

CATEGORY_GROUPS = {
    "crack": "crack",
    "裂缝": "crack",
    "seepage": "water",
    "leak": "water",
    "leakage": "water",
    "water": "water",
    "渗水": "water",
    "漏水": "water",
}

METRICS = (
    {
        "key": "length",
        "field": "lengthMm",
        "unit": "mm",
        "error_field": "length_error_mm",
        "tolerance_field": "tolerance_length_mm",
        "primary_group": "crack",
    },
    {
        "key": "width",
        "field": "widthMm",
        "unit": "mm",
        "error_field": "width_error_mm",
        "tolerance_field": "tolerance_width_mm",
        "primary_group": None,
    },
    {
        "key": "area",
        "field": "areaCm2",
        "unit": "cm2",
        "error_field": "area_error_cm2",
        "tolerance_field": "tolerance_area_cm2",
        "primary_group": "water",
    },
)

INVALID_CAMERA_STATUSES = {"failed", "unavailable", "not_ready", "degraded"}


def category_group(category: str | None) -> str | None:
    if category is None:
        return None
    lowered = category.lower()
    return CATEGORY_GROUPS.get(lowered, lowered)


def infer_wall(obs: dict) -> str:
    wall = obs.get("wall")
    if wall in {"left", "right", "crown"}:
        return wall
    if wall == "top":
        return "crown"
    coverage = obs.get("coverage")
    if coverage:
        prefix = coverage.lower().split("-")[0]
        if prefix in {"left", "right", "crown"}:
            return prefix
    camera = obs.get("camera")
    if camera in {"left", "right", "crown"}:
        return camera
    x_m = obs.get("xM")
    if x_m is not None:
        if x_m < -0.05:
            return "left"
        if x_m > 0.05:
            return "right"
    return "unknown"


def coverage_state(obs: dict) -> str:
    """Return complete / partial / unknown for one observation."""
    raw = obs.get("coverage")
    if raw is None:
        return "unknown"
    lowered = raw.lower()
    tokens = set(re.split(r"[-_,/\s]+", lowered))
    evidence = (obs.get("coverage_evidence") or "").lower()
    if "partial" in tokens or "partial" in lowered:
        return "partial"
    if "partial" in evidence:
        return "partial"
    if tokens & {"unknown", "none", "null", "unrecorded"}:
        return "unknown"
    if evidence in {"missing", "unknown", "none"}:
        return "unknown"
    return "complete"


def camera_status_valid(obs: dict) -> bool:
    status = obs.get("camera_status")
    if status is None or status == "unknown" or status == "ok":
        return True
    if status in INVALID_CAMERA_STATUSES:
        return False
    return False


def _position_check(base: dict, review: dict):
    deltas = {}
    for axis in ("xM", "yM", "zM"):
        if base.get(axis) is not None and review.get(axis) is not None:
            deltas[axis] = round(abs(review[axis] - base[axis]), 6)
    conflict = any(delta > POSITION_TOLERANCE_M for delta in deltas.values())
    if base.get("xM") is not None and review.get("xM") is not None:
        bx = base["xM"]
        rx = review["xM"]
        if (bx < -0.05 and rx > 0.05) or (bx > 0.05 and rx < -0.05):
            conflict = True
    return conflict, deltas


def _events(active: list[dict]) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for obs in active:
        if obs.get("stop_id"):
            key = (obs["day"], obs["task"], obs["stop_id"])
            event_id = f"{obs['day']}:stop:{obs['stop_id']}"
        else:
            key = (obs["day"], obs["task"], "obs", obs["id"])
            event_id = f"{obs['day']}:obs:{obs['id']}"
        entry = groups.setdefault(
            key,
            {"day": obs["day"], "event_id": event_id, "stop_id": obs.get("stop_id"), "observation_ids": []},
        )
        entry["observation_ids"].append(obs["id"])
    return sorted(groups.values(), key=lambda item: (item["day"], item["event_id"]))


def _execution_state(day_tasks: list[dict]) -> str:
    states = [task["state"] for task in day_tasks]
    if "done" in states:
        return "done"
    if "failed" in states:
        return "failed"
    if any(state in {"queued", "running"} for state in states):
        return "not_completed"
    return "unknown"


def analyze_history(request: dict) -> dict:
    baseline_day = request["baseline_day"]
    review_day = request["review_day"]
    observations = request["observations"]
    tasks = request["tasks"]

    active = [obs for obs in observations if obs["decision"] != "review"]
    pending_review = [obs for obs in observations if obs["decision"] == "review"]

    base_active = [obs for obs in active if obs["day"] == baseline_day]
    review_active = [obs for obs in active if obs["day"] == review_day]
    base_single = base_active[0] if len(base_active) == 1 else None
    review_single = review_active[0] if len(review_active) == 1 else None

    # --- per-day tasks / observations / not-detected handling -------------
    by_day = {}
    conflicts: list[str] = []
    for day, day_active in ((baseline_day, base_active), (review_day, review_active)):
        day_tasks = [task for task in tasks if task["day"] == day]
        execution = _execution_state(day_tasks)
        if len(day_active) > 1:
            observations_status = "multiple_observations"
            conflicts.append(f"multiple_observations_{day}")
        elif day_active:
            observations_status = "recorded"
        elif execution == "done":
            done_tasks = [task for task in day_tasks if task["state"] == "done"]
            verified = any(
                task.get("coverage_evidence") == "confirmed" and task.get("detection_valid") is True
                for task in done_tasks
            )
            observations_status = "not_detected" if verified else "not_detected_unverified"
        elif execution == "failed":
            observations_status = "task_failed"
        elif execution == "not_completed":
            observations_status = "not_executed"
        else:
            observations_status = "task_unknown"
        if day_active and execution in {"not_completed", "failed"}:
            conflicts.append(f"task_state_inconsistent_{day}")
        by_day[day] = {
            "day": day,
            "task_states": [
                {
                    "task_id": task["task_id"],
                    "state": task["state"],
                    "coverage_evidence": task.get("coverage_evidence"),
                    "detection_valid": task.get("detection_valid"),
                }
                for task in day_tasks
            ],
            "execution": execution,
            "observation_status": observations_status,
            "observation_ids": [obs["id"] for obs in day_active],
        }

    # --- archive / defect association -------------------------------------
    association = {
        "status": "insufficient",
        "same_defect": None,
        "archive_id_matches": True,
        "reasons": [],
        "conflicts": [],
        "insufficient_reasons": [],
        "baseline_id": base_single["id"] if base_single else None,
        "review_id": review_single["id"] if review_single else None,
        "wall": {
            "baseline": infer_wall(base_single) if base_single else None,
            "review": infer_wall(review_single) if review_single else None,
        },
        "category_group": {
            "baseline": category_group(base_single["category"]) if base_single else None,
            "review": category_group(review_single["category"]) if review_single else None,
        },
        "position_deltas_m": {},
    }
    if len(base_active) > 1 or len(review_active) > 1:
        association["conflicts"].extend(
            reason for reason in conflicts if reason.startswith("multiple_observations_")
        )
    if not base_active:
        association["insufficient_reasons"].append("baseline_observation_missing")
    if not review_active:
        association["insufficient_reasons"].append("review_observation_missing")

    if base_single and review_single:
        if base_single.get("archive") != review_single.get("archive"):
            association["archive_id_matches"] = False
            association["conflicts"].append("archive_mismatch")
        if category_group(base_single["category"]) != category_group(review_single["category"]):
            association["conflicts"].append("category_mismatch")
        wall_base = association["wall"]["baseline"]
        wall_review = association["wall"]["review"]
        if wall_base == "unknown" or wall_review == "unknown":
            association["insufficient_reasons"].append("wall_unknown")
        elif wall_base != wall_review:
            association["conflicts"].append("wall_mismatch")
        if base_single["camera"] != review_single["camera"]:
            association["conflicts"].append("camera_mismatch")
        position_conflict, deltas = _position_check(base_single, review_single)
        association["position_deltas_m"] = deltas
        if position_conflict:
            association["conflicts"].append("position_conflict")

    if association["conflicts"]:
        association["status"] = "paused"
        association["same_defect"] = False
        association["reasons"] = list(association["conflicts"])
        conflicts.extend(association["conflicts"])
    elif association["insufficient_reasons"]:
        association["status"] = "insufficient"
        association["same_defect"] = None
        association["reasons"] = list(association["insufficient_reasons"])
    else:
        association["status"] = "confirmed"
        association["same_defect"] = True
        association["reasons"] = []

    # --- one stop / multiple photos counts as one event -------------------
    events = _events(active)
    events_by_day = {
        day: [event for event in events if event["day"] == day] for day in (baseline_day, review_day)
    }
    event_counts = {
        "baseline": {
            "observation_count": len(base_active),
            "stop_event_count": len(events_by_day[baseline_day]),
            "events": events_by_day[baseline_day],
        },
        "review": {
            "observation_count": len(review_active),
            "stop_event_count": len(events_by_day[review_day]),
            "events": events_by_day[review_day],
        },
        "total_observation_count": len(active),
        "total_stop_event_count": len(events),
    }

    analysis = {
        "baseline_day": baseline_day,
        "review_day": review_day,
        "active": active,
        "pending_review": pending_review,
        "baseline_obs": base_single,
        "review_obs": review_single,
        "baseline_observations": base_active,
        "review_observations": review_active,
        "by_day": by_day,
        "association": association,
        "event_counts": event_counts,
        "conflicts": sorted(set(conflicts)),
        "has_conflict": bool(conflicts),
    }
    changes = [
        evaluate_metric(metric, request, analysis)
        for metric in METRICS
    ]
    analysis["changes"] = changes
    analysis["missing_evidence"] = collect_missing_evidence(request, analysis, changes)
    return analysis


def evaluate_metric(metric: dict, request: dict, analysis: dict) -> dict:
    base = analysis["baseline_obs"]
    review = analysis["review_obs"]
    association_ok = analysis["association"]["status"] == "confirmed"

    field = metric["field"]
    error_field = metric["error_field"]
    tolerance_field = metric["tolerance_field"]
    unit = metric["unit"]

    base_value = base.get(field) if base else None
    review_value = review.get(field) if review else None
    base_error = base.get(error_field) if base else None
    review_error = review.get(error_field) if review else None

    if base and review:
        coverage_base = coverage_state(base)
        coverage_review = coverage_state(review)
        camera_same = base["camera"] == review["camera"]
        camera_ok = camera_status_valid(base) and camera_status_valid(review)
        coverage_known = coverage_base != "unknown" and coverage_review != "unknown"
        coverage_complete = coverage_base == "complete" and coverage_review == "complete"
        coverage_equal = bool(base.get("coverage")) and bool(review.get("coverage")) and (
            base["coverage"].lower() == review["coverage"].lower()
        )
        coverage_complete_equal = coverage_complete and coverage_equal
        base_cal = base.get("calibration_version")
        review_cal = review.get("calibration_version")
        calibration_known = bool(base_cal) and bool(review_cal)
        calibration_equal = calibration_known and base_cal == review_cal
    else:
        coverage_base = coverage_state(base) if base else "unknown"
        coverage_review = coverage_state(review) if review else "unknown"
        camera_same = False
        camera_ok = camera_status_valid(base) if base else True
        if review and not camera_ok:
            camera_ok = False
        coverage_known = False
        coverage_complete = False
        coverage_equal = False
        coverage_complete_equal = False
        base_cal = base.get("calibration_version") if base else None
        review_cal = review.get("calibration_version") if review else None
        calibration_known = bool(base_cal) and bool(review_cal)
        calibration_equal = calibration_known and base_cal == review_cal

    comparison = request.get("comparison") or {}
    fixture = bool(request.get("fixture"))
    tolerance = comparison.get(tolerance_field)
    comparison_calibration = comparison.get("calibration_id")
    calibration_substantiated = (
        calibration_equal
        and bool(comparison_calibration)
        and comparison_calibration == base_cal
    )

    guards = {
        "same_defect_association": association_ok,
        "baseline_measurement_present": base_value is not None,
        "review_measurement_present": review_value is not None,
        "unit_consistent": True,  # field names fix mm/cm2 units
        "camera_compatible": bool(base and review and camera_same and camera_ok),
        "wall_compatible": bool(
            base
            and review
            and analysis["association"]["wall"]["baseline"] not in (None, "unknown")
            and analysis["association"]["wall"]["baseline"]
            == analysis["association"]["wall"]["review"]
        ),
        "coverage_range_known": coverage_known,
        "coverage_complete_and_equal": coverage_complete_equal,
        "calibration_recorded_equal": calibration_equal,
    }

    raw_allowed = (
        association_ok
        and base_value is not None
        and review_value is not None
        and camera_ok
        and camera_same
        and coverage_known
    )
    raw_reasons = []
    if not association_ok:
        raw_reasons.append("association_not_confirmed")
    if base_value is None:
        raw_reasons.append("baseline_measurement_missing")
    if review_value is None:
        raw_reasons.append("review_measurement_missing")
    if base and review:
        if not camera_same:
            raw_reasons.append("camera_mismatch")
        if not camera_ok:
            raw_reasons.append("camera_status_invalid")
        if not coverage_known:
            raw_reasons.append("coverage_unknown")
    raw_delta = None
    if raw_allowed:
        raw_delta = round(review_value - base_value, 6)
    comparable = raw_allowed and coverage_complete_equal

    trend_reasons = []
    if not raw_allowed:
        trend_reasons.extend(raw_reasons)
    else:
        if not coverage_complete_equal:
            if coverage_base == "partial" or coverage_review == "partial":
                trend_reasons.append("coverage_partial")
            if coverage_known and not coverage_equal:
                trend_reasons.append("coverage_mismatch")
            if not coverage_known:
                trend_reasons.append("coverage_unknown")
        if not calibration_known:
            trend_reasons.append("calibration_unknown")
        elif not calibration_equal:
            trend_reasons.append("calibration_mismatch")
        if not fixture:
            trend_reasons.append("fixture_not_marked")
        if tolerance is None:
            trend_reasons.append("tolerance_not_configured")
        if not comparison_calibration:
            trend_reasons.append("comparison_calibration_not_configured")
        elif calibration_equal and comparison_calibration != base_cal:
            trend_reasons.append("comparison_calibration_mismatch")

    trend_conditions = (
        raw_allowed
        and coverage_complete_equal
        and calibration_equal
        and fixture
        and tolerance is not None
        and calibration_substantiated
    )
    trend = None
    trend_basis = None
    if trend_conditions:
        difference = review_value - base_value
        if difference > tolerance:
            trend = "increase"
        elif difference < -tolerance:
            trend = "decrease"
        else:
            trend = "stable"
        trend_basis = {
            "type": "fixture_configured_tolerance",
            "fixture": True,
            "tolerance": tolerance,
            "units": unit,
            "calibration_id": comparison_calibration,
        }

    if base_value is None or review_value is None:
        status = "insufficient_measurements"
    elif trend is not None:
        status = "trend_fixture_configured"
    elif raw_delta is None:
        status = "not_comparable"
    elif not comparable:
        status = "raw_only_not_comparable"
    else:
        status = "raw_only_unconfigured"

    if trend == "decrease" and metric["key"] in {"length", "area"}:
        note = "可见尺寸减小不代表病害已修复；需结合人工复查，不能据此判定修复。"
    elif trend is not None:
        note = "该趋势仅在显式测试夹具与已配置容差/标定条件下计算，不代表工程标定或正式结论。"
    elif raw_delta is not None and not comparable:
        note = "仅显示记录值的算术原始差值；覆盖 partial 或覆盖标记不一致，不可比，不判定增长或稳定。"
    elif raw_delta is not None:
        note = "仅显示记录值的算术原始差值；误差阈值/夹具比较条件未配置，不判定增长或稳定。"
    else:
        reason_text = "、".join(sorted(set(raw_reasons))) if raw_reasons else "缺少可比条件"
        note = "未计算原始差值：" + reason_text

    return {
        "metric": metric["key"],
        "field": field,
        "units": unit,
        "baseline_observation_id": base["id"] if base else None,
        "review_observation_id": review["id"] if review else None,
        "baseline_value": base_value,
        "review_value": review_value,
        "baseline_error": base_error,
        "review_error": review_error,
        "baseline_coverage_state": coverage_base,
        "review_coverage_state": coverage_review,
        "baseline_calibration_version": base_cal,
        "review_calibration_version": review_cal,
        "guards": guards,
        "raw_delta_allowed": raw_allowed,
        "raw_delta": raw_delta,
        "raw_delta_reasons": raw_reasons,
        "comparable": comparable,
        "trend": trend,
        "trend_basis": trend_basis,
        "trend_reasons": sorted(set(trend_reasons)),
        "status": status,
        "note": note,
    }


def collect_missing_evidence(request: dict, analysis: dict, changes: list[dict]) -> list[dict]:
    gaps: list[dict] = []

    def add(code: str, message: str, *, day=None, observation_id=None, blocking: bool = True):
        gaps.append(
            {
                "code": code,
                "day": day,
                "observation_id": observation_id,
                "message": message,
                "blocking": blocking,
            }
        )

    baseline_day = request["baseline_day"]
    review_day = request["review_day"]

    for day in (baseline_day, review_day):
        info = analysis["by_day"][day]
        execution = info["execution"]
        if execution == "unknown":
            add("task_state_unknown", "当日无已完成任务记录，无法确认巡检是否执行。", day=day)
        elif execution == "not_completed":
            add("task_not_completed", "任务状态为 queued/running，尚未完成巡检。", day=day)
        elif execution == "failed":
            add("task_failed", "任务状态为 failed，巡检未成功完成。", day=day)
        if info["observation_ids"] and execution != "done":
            if execution == "unknown":
                add(
                    "task_state_unconfirmed",
                    "存在观测但无已完成任务记录，执行状态未确认。",
                    day=day,
                )
        if not info["observation_ids"]:
            if info["observation_status"] == "not_detected_unverified":
                add(
                    "not_detected_unverified",
                    "任务已完成但无观测；缺少目标区域覆盖确认或检测有效性证据，不能判定为未检出。",
                    day=day,
                )

    if analysis["association"]["status"] == "paused":
        add(
            "archive_association_paused",
            "档案关联检查未通过（" + "、".join(analysis["association"]["reasons"]) + "），已暂停自动比较。",
            blocking=True,
        )
    elif analysis["association"]["status"] == "insufficient":
        for reason in analysis["association"]["insufficient_reasons"]:
            if reason == "baseline_observation_missing":
                add("baseline_observation_missing", "基准日缺少该档案的历史观测。", day=baseline_day)
            elif reason == "review_observation_missing":
                add("review_observation_missing", "复查日缺少该档案的观测。", day=review_day)
            elif reason == "wall_unknown":
                add("wall_unknown", "观测墙面无法确定，不能确认同一病害。")

    for obs in analysis["active"]:
        day = obs["day"]
        obs_id = obs["id"]
        cov = coverage_state(obs)
        if cov == "unknown":
            add("coverage_unknown", "无覆盖证据或覆盖标记未知，不能确认目标区域覆盖。", day=day, observation_id=obs_id)
        elif cov == "partial":
            add("coverage_partial", "覆盖不完整（partial）或存在断段/遮挡，不给出确定变化。", day=day, observation_id=obs_id)
        if not camera_status_valid(obs):
            add(
                "camera_status_invalid",
                f"相机状态为 {obs.get('camera_status')}，测量有效性不可确认。",
                day=day,
                observation_id=obs_id,
            )
        if obs.get("photo") is None:
            add(
                "photo_reference_missing",
                "原图引用缺失或无法在允许的档案根目录内核对。",
                day=day,
                observation_id=obs_id,
            )
        if not obs.get("calibration_version"):
            add(
                "calibration_unknown",
                "标定版本未记录（null/unknown），不判增长或稳定。",
                day=day,
                observation_id=obs_id,
            )
        if obs.get("widthMm") is None:
            add("width_unavailable", "宽度未记录（补充字段）。", day=day, observation_id=obs_id, blocking=False)
        group = category_group(obs["category"])
        if group == "crack":
            if obs.get("lengthMm") is None:
                add("length_missing", "裂缝长度缺失，不能进行尺寸变化比较。", day=day, observation_id=obs_id)
            elif obs.get("length_error_mm") is None:
                add(
                    "measurement_error_unknown",
                    "长度测量误差未记录（null/unknown）。",
                    day=day,
                    observation_id=obs_id,
                    blocking=False,
                )
        if group == "water":
            if obs.get("areaCm2") is None:
                add("area_missing", "渗水面积缺失，不能进行面积变化比较。", day=day, observation_id=obs_id)
            elif obs.get("area_error_cm2") is None:
                add(
                    "measurement_error_unknown",
                    "面积测量误差未记录（null/unknown）。",
                    day=day,
                    observation_id=obs_id,
                    blocking=False,
                )

    base = analysis["baseline_obs"]
    review = analysis["review_obs"]
    if base and review:
        if base.get("calibration_version") and review.get("calibration_version") and (
            base["calibration_version"] != review["calibration_version"]
        ):
            add(
                "calibration_mismatch",
                "基准日与复查日标定版本不一致，不给出确定变化。",
            )
        if (
            coverage_state(base) != "unknown"
            and coverage_state(review) != "unknown"
            and base.get("coverage")
            and review.get("coverage")
            and base["coverage"].lower() != review["coverage"].lower()
        ):
            add(
                "coverage_mismatch",
                "基准日与复查日覆盖标记不一致，仅可查看原始记录值。",
            )

    for change in changes:
        if change["status"] == "raw_only_unconfigured" and change["metric"] in {"length", "width", "area"}:
            add(
                "trend_conditions_not_configured",
                f"{change['metric']} 仅能显示原始差值：误差容差、标定与夹具比较条件未配置。",
                blocking=True,
            )

    for obs in analysis["pending_review"]:
        add(
            "pending_review",
            "未归入档案的 review 观测，需人工复核，不作为历史事实参与比较。",
            day=obs["day"],
            observation_id=obs["id"],
            blocking=True,
        )

    deduped = {}
    for gap in gaps:
        key = (gap["code"], gap["day"], gap["observation_id"])
        if key not in deduped:
            deduped[key] = gap
    return sorted(
        deduped.values(),
        key=lambda item: (
            item["day"] or "",
            item["observation_id"] or "",
            item["code"],
        ),
    )
