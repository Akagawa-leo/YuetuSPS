"""Read-only adapter from existing P1 reports to a frozen video handoff."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from .contracts import ADAPTER_VERSION, SCHEMA_VERSION, atomic_json, contained_path, digest, file_sha256, identifier, validate_handoff

WALL = {"left": "左侧墙面", "right": "右侧墙面", "crown": "拱顶", "top": "拱顶", "front": "前方", "unknown": "位置待复核"}
CATEGORY = {"crack": "疑似裂缝", "seepage": "疑似渗漏", "leak": "疑似漏水", "water": "疑似渗漏"}
METRIC = {"length": ("长度", "length_error_mm", "lengthMm"), "width": ("宽度", "width_error_mm", "widthMm"), "area": ("面积", "area_error_cm2", "areaCm2")}


def _number(value):
    return "未记录" if value is None else f"{value:g}"


def _observation_claim(fact: dict, evidence_id: str) -> dict:
    wall = fact.get("wall_inferred") or fact.get("wall")
    location = WALL.get(wall, "位置待复核")
    category = CATEGORY.get(fact.get("category_group"), f"疑似{fact.get('category', '异常')}")
    limitations = []
    if fact.get("wall") is None:
        limitations.append("墙面由相机观测推定")
    if fact.get("coverage_state") != "full":
        limitations.append("仅针对已记录的部分覆盖区域")
    if fact.get("calibration_version") is None:
        limitations.append("尺寸未标定，不用于现场阈值判断")
    measures = []
    for metric, (name, error, field) in METRIC.items():
        value = fact.get(field)
        if value is None:
            continue
        unit = "mm" if metric != "area" else "cm2"
        measures.append({
            "metric": metric, "name": name, "value": value, "unit": unit,
            "measurement_status": "recorded_unverified_calibration" if fact.get("calibration_version") is None else "recorded",
            "error": fact.get(error), "error_unit": unit if fact.get(error) is not None else None,
            "observation_id": fact["id"], "coverage_state": fact.get("coverage_state"),
            "calibration_version": fact.get("calibration_version"),
        })
    return {
        "type": "observation", "defect_id": fact["archive"],
        "text": f"{fact['day']} 的{location}记录一处{category}。",
        "status": "partial" if limitations else "supported",
        "evidence_ids": [evidence_id], "conditions": ["仅针对本轮有效记录"], "limitations": limitations,
        "priority": "report_focus", "measurements": measures,
    }


def _change_claim(change: dict, baseline_eid: str, review_eid: str) -> dict:
    name, _, _ = METRIC.get(change["metric"], (change["metric"], "", ""))
    unit = change["units"]
    b, r, d = change.get("baseline_value"), change.get("review_value"), change.get("raw_delta")
    limitations = ["原始差值不是增长结论，未判定病害发展趋势"]
    conditions = ["两期覆盖或标定条件不满足可比要求"]
    if change.get("comparable") is True and change.get("trend") is not None:
        text = f"{name}按已配置条件判为{change['trend']}。"
        limitations = ["变化判断仅适用于本次仿真及已声明条件"]
        conditions = [change.get("trend_basis") or "按研判版本中的比较条件"]
        status = "partial"
    elif d is not None:
        text = f"两期{name}记录值分别为 {_number(b)} 和 {_number(r)} {unit}，原始算术差值为 {d:+g} {unit}；不可比，不判趋势。"
        status = "unknown"
    else:
        text = f"{name}两期测量不足，不能计算差值或判断变化。"
        status = "unknown"
    return {
        "type": "historical_change", "text": text, "status": status,
        "evidence_ids": [baseline_eid, review_eid], "conditions": conditions, "limitations": limitations,
        "priority": "report_focus" if d is not None else "optional",
        "measurement_status": "raw_difference_not_comparable" if d is not None else "missing",
        "measurements": [{"metric": change["metric"], "value": d, "unit": unit, "measurement_status": "raw_difference_not_trend", "error": None}] if d is not None else [],
    }


def _append_v11_sections(report, claims, inspection_id, assessment_id):
    overall = report["overall_analysis"]
    risk = report["future_risk"]

    def add(section, title, text, rows, boundary):
        claims.append({
            "claim_id": f"C-{assessment_id}-{len(claims) + 1:03d}",
            "inspection_id": inspection_id, "assessment_revision": assessment_id,
            "defect_id": report["archive_id"], "type": "rule_result" if section == "overall" else "scenario",
            "text": text, "status": "supported" if report["status"] == "complete" else "partial",
            "evidence_ids": [], "conditions": [], "limitations": [boundary],
            "priority": "report_focus", "measurements": [],
            "report_card": {"section": section, "title": title, "rows": rows, "source_assessment_id": assessment_id},
        })

    add("overall", "总体分析", overall["summary"], [
        ["当前结论", overall["summary"]],
        ["优先补查", overall["recheck_conditions"][0]],
    ], overall["scope"])
    for branch in risk["branches"]:
        add("risk", branch["title"], branch["condition"], [
            ["触发条件", branch["condition"]],
            ["观察信号", branch["trackable_conditions"][0]],
            ["复查动作", branch["recheck_conditions"][0]],
            ["转复核条件", branch["escalation_conditions"][0]],
        ], risk["disclaimer"])


def export_handoff(reports: list[dict], asset_root: str | Path) -> dict:
    if isinstance(reports, dict):
        reports = [reports]
    if not reports:
        raise ValueError("至少需要一份研判报告")
    reports = sorted(reports, key=lambda r: (r["experiment_id"], r["assessment_id"]))
    experiment_ids = {r["experiment_id"] for r in reports}
    if len(experiment_ids) != 1:
        raise ValueError("一个视频交接包只能包含同一巡检实验")
    inspection_id = next(iter(experiment_ids))
    claims, evidence, sources, refs, missing = [], [], [], [], []
    latest_day = ""
    revisions = []
    counts = Counter()
    coverage_states = set()
    for report in reports:
        assessment_id = identifier(report["assessment_id"], "assessment_id")
        refs.append(assessment_id)
        revisions.append({"assessment_id": assessment_id, "report_hash": digest(report), "status": report["status"]})
        latest_day = max(latest_day, report["review_day"])
        versions = report.get("versions", {})
        source_map = {}
        for source in report.get("sources", []):
            sid = f"SRC-{assessment_id}-{len(source_map) + 1:03d}"
            source_map[source.get("ref", source.get("source_id", ""))] = sid
            sources.append({"source_id": sid, "assessment_id": assessment_id, **source})
        for gap in report.get("missing_evidence", []):
            missing.append({"assessment_id": assessment_id, **gap})
        obs_by_id = {o["id"]: o for o in report.get("observed_facts", [])}
        evidence_by_obs = {}
        for obs in report.get("observed_facts", []):
            oid = identifier(obs["id"], "observation_id")
            counts[CATEGORY.get(obs.get("category_group"), obs.get("category", "unknown"))] += 1
            coverage_states.add(obs.get("coverage_state", "unknown"))
            eid = f"E-{oid}"
            item = {
                "evidence_id": eid, "kind": "inspection_image", "observation_id": oid,
                "defect_id": obs["archive"], "asset_id": f"V-{oid}",
                "source_range_seconds": None, "sim_time": obs["day"], "sim_seconds": obs["capturedSec"],
                "camera_id": obs["camera"], "frame_id": obs["frame"],
                "world_position": {"x_m": obs["xM"], "y_m": obs["yM"], "z_m": obs["zM"], "position_error_m": None},
                "wall": obs.get("wall") or obs.get("wall_inferred"), "wall_inferred": obs.get("wall") is None,
                "snapshot_ref": None, "capture_capability": "unverified",
                "source_label": "模拟巡检照片", "measurement_support": True,
            }
            if obs.get("photo"):
                photo = contained_path(asset_root, obs["photo"])
                item.update({"media_ref": str(photo), "media_sha256": file_sha256(photo)})
            else:
                item.update({"media_ref": None, "media_sha256": None})
            evidence.append(item)
            evidence_by_obs[oid] = eid
            claim = _observation_claim(obs, eid)
            claim.update({"claim_id": f"C-{assessment_id}-{len(claims) + 1:03d}", "inspection_id": inspection_id, "assessment_revision": assessment_id})
            claims.append(claim)
        for change in report.get("changes", []):
            b, r = change.get("baseline_observation_id"), change.get("review_observation_id")
            if b not in evidence_by_obs or r not in evidence_by_obs:
                continue
            claim = _change_claim(change, evidence_by_obs[b], evidence_by_obs[r])
            claim.update({
                "claim_id": f"C-{assessment_id}-{len(claims) + 1:03d}", "inspection_id": inspection_id,
                "assessment_revision": assessment_id, "defect_id": obs_by_id[r]["archive"],
                "change_status": change["status"], "trend": change.get("trend"),
            })
            claims.append(claim)
        if report.get("schema_version") in ("1.1", "1.2") or (
            "overall_analysis" in report and "future_risk" in report
        ):
            _append_v11_sections(report, claims, inspection_id, assessment_id)
        # Preserve action texts without upgrading them into maintenance orders.
        for i, action in enumerate(report.get("followup_actions", []), 1):
            eids = [evidence_by_obs[o["id"]] for o in report.get("observed_facts", []) if o["day"] == report["review_day"]]
            if not eids:
                eids = list(evidence_by_obs.values())
            claims.append({
                "claim_id": f"C-{assessment_id}-{len(claims) + 1:03d}", "inspection_id": inspection_id,
                "assessment_revision": assessment_id, "defect_id": report["archive_id"], "type": "recommendation",
                "text": action, "status": "supported", "evidence_ids": eids, "conditions": ["建议人工复核，不是自动维修指令"],
                "limitations": [], "priority": "report_focus" if i == 1 else "optional", "measurements": [],
            })
    frozen_revision = "rev-" + digest(revisions)[:20]
    for claim in claims:
        claim["assessment_revision"] = frozen_revision
    doc = {
        "schema_version": SCHEMA_VERSION, "inspection_id": inspection_id,
        "assessment_revision": frozen_revision, "as_of_sim_time": latest_day,
        "defect_id": reports[0]["archive_id"] if len({r["archive_id"] for r in reports}) == 1 else None,
        "observation_ids": sorted(e["observation_id"] for e in evidence if e["observation_id"]),
        "summary": {
            "coverage_status": "partial" if coverage_states != {"full"} else "full",
            "coverage_basis": "observation_coverage_states_not_route_coverage",
            "counts_by_class": dict(sorted(counts.items())), "count_basis": "recorded_observations_in_selected_assessments_not_route_defects",
            "observation_count": sum(counts.values()), "assessment_count": len(reports),
            "task_execution": "unknown" if any(r.get("day_findings", {}).get("review", {}).get("execution") == "unknown" for r in reports) else "recorded",
        },
        "claims": claims, "evidence": evidence, "assessment_refs": refs, "assessment_revisions": revisions,
        "scenario_refs": [], "sources": sources, "missing_evidence": missing,
        "status": "partial" if missing or any(r["status"] != "complete" for r in reports) else "complete",
        "adapter": {"version": ADAPTER_VERSION, "model_version": [r.get("versions", {}).get("model") for r in reports], "kb_version": [r.get("versions", {}).get("knowledge") for r in reports]},
        "disclosure": "本包来自 Unity 仿真巡检档案，不是现场工程安全评估。",
    }
    return validate_handoff(doc)


def export_file(report_path: str | Path, asset_root: str | Path, output_path: str | Path) -> dict:
    from .contracts import read_json
    doc = export_handoff(read_json(report_path), asset_root)
    atomic_json(output_path, doc)
    return doc
