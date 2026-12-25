"""Stage 2: display trend + current physical opening -> localized RGBA tiles.

A renderer is selected strictly by (dataset, raw class id). Learned patterns are
accepted only when an independently produced visible mask covers the physical
width-control support without extra regions; otherwise deterministic width
rendering is used. No solver state is modified.
"""
import json
import math
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Protocol

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from stage1_trend import DisplayTrend, DisplayBranch


class PatternRenderer(Protocol):
    class_key: str

    def render(self, request: dict[str, Any]) -> Any:
        ...


class DeterministicWidthRenderer:
    """Approved fallback: render only physical coverage, no ML and no extra disease."""
    def __init__(self, class_key='tack_tunnel_data:40', color=(25, 25, 25)):
        self.class_key = class_key
        self.color = tuple(int(c) for c in color)
        if len(self.color) != 3 or any(not 0 <= c <= 255 for c in self.color):
            raise ValueError('color must be RGB 0..255')

    def render(self, request):
        alpha = np.clip(np.asarray(request['control_alpha'], dtype=float), 0, 1)
        rgba = np.zeros((*alpha.shape, 4), dtype=np.uint8)
        rgba[..., 0], rgba[..., 1], rgba[..., 2] = self.color
        rgba[..., 3] = np.round(alpha * 255).astype(np.uint8)
        return {'rgba': rgba, 'modelVersion': 'deterministic-physical-width',
                'classKey': self.class_key}


class PatternRendererRegistry:
    """One renderer per exact class key; missing renderer => safe fallback."""
    def __init__(self, fallback_renderers: Mapping[str, PatternRenderer] | None = None):
        self.renderers = {}
        self.fallbacks = dict(fallback_renderers or {})

    def register(self, renderer: PatternRenderer, *, approved: bool = False):
        key = getattr(renderer, 'class_key', None)
        if not key:
            raise ValueError('renderer must declare class_key')
        if getattr(renderer, 'approved', False) and not approved:
            renderer.approved = True
        if getattr(renderer, 'approved', False) is not True and approved:
            renderer.approved = True
        if not getattr(renderer, 'approved', False):
            raise ValueError('only accepted renderers may be registered for display')
        self.renderers[key] = renderer

    def resolve(self, class_key: str):
        renderer = self.renderers.get(class_key)
        if renderer is not None:
            return renderer, 'learned'
        if class_key in self.fallbacks:
            return self.fallbacks[class_key], 'class_fallback'
        return DeterministicWidthRenderer(class_key), 'deterministic'


def _distance_to_segment(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    den = dx * dx + dy * dy
    if den <= 1e-18:
        return np.hypot(px - ax, py - ay)
    t = np.clip(((px - ax) * dx + (py - ay) * dy) / den, 0.0, 1.0)
    return np.hypot(px - (ax + t * dx), py - (ay + t * dy))


def width_control_for_tile(trend: DisplayTrend, class_key: str, tile: Mapping[str, Any]) -> np.ndarray:
    """Physical subpixel capsule coverage from current opening only, in mm.

    Uses analytic box-filtered stripe coverage along each segment normal so a
    zero opening yields zero alpha and a subpixel opening has integrated alpha
    proportional to opening/texel rather than being rounded to one pixel.
    Returns [height, width] float alpha. maxOpening is never read.
    """
    width_px = int(round(tile['widthMm'] / trend.texel_mm))
    height_px = int(round(tile['heightMm'] / trend.texel_mm))
    if width_px <= 0 or height_px <= 0:
        raise ValueError('empty tile')
    alpha = np.zeros((height_px, width_px), dtype=float)
    x0_mm, top_mm = float(tile['xMm']), float(tile['yMm']) + float(tile['heightMm'])
    cols = np.arange(width_px, dtype=float) + 0.5
    rows = np.arange(height_px, dtype=float) + 0.5
    X, Y = np.meshgrid(x0_mm + cols * trend.texel_mm,
                       top_mm - rows * trend.texel_mm)
    for branch in trend.branches:
        if branch.class_key != class_key:
            continue
        pts = branch.display_points_mm
        for edge_index, opening in enumerate(branch.opening_mm):
            opening = float(opening)
            if not math.isfinite(opening) or opening <= 0:
                continue
            ax, ay = float(pts[edge_index][0]), float(pts[edge_index][1])
            bx, by = float(pts[edge_index + 1][0]), float(pts[edge_index + 1][1])
            radius_px = opening / (2.0 * trend.texel_mm)
            dx, dy = (bx - ax) / trend.texel_mm, -(by - ay) / trend.texel_mm
            length_px = math.hypot(dx, dy)
            if length_px <= 1e-12:
                continue
            # Pixel coordinates relative to segment start, +y downward in PNG.
            px = (X - ax) / trend.texel_mm
            py = -(Y - ay) / trend.texel_mm
            t = px * dx / length_px + py * dy / length_px
            # Perpendicular distance to the infinite line and clamped segment.
            perp_x = px - (dx / length_px) * t
            perp_y = py - (dy / length_px) * t
            along = np.clip(t, 0.0, length_px)
            qx = (dx / length_px) * along
            qy = (dy / length_px) * along
            distance = np.hypot(px - qx, py - qy)
            # Exact stripe overlap in the normal direction (pixel width 1).
            normal_coverage = np.clip(radius_px + 0.5 - distance, 0.0, min(1.0, 2.0 * radius_px))
            # Partial cell overlap at endpoints along the segment tangent.
            tangent_coverage = np.clip(np.minimum(length_px, t + 0.5) - np.maximum(0.0, t - 0.5), 0.0, 1.0)
            alpha = np.maximum(alpha, normal_coverage * tangent_coverage)
    return alpha

def dilate(mask: np.ndarray, radius: int) -> np.ndarray:
    mask = np.asarray(mask, dtype=bool)
    if radius <= 0:
        return mask.copy()
    output = np.zeros_like(mask)
    h, w = mask.shape
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dx * dx + dy * dy > radius * radius:
                continue
            y0, y1 = max(0, dy), min(h, h + dy)
            x0, x1 = max(0, dx), min(w, w + dx)
            output[y0:y1, x0:x1] |= mask[y0 - dy:y1 - dy, x0 - dx:x1 - dx]
    return output


def _normalise_rendered(raw, shape, class_key):
    if isinstance(raw, Mapping):
        declared = raw.get('classKey')
        if declared is not None and declared != class_key:
            raise ValueError('renderer returned a patch for a different class')
        rgba = raw.get('rgba')
        model_version = str(raw.get('modelVersion', 'unknown'))
        if rgba is None and raw.get('rgb') is not None:
            rgb = np.asarray(raw['rgb'])
            mask = np.asarray(raw.get('mask', raw.get('visible_mask')))
            if rgb.shape != (*shape, 3) or mask.shape != shape:
                raise ValueError('renderer rgb/mask shape mismatch')
            rgba = np.dstack((rgb.astype(np.uint8), (mask.astype(bool) * 255).astype(np.uint8)))
        if rgba is None:
            raise ValueError('renderer response missing rgba or rgb/mask')
    else:
        rgba = raw
        model_version = 'unspecified'
    rgba = np.asarray(rgba)
    if rgba.shape != (*shape, 4) or rgba.dtype != np.uint8:
        raise ValueError('rendered patch must be uint8 RGBA with tile shape')
    return rgba, model_version


def composite_patch(control_alpha: np.ndarray, rendered_rgba: np.ndarray, *,
                    extra_tolerance_px: int = 2, min_coverage: float = 0.60,
                    min_precision: float = 0.85, mask_threshold: int = 1):
    """Validate an independent visible mask; crop extra spill or reject.

    Returns (rgba_cropped, accepted, reason, stats). Rejection triggers caller's
    deterministic fallback. Accepted alpha is strictly confined to dilated
    control support, so original wall pixels outside editing support are intact.
    """
    control = np.asarray(control_alpha, dtype=float)
    support = control > 0
    visible = rendered_rgba[..., 3] >= mask_threshold
    stats = {'support_pixels': int(support.sum()), 'visible_pixels': int(visible.sum()),
             'accepted': False, 'reason': None}
    if not support.any():
        return np.zeros_like(rendered_rgba), True, 'empty_support', stats
    allowed = dilate(support, extra_tolerance_px)
    covered = int((visible & support).sum())
    extra = int((visible & ~allowed).sum())
    stats.update({'covered_support_pixels': covered,
                  'coverage': covered / max(1, int(support.sum())),
                  'precision': covered / max(1, int(visible.sum())),
                  'extra_pixels': extra})
    if extra > 0:
        stats['reason'] = 'extra_visible_region'
        out = np.zeros_like(rendered_rgba)
        return out, False, stats['reason'], stats
    if stats['coverage'] < min_coverage:
        stats['reason'] = 'incomplete_control_coverage'
        return np.zeros_like(rendered_rgba), False, stats['reason'], stats
    if stats['precision'] < min_precision:
        stats['reason'] = 'extra_region_precision'
        return np.zeros_like(rendered_rgba), False, stats['reason'], stats
    out = rendered_rgba.copy()
    out[..., 3] = np.where(visible & allowed, out[..., 3], 0)
    out[..., :3][out[..., 3] == 0] = 0
    stats['accepted'] = True
    stats['reason'] = 'accepted'
    return out, True, 'accepted', stats




def composite_rgba(layers):
    """Straight-alpha source-over for a list of uint8 RGBA patches."""
    base = np.zeros_like(layers[0]) if layers else None
    for layer in layers:
        a = layer[..., 3:4].astype(float) / 255.0
        b = base[..., 3:4].astype(float) / 255.0
        out_a = a + b * (1.0 - a)
        numerator = layer[..., :3].astype(float) * a + base[..., :3].astype(float) * b * (1.0 - a)
        rgb = np.divide(numerator, out_a, out=np.zeros_like(numerator), where=out_a > 1e-12)
        base = np.dstack((np.clip(np.round(rgb), 0, 255).astype(np.uint8),
                          np.clip(np.round(out_a[..., 0] * 255.0), 0, 255).astype(np.uint8)))
    return base


def render_trend_bundle(trend: DisplayTrend, output_dir: str | Path, registry: PatternRendererRegistry, *,
                        tile_mm: float = 64.0, overlap_mm: float = 8.0,
                        extra_tolerance_px: int = 2, min_coverage: float = 0.60,
                        save_png: bool = True) -> dict[str, Any]:
    """Render each wall tile from display trend + current openings.

    Returns manifest compatible with the existing V4.3 Unity wall reader fields
    and an algorithm report. No history/physics fields are changed.
    """
    if tile_mm <= 0 or overlap_mm < 0:
        raise ValueError('tile_mm>0 and overlap_mm>=0 required')
    out = Path(output_dir)
    tiles_dir = out / 'tiles'
    if save_png:
        tiles_dir.mkdir(parents=True, exist_ok=True)
    W = int(round(trend.width_mm / trend.texel_mm))
    H = int(round(trend.height_mm / trend.texel_mm))
    core_px = max(1, int(math.ceil(tile_mm / trend.texel_mm)))
    overlap_px = int(math.ceil(overlap_mm / trend.texel_mm))
    classes = sorted({b.class_key for b in trend.branches})
    # Also allow explicitly registered approved foreign classes? No: only physical classes.
    records = []
    reports = []
    index = 0
    from PIL import Image
    for y0 in range(0, H, core_px):
        y1 = min(H, y0 + core_px)
        for x0 in range(0, W, core_px):
            x1 = min(W, x0 + core_px)
            fx0, fx1 = max(0, x0 - overlap_px), min(W, x1 + overlap_px)
            fy0, fy1 = max(0, y0 - overlap_px), min(H, y1 + overlap_px)
            tile = {
                'index': index,
                'xMm': fx0 * trend.texel_mm,
                'yMm': trend.height_mm - fy1 * trend.texel_mm,
                'widthMm': (fx1 - fx0) * trend.texel_mm,
                'heightMm': (fy1 - fy0) * trend.texel_mm,
                'contentX': x0 * trend.texel_mm,
                'contentY': trend.height_mm - y1 * trend.texel_mm,
                'contentWidth': (x1 - x0) * trend.texel_mm,
                'contentHeight': (y1 - y0) * trend.texel_mm,
                'pixels': {'x': fx0, 'y': fy0, 'width': fx1 - fx0, 'height': fy1 - fy0,
                           'contentX': x0 - fx0, 'contentY': y0 - fy0,
                           'contentWidth': x1 - x0, 'contentHeight': y1 - y0},
            }
            # Verify tile key only affects local origin for wall-coordinate rasterization.
            tile_render = {**tile, 'xMm': fx0 * trend.texel_mm,
                           'yMm': trend.height_mm - fy1 * trend.texel_mm}
            shape = (fy1 - fy0, fx1 - fx0)
            layers = []
            tile_classes = {}
            for class_key in classes:
                control = width_control_for_tile(trend, class_key, tile_render)
                if not (control > 0).any():
                    continue
                renderer, source_kind = registry.resolve(class_key)
                request = {'class_key': class_key, 'wall_id': trend.wall_id,
                           'tile_index': index, 'tile': tile, 'texel_mm': trend.texel_mm,
                           'control_alpha': control.copy(), 'width': shape[1], 'height': shape[0]}
                try:
                    raw = renderer.render(request)
                    rgba, version = _normalise_rendered(raw, shape, class_key)
                    accepted_rgba, accepted, reason, stats = composite_patch(
                        control, rgba, extra_tolerance_px=extra_tolerance_px,
                        min_coverage=min_coverage)
                except Exception as exc:
                    rgba = None
                    accepted = False
                    reason = f'renderer_error:{type(exc).__name__}'
                    version = 'error'
                    stats = {'reason': reason}
                if not accepted:
                    fallback = DeterministicWidthRenderer(class_key)
                    rgba = fallback.render({**request, 'control_alpha': control})['rgba']
                    version = 'deterministic-physical-width-fallback'
                    source_kind = 'fallback_after_reject'
                layers.append(accepted_rgba if accepted else rgba)
                tile_classes[class_key] = {'renderer': source_kind, 'modelVersion': version,
                                           'validation': stats}
            if layers:
                combined = composite_rgba(layers)
            else:
                combined = np.zeros((*shape, 4), dtype=np.uint8)
            file_rel = f'tiles/tile_{index:04d}.png'
            if save_png:
                Image.fromarray(combined, mode='RGBA').save(out / file_rel)
            record = {**tile, 'file': file_rel, 'classes': tile_classes}
            records.append(record)
            reports.append({'index': index, 'classes': tile_classes,
                            'nonzero_alpha_pixels': int((combined[..., 3] > 0).sum())})
            index += 1
    manifest = {
        'schemaVersion': '4.3', 'algorithm': 'v43.algorithm.two_stage',
        'wallId': trend.wall_id, 'timeSec': trend.time_sec,
        'widthMm': trend.width_mm, 'heightMm': trend.height_mm,
        'texelMm': trend.texel_mm, 'tileMm': tile_mm, 'overlapMm': overlap_mm,
        'wallOriginMm': [0.0, 0.0],
        'coordinates': {'wall': {'x': 'right', 'y': 'up', 'units': 'mm', 'origin': 'bottom-left'},
                        'tile': {'pngOrigin': 'top-left', 'content': 'non-overlapping owned region'}},
        'classKeys': classes,
        'tiles': records,
        'snapshotDigest': trend.source_digest,
    }
    if save_png:
        (out / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        (out / 'render_report.json').write_text(json.dumps({'tiles': reports}, indent=2), encoding='utf-8')
    return {'manifest': manifest, 'tiles': reports}
