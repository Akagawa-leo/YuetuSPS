"""Reproducible no-avatar pilot: frozen handoff, local Qwen and source-locked montage."""
from pathlib import Path
import argparse
import json
import time

from .assets import build_index, _probe
from .avatar import SystemSpeech, SilentTimelineAudio
from .contracts import atomic_json, digest, file_sha256, read_json, require, validate_storyboard
from .local_qwen import MODELS, STYLES, direct
from .render import render, tools
from .timeline import finalize


def produce(handoff, out, *, model=MODELS[0], duration=90, draft=None, capture=None, silent=False):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if draft:
        board = validate_storyboard(read_json(draft), handoff)
        require(board['handoff_hash'] == digest(handoff), 'draft_handoff_mismatch')
        from .planner import plan
        baseline = plan(handoff, target_duration_seconds=board['target_duration_seconds'])
        frozen = {tuple(s['claim_ids']): s for s in baseline['segments']}
        require(len(board['segments']) == len(frozen) and {tuple(s['claim_ids']) for s in board['segments']} == set(frozen), 'draft_beat_mismatch')
        for segment in board['segments']:
            original = frozen[tuple(segment['claim_ids'])]
            require(segment['narration'] == original['narration'] and segment['required_evidence_ids'] == original['required_evidence_ids'], 'draft_facts_mismatch')
            require(len(segment['shot_requests']) == 1 and segment['shot_requests'][0]['target'] == original['shot_requests'][0]['target'] and segment['shot_requests'][0]['scene_time'] == original['shot_requests'][0]['scene_time'], 'draft_capture_target_mismatch')
        log = {'status':'reused_validated_draft', 'planner':board['planner']}
    else:
        start = time.monotonic()
        board, log = direct(handoff, duration, model)
        log['elapsed_seconds'] = round(time.monotonic()-start, 2)
    atomic_json(out/'planning_log.json',log)
    atomic_json(out/'storyboard_draft.json',board)
    index = build_index(handoff)
    choices = {}
    for segment in board['segments']:
        ids = [a['asset_id'] for e in segment['required_evidence_ids'] for a in index['assets'] if a['evidence_id']==e]
        for shot in segment['shot_requests']:
            choices[shot['shot_id']] = {'selected_asset_ids':ids}
    requests = [q for seg in board['segments'] for q in seg['shot_requests'] if 'motion_style' in q]
    require(len(requests) <= 1, 'multiple_motion_requests_unsupported')
    if requests:
        require(requests[0]['motion_style'] in STYLES, 'unknown_motion_style')
        target = requests[0]['target']
        p = target['world_position']
        atomic_json(out/'unity_request.json', {**{k:requests[0][k] for k in ('shot_id','motion_style')},'sim_time':requests[0]['scene_time'],'observation_id':target['observation_id'],'target_ref':target['defect_id'],'wall':target['wall'],'position': {'x':p['x_m'],'y':p['y_m'],'z':p['z_m']}})
    provider = SilentTimelineAudio() if silent else SystemSpeech()
    audio = provider.synthesize(board['segments'],out/'audio')
    final = finalize(board,audio,index,choices)
    if silent:
        final['planner']['timing_basis'] = 'silent_estimate'
    capture_note = {'status':'not_requested' if not requests else 'not_supplied'}
    if capture:
        candidate = None
        if callable(capture) and requests:
            try:
                candidate = capture(out/'unity_request.json',out)
            except (OSError, ValueError) as exc:
                capture_note = {'status':'fallback','reason':getattr(exc,'code',type(exc).__name__)}
        elif not callable(capture):
            candidate = read_json(capture)
        if candidate is not None:
            wanted = read_json(out/'unity_request.json') if requests else None
            require(wanted is not None and all(candidate.get(k)==wanted[k] for k in ('shot_id','observation_id','target_ref','sim_time','motion_style')), 'capture_target_mismatch')
            require(candidate.get('source_kind')=='unity_illustration','capture_wrong_kind')
            media = Path(candidate['file_path']).resolve(strict=True)
            info = _probe(tools()[1],media)
            require(any(x['codec_type']=='video' for x in info['streams']) and info['duration_seconds'] and info['duration_seconds']>0,'capture_not_video')
            require(candidate['hash']==file_sha256(media),'capture_hash_mismatch')
            seg = next(s for s in final['segments'] if any(q['shot_id']==wanted['shot_id'] for q in s['shot_requests']))
            seg['selected_shots'].append({'asset_id':candidate['asset_id'],'source_kind':'unity_illustration','source_label':'Unity 示意演示 · 非测量证据','scope':'generic_scene_not_historical','file_path':str(media),'hash':candidate['hash'],'duration_seconds':info['duration_seconds'],'source_range_seconds':[0,info['duration_seconds']],'motion':True})
            capture_note = {'status':'selected','asset_id':candidate['asset_id'],'shot_id':wanted['shot_id']}
    atomic_json(out/'capture_status.json',capture_note)
    atomic_json(out/'storyboard_final.json',final)
    result = render(final,out)
    atomic_json(out/'storyboard_final.json',final)
    atomic_json(out/'result.json',result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--handoff',required=True)
    p.add_argument('--out',required=True)
    p.add_argument('--model',choices=MODELS,default=MODELS[0])
    p.add_argument('--draft')
    source = p.add_mutually_exclusive_group()
    source.add_argument('--capture',help='path to verified Unity candidate JSON')
    source.add_argument('--unity',help='Windows Unity.exe path; runs an isolated batch capture')
    p.add_argument('--silent',action='store_true')
    args=p.parse_args()
    capture = args.capture
    if args.unity:
        from functools import partial
        from .unity_pilot import capture_unity
        capture = partial(capture_unity, args.unity)
    result=produce(read_json(args.handoff),args.out,model=args.model,draft=args.draft,capture=capture,silent=args.silent)
    print(json.dumps({'video':result['video'],'duration_seconds':result['duration_seconds']},ensure_ascii=False))


if __name__=='__main__':
    main()
