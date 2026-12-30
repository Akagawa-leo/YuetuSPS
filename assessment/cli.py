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
from uuid import uuid4

from .archive_adapter import load_archive_request
from .contracts import (
    ContractError,
    input_hash,
    load_json_file,
    validate_report,
    validate_request,
    validate_status,
)
from .formal_retrieval import validate_formal_arguments
from .references import load_reference_seed
from .report import build_report
from .report_context import CANDIDATE_MODE, model_candidate_review, model_review
from .report_markdown import render_model_review_markdown, render_report_markdown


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
    parser.add_argument(
        "--formal-registry",
        help="optional formal clause registry JSON (default assessment/knowledge/formal_clauses.json)",
    )
    parser.add_argument(
        "--formal-as-of",
        help="explicit evaluation reference date YYYY-MM-DD for formal clause retrieval (never inferred)",
    )
    parser.add_argument(
        "--formal-scope",
        help="explicit target-type scope for formal clause retrieval (e.g. urban_rail_transit_tunnel)",
    )
    parser.add_argument(
        "--model-mode",
        choices=("candidate", "ranking", "review", "off"),
        default="candidate",
        help="candidate: legacy candidate review; ranking: legacy ranking; review: model-assisted report revision; off: skip model",
    )
    parser.add_argument("--p2-context", help="optional validated p2-context-v1 evidence snapshot for review mode")
    parser.add_argument(
        "--video-asset-root",
        help="optional original inspection image root; exports the existing video handoff for validated P2 conclusions",
    )
    parser.add_argument(
        "--p2-provider", choices=("ollama", "deepseek"), default="ollama",
        help="review-mode model transport (default local Ollama)",
    )
    parser.add_argument(
        "--p2-model",
        help="review-mode model name (Ollama tag, or deepseek-flash/deepseek-v4-pro); optional",
    )
    parser.add_argument(
        "--p2-timeout", type=float, default=None,
        help="per-request review-model timeout in seconds",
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


def _formal_clause_options(args) -> dict | None:
    registry = args.formal_registry
    as_of = args.formal_as_of
    scope = args.formal_scope
    if registry is None and as_of is None and scope is None:
        return None
    if as_of is None or scope is None:
        raise ContractError(
            "incomplete_formal_clause_arguments",
            "formal clause retrieval requires --formal-as-of and --formal-scope together "
            "(simulation or snapshot dates are never used implicitly)",
        )
    reference_date, target_scope = validate_formal_arguments(as_of, scope)
    return {
        "registry_path": registry,
        "as_of_date": reference_date,
        "scope": target_scope,
    }


def _attach_model_result(target, report, payload, mode="candidate", env=None):
    if mode == "off":
        result = {"status": "disabled"}
    elif mode == "ranking":
        result = model_review(report, env)
    else:
        result = model_candidate_review(report, env)
    payload["model_review"] = result
    if result["status"] != "disabled":
        sidecar = {
            "assessment_id": report["assessment_id"],
            "mode": result.get("mode", "ranking_legacy_v1" if mode == "ranking" else CANDIDATE_MODE),
            **result,
        }
        _atomic_write_json(target / "model_review.json", sidecar)
        payload["files"]["model_review"] = str(target / "model_review.json")
        if sidecar["mode"] == CANDIDATE_MODE and result["status"] == "available":
            _atomic_write_text(
                target / "model_review.md",
                render_model_review_markdown(sidecar),
            )
            payload["files"]["model_review_md"] = str(target / "model_review.md")


def _attach_p2_publication(target, report, payload, args):
    from .p2_review import build_ollama_model, review_report, rule_publication
    from .p2_tools import build_toolbox

    try:
        toolbox = build_toolbox(
            report, context_path=args.p2_context,
            archive_store=args.archive_store, formal_registry_path=args.formal_registry,
            reference_seed_path=args.reference_seed,
        )
        if args.p2_provider == "deepseek":
            from .p2_deepseek import DeepSeekModel, DEFAULT_DEEPSEEK_MODEL
            model = DeepSeekModel(
                model=args.p2_model or DEFAULT_DEEPSEEK_MODEL,
                timeout=args.p2_timeout if args.p2_timeout is not None else 90.0,
            )
        else:
            model = build_ollama_model(
                model=args.p2_model or "qwen3.5:9b",
                timeout=args.p2_timeout if args.p2_timeout is not None else 120.0,
            )
    except (ContractError, OSError, ValueError) as exc:
        reason = exc.code if isinstance(exc, ContractError) else (
            "evidence_io_error" if isinstance(exc, OSError) else "invalid_model_config"
        )
        publication = rule_publication(report)
        review = {"schema": "p2-review-record-v1", "assessment_id": report["assessment_id"],
                  "status": "fallback_1_1", "fallbacks": [{"reason": reason}],
                  "model": {"calls": [], "call_count": 0}}
    else:
        outcome = review_report(report, model=model, model_name=model.model_name, tools=toolbox.tools)
        review, publication = outcome["review"], outcome["publication"]
    run_dir = target / "p2_runs" / uuid4().hex
    _atomic_write_json(run_dir / "review.json", review)
    _atomic_write_json(run_dir / "publication.json", publication)
    _atomic_write_text(run_dir / "publication.md", publication["markdown"])
    payload["p2_review"] = {"status": review["status"], "calls": review.get("model", {}).get("call_count", 0)}
    payload["files"].update(p2_review=str(run_dir / "review.json"),
                            publication=str(run_dir / "publication.json"),
                            publication_md=str(run_dir / "publication.md"))
    try:
        from .p2_integration import (
            build_integration_bundle,
            export_video_handoff_from_bundle,
        )
        bundle = build_integration_bundle(report, review, publication)
        _atomic_write_json(run_dir / "reading_report.json", bundle["reading_report"])
        _atomic_write_json(run_dir / "planning_handoff.json", bundle["planning_handoff"])
        _atomic_write_json(run_dir / "video_handoff.json", bundle["video_handoff"])
        _atomic_write_json(run_dir / "hypothesis_snapshot.json", bundle["hypothesis_snapshot"])
        _atomic_write_json(run_dir / "video_source_report.json", bundle["video_source_report"])
        _atomic_write_json(run_dir / "integration_bundle.json", bundle)
        payload["files"].update(
            reading_report=str(run_dir / "reading_report.json"),
            planning_handoff=str(run_dir / "planning_handoff.json"),
            video_handoff=str(run_dir / "video_handoff.json"),
            hypothesis_snapshot=str(run_dir / "hypothesis_snapshot.json"),
            video_source_report=str(run_dir / "video_source_report.json"),
            integration_bundle=str(run_dir / "integration_bundle.json"),
        )
        payload["p2_integration"] = {
            "status": "available" if not bundle.get("warnings") else "partial_fallback",
            "warnings": bundle.get("warnings") or [],
        }
        if args.video_asset_root:
            video_export = export_video_handoff_from_bundle(
                bundle, args.video_asset_root, run_dir / "video_generation_handoff.json"
            )
            payload["files"]["video_generation_handoff"] = str(run_dir / "video_generation_handoff.json")
            payload["p2_integration"]["video_generation_handoff"] = {
                "status": video_export.get("status"),
                "claims": len(video_export.get("claims") or []),
            }
    except (ContractError, OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        reason = getattr(exc, "code", type(exc).__name__)
        failure = {
            "schema_version": "p2-integration-error-v1",
            "assessment_id": report.get("assessment_id"),
            "status": "failed",
            "error": reason,
            "message": str(exc)[:500],
        }
        _atomic_write_json(run_dir / "integration_error.json", failure)
        payload["files"]["integration_error"] = str(run_dir / "integration_error.json")
        payload["p2_integration"] = {"status": "failed", "error": reason}


def _attach_requested_model(target, report, payload, args):
    if args.model_mode == "review":
        _attach_p2_publication(target, report, payload, args)
    else:
        _attach_model_result(target, report, payload, args.model_mode)


def main(argv=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        out_root = Path(args.out)
        if out_root.exists() and not out_root.is_dir():
            raise ContractError("output_path_invalid", f"{args.out} is not a directory")
        request = _resolve_request(args)
        formal_options = _formal_clause_options(args)
        reference = load_reference_seed(
            args.reference_seed, explicit=args.reference_seed is not None
        )
        report, status = build_report(
            request, reference=reference, formal_clause_options=formal_options
        )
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
            _attach_requested_model(target, existing_result, payload, args)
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
        _attach_requested_model(target, report, payload, args)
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
