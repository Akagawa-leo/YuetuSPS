"""Shared synthetic fixtures for P1 assessment tests (no field or truth data)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = REPO_ROOT / "assessment" / "examples"


def base_observation(obs_id: str, day: str, **overrides) -> dict:
    obs = {
        "id": obs_id,
        "task": "T-" + day,
        "day": day,
        "capturedSec": 1000.0,
        "stoppedSec": 0.8,
        "frame": "F1",
        "camera": "right",
        "category": "crack",
        "archive": "A-demo-001",
        "decision": "new",
        "source": "inference",
        "xM": 6.0,
        "yM": 2.5,
        "zM": 16.0,
        "confidence": 0.8,
        "lengthMm": 1000.0,
        "widthMm": 2.0,
        "areaCm2": None,
        "coverage": "right-right",
        "missingReason": None,
        "photo": f"obs-{obs_id}/photo.png",
        "wall": "right",
        "stop_id": "stop-1",
        "calibration_version": "CAL-1",
        "length_error_mm": 2.0,
        "width_error_mm": 0.1,
        "area_error_cm2": None,
        "camera_status": "ok",
        "coverage_evidence": "confirmed",
    }
    obs.update(overrides)
    return obs


def base_request(**overrides) -> dict:
    req = {
        "schema_version": "1.0",
        "experiment_id": "exp-demo",
        "archive_id": "A-demo-001",
        "baseline_day": "2026-01-02",
        "review_day": "2026-01-03",
        "fixture": False,
        "tasks": [
            {
                "task_id": "T-2026-01-02",
                "day": "2026-01-02",
                "state": "done",
                "coverage_evidence": "confirmed",
                "detection_valid": True,
            },
            {
                "task_id": "T-2026-01-03",
                "day": "2026-01-03",
                "state": "done",
                "coverage_evidence": "confirmed",
                "detection_valid": True,
            },
        ],
        "observations": [
            base_observation("obs-base", "2026-01-02", decision="new"),
            base_observation(
                "obs-review",
                "2026-01-03",
                decision="matched",
                lengthMm=1010.0,
                widthMm=2.1,
                stop_id="stop-2",
            ),
        ],
    }
    req.update(overrides)
    return req


def fixture_trend_request(**overrides) -> dict:
    req = base_request(
        experiment_id="exp-fixture",
        archive_id="A-demo-001",
        fixture=True,
        comparison={
            "tolerance_length_mm": 5.0,
            "tolerance_width_mm": 0.2,
            "calibration_id": "CAL-1",
        },
    )
    req.update(overrides)
    return req


def load_example(name: str) -> dict:
    return json.loads((EXAMPLES / name).read_text(encoding="utf-8"))


def copy_request(req: dict) -> dict:
    return copy.deepcopy(req)
