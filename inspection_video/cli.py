"""Inspection video V1 command line.

Run ``python -m inspection_video --help`` from the project root.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .contracts import VideoContractError, atomic_json, read_json
from .handoff import export_file
from .jobs import cancel, run, status
from .llm_planner import generate_storyboard_with_log
from .render import tools
from .supplement import discover_gaps


def parser():
    p = argparse.ArgumentParser(prog="python -m inspection_video", description="证据约束的巡检汇报视频 V1")
    p.add_argument("command", choices=["patrol", "export", "plan", "gaps", "render", "status", "cancel"])
    p.add_argument("--root", help="巡检记录根目录，含 tasks 和 Inspection")
    p.add_argument("--task-id", help="已完成的往返巡检任务编号")
    p.add_argument("--voice", choices=["warm", "steady", "system"], help="整趟播报声音，默认沿用 YUETU_VOICE")
    p.add_argument("--sample", action="store_true", help="整片明确标记为模拟样例")
    p.add_argument("--force", action="store_true", help="档案未变时也重新合成")
    p.add_argument("--report", help="现有研判 result.json")
    p.add_argument("--asset-root", help="原 Inspection 档案根目录（只读）")
    p.add_argument("--out", required=True, help="交接文件或任务输出根目录")
    p.add_argument("--duration", type=float, default=90)
    p.add_argument("--job-id")
    p.add_argument("--candidates", help="Unity 拍摄素材 JSON 数组；省略不生成拍摄素材")
    p.add_argument("--speech", choices=["silent", "system"], default="silent", help="silent 为无声讲解占位；system 为离线语音")
    p.add_argument("--avatar-renderer-config", help="可选：本地 WAV→透明帧数字人渲染器 JSON；配置后必须验证并合成到成片")
    p.add_argument("--planner", choices=["auto", "llm", "deterministic"], default="auto", help="auto 在配置并启用模型时用 LLM 语义分镜，失败自动回退确定性基线")
    p.add_argument("--video-model-preset", help="视频规划模型的 OpenAI 兼容 HTTPS 预设 JSON；密钥从指定环境变量读")
    p.add_argument("--ffmpeg")
    p.add_argument("--ffprobe")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "patrol":
            if not args.root or not args.task_id:
                raise VideoContractError("missing_arguments", "--root 与 --task-id 必填")
            from .patrol import generate_patrol
            doc = generate_patrol(args.root, args.task_id, args.out, voice=args.voice,
                                  sample=args.sample, force=args.force)
            print(json.dumps(doc, ensure_ascii=False))
        elif args.command == "export":
            if not args.report or not args.asset_root:
                raise VideoContractError("missing_arguments", "--report 与 --asset-root 必填")
            doc = export_file(args.report, args.asset_root, args.out)
            print(json.dumps({"handoff": args.out, "status": doc["status"], "claims": len(doc["claims"])}, ensure_ascii=False))
        elif args.command == "plan":
            doc, log = generate_storyboard_with_log(
                read_json(args.report), target_duration_seconds=args.duration,
                mode=args.planner, preset_path=args.video_model_preset,
            )
            atomic_json(args.out, doc)
            atomic_json(str(args.out) + ".planning.json", log)
            print(json.dumps({"storyboard": args.out, "segments": len(doc["segments"]), "planner": doc["planner"], "planning_log": log}, ensure_ascii=False))
        elif args.command == "gaps":
            print(json.dumps({"requests": discover_gaps(read_json(args.report))}, ensure_ascii=False))
        elif args.command == "render":
            if not args.report or not args.asset_root:
                raise VideoContractError("missing_arguments", "--report 与 --asset-root 必填")
            from .avatar import SystemSpeech
            from .render import tools
            ffmpeg, ffprobe = tools(args.ffmpeg, args.ffprobe)
            result = run(args.report, args.asset_root, args.out, target_duration=args.duration, speech=SystemSpeech() if args.speech == "system" else None, candidates_path=args.candidates, ffmpeg=ffmpeg, ffprobe=ffprobe, planner_mode=args.planner, video_model_preset=args.video_model_preset, avatar_renderer_config=args.avatar_renderer_config)
            print(json.dumps(result, ensure_ascii=False))
        elif args.command == "status":
            if not args.job_id:
                raise VideoContractError("missing_arguments", "--job-id 必填")
            print(json.dumps(status(args.out, args.job_id), ensure_ascii=False))
        elif args.command == "cancel":
            if not args.job_id:
                raise VideoContractError("missing_arguments", "--job-id 必填")
            print(json.dumps(cancel(args.out, args.job_id), ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"error": getattr(exc, "code", "video_error"), "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
