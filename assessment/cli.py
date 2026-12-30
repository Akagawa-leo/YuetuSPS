"""Unified offline CLI entry point for P1 assessment.

Examples::

    python -m assessment.cli --input snapshot.json --out LocalData/Assessment
    python -m assessment.cli --archive-store LocalData/验证记录/Unified/Inspection \\
        --experiment <id> --archive A-<id> \\
        --baseline-day 2026-01-02 --review-day 2026-01-03 \\
        --tasks-dir LocalData/验证记录/Unified/tasks --out LocalData/Assessment

Reports are written to ``<out>/<experiment_id>/<assessment_id>/`` containing
``input.json``, ``result.json``, ``status.json`` and the deterministic readable
``report.md``. Files are written to a temporary name in the target directory and
atomically replaced. Re-submitting the same snapshot and configuration versions
reuses an existing valid report (including a matching ``report.md``).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from .archive_adapter import load_archive_request
from .contracts import (
    ContractError,
    input_hash,
    load_json_file,
    validate_report,
    validate_request,
    validate_status,
)
from .references import load_reference_seed
from .report import build_report
from .report_context import model_review
from .report_markdown import render_report_markdown


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m assessment.cli",
        description="Offline P1 assessment CLI (stdlib only, deterministic).",
    )
    parser.add_argument("--input", help="validated JSON snapshot path")
    parser.add_argument("--archive-store", help="Unity B-side Archive base path (contains exp-<experiment>)")
    parser.add_argument("--experiment", help="explicit experiment id")
    parser.add_argument("--archive", help="explicit B-side archive id")
    parser.add_argument("--baseline-day", help="baseline simulation date YYYY-MM-DD")
    parser.add_argument("--review-day", help="review simulation date YYYY-MM-DD (later)")
    parser.add_argument("--tasks-dir", help="optional explicit Unity task records directory (T*.json only)")
    parser.add_argument(
        "--reference-seed",
        help="optional reference seed JSON (default assessment/knowledge/reference_seed.json)",
    )
    parser.add_argument("--out", required=True, help="assessment output root (LocalData/Assessment)")
    return parser


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=".tmp-", suffix=path.suffix or ".txt"
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, data: object) -> None:
    _atomic_write_text(
        path,
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n",
    )


def _sweep_stale_temp_files(target: Path) -> None:
    if not target.is_dir():
        return
    for entry in target.iterdir():
        if (
            entry.name.startswith(".tmp-")
            and entry.name.endswith((".json", ".md"))
            and (entry.is_file() or entry.is_symlink())
        ):
            try:
                entry.unlink()
            except FileNotFoundError:
                pass


def _without_generated_at(document: dict) -> dict:
    return {key: value for key, value in document.items() if key != "generated_at"}


def _load_existing(
    target: Path,
    request: dict,
    expected_versions: dict,
    expected_id: str,
    fresh_report: dict,
    fresh_status: dict,
):
    input_path = target / "input.json"
    result_path = target / "result.json"
    status_path = target / "status.json"
    report_md_path = target / "report.md"
    if not (
        input_path.is_file()
        and result_path.is_file()
        and status_path.is_file()
        and report_md_path.is_file()
    ):
        return None
    try:
        existing_input = load_json_file(input_path)
        existing_result = load_json_file(result_path)
        existing_status = load_json_file(status_path)
        existing_markdown = report_md_path.read_text(encoding="utf-8")
        validate_request(existing_input)
        validate_report(existing_result)
        validate_status(existing_status)
    except (ContractError, OSError, UnicodeDecodeError):
        return None
    if existing_input != request:
        return None
    if existing_status.get("input_hash") != input_hash(request):
        return None
    if existing_result.get("assessment_id") != existing_status.get("assessment_id"):
        return None
    if existing_result.get("assessment_id") != expected_id:
        return None
    if existing_result.get("status") != existing_status.get("report_status"):
        return None
    if existing_result.get("versions") != expected_versions or existing_status.get(
        "versions"
    ) != expected_versions:
        return None
    result_generated_at = existing_result.get("generated_at")
    status_generated_at = existing_status.get("generated_at")
    if (
        not isinstance(result_generated_at, str)
        or not result_generated_at
        or result_generated_at != status_generated_at
    ):
        return None
    if _without_generated_at(existing_result) != _without_generated_at(fresh_report):
        return None
    if _without_generated_at(existing_status) != _without_generated_at(fresh_status):
        return None
    if existing_markdown != render_report_markdown(existing_result):
        return None
    return existing_result, existing_status


def _resolve_request(args) -> dict:
    archive_flags = {
        "--archive-store": args.archive_store,
        "--experiment": args.experiment,
        "--archive": args.archive,
        "--baseline-day": args.baseline_day,
        "--review-day": args.review_day,
        "--tasks-dir": args.tasks_dir,
    }
    if args.input:
        used = [name for name, value in archive_flags.items() if value is not None]
        if used:
            raise ContractError("mixed_input_modes", f"--input cannot be combined with {used}")
        raw = load_json_file(Path(args.input))
        return validate_request(raw)

    missing = [name for name, value in archive_flags.items() if value is None and name != "--tasks-dir"]
    if missing:
        raise ContractError("missing_archive_arguments", f"archive mode requires {missing}")
    return load_archive_request(
        args.archive_store,
        args.experiment,
        args.archive,
        args.baseline_day,
        args.review_day,
        tasks_dir=args.tasks_dir,
    )


def _attach_model_result(target, report, payload):
    result = model_review(report)
    payload['model_review'] = result
    if result['status'] != 'disabled':
        result = {'assessment_id': report['assessment_id'], **result}
        _atomic_write_json(target / 'model_review.json', result)
        payload['files']['model_review'] = str(target / 'model_review.json')


def main(argv=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        out_root = Path(args.out)
        if out_root.exists() and not out_root.is_dir():
            raise ContractError("output_path_invalid", f"{args.out} is not a directory")
        request = _resolve_request(args)
        reference = load_reference_seed(
            args.reference_seed, explicit=args.reference_seed is not None
        )
        report, status = build_report(request, reference=reference)
        expected_versions = report['versions']
        target = out_root / request["experiment_id"] / report["assessment_id"]

        existing = _load_existing(
            target, request, expected_versions, report["assessment_id"], report, status
        )
        if existing is not None:
            existing_result, existing_status = existing
            payload = {
                "assessment_id": existing_result["assessment_id"],
                "experiment_id": existing_result["experiment_id"],
                "archive_id": existing_result["archive_id"],
                "report_status": existing_result["status"],
                "reused": True,
                "report_dir": str(target),
                "files": {
                    "input": str(target / "input.json"),
                    "result": str(target / "result.json"),
                    "status": str(target / "status.json"),
                    "report_md": str(target / "report.md"),
                },
                "reference_seed": existing_result.get("reference_seed"),
                "generated_at": existing_status["generated_at"],
            }
            _attach_model_result(target, existing_result, payload)
            print(json.dumps(payload, ensure_ascii=False))
            return 0

        _sweep_stale_temp_files(target)
        _atomic_write_json(target / "input.json", request)
        _atomic_write_json(target / "result.json", report)
        _atomic_write_json(target / "status.json", status)
        _atomic_write_text(target / "report.md", render_report_markdown(report))
        payload = {
            "assessment_id": report["assessment_id"],
            "experiment_id": report["experiment_id"],
            "archive_id": report["archive_id"],
            "report_status": report["status"],
            "reused": False,
            "report_dir": str(target),
            "files": {
                "input": str(target / "input.json"),
                "result": str(target / "result.json"),
                "status": str(target / "status.json"),
                "report_md": str(target / "report.md"),
            },
            "reference_seed": report["reference_seed"],
            "generated_at": report["generated_at"],
        }
        _attach_model_result(target, report, payload)
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    except ContractError as exc:
        print(
            json.dumps(
                {"error": exc.code, "message": exc.message},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    except OSError as exc:
        print(
            json.dumps({"error": "io_error", "message": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
