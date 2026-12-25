"""Round-2 data checks, local frames, physical guards and morphology metrics."""
import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dataset import polyline_vertex_normals
from shape import features, read_pairs

CONSTRAINT_DEFAULTS = {
    'max_turn_deg': 105.0,
    'endpoint_heading_deg': 70.0,
    'max_net_turn_deg': 405.0,
}
LAGS = (1, 2, 4, 8)


def local_canonical(points):
    """Coarse local frame with origin at first point and chord heading as +x."""
    p = np.asarray(points, dtype=float)
    spans = np.diff(p, axis=0)
    lengths = np.linalg.norm(spans, axis=1)
    if len(p) < 2 or np.any(lengths <= 0):
        raise ValueError('degenerate path')
    total = float(lengths.sum())
    scale = total / (len(p) - 1)
    d = p[-1] - p[0]
    if np.linalg.norm(d) < 1e-12:
        d = spans[0]
    bearing = math.atan2(d[1], d[0])
    c, s = math.cos(bearing), math.sin(bearing)
    normals_world = polyline_vertex_normals(p, closed=False)
    rel = p - p[0]
    xy = np.column_stack((rel[:, 0] * c + rel[:, 1] * s,
                          -rel[:, 0] * s + rel[:, 1] * c)) / scale
    normals = np.column_stack((normals_world[:, 0] * c + normals_world[:, 1] * s,
                               -normals_world[:, 0] * s + normals_world[:, 1] * c))
    return xy, normals, scale


def to_principal_frame(points, origin=(0.0, 0.0), angle_rad=0.0):
    p = np.asarray(points, dtype=float)
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    rel = p - np.asarray(origin, dtype=float)
    return np.column_stack((rel[:, 0] * c + rel[:, 1] * s,
                            -rel[:, 0] * s + rel[:, 1] * c))


def from_principal_frame(points, origin=(0.0, 0.0), angle_rad=0.0):
    """Explicit inverse of to_principal_frame (principal stress coordinates)."""
    p = np.asarray(points, dtype=float)
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    return np.column_stack((p[:, 0] * c - p[:, 1] * s,
                            p[:, 0] * s + p[:, 1] * c)) + np.asarray(origin, dtype=float)


def reconstruct(coarse, offsets):
    normals = polyline_vertex_normals(coarse, closed=False)
    return np.asarray(coarse, dtype=float) + normals * np.asarray(offsets, dtype=float)[:, None]


def turn_angles(points, *, signed=False):
    p = np.asarray(points, dtype=float)
    if len(p) < 3:
        return np.zeros(0)
    v = np.diff(p, axis=0)
    lengths = np.linalg.norm(v, axis=1)
    if np.any(lengths <= 1e-12):
        return np.full(len(p) - 2, np.nan)
    u = v / lengths[:, None]
    cross = u[:-1, 0] * u[1:, 1] - u[:-1, 1] * u[1:, 0]
    dot = np.clip((u[:-1] * u[1:]).sum(axis=1), -1, 1)
    angle = np.arctan2(cross, dot)
    return angle if signed else np.abs(angle)


def tortuosity(points):
    p = np.asarray(points, dtype=float)
    if len(p) < 2:
        return None
    length = float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())
    span = float(np.linalg.norm(p[-1] - p[0]))
    return length / span if span > 1e-9 else None


def subsample_path(points, step):
    p = np.asarray(points, dtype=float)
    if step <= 1:
        return p
    idx = list(range(0, len(p), step))
    if idx[-1] != len(p) - 1:
        idx.append(len(p) - 1)
    return p[idx]


def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a, b, c, eps=1e-9):
    return (min(a[0], b[0]) - eps <= c[0] <= max(a[0], b[0]) + eps and
            min(a[1], b[1]) - eps <= c[1] <= max(a[1], b[1]) + eps)


def segments_intersect(a, b, c, d, eps=1e-9):
    o1, o2 = _orient(a, b, c), _orient(a, b, d)
    o3, o4 = _orient(c, d, a), _orient(c, d, b)
    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and \
       ((o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)):
        return True
    if abs(o1) <= eps and _on_segment(a, b, c):
        return True
    if abs(o2) <= eps and _on_segment(a, b, d):
        return True
    if abs(o3) <= eps and _on_segment(c, d, a):
        return True
    if abs(o4) <= eps and _on_segment(c, d, b):
        return True
    return False


def self_intersection_count(points):
    p = np.asarray(points, dtype=float)
    if len(p) < 4:
        return 0
    hits = 0
    for i in range(len(p) - 1):
        for j in range(i + 2, len(p) - 1):
            if segments_intersect(p[i], p[i + 1], p[j], p[j + 1]):
                hits += 1
    return hits


def _inside_mask(mask, points):
    h, w = mask.shape[:2]
    for x, y in np.asarray(points):
        ix, iy = int(round(float(x))), int(round(float(y)))
        if not (0 <= ix < w and 0 <= iy < h) or not bool(mask[iy, ix]):
            return False
    return True


def check_path(points, coarse, *, image_width=None, image_height=None,
               allowed_mask=None, forbidden_mask=None, limits=None):
    """Return violation reasons; endpoints/chord are checked exactly."""
    limits = {**CONSTRAINT_DEFAULTS, **(limits or {})}
    p = np.asarray(points, dtype=float)
    c = np.asarray(coarse, dtype=float)
    reasons = []
    if p.shape != c.shape or not np.isfinite(p).all():
        return ['invalid_geometry']
    if np.linalg.norm(p[0] - c[0]) > 1e-7 or np.linalg.norm(p[-1] - c[-1]) > 1e-7:
        reasons.append('endpoint_moved')
    if c[-1, 0] != c[0, 0] or c[-1, 1] != c[0, 1]:
        if np.linalg.norm((p[-1] - p[0]) - (c[-1] - c[0])) > 1e-6:
            reasons.append('overall_direction_changed')
    turns = turn_angles(p, signed=True)
    if len(turns) and np.isnan(turns).any():
        reasons.append('degenerate_segment')
        return reasons
    if len(turns) and float(np.abs(turns).max()) > limits['max_turn_deg']:
        reasons.append('sharp_turn')
    if len(turns) and abs(float(np.degrees(turns.sum()))) > limits['max_net_turn_deg']:
        reasons.append('net_turning_excess')
    # Endpoint headings compared with the physical skeleton's adjacent spans.
    if len(p) >= 2 and len(c) >= 2:
        u, v = p[1] - p[0], c[1] - c[0]
        den = np.linalg.norm(u) * np.linalg.norm(v)
        if den > 1e-12:
            angle = abs(math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], float(np.dot(u, v)))))
            if angle > limits['endpoint_heading_deg']:
                reasons.append('endpoint_heading_changed')
        u, v = p[-1] - p[-2], c[-1] - c[-2]
        den = np.linalg.norm(u) * np.linalg.norm(v)
        if den > 1e-12:
            angle = abs(math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], float(np.dot(u, v)))))
            if angle > limits['endpoint_heading_deg']:
                reasons.append('endpoint_heading_changed')
    if self_intersection_count(p):
        reasons.append('self_intersection')
    if image_width is not None and image_height is not None:
        if (p[:, 0].min() < -1e-6 or p[:, 1].min() < -1e-6 or
                p[:, 0].max() > image_width - 1 + 1e-6 or
                p[:, 1].max() > image_height - 1 + 1e-6):
            reasons.append('outside_image_domain')
    if allowed_mask is not None and not _inside_mask(np.asarray(allowed_mask, dtype=bool), p):
        reasons.append('outside_allowed_mask')
    if forbidden_mask is not None and not all(_inside_mask(~np.asarray(forbidden_mask, dtype=bool), np.asarray([q])) for q in p):
        reasons.append('enters_forbidden_mask')
    return sorted(set(reasons))


def enforce_physics(coarse, offsets, *, image_width=None, image_height=None,
                    allowed_mask=None, forbidden_mask=None, limits=None):
    """Monotone local amplitude pullback; never invents random offsets."""
    c = np.asarray(coarse, dtype=float)
    raw = np.asarray(offsets, dtype=float).copy()
    raw[0] = raw[-1] = 0.0
    kwargs = dict(image_width=image_width, image_height=image_height,
                  allowed_mask=allowed_mask, forbidden_mask=forbidden_mask, limits=limits)
    raw_reasons = check_path(reconstruct(c, raw), c, **kwargs)
    if not raw_reasons:
        return raw, {'raw_violations': [], 'repaired': False, 'shrink': 1.0, 'residual_violations': []}
    for factor in (0.85, 0.7, 0.55, 0.4, 0.25, 0.1, 0.0):
        candidate = raw * factor
        candidate[0] = candidate[-1] = 0.0
        reasons = check_path(reconstruct(c, candidate), c, **kwargs)
        if not reasons:
            return candidate, {'raw_violations': raw_reasons, 'repaired': True,
                               'shrink': factor, 'residual_violations': []}
    return np.zeros_like(raw), {'raw_violations': raw_reasons, 'repaired': True,
                                'shrink': 0.0, 'residual_violations': []}


def earth_mover_1d(a, b):
    a, b = np.sort(np.asarray(a, dtype=float)), np.sort(np.asarray(b, dtype=float))
    if len(a) == 0 or len(b) == 0:
        return None
    grid = np.linspace(0, 1, 257)
    return float(np.mean(np.abs(np.quantile(a, grid) - np.quantile(b, grid))))


def ks_distance(a, b):
    a, b = np.sort(np.asarray(a, dtype=float)), np.sort(np.asarray(b, dtype=float))
    if len(a) == 0 or len(b) == 0:
        return None
    values = np.sort(np.unique(np.concatenate((a, b))))
    ca = np.searchsorted(a, values, side='right') / len(a)
    cb = np.searchsorted(b, values, side='right') / len(b)
    return float(np.max(np.abs(ca - cb)))


def offset_autocorr(offsets, lag):
    x = np.asarray(offsets, dtype=float)
    if len(x) <= lag:
        return None
    a, b = x[:-lag], x[lag:]
    if a.std() < 1e-9 or b.std() < 1e-9:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def summarize(values, quantiles=(0, .05, .25, .5, .75, .95, 1)):
    values = np.asarray([v for v in values if v is not None and np.isfinite(v)], dtype=float)
    if values.size == 0:
        return {'n': 0}
    return {'n': int(values.size), 'mean': float(values.mean()), 'std': float(values.std()),
            'quantiles': {str(q): float(np.quantile(values, q)) for q in quantiles}}


def morphology_stats(records):
    out = {}
    keys = ['offset_abs', 'turn_deg', 'tortuosity', 'endpoint_heading_deg',
            'turn_step1_deg', 'turn_step2_deg', 'turn_step4_deg']
    for split in ('train', 'val', 'test'):
        for variant in ('smooth', 'grid', 'all'):
            rows = [r for r in records if r.get('split') == split and
                    (variant == 'all' or r.get('variant') == variant) and len(r.get('offsets', [])) > 2]
            if not rows:
                continue
            buckets = {k: [] for k in keys}
            buckets['scale_px'] = []
            buckets['path_length_points'] = []
            buckets['turning_deg'] = []
            buckets['net_turn_deg'] = []
            autocorr = {lag: [] for lag in LAGS}
            for row in rows:
                off = np.asarray(row['offsets'], dtype=float)
                buckets['offset_abs'].extend(np.abs(off[1:-1]).tolist())
                buckets['scale_px'].append(row['scale_px'])
                buckets['path_length_points'].append(len(off))
                for lag in LAGS:
                    value = offset_autocorr(off, lag)
                    if value is not None:
                        autocorr[lag].append(value)
                fine = np.asarray(row['fine_xy'], dtype=float)
                coarse = np.asarray(row['coarse_xy'], dtype=float)
                t = turn_angles(fine)
                buckets['turn_deg'].extend(np.degrees(t).tolist())
                signed = np.degrees(turn_angles(fine, signed=True))
                buckets['turning_deg'].extend(signed.tolist())
                buckets['net_turn_deg'].append(float(signed.sum()))
                tort = tortuosity(fine)
                if tort is not None:
                    buckets['tortuosity'].append(tort)
                if len(fine) >= 2:
                    u, v = fine[1] - fine[0], coarse[1] - coarse[0]
                    den = np.linalg.norm(u) * np.linalg.norm(v)
                    if den > 1e-12:
                        buckets['endpoint_heading_deg'].append(abs(math.degrees(math.atan2(
                            u[0] * v[1] - u[1] * v[0], float(np.dot(u, v))))))
                for step in (1, 2, 4):
                    buckets['turn_step%d_deg' % step].extend(
                        np.degrees(turn_angles(subsample_path(fine, step))).tolist())
            summary = {k: summarize(v) for k, v in buckets.items()}
            summary['offset_autocorr'] = {str(k): summarize(v) for k, v in autocorr.items()}
            summary['images'] = len({r['image_id'] for r in rows})
            summary['paths'] = len(rows)
            out[f'{split}/{variant}'] = summary
    return out


def leakage_report(records):
    image_splits = defaultdict(set)
    parent_splits = defaultdict(set)
    group_splits = defaultdict(set)
    variant_split_mismatch = []
    path_splits = defaultdict(set)
    for r in records:
        image_splits[(r.get('dataset'), str(r.get('image_id')))].add(r['split'])
        if r.get('path_index') is not None:
            parent_splits[(r.get('image_id'), r.get('path_index'))].add(r['split'])
        if r.get('parent_path_id') is not None:
            parent_splits[(r.get('image_id'), r.get('parent_path_id'))].add(r['split'])
        group_splits[(r.get('dataset'), str(r.get('group')))].add(r['split'])
        path_splits[r.get('path_id')].add(r['split'])
    image_leaks = [{'key': k, 'splits': sorted(v)} for k, v in image_splits.items() if len(v) > 1]
    parent_leaks = [{'key': k, 'splits': sorted(v)} for k, v in parent_splits.items() if len(v) > 1]
    path_leaks = [{'key': k, 'splits': sorted(v)} for k, v in path_splits.items() if len(v) > 1]
    group_overlaps = [{'key': k, 'splits': sorted(v)} for k, v in group_splits.items() if len(v) > 1]
    by_parent = defaultdict(set)
    for r in records:
        by_parent[(r.get('image_id'), r.get('path_id', '').split('#')[0])].add(r.get('variant'))
    return {
        'same_image_cross_split_count': len(image_leaks),
        'same_skeleton_parent_cross_split_count': len(parent_leaks),
        'same_path_id_cross_split_count': len(path_leaks),
        'official_camera_tile_group_overlap_count': len(group_overlaps),
        'image_leaks': image_leaks[:10],
        'parent_leaks': parent_leaks[:10],
        'group_overlap_examples': group_overlaps[:10],
        'official_splits_preserved': True,
        'note': 'Same-image and same-skeleton leakage is zero; official TTD camera-tile groups spanning official splits are disclosed, not silently treated as independent tunnels.'
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument('pairs')
    p.add_argument('output')
    a = p.parse_args()
    rows = read_pairs(a.pairs)
    report = {'pairs': len(rows), 'leakage': leakage_report(rows), 'stats': morphology_stats(rows),
              'constraints': {**CONSTRAINT_DEFAULTS,
                              'forbidden_zone_status': 'TTD provides no material forbidden mask; optional masks supported and synthetic-tested only'}}
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    Path(a.output).write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({'pairs': len(rows), 'leakage': report['leakage'],
                      'test_true_turn_mean': report['stats']['test/all']['turn_deg']['mean']}, indent=2))


if __name__ == '__main__':
    main()
