"""Stage 1: read-only physical trend -> local mapping -> display trend.

The physical snapshot/manifest is never modified. Mapping learns/uses only the
display centerline offsets; widths remain the physical current openings in mm.
"""
import hashlib
import math
import sys
from dataclasses import dataclass, field
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Protocol

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'round2'))
from dataset import polyline_vertex_normals
from common import (CONSTRAINT_DEFAULTS, check_path, enforce_physics, reconstruct,
                    to_principal_frame, from_principal_frame)


@dataclass
class PhysicalBranch:
    branch_id: str
    path_id: str
    class_key: str
    points_mm: np.ndarray
    segment_ids: list[str]
    openings_mm: list[float]
    times_sec: list[float]
    root: int
    principal_angle_rad: float | None = None


@dataclass
class PhysicalTrend:
    wall_id: str
    width_mm: float
    height_mm: float
    texel_mm: float
    time_sec: float
    branches: list[PhysicalBranch]
    source_digest: str | None = None


@dataclass
class DisplayBranch:
    branch_id: str
    path_id: str
    class_key: str
    physical_points_mm: np.ndarray
    display_points_mm: np.ndarray
    offsets_mm: np.ndarray
    segment_ids: list[str]
    opening_mm: list[float]
    times_sec: list[float]
    root: int
    constraint: dict[str, Any] = field(default_factory=dict)
    principal_angle_rad: float = 0.0


@dataclass
class DisplayTrend:
    wall_id: str
    width_mm: float
    height_mm: float
    texel_mm: float
    time_sec: float
    branches: list[DisplayBranch]
    source_digest: str | None = None


def _point(value):
    p = [float(value[0]), float(value[1])]
    if len(p) != 2 or not all(math.isfinite(v) for v in p):
        raise ValueError('invalid physical point')
    return tuple(round(v, 6) for v in p)


def _edge_id(wall_id, root, a, b, time):
    raw = f'{wall_id}|{root}|{a[0]},{a[1]}|{b[0]},{b[1]}|{float(time):.6f}'
    return 'seg-' + hashlib.sha1(raw.encode('utf-8')).hexdigest()[:16]


def physical_trend_from_manifest(manifest: Mapping[str, Any], *, default_class_key='tack_tunnel_data:40') -> PhysicalTrend:
    """Trace per-branch ordered chains from the physical manifest (read-only)."""
    if not isinstance(manifest, Mapping):
        raise ValueError('manifest must be a mapping')
    wall_id = manifest.get('wallId')
    if not wall_id:
        raise ValueError('manifest missing wallId')
    width, height = float(manifest['widthMm']), float(manifest['heightMm'])
    if width <= 0 or height <= 0:
        raise ValueError('invalid wall dimensions')
    texel = float(manifest.get('texelMm', 0.5))
    grouped = defaultdict(list)
    for seg in manifest.get('segments') or []:
        physical = seg.get('physical') or {}
        a = physical.get('fromMm') or (seg.get('display') or {}).get('pointsMm', [None])[0]
        b = physical.get('toMm') or (seg.get('display') or {}).get('pointsMm', [None, None])[-1]
        if a is None or b is None:
            continue
        a, b = _point(a), _point(b)
        if a == b:
            continue
        sid = seg.get('segmentId') or _edge_id(wall_id, seg.get('root', 0), a, b, seg.get('timeSec', 0))
        grouped[str(seg.get('branchId', 'branch'))].append({
            'id': sid, 'a': a, 'b': b,
            'opening': float(seg.get('currentOpeningMm', seg.get('openingMm', 0.0))),
            'time': float(seg.get('timeSec', 0.0)),
            'root': int(seg.get('root', 0)),
            'class_key': str(seg.get('classKey', manifest.get('classKey', default_class_key))),
            'principal_angle_rad': seg.get('principalAngleRad'),
        })
    branches = []
    for branch_id, edges in sorted(grouped.items()):
        adjacency = defaultdict(list)
        for index, edge in enumerate(edges):
            adjacency[edge['a']].append(index)
            adjacency[edge['b']].append(index)
        unused = set(range(len(edges)))
        trails = []
        start_nodes = [node for node, items in adjacency.items() if len(items) == 1]
        # Start from endpoints first, then closed/nonstandard remnants.
        for start in [n for n in sorted(start_nodes)] + [n for n in sorted(adjacency) if n not in start_nodes]:
            while any(i in unused for i in adjacency[start]):
                current = start
                idx = next(i for i in adjacency[current] if i in unused)
                points = [current]
                trail = []
                while True:
                    unused.remove(idx)
                    edge = edges[idx]
                    here = edge['a'] if current == edge['a'] else edge['b']
                    nxt = edge['b'] if current == edge['a'] else edge['a']
                    trail.append(edge)
                    points.append(nxt)
                    current = nxt
                    options = [i for i in adjacency[current] if i in unused]
                    if not options:
                        break
                    # At a fork prefer continuing along same edge branch; current branch is a chain.
                    idx = options[0]
                trails.append((points, trail))
        for trail_index, (points, trail) in enumerate(trails):
            # Orientation: preserve physical edge direction when possible.
            pts = np.asarray(points, dtype=float)
            # All segment times/opening align with traversed direction (scalar values).
            angle = next((e['principal_angle_rad'] for e in trail if e['principal_angle_rad'] is not None), None)
            branches.append(PhysicalBranch(
                branch_id=branch_id,
                path_id=f'{branch_id}:{trail_index}',
                class_key=trail[0]['class_key'],
                points_mm=pts,
                segment_ids=[e['id'] for e in trail],
                openings_mm=[e['opening'] for e in trail],
                times_sec=[e['time'] for e in trail],
                root=trail[0]['root'],
                principal_angle_rad=None if angle is None else float(angle),
            ))
    return PhysicalTrend(wall_id, width, height, texel, float(manifest.get('timeSec', 0.0)),
                         branches, manifest.get('snapshotDigest'))


class TrendMapper(Protocol):
    """Per-class mapping rule: physical local skeleton -> signed normal offset in mm."""
    class_key: str

    def map(self, points_local_mm: np.ndarray, branch: PhysicalBranch) -> np.ndarray:
        ...


class IdentityTrendMapper:
    """Default safe rule: no learned shape change; render the physical skeleton."""
    def __init__(self, class_key='tack_tunnel_data:40'):
        self.class_key = class_key

    def map(self, points_local_mm, branch):
        return np.zeros(len(points_local_mm), dtype=float)


class TrendMapperRegistry:
    """Exact (dataset, raw class) separation; no cross-class fallback."""
    def __init__(self, default_class_key='tack_tunnel_data:40'):
        self.mappers = {}
        self.identity = IdentityTrendMapper(default_class_key)

    def register(self, class_key: str, mapper: TrendMapper):
        if getattr(mapper, 'class_key', None) != class_key:
            raise ValueError('mapper class_key mismatch; train each class separately')
        self.mappers[class_key] = mapper

    def resolve(self, class_key: str) -> TrendMapper:
        mapper = self.mappers.get(class_key)
        if mapper is not None:
            return mapper
        return IdentityTrendMapper(class_key)


def map_physical_trend(trend: PhysicalTrend, registry: TrendMapperRegistry, *,
                       principal_angle_override_rad: float | None = None,
                       limits: Mapping[str, float] | None = None) -> DisplayTrend:
    """Apply display-only mappings and physical guards; widths/physics unchanged."""
    branches = []
    lim = {**CONSTRAINT_DEFAULTS, **(limits or {})}
    for branch in trend.branches:
        mapper = registry.resolve(branch.class_key)
        if getattr(mapper, 'class_key', None) != branch.class_key:
            raise ValueError('resolved mapper class does not match physical branch class')
        world = np.asarray(branch.points_mm, dtype=float)
        if len(world) < 2:
            raise ValueError('branch needs at least two points')
        angle = (branch.principal_angle_rad if principal_angle_override_rad is None
                 else float(principal_angle_override_rad)) if (
                    branch.principal_angle_rad is not None or principal_angle_override_rad is not None) else 0.0
        origin = world[0]
        local = to_principal_frame(world, origin=origin, angle_rad=angle)
        raw_offsets_local = np.asarray(mapper.map(local, branch), dtype=float)
        if raw_offsets_local.shape != (len(world),) or not np.isfinite(raw_offsets_local).all():
            raise ValueError('mapper must return finite per-vertex offsets')
        raw_offsets_local[0] = raw_offsets_local[-1] = 0.0
        normals_local = polyline_vertex_normals(local, closed=False)
        local_display = local + normals_local * raw_offsets_local[:, None]
        world_display = from_principal_frame(local_display, origin=origin, angle_rad=angle)
        # Offsets are normal-projected scalars; apply identical constraints in world coordinates.
        normals_world = polyline_vertex_normals(world, closed=False)
        raw_offsets_world = np.einsum('ij,ij->i', world_display - world, normals_world)
        fixed, info = enforce_physics(world, raw_offsets_world, image_width=None,
                                      image_height=None, limits=lim)
        final_points = reconstruct(world, fixed)
        branches.append(DisplayBranch(
            branch_id=branch.branch_id, path_id=branch.path_id, class_key=branch.class_key,
            physical_points_mm=world.copy(), display_points_mm=final_points,
            offsets_mm=fixed, segment_ids=list(branch.segment_ids),
            opening_mm=list(branch.openings_mm), times_sec=list(branch.times_sec),
            root=branch.root, constraint=info, principal_angle_rad=float(angle),
        ))
    return DisplayTrend(trend.wall_id, trend.width_mm, trend.height_mm, trend.texel_mm,
                        trend.time_sec, branches, trend.source_digest)
