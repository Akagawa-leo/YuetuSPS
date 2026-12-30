"""Deterministic P2 evidence-tool fixtures (test data only, never shipped truth).

The main fixture from the P2 taskbook: four patrol periods with crack widths
``0.19, 0.20, 0.20, 0.28`` mm and calibration versions ``A/A/A/B``.  The
baseline report compares period 3 (0.20 mm, CAL-A) and period 4 (0.28 mm,
CAL-B), so a raw arithmetic difference (+0.08 mm) exists but calibration is not
comparable.  ``with_neighbors=True`` adds declared same-batch comparison targets
whose widths move in the same raw direction on the aligned periods; the
``with_neighbors=False`` variant keeps the target records identical but has no
comparison targets, so the tools must return ``no_records`` instead of
inventing neighbor evidence.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from .contracts import validate_request
from .p2_tools import CONTEXT_SCHEMA_VERSION, TOOL_NAMES
from .report import build_report

EXPERIMENT_ID = "exp-crack-4p"
ARCHIVE_ID = "A-crack-4p"
DAYS = ("2026-01-02", "2026-01-03", "2026-01-04", "2026-01-05")
WIDTHS_MM = (0.19, 0.20, 0.20, 0.28)
CALIBRATIONS = ("CAL-A", "CAL-A", "CAL-A", "CAL-B")
OBSERVATION_IDS = ("obs-p1", "obs-p2", "obs-p3", "obs-p4")
SAME_BATCH = "BATCH-2026-W01"
NEIGHBOR_ARCHIVES = ("A-crack-4p-N1", "A-crack-4p-N2")
NEIGHBOR_WIDTHS_MM = {
    "A-crack-4p-N1": (0.18, 0.19, 0.19, 0.26),
    "A-crack-4p-N2": (0.17, 0.18, 0.18, 0.25),
}
NEIGHBOR_DISTANCES_M = {"A-crack-4p-N1": 1.2, "A-crack-4p-N2": 2.1}


def _observation(
    obs_id: str,
    index: int,
    archive_id: str,
    width_mm: float,
    *,
    calibration: str | None = None,
    decision: str | None = None,
) -> dict:
    day = DAYS[index]
    return {
        "id": obs_id,
        "task": "T-" + day,
        "day": day,
        "capturedSec": 1000.0 + index * 120.0,
        "stoppedSec": 0.8,
        "frame": "F" + str(index + 1),
        "camera": "right",
        "category": "crack",
        "archive": archive_id,
        "decision": decision or ("new" if index == 0 else "matched"),
        "source": "inference",
        "xM": 6.0,
        "yM": 2.5,
        "zM": 16.0,
        "confidence": 0.85,
        "lengthMm": 1000.0,
        "widthMm": width_mm,
        "areaCm2": None,
        "coverage": "right-right",
        "missingReason": None,
        "photo": f"obs-{obs_id}/photo.png",
        "wall": "right",
        "stop_id": "stop-1",
        "calibration_version": calibration if calibration is not None else CALIBRATIONS[index],
        "length_error_mm": 2.0,
        "width_error_mm": 0.01,
        "area_error_cm2": None,
        "camera_status": "ok",
        "coverage_evidence": "confirmed",
    }


def target_observations() -> list[dict]:
    return [
        _observation(OBSERVATION_IDS[index], index, ARCHIVE_ID, WIDTHS_MM[index])
        for index in range(len(DAYS))
    ]


def neighbor_observations() -> list[dict]:
    result = []
    for archive_id in NEIGHBOR_ARCHIVES:
        widths = NEIGHBOR_WIDTHS_MM[archive_id]
        for index in range(len(DAYS)):
            obs_id = f"{archive_id}-p{index + 1}"
            result.append(_observation(obs_id, index, archive_id, widths[index]))
    return result


def build_four_period_fixture(with_neighbors: bool = True) -> dict:
    """Build ``request``, validated ``report``/``status`` and ``context``."""
    target_obs = target_observations()
    by_day = {obs["day"]: obs for obs in target_obs}
    baseline_day, review_day = DAYS[2], DAYS[3]
    request_raw = {
        "schema_version": "1.0",
        "experiment_id": EXPERIMENT_ID,
        "archive_id": ARCHIVE_ID,
        "baseline_day": baseline_day,
        "review_day": review_day,
        "fixture": True,
        "comparison": {
            "tolerance_length_mm": 2.0,
            "tolerance_width_mm": 0.02,
            "tolerance_area_cm2": None,
            "calibration_id": "CAL-A",
        },
        "tasks": [
            {
                "task_id": "T-" + day,
                "day": day,
                "state": "done",
                "coverage_evidence": "confirmed",
                "detection_valid": True,
            }
            for day in (baseline_day, review_day)
        ],
        "observations": [copy.deepcopy(by_day[baseline_day]), copy.deepcopy(by_day[review_day])],
    }
    request = validate_request(request_raw)
    report, status = build_report(request)

    targets = [
        {
            "archive_id": ARCHIVE_ID,
            "role": "target",
            "same_batch": SAME_BATCH,
            "region": "right-wall-z16",
            "wall": "right",
            "category_group": "crack",
            "category": "crack",
            "note": "target crack in four-period fixture",
        }
    ]
    observations = copy.deepcopy(target_obs)
    coverage = []
    for index, day in enumerate(DAYS):
        coverage.append(
            {
                "archive_id": ARCHIVE_ID,
                "day": day,
                "task_id": "T-" + day,
                "task_state": "done",
                "coverage": "confirmed",
                "detection_valid": True,
                "reason": "fixture coverage confirmed",
            }
        )
    neighbor_obs = []
    if with_neighbors:
        neighbor_obs = neighbor_observations()
        for archive_id in NEIGHBOR_ARCHIVES:
            targets.append(
                {
                    "archive_id": archive_id,
                    "role": "comparison",
                    "relation": "same_batch_control",
                    "same_batch": SAME_BATCH,
                    "distance_m": NEIGHBOR_DISTANCES_M[archive_id],
                    "region": "right-wall-z16",
                    "wall": "right",
                    "category_group": "crack",
                    "category": "crack",
                    "note": "same-batch comparison control target",
                }
            )
            for day in DAYS:
                coverage.append(
                    {
                        "archive_id": archive_id,
                        "day": day,
                        "task_id": "T-" + day,
                        "task_state": "done",
                        "coverage": "confirmed",
                        "detection_valid": True,
                        "reason": "fixture comparison coverage confirmed",
                    }
                )
        observations.extend(neighbor_obs)

    context = {
        "schema_version": CONTEXT_SCHEMA_VERSION,
        "experiment_id": EXPERIMENT_ID,
        "archive_id": ARCHIVE_ID,
        "cutoff_date": DAYS[-1],
        "permissions": {"read": True, "tools": list(TOOL_NAMES), "archives": None},
        "related_targets": targets,
        "observations": observations,
        "coverage": coverage,
    }
    return {
        "request": request,
        "report": report,
        "status": status,
        "context": context,
        "target_observations": copy.deepcopy(target_obs),
        "neighbor_observations": copy.deepcopy(neighbor_obs),
        "report_days": {"baseline_day": baseline_day, "review_day": review_day},
        "archive_id": ARCHIVE_ID,
        "experiment_id": EXPERIMENT_ID,
        "neighbor_archive_ids": list(NEIGHBOR_ARCHIVES) if with_neighbors else [],
        "days": list(DAYS),
        "widths_mm": list(WIDTHS_MM),
        "calibrations": list(CALIBRATIONS),
    }


def write_four_period_context(path, with_neighbors: bool = True) -> tuple[dict, Path]:
    fixture = build_four_period_fixture(with_neighbors=with_neighbors)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(fixture["context"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return fixture, target


def build_four_period_toolbox(with_neighbors: bool = True, **kwargs):
    from .p2_tools import build_toolbox

    fixture = build_four_period_fixture(with_neighbors=with_neighbors)
    toolbox = build_toolbox(fixture["report"], context=fixture["context"], **kwargs)
    return fixture, toolbox


def write_four_period_inputs(directory, with_neighbors: bool = True) -> dict:
    """Write reproducible temporary fixture files for CLI/parent integration.

    Writes ``request.json``, ``context.json``, ``report.json`` and ``status.json``
    under the explicitly supplied directory and returns their paths with the
    fixture.  Callers should point this at a scratch/test directory, never at
    existing archives or saved reports.
    """
    fixture = build_four_period_fixture(with_neighbors=with_neighbors)
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, value in (
        ("request.json", fixture["request"]),
        ("context.json", fixture["context"]),
        ("report.json", fixture["report"]),
        ("status.json", fixture["status"]),
    ):
        target = root / name
        target.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        paths[name] = str(target)
    return {**fixture, "files": paths}
