"""Independent evaluation and plots for round-2 A0/A1/A2/A3 experiments."""
import argparse
import json
import math
import sys
import time
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (check_path, enforce_physics, earth_mover_1d, ks_distance,
                    morphology_stats, offset_autocorr, reconstruct, summarize,
                    tortuosity, turn_angles, subsample_path, LAGS)
from shape import load_model as load_a0, predict_with_model, read_pairs
from train_round2 import (_items, EmpiricalSampler, load_round2_model, generate_with_model,
                          FEATURE_VERSION)


def generate_outputs(exp, item, args, state, rng, seed):
    if exp == 'a0':
        return [np.asarray(predict_with_model(state['a0'], item['row']['coarse_xy'],
                                              args.device), dtype=float)[:item['length']]]
    if exp in ('a2', 'a3'):
        model, data = state['model']
        samples = args.samples if exp == 'a3' else 1
        return [o[:item['length']] for o in generate_with_model(
            model, data, item, device=args.device, sample_count=samples, seed=seed)]
    if exp == 'a1':
        samples = args.samples if args.a1_stochastic else 1
        out = []
        for _ in range(samples):
            out.append(state['a1'].sample(item, rng)[:item['length']].astype(float))
        return out
    raise ValueError('unknown experiment')


def evaluate(exp, rows, args):
    items = _items(rows)
    state = {}
    if exp == 'a0':
        state['a0'] = load_a0(args.a0_model, args.device)
    elif exp == 'a1':
        state['a1'] = EmpiricalSampler.load(args.a1_model)
    elif exp in ('a2', 'a3'):
        state['model'] = load_round2_model(args.model, args.device)
    rng = np.random.default_rng(args.seed)
    stochastic = exp in ('a1', 'a3')
    max_samples = args.samples if stochastic else 1
    metrics = {k: [] for k in ('mae', 'turn_pred', 'turn_true', 'turn_coarse',
                                'tort_pred', 'tort_true', 'tort_coarse',
                                'tort_abs_diff', 'autocorr_err')}
    autocorr = {lag: {'true': [], 'gen': []} for lag in LAGS}
    turn_ms = {step: {'pred': [], 'true': []} for step in (1, 2, 4)}
    raw_bad = Counter()
    raw_bad_paths = 0
    repaired = 0
    residual_bad = 0
    endpoint_error = 0.0
    self_intersections_raw = 0
    latency = []
    constraint_latency = []
    diversity = []
    examples = []
    chosen_examples = set()
    if len(items) >= 4:
        chosen_examples = set(int(round(q * (len(items) - 1))) for q in (0.10, 0.35, 0.65, 0.90))
    else:
        chosen_examples = set(range(len(items)))

    for idx, item in enumerate(items):
        row = item['row']
        coarse = np.asarray(row['coarse_xy'], dtype=float)
        true_pts = np.asarray(row['fine_xy'], dtype=float)
        true_off = np.asarray(row['offsets'], dtype=float)
        width, height = int(row['image_width']), int(row['image_height'])
        start = time.perf_counter()
        outs = generate_outputs(exp, item, args, state, rng, seed=args.seed + idx * 17)
        latency.append((time.perf_counter() - start) * 1000.0)
        constrained = []
        for generated in outs[:max_samples]:
            t0 = time.perf_counter()
            fixed, info = enforce_physics(coarse, generated, image_width=width, image_height=height)
            constraint_latency.append((time.perf_counter() - t0) * 1000.0)
            if info['raw_violations']:
                raw_bad_paths += 1
                raw_bad.update(info['raw_violations'])
                self_intersections_raw += int('self_intersection' in info['raw_violations'])
            repaired += int(info['repaired'])
            residual = check_path(reconstruct(coarse, fixed), coarse,
                                  image_width=width, image_height=height)
            residual_bad += int(bool(residual))
            constrained.append(fixed)
        if len(constrained) > 1:
            diffs = []
            for i in range(len(constrained)):
                for j in range(i + 1, len(constrained)):
                    a = constrained[i][1:-1]
                    b = constrained[j][1:-1]
                    if len(a):
                        diffs.append(float(np.sqrt(np.mean((a - b) ** 2))))
            if diffs:
                diversity.append(float(np.mean(diffs)))
        primary = constrained[0]
        if len(primary) and len(true_off):
            endpoint_error = max(endpoint_error, float(np.max(np.abs(primary[[0, -1]] - true_off[[0, -1]]))))
        pred_pts = reconstruct(coarse, primary)
        metrics['mae'].append(float(np.mean(np.abs(primary[1:-1] - true_off[1:-1]))))
        turn_pred = np.degrees(turn_angles(pred_pts))
        turn_true = np.degrees(turn_angles(true_pts))
        turn_coarse = np.degrees(turn_angles(coarse))
        metrics['turn_pred'].extend(turn_pred.tolist())
        metrics['turn_true'].extend(turn_true.tolist())
        metrics['turn_coarse'].extend(turn_coarse.tolist())
        tp, tt, tc = tortuosity(pred_pts), tortuosity(true_pts), tortuosity(coarse)
        metrics['tort_pred'].append(tp)
        metrics['tort_true'].append(tt)
        metrics['tort_coarse'].append(tc)
        if tp is not None and tt is not None:
            metrics['tort_abs_diff'].append(abs(tp - tt))
        for step in (1, 2, 4):
            turn_ms[step]['pred'].extend(np.degrees(turn_angles(subsample_path(pred_pts, step))).tolist())
            turn_ms[step]['true'].extend(np.degrees(turn_angles(subsample_path(true_pts, step))).tolist())
        for lag in LAGS:
            a, b = offset_autocorr(primary, lag), offset_autocorr(true_off, lag)
            if a is not None:
                autocorr[lag]['gen'].append(a)
            if b is not None:
                autocorr[lag]['true'].append(b)
        if idx in chosen_examples:
            examples.append({'coarse': coarse.tolist(), 'true': true_pts.tolist(),
                              'generated': [reconstruct(coarse, p).tolist() for p in constrained]})

    pred_turn = np.asarray(metrics['turn_pred'])
    true_turn = np.asarray(metrics['turn_true'])
    coarse_turn = np.asarray(metrics['turn_coarse'])
    ac_diff = []
    for lag in LAGS:
        if autocorr[lag]['gen'] and autocorr[lag]['true']:
            ac_diff.append(abs(np.mean(autocorr[lag]['gen']) - np.mean(autocorr[lag]['true'])))
    report = {
        'experiment': exp, 'split': args.split, 'paths': len(items), 'seed': args.seed,
        'stochastic': stochastic, 'samples_generated_per_path': max_samples,
        'feature_version': FEATURE_VERSION,
        'mae_px': summarize(metrics['mae']),
        'turn_deg': {
            'true_fine': summarize(true_turn), 'coarse': summarize(coarse_turn),
            'generated': summarize(pred_turn),
            'generated_vs_true_wasserstein1_deg': earth_mover_1d(pred_turn, true_turn),
            'generated_vs_true_ks': ks_distance(pred_turn, true_turn),
            'coarse_vs_true_wasserstein1_deg': earth_mover_1d(coarse_turn, true_turn),
        },
        'multiscale_turn_wasserstein1_deg': {
            f'step{step}': earth_mover_1d(turn_ms[step]['pred'], turn_ms[step]['true'])
            for step in (1, 2, 4)},
        'tortuosity': {
            'true_fine': summarize(metrics['tort_true']),
            'coarse': summarize(metrics['tort_coarse']),
            'generated': summarize(metrics['tort_pred']),
            'mean_abs_error': float(np.mean(metrics['tort_abs_diff'])) if metrics['tort_abs_diff'] else None,
        },
        'offset_autocorrelation': {
            'lags': list(LAGS),
            'true_mean': {str(lag): float(np.mean(autocorr[lag]['true'])) if autocorr[lag]['true'] else None for lag in LAGS},
            'generated_mean': {str(lag): float(np.mean(autocorr[lag]['gen'])) if autocorr[lag]['gen'] else None for lag in LAGS},
            'mean_abs_difference': float(np.mean(ac_diff)) if ac_diff else None,
        },
        'diversity': {
            'sampled_paths_with_variance': len(diversity),
            'mean_pairwise_rms_offset_px': float(np.mean(diversity)) if diversity else (0.0 if not stochastic else None),
            'deterministic': not stochastic,
        },
        'physics': {
            'constraint_limits': {k: v for k, v in __import__('common').CONSTRAINT_DEFAULTS.items()},
            'raw_violation_path_rate': raw_bad_paths / max(1, len(items)),
            'raw_violation_reasons': dict(raw_bad),
            'raw_self_intersection_path_rate': self_intersections_raw / max(1, len(items)),
            'repaired_path_rate': repaired / max(1, len(items)),
            'residual_violation_path_rate': residual_bad / max(1, len(items)),
            'endpoint_max_error_px': endpoint_error,
            'forbidden_masks': 'not provided by TTD; bounds/self-intersection/turn/heading constraints active; optional masks supported by enforce_physics',
        },
        'latency_ms': {
            'mean_generation_per_path_ms': float(np.mean(latency)),
            'mean_constraint_per_path_ms': float(np.mean(constraint_latency)),
            'total_seconds': float(sum(latency) / 1000.0),
            'note': 'single-process sequential latency; includes Python/torch dispatch; not a deployment benchmark',
        },
        'recommended_for_default_display': False,
        'examples': examples,
    }
    return report


def draw_examples(report, out_path, title):
    from PIL import Image, ImageDraw
    examples = report.get('examples', [])
    if not examples:
        return
    w, h = 480, 260
    canvas = Image.new('RGB', (2 * w, 2 * h), (20, 24, 30))
    draw = ImageDraw.Draw(canvas)
    for index, sample in enumerate(examples[:4]):
        ox, oy = (index % 2) * w, (index // 2) * h
        draw.rectangle([ox, oy, ox + w - 1, oy + h - 1], outline=(50, 60, 75))
        all_pts = np.asarray([pt for group in (sample['coarse'], sample['true']) for pt in group] +
                             [pt for g in sample['generated'] for pt in g], dtype=float)
        lo, hi = all_pts.min(0), all_pts.max(0)
        span = max(hi[0] - lo[0], hi[1] - lo[1], 1.0)
        pad = 35
        scale = min((w - 2 * pad) / span, (h - 2 * pad - 20) / span)
        def project(points):
            p = (np.asarray(points) - lo) * scale
            return [(ox + pad + float(x), oy + pad + 20 + (h - 2 * pad - 20) - float(y))
                    for x, y in p]
        draw.text((ox + 8, oy + 5), title + f' — example {index + 1}', fill=(230, 235, 240))
        draw.line(project(sample['coarse']), fill=(160, 170, 180), width=2)
        draw.line(project(sample['true']), fill=(80, 220, 140), width=2)
        for generated in sample['generated'][:1]:
            draw.line(project(generated), fill=(255, 155, 60), width=2)
        draw.text((ox + 8, oy + h - 17), 'gray=coarse   green=true fine   orange=generated', fill=(180, 190, 200))
    canvas.save(out_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pairs')
    parser.add_argument('experiment', choices=['a0', 'a1', 'a2', 'a3'])
    parser.add_argument('--a0-model')
    parser.add_argument('--a1-model')
    parser.add_argument('--model')
    parser.add_argument('--split', choices=['val', 'test'], default='val')
    parser.add_argument('--samples', type=int, default=4)
    parser.add_argument('--a1-stochastic', action='store_true')
    parser.add_argument('--seed', type=int, default=43)
    parser.add_argument('--device', default='cpu')
    parser.add_argument('--output', required=True)
    parser.add_argument('--plot')
    args = parser.parse_args()
    if args.samples < 1:
        parser.error('samples must be positive')
    rows = [r for r in read_pairs(args.pairs) if r.get('split') == args.split and
            not r.get('closed') and len(r.get('offsets', [])) > 2]
    report = evaluate(args.experiment, rows, args)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    # Keep examples in report; plots consume them. For very long runs they are small.
    Path(args.output).write_text(json.dumps(report, indent=2), encoding='utf-8')
    if args.plot:
        Path(args.plot).parent.mkdir(parents=True, exist_ok=True)
        draw_examples(report, args.plot, f"{args.experiment} {args.split}")
    print(json.dumps({k: v for k, v in report.items() if k != 'examples'}, indent=2))


if __name__ == '__main__':
    main()
