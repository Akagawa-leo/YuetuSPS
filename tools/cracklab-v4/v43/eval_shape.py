"""Evaluate saved experimental shape A offsets; not a production approval."""
import argparse
import json
import math
from pathlib import Path

import numpy as np

from shape import load_model, predict_with_model, read_pairs
from dataset import polyline_vertex_normals


def turns(points):
    p = np.asarray(points, dtype=float)
    if len(p) < 3:
        return np.zeros(0), None
    vec = np.diff(p, axis=0)
    lengths = np.linalg.norm(vec, axis=1)
    if np.any(lengths <= 0):
        return np.zeros(0), None
    unit = vec / lengths[:, None]
    dot = np.clip((unit[:-1] * unit[1:]).sum(axis=1), -1, 1)
    cross = unit[:-1, 0] * unit[1:, 1] - unit[:-1, 1] * unit[1:, 0]
    angle = np.abs(np.degrees(np.arctan2(cross, dot)))
    path_length = float(lengths.sum())
    span = float(np.linalg.norm(p[-1] - p[0]))
    return angle, (path_length / span if span > 1e-9 else None)


def summarize(values):
    values = np.asarray(values, dtype=float)
    if values.size == 0:
        return None
    return {'n': int(values.size), 'mean': float(values.mean()),
            'median': float(np.median(values)), 'p95': float(np.percentile(values, 95))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pairs')
    parser.add_argument('model')
    parser.add_argument('output')
    parser.add_argument('--split', default='test', choices=['train', 'val', 'test'])
    parser.add_argument('--device', default='cpu')
    args = parser.parse_args()
    rows = [r for r in read_pairs(args.pairs)
            if r.get('split') == args.split and not r.get('closed') and len(r.get('coarse_xy', [])) > 2]
    model = load_model(args.model, args.device)
    stats = {k: {'abs_deg': [], 'tortuosity': []} for k in ('coarse', 'predicted', 'true_fine')}
    abs_error = {'model': [], 'coarse': []}
    errors_by_tunnel = {}
    paths = 0
    for row in rows:
        coarse = row['coarse_xy']
        target = row['offsets']
        pred = predict_with_model(model, coarse, args.device)
        normals = polyline_vertex_normals(coarse, closed=False)
        reconstructed = (np.asarray(coarse) + normals * np.asarray(pred)[:, None]).tolist()
        for label, points in [('coarse', coarse), ('predicted', reconstructed),
                              ('true_fine', row['fine_xy'])]:
            angle, tort = turns(points)
            stats[label]['abs_deg'].extend(angle.tolist())
            if tort is not None:
                stats[label]['tortuosity'].append(tort)
        err = float(np.mean(np.abs(np.asarray(pred[1:-1]) - np.asarray(target[1:-1]))))
        base = float(np.mean(np.abs(np.asarray(target[1:-1]))))
        abs_error['model'].append(err)
        abs_error['coarse'].append(base)
        tunnel = str(row.get('group', ''))[:2]
        errors_by_tunnel.setdefault(tunnel, {'model': [], 'coarse': []})
        errors_by_tunnel[tunnel]['model'].append(err)
        errors_by_tunnel[tunnel]['coarse'].append(base)
        paths += 1
    report = {
        'split': args.split, 'paths': paths, 'units': 'px', 'production_approved': False,
        'mean_abs_offset_error_px': {k: float(np.mean(v)) if v else None for k, v in abs_error.items()},
        'per_tunnel': {k: {'paths': len(v['model']),
                           'model_mae_px': float(np.mean(v['model'])),
                           'coarse_mae_px': float(np.mean(v['coarse']))}
                       for k, v in sorted(errors_by_tunnel.items())},
        'turn_magnitude_deg': {k: summarize(v['abs_deg']) for k, v in stats.items()},
        'tortuosity': {k: summarize(v['tortuosity']) for k, v in stats.items()},
        'caveats': [
            'Predicted points are a diagnostic reconstruction, not written to physics or display cache.',
            'Official TTD splits contain camera-tile groups across splits; per-tunnel test is not leave-one-tunnel-out.',
            'Only pixel geometry measured. No physical-scale, realism, four-group A-D or detector mAP claim.'
        ]
    }
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
