"""CrackLab V4.3 offline physical snapshot -> display cache.

This module is the V4.3 display layer only. It consumes an *unmodified* JS
CrackLab V4.0 snapshot (``v4-core.js`` ``snapshot()`` output) and writes a
wall-space tile cache for Unity / CLI consumption:

    out_dir/
      manifest.json          contract manifest (schemaVersion "4.3")
      history.json           private cache history (frozen centerlines/seeds/tiles)
      tiles/tile_NNNN.png    RGBA8 tiles, wall-space content + overlap margin

No physics is recomputed or written back. Display refinements live in the
manifest/history only, separately from the physical skeleton.

Coordinate conventions
----------------------
* Snapshot grid (JS V4.0): x right, y down, millimetres.  V4.0 uses 251
  nodes at 1 mm pitch -> 250 x 250 mm; ``edges[].from`` / ``to`` are node
  coordinates in mm.
* Wall coordinates (manifest + tiles): x right, **y up**, millimetres, origin
  at the bottom-left of the exported window plus ``wall_origin_mm``::

      xWall = originX + xGrid
      yWall = originY + heightMm - yGrid

* PNG pixels: column 0 is the left wall x (``xMm``), row 0 is the top wall y
  (``yMm + heightMm``); standard top-down image rows.
* Tile manifest fields ``xMm, yMm, widthMm, heightMm`` describe the full tile
  extent (owned content + overlap margin). ``contentX, contentY,
  contentWidth, contentHeight`` describe the non-overlapping owned region in
  wall mm.  Stitch the wall from content regions only; overlap margins are
  shared context and agree pixel-wise in control-only (``alpha_only``) mode.

Render policy
-------------
* Only the *current* ``opening`` (mm) of each segment is rendered.  The
  historical ``maxOpening`` is kept in the manifest as metadata and never
  drawn.
* Width control uses anti-aliased capsule coverage so a sub-texel opening is
  rendered with ``min(1, openingMm / texelMm)`` coverage instead of being
  forced to one opaque pixel.  Integrated coverage equals ``opening * length``.
* When no external texture model (or no valid model mask) is available the
  PNG is black RGB with the control alpha ("PNG black alpha only if
  unavailable externally").
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
from PIL import Image

SCHEMA_VERSION = "4.3"
SUPPORTED_SNAPSHOT_PREFIX = "4."
SNAPSHOT_DIGEST_FIELDS = (
    "version",
    "time",
    "timeSec",
    "grid",
    "edges",
    "seed",
    "pressure",
    "stats",
    "widthMm",
    "heightMm",
)
DEFAULT_TILE_MM = 64.0
DEFAULT_OVERLAP_MM = 8.0
DEFAULT_TEXEL_MM = 0.5
DEFAULT_WALL_ORIGIN_MM = (0.0, 0.0)
DEFAULT_MODEL_EXTRA_TOLERANCE = 0.05
DEFAULT_MODEL_COVERAGE_MIN = 0.5
MODEL_DILATE_PX = 2
RENDER_POLICY_VERSION = 1

__all__ = [
    "SCHEMA_VERSION",
    "export_display",
    "restore_display",
    "compose_wall",
    "load_manifest",
    "snapshot_digest",
]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _number(value: Any, name: str) -> float:
    if not _is_number(value):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    return float(value)


def _pair(value: Any, name: str) -> tuple[float, float]:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence) or len(value) != 2:
        raise ValueError(f"{name} must be a 2-element [x, y] pair, got {value!r}")
    return (_number(value[0], f"{name}[0]"), _number(value[1], f"{name}[1]"))


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, (tuple, set, frozenset)):
        return list(obj)
    raise TypeError(f"not JSON serializable: {type(obj).__name__}")


def _canonical_json(obj: Any) -> str:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
        default=_json_default,
    )


def _sha(payload: str, length: int = 16) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:length]


def _round(value: float, digits: int = 6) -> float:
    return float(round(float(value), digits))


def _snapshot_digest_payload(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for key in SNAPSHOT_DIGEST_FIELDS:
        if key in snapshot:
            payload[key] = snapshot[key]
    if "edges" not in payload:
        # Digest still works for snapshot-shaped objects that omit edges; callers
        # validate edges separately before exporting.
        payload["edges"] = None
    return payload


def snapshot_digest(snapshot: Mapping[str, Any]) -> str:
    """Stable SHA-256 digest of the physics fields that drive the display cache."""
    if not isinstance(snapshot, Mapping):
        raise ValueError("snapshot must be a mapping")
    return hashlib.sha256(_canonical_json(_snapshot_digest_payload(snapshot)).encode("utf-8")).hexdigest()


def _png_size(path: Path) -> tuple[int, int] | None:
    try:
        with Image.open(path) as img:
            return img.size  # (width, height)
    except Exception:
        return None


def _save_rgba_png(path: Path, rgba: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if rgba.dtype != np.uint8 or rgba.ndim != 3 or rgba.shape[2] != 4:
        raise ValueError("RGBA image must be uint8 HxWx4")
    Image.fromarray(rgba).save(path, format="PNG")


def _load_rgba_png(path: Path) -> np.ndarray:
    with Image.open(path) as img:
        return np.asarray(img.convert("RGBA"), dtype=np.uint8).copy()


# ---------------------------------------------------------------------------
# Snapshot parsing (read-only)
# ---------------------------------------------------------------------------

@dataclass
class _RawEdge:
    raw_index: int
    root: Any
    root_key: str
    grid_from: tuple[float, float]
    grid_to: tuple[float, float]
    time_sec: float
    opening_mm: float
    max_opening_mm: float
    length_mm: float
    base_key: str = ""
    segment_id: str = ""
    physical_key: str = ""


@dataclass
class _Segment:
    segment_id: str
    branch_id: str = ""
    root: Any = None
    raw_index: int = 0
    grid_from: tuple[float, float] = (0.0, 0.0)
    grid_to: tuple[float, float] = (0.0, 0.0)
    wall_from: tuple[float, float] = (0.0, 0.0)
    wall_to: tuple[float, float] = (0.0, 0.0)
    time_sec: float = 0.0
    opening_mm: float = 0.0
    max_opening_mm: float = 0.0
    length_mm: float = 0.0
    physical_key: str = ""
    root_key: str = ""
    display_points_wall: list[tuple[float, float]] = field(default_factory=list)
    display_refined: bool = False
    seed: int = 0
    frozen: bool = False
    status: str = "new"
    img_points: list[tuple[float, float]] = field(default_factory=list)
    bbox_px: tuple[int, int, int, int] = (0, 0, 0, 0)
    addresses: list["_Tile"] = field(default_factory=list)


def _resolve_domain(snapshot: Mapping[str, Any]) -> tuple[float, float]:
    grid = snapshot.get("grid")
    width = height = None
    if isinstance(grid, Mapping):
        n = grid.get("n")
        pitch = grid.get("pitchMm", 1.0)
        if _is_number(n) and float(n) >= 2 and _is_number(pitch) and float(pitch) > 0:
            width = (float(n) - 1.0) * float(pitch)
            height = width
    if width is None and _is_number(snapshot.get("widthMm")):
        width = float(snapshot["widthMm"])
    if height is None and _is_number(snapshot.get("heightMm")):
        height = float(snapshot["heightMm"])
    if width is None:
        width = 250.0
    if height is None:
        height = width
    if width <= 0 or height <= 0:
        raise ValueError("snapshot domain must have positive width/height")
    return width, height


def _parse_snapshot(snapshot: Mapping[str, Any], wall_id: str) -> dict[str, Any]:
    if not isinstance(snapshot, Mapping):
        raise ValueError("snapshot must be a JSON object")
    version = snapshot.get("version")
    if version is not None:
        if not isinstance(version, str) or not version.startswith(SUPPORTED_SNAPSHOT_PREFIX):
            raise ValueError(f"unsupported snapshot version {version!r}; expected V4.x")
    edges = snapshot.get("edges")
    if isinstance(edges, (str, bytes)) or not isinstance(edges, Sequence):
        raise ValueError("snapshot.edges must be a list")
    time_value = snapshot.get("time", snapshot.get("timeSec", 0.0))
    time_sec = _number(time_value, "snapshot.time")
    width_mm, height_mm = _resolve_domain(snapshot)

    raw_list: list[_RawEdge] = []
    for idx, raw in enumerate(edges):
        if not isinstance(raw, Mapping):
            raise ValueError(f"edges[{idx}] must be an object")
        grid_from = _pair(raw.get("from"), f"edges[{idx}].from")
        grid_to = _pair(raw.get("to"), f"edges[{idx}].to")
        opening = _number(raw.get("opening", raw.get("openingMm", 0.0)), f"edges[{idx}].opening")
        if opening < 0.0:
            opening = 0.0
        max_opening = _number(
            raw.get("maxOpening", raw.get("maxOpeningMm", opening)),
            f"edges[{idx}].maxOpening",
        )
        if max_opening < 0.0:
            max_opening = 0.0
        edge_time = _number(raw.get("time", time_sec), f"edges[{idx}].time")
        length = raw.get("lengthMm")
        if not _is_number(length) or float(length) <= 0.0:
            length = math.hypot(grid_to[0] - grid_from[0], grid_to[1] - grid_from[1])
        root = raw.get("root")
        root_key = _canonical_json(root)
        # Canonical geometry key: direction independent, coordinates quantized
        # to 1e-6 mm so float noise in a restored snapshot cannot fork IDs.
        a = (round(grid_from[0], 6), round(grid_from[1], 6))
        b = (round(grid_to[0], 6), round(grid_to[1], 6))
        if b < a:
            a, b = b, a
        base = _sha(f"{wall_id}|{root_key}|{a[0]:.6f},{a[1]:.6f}|{b[0]:.6f},{b[1]:.6f}")
        physical_key = _sha(
            f"{wall_id}|{root_key}|{a[0]:.6f},{a[1]:.6f}|{b[0]:.6f},{b[1]:.6f}|{edge_time:.9f}",
            32,
        )
        raw_list.append(
            _RawEdge(
                raw_index=idx,
                root=root,
                root_key=root_key,
                grid_from=grid_from,
                grid_to=grid_to,
                time_sec=edge_time,
                opening_mm=opening,
                max_opening_mm=max(max_opening, opening),
                length_mm=float(length),
                base_key=base,
                physical_key=physical_key,
            )
        )

    # Disambiguate exact duplicate geometry deterministically (occurrence suffix).
    groups: dict[str, list[_RawEdge]] = defaultdict(list)
    for entry in raw_list:
        groups[entry.base_key].append(entry)
    for base, group in groups.items():
        if len(group) == 1:
            group[0].segment_id = f"seg-{base}"
        else:
            group.sort(key=lambda e: (e.time_sec, e.opening_mm, e.max_opening_mm, e.length_mm, e.raw_index))
            for n, entry in enumerate(group):
                entry.segment_id = f"seg-{base}" if n == 0 else f"seg-{base}-{n + 1}"

    seeds = snapshot.get("seed")
    return {
        "version": version,
        "time_sec": time_sec,
        "width_mm": width_mm,
        "height_mm": height_mm,
        "seed": seeds if _is_number(seeds) else None,
        "pressure": snapshot.get("pressure") if _is_number(snapshot.get("pressure")) else None,
        "raw_edges": raw_list,
        "edge_count": len(raw_list),
    }


# ---------------------------------------------------------------------------
# Stable IDs, branches, and offline display centerline
# ---------------------------------------------------------------------------

def _segment_seed(wall_id: str, segment_id: str) -> int:
    digest = hashlib.blake2b(f"{wall_id}|{segment_id}|seed|v43".encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big")


def _hash_unit(*parts: str) -> float:
    """Deterministic hash -> [-1, 1)."""
    digest = hashlib.blake2b("|".join(parts).encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    return (value / float(1 << 64)) * 2.0 - 1.0


def _refine_centerline(
    wall_from: tuple[float, float],
    wall_to: tuple[float, float],
    wall_id: str,
    segment_id: str,
    amplitude_mm: float,
) -> list[tuple[float, float]]:
    """Deterministic offline preview refinement.

    Endpoints stay fixed at the physical nodes (so endpoints and fork/join
    vertices are immutable and the display polyline keeps physical topology).
    Only interior sample points receive a small perpendicular offset seeded by
    ``wallId + segmentId``.  This is *not* a trained model; production output
    defaults to the physical skeleton when no material exclusion model exists.
    """
    ax, ay = wall_from
    bx, by = wall_to
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if amplitude_mm <= 0.0 or length <= 1e-9:
        return [wall_from, wall_to]
    nx, ny = -dy / length, dx / length
    amplitude = min(amplitude_mm, 0.45 * length)
    sample_count = 4 if length > 2.0 else 3
    points: list[tuple[float, float]] = [wall_from]
    for k in range(1, sample_count):
        s = k / float(sample_count)
        envelope = math.sin(math.pi * s)
        jitter = _hash_unit(wall_id, segment_id, "centerline", str(k))
        offset = amplitude * envelope * jitter
        points.append((ax + dx * s + nx * offset, ay + dy * s + ny * offset))
    points.append(wall_to)
    return points


def _build_branches(wall_id: str, segments: list[_Segment]) -> list[dict[str, Any]]:
    """Partition segments into maximal chains split at endpoints/junctions.

    A branch ID is anchored on the earliest segment of its chain (by creation
    time, then segment ID), so extending a tip or restoring a snapshot keeps
    the ID.  A new fork arm receives a new ID while the existing trunk keeps
    its ID.  ``root`` alone never identifies a segment or a branch.
    """
    by_root: dict[str, list[_Segment]] = defaultdict(list)
    for seg in segments:
        by_root[seg.root_key].append(seg)
    branches: list[dict[str, Any]] = []
    for root_key in sorted(by_root):
        root_segs = sorted(by_root[root_key], key=lambda s: (s.time_sec, s.segment_id))
        seg_by_id = {s.segment_id: s for s in root_segs}
        adj: dict[tuple[float, float], list[str]] = defaultdict(list)
        for seg in root_segs:
            adj[_vkey(seg.grid_from)].append(seg.segment_id)
            adj[_vkey(seg.grid_to)].append(seg.segment_id)

        def other_vertex(seg: _Segment, vertex: tuple[float, float]) -> tuple[float, float]:
            return _vkey(seg.grid_to) if _vkey(seg.grid_from) == vertex else _vkey(seg.grid_from)

        visited: set[str] = set()

        def extend(start: _Segment) -> list[_Segment]:
            chain: list[_Segment] = [start]
            visited.add(start.segment_id)
            for side, start_vertex in (("forward", _vkey(start.grid_from)), ("backward", _vkey(start.grid_to))):
                cur_v = start_vertex
                cur_s = start
                while True:
                    if len(adj[cur_v]) != 2:
                        break
                    candidates = [sid for sid in adj[cur_v] if sid != cur_s.segment_id and sid not in visited]
                    if not candidates:
                        break
                    nxt = seg_by_id[candidates[0]]
                    visited.add(nxt.segment_id)
                    if side == "forward":
                        chain.append(nxt)
                    else:
                        chain.insert(0, nxt)
                    cur_v = other_vertex(nxt, cur_v)
                    cur_s = nxt
            return chain

        for seg in root_segs:
            if seg.segment_id in visited:
                continue
            chain = extend(seg)
            anchor = min(chain, key=lambda s: (s.time_sec, s.segment_id))
            branch_id = "br-" + _sha(f"{wall_id}|{root_key}|{anchor.segment_id}")
            for member in chain:
                member.branch_id = branch_id
            branches.append(
                {
                    "branchId": branch_id,
                    "root": anchor.root,
                    "segmentIds": [s.segment_id for s in chain],
                    "lengthMm": _round(sum(s.length_mm for s in chain)),
                    "currentOpenLengthMm": _round(sum(s.length_mm for s in chain if s.opening_mm > 0.0)),
                }
            )
    branches.sort(key=lambda b: (b["root"] is None, _canonical_json(b["root"]), b["branchId"]))
    return branches


def _vkey(point: tuple[float, float]) -> tuple[float, float]:
    return (round(point[0], 6), round(point[1], 6))


# ---------------------------------------------------------------------------
# Tile layout and rasterization
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Tile:
    index: int
    col: int
    row: int
    x0: int
    y0: int
    x1: int
    y1: int
    cx0: int
    cy0: int
    cx1: int
    cy1: int

    @property
    def width_px(self) -> int:
        return self.x1 - self.x0

    @property
    def height_px(self) -> int:
        return self.y1 - self.y0

    @property
    def file_rel(self) -> str:
        return f"tiles/tile_{self.index:04d}.png"


def _build_tiles(width_px: int, height_px: int, tile_px: int, overlap_px: int) -> list[_Tile]:
    n_cols = int(math.ceil(width_px / tile_px))
    n_rows = int(math.ceil(height_px / tile_px))
    tiles: list[_Tile] = []
    for row in range(n_rows):
        cy0 = row * tile_px
        cy1 = min((row + 1) * tile_px, height_px)
        y0 = max(0, cy0 - overlap_px)
        y1 = min(height_px, cy1 + overlap_px)
        for col in range(n_cols):
            cx0 = col * tile_px
            cx1 = min((col + 1) * tile_px, width_px)
            x0 = max(0, cx0 - overlap_px)
            x1 = min(width_px, cx1 + overlap_px)
            index = row * n_cols + col
            tiles.append(_Tile(index, col, row, x0, y0, x1, y1, cx0, cy0, cx1, cy1))
    return tiles


def _wall_to_img(
    point: tuple[float, float],
    origin: tuple[float, float],
    texel_mm: float,
    height_mm: float,
) -> tuple[float, float]:
    """Wall mm (+y up) -> global image px (x right, row down)."""
    return ((point[0] - origin[0]) / texel_mm, (height_mm - (point[1] - origin[1])) / texel_mm)


def _segment_image_bbox(
    img_points: list[tuple[float, float]],
    opening_mm: float,
    texel_mm: float,
    width_px: int,
    height_px: int,
) -> tuple[int, int, int, int]:
    half_width_px = max(0.5 * max(0.0, opening_mm) / texel_mm, 0.5)
    margin = half_width_px + 1.0
    xs = [p[0] for p in img_points]
    ys = [p[1] for p in img_points]
    x0 = max(0, int(math.floor(min(xs) - margin)))
    y0 = max(0, int(math.floor(min(ys) - margin)))
    x1 = min(width_px, int(math.ceil(max(xs) + margin)) + 1)
    y1 = min(height_px, int(math.ceil(max(ys) + margin)) + 1)
    return (x0, y0, x1, y1)


def _bbox_intersects_tile(bbox: tuple[int, int, int, int], tile: _Tile) -> bool:
    x0, y0, x1, y1 = bbox
    return x0 < tile.x1 and x1 > tile.x0 and y0 < tile.y1 and y1 > tile.y0


def _render_tile_control(tile: _Tile, segments: list[_Segment], texel_mm: float) -> np.ndarray:
    """Anti-aliased capsule coverage for one tile, in global pixel coordinates.

    Every pixel value is computed from global pixel coordinates, so the two
    tiles sharing an overlap region produce bit-identical pixels there.
    """
    alpha = np.zeros((tile.height_px, tile.width_px), dtype=np.float64)
    for seg in sorted(segments, key=lambda s: s.segment_id):
        if not (seg.opening_mm > 0.0):
            continue
        width_px = seg.opening_mm / texel_mm
        coverage_peak = min(1.0, width_px)
        radius_px = max(0.5 * width_px, 0.5)
        pts = seg.img_points
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            x0 = max(tile.x0, int(math.floor(min(ax, bx) - radius_px - 1.0)))
            x1 = min(tile.x1, int(math.ceil(max(ax, bx) + radius_px + 1.0)) + 1)
            y0 = max(tile.y0, int(math.floor(min(ay, by) - radius_px - 1.0)))
            y1 = min(tile.y1, int(math.ceil(max(ay, by) + radius_px + 1.0)) + 1)
            if x0 >= x1 or y0 >= y1:
                continue
            cols = np.arange(x0, x1, dtype=np.float64) + 0.5
            rows = np.arange(y0, y1, dtype=np.float64) + 0.5
            dx = bx - ax
            dy = by - ay
            length_sq = dx * dx + dy * dy
            rel_x = cols[None, :] - ax
            rel_y = rows[:, None] - ay
            if length_sq <= 1e-18:
                dist = np.hypot(rel_x, rel_y)
            else:
                t = np.clip((rel_x * dx + rel_y * dy) / length_sq, 0.0, 1.0)
                dist = np.hypot(rel_x - t * dx, rel_y - t * dy)
            cov = np.clip(radius_px + 0.5 - dist, 0.0, 1.0) * coverage_peak
            sl = (slice(y0 - tile.y0, y1 - tile.y0), slice(x0 - tile.x0, x1 - tile.x0))
            dst = alpha[sl]
            alpha[sl] = dst + cov * (1.0 - dst)
    return np.clip(alpha, 0.0, 1.0).astype(np.float32)


# ---------------------------------------------------------------------------
# External texture model contract + fail-safe validation
# ---------------------------------------------------------------------------

def _model_signature(model: Any) -> Any:
    if model is None:
        return None
    return {
        "name": str(
            getattr(model, "name", None)
            or getattr(model, "__name__", None)
            or type(model).__name__
        ),
        "version": str(getattr(model, "version", "") or "") or None,
        "id": str(getattr(model, "model_id", "") or "") or None,
    }


def _dilate(mask: np.ndarray, radius: int) -> np.ndarray:
    if radius <= 0:
        return mask.copy()
    out = np.zeros_like(mask, dtype=bool)
    height, width = mask.shape
    padded = np.pad(mask, radius, mode="constant", constant_values=False)
    for dy in range(2 * radius + 1):
        for dx in range(2 * radius + 1):
            out |= padded[dy : dy + height, dx : dx + width]
    return out


def _to_uint8_rgb(value: Any, shape: tuple[int, int]) -> np.ndarray:
    arr = np.asarray(value)
    if arr.shape[:2] != shape:
        raise ValueError(f"rgb shape {arr.shape[:2]} does not match tile {shape}")
    if arr.ndim == 2:
        arr = np.repeat(arr[:, :, None], 3, axis=2)
    if arr.ndim != 3 or arr.shape[2] not in (3, 4):
        raise ValueError("rgb must be HxWx3 or HxWx4")
    rgb = arr[:, :, :3]
    if np.issubdtype(rgb.dtype, np.integer):
        return np.clip(rgb, 0, 255).astype(np.uint8)
    floats = rgb.astype(np.float64)
    if not np.all(np.isfinite(floats)):
        raise ValueError("rgb contains non-finite values")
    if floats.size and floats.min() >= 0.0 and floats.max() <= 1.0:
        floats = floats * 255.0
    return np.floor(np.clip(floats, 0.0, 255.0) + 0.5).astype(np.uint8)


def _apply_texture_model(
    model: Callable[[dict[str, Any]], Mapping[str, Any]],
    request: dict[str, Any],
    control_alpha: np.ndarray,
    extra_tolerance: float,
    coverage_min: float,
) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """Run the external model for one tile; reject unsafe output (fail safe)."""
    try:
        response = model(request)
    except Exception as exc:  # noqa: BLE001 - model failures must fall back
        return None, "model_error", f"{type(exc).__name__}: {exc}"
    if not isinstance(response, Mapping):
        return None, "model_error", "model response must be a mapping"
    if "mask" not in response or response.get("mask") is None:
        return None, "model_mask_missing", "model response has no mask"
    if "rgb" not in response or response.get("rgb") is None:
        return None, "model_rgb_missing", "model response has no rgb"
    shape = (control_alpha.shape[0], control_alpha.shape[1])
    try:
        mask = np.asarray(response["mask"], dtype=np.float64)
    except Exception as exc:  # noqa: BLE001
        return None, "model_mask_invalid", f"{type(exc).__name__}: {exc}"
    if mask.shape != shape:
        return None, "model_mask_invalid", f"mask shape {mask.shape} != tile {shape}"
    if not np.all(np.isfinite(mask)) or mask.min() < -1e-6 or mask.max() > 1.0 + 1e-6:
        return None, "model_mask_invalid", "mask values must be finite within [0, 1]"
    mask = np.clip(mask, 0.0, 1.0)
    try:
        rgb = _to_uint8_rgb(response["rgb"], shape)
    except Exception as exc:  # noqa: BLE001
        return None, "model_rgb_invalid", f"{type(exc).__name__}: {exc}"

    visible_model = mask > 0.05
    control_region = control_alpha > 0.02
    if not np.any(visible_model):
        return None, "model_empty_mask", "model mask has no visible region"
    dilated_control = _dilate(control_region, MODEL_DILATE_PX)
    extra = visible_model & ~dilated_control
    extra_ratio = float(extra.sum()) / float(max(1, int(visible_model.sum())))
    if extra_ratio > extra_tolerance:
        return None, "model_extra_region", (
            f"extra visible region {extra_ratio:.4f} outside dilated control mask "
            f"(tolerance {extra_tolerance:.4f})"
        )
    control_count = int(control_region.sum())
    if control_count > 0:
        coverage = float((visible_model & control_region).sum()) / float(control_count)
        if coverage < coverage_min:
            return None, "model_incomplete_mask", (
                f"model mask covers {coverage:.3f} of control region (< {coverage_min:.3f})"
            )
    alpha = (control_alpha.astype(np.float64) * mask).astype(np.float32)
    version = response.get("modelVersion")
    return (
        {
            "rgb": rgb,
            "alpha": np.clip(alpha, 0.0, 1.0).astype(np.float32),
            "modelVersion": None if version is None else str(version),
        },
        None,
        None,
    )


def _alpha_to_rgba(alpha: np.ndarray, rgb: np.ndarray | None = None) -> np.ndarray:
    height, width = alpha.shape
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    alpha_u8 = np.floor(np.clip(alpha, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
    if rgb is not None:
        rgba[:, :, :3][alpha_u8 > 0] = rgb[alpha_u8 > 0]
    rgba[:, :, 3] = alpha_u8
    return rgba


# ---------------------------------------------------------------------------
# History (private cache state)
# ---------------------------------------------------------------------------

def _layout_spec(
    wall_id: str,
    width_px: int,
    height_px: int,
    texel_mm: float,
    tile_px: int,
    overlap_px: int,
    origin: tuple[float, float],
) -> dict[str, Any]:
    return {
        "wallId": wall_id,
        "widthPx": width_px,
        "heightPx": height_px,
        "texelMm": float(texel_mm),
        "tilePx": tile_px,
        "overlapPx": overlap_px,
        "wallOriginMm": [_round(origin[0]), _round(origin[1])],
        "coordinates": "wall x right, y up, mm; snapshot grid x right, y down; image rows top-down",
    }


def _layout_compatible(history: Mapping[str, Any], layout: Mapping[str, Any]) -> bool:
    old = history.get("layout")
    if not isinstance(old, Mapping):
        return False
    if history.get("schemaVersion") != SCHEMA_VERSION:
        return False
    for key in ("wallId", "widthPx", "heightPx", "texelMm", "tilePx", "overlapPx"):
        if old.get(key) != layout.get(key):
            return False
    old_origin = old.get("wallOriginMm")
    new_origin = layout.get("wallOriginMm")
    if not isinstance(old_origin, Sequence) or len(old_origin) != 2:
        return False
    return abs(float(old_origin[0]) - float(new_origin[0])) < 1e-9 and abs(
        float(old_origin[1]) - float(new_origin[1])
    ) < 1e-9


def _load_previous_history(out_dir: Path) -> dict[str, Any] | None:
    path = out_dir / "history.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _tile_digest(
    tile: _Tile,
    segs_in_tile: list[_Segment],
    texel_mm: float,
    model_signature: Any,
    extra_tolerance: float,
    coverage_min: float,
) -> str:
    payload = {
        "schema": SCHEMA_VERSION,
        "renderPolicy": RENDER_POLICY_VERSION,
        "texelMm": texel_mm,
        "tile": [tile.index, tile.x0, tile.y0, tile.x1, tile.y1, tile.cx0, tile.cy0, tile.cx1, tile.cy1],
        "model": model_signature,
        "modelExtraTolerance": extra_tolerance,
        "modelCoverageMin": coverage_min,
        "segments": [
            [
                seg.segment_id,
                repr(seg.opening_mm),
                _sha(_canonical_json([[round(p[0], 9), round(p[1], 9)] for p in seg.display_points_wall])),
            ]
            for seg in sorted(segs_in_tile, key=lambda s: s.segment_id)
        ],
    }
    return _sha(_canonical_json(payload), 32)


# ---------------------------------------------------------------------------
# Public API: export
# ---------------------------------------------------------------------------

def export_display(
    snapshot: Mapping[str, Any],
    out_dir: str | os.PathLike[str],
    *,
    wall_id: str,
    tile_mm: float = DEFAULT_TILE_MM,
    overlap_mm: float = DEFAULT_OVERLAP_MM,
    texel_mm: float = DEFAULT_TEXEL_MM,
    wall_origin_mm: Sequence[float] = DEFAULT_WALL_ORIGIN_MM,
    refine_centerline: bool = False,
    refine_amplitude_mm: float = 0.12,
    texture_model: Callable[[dict[str, Any]], Mapping[str, Any]] | None = None,
    model_extra_tolerance: float = DEFAULT_MODEL_EXTRA_TOLERANCE,
    model_coverage_min: float = DEFAULT_MODEL_COVERAGE_MIN,
    use_history: bool = True,
) -> dict[str, Any]:
    """Export a V4.3 display cache from an unmodified JS V4 snapshot.

    Parameters
    ----------
    snapshot:
        Actual JS ``CrackLabV4.snapshot()`` mapping (read-only; never mutated).
    out_dir:
        Cache directory.  Written atomically: tiles are staged and only moved
        into place after every tile rendered and validated, so a failure leaves
        any previous cache intact.
    wall_id:
        Stable wall/block identifier.  Combined with per-segment IDs for
        addressing and seeds; ``root`` alone is never used as an address.
    tile_mm, overlap_mm, texel_mm:
        Fixed wall-space chunking.  ``texel_mm`` is the wall mm per PNG pixel.
        Adjacent tiles share at least ``overlap_mm`` of context on each side.
    wall_origin_mm:
        Bottom-left wall coordinate offset in mm.
    refine_centerline, refine_amplitude_mm:
        Offline display-skeleton preview only (endpoints fixed, deterministic
        from ``wallId + segmentId``).  Default ``False`` keeps the physical
        skeleton; refinements are stored separately from physics.
    texture_model:
        Optional external local-appearance model.  Called once per changed
        tile: ``texture_model(request) -> {"rgb": HxWx3|HxWx4, "mask": HxW,
        "modelVersion": str}``.  Missing model/mask or unsafe output (extra
        region, incomplete mask, exception) falls back to black-RGB alpha.
    model_extra_tolerance, model_coverage_min:
        Acceptance thresholds for the external model mask.
    use_history:
        Reuse frozen centerlines/seeds and untouched tile files from a
        compatible previous cache in ``out_dir`` (default ``True``).

    Returns
    -------
    dict
        JSON-serializable report including resolved parameters, counts,
        history statistics and render/fallback information.
    """
    if not isinstance(wall_id, str) or not wall_id.strip():
        raise ValueError("wall_id must be a non-empty string")
    tile_mm_req = _number(tile_mm, "tile_mm")
    overlap_req = _number(overlap_mm, "overlap_mm")
    texel = _number(texel_mm, "texel_mm")
    if tile_mm_req <= 0.0:
        raise ValueError("tile_mm must be > 0")
    if overlap_req < 0.0:
        raise ValueError("overlap_mm must be >= 0")
    if texel <= 0.0:
        raise ValueError("texel_mm must be > 0")
    amplitude = _number(refine_amplitude_mm, "refine_amplitude_mm")
    if amplitude < 0.0:
        raise ValueError("refine_amplitude_mm must be >= 0")
    if isinstance(wall_origin_mm, (str, bytes)) or not isinstance(wall_origin_mm, Sequence) or len(wall_origin_mm) != 2:
        raise ValueError("wall_origin_mm must be a 2-element sequence")
    origin = (_number(wall_origin_mm[0], "wall_origin_mm[0]"), _number(wall_origin_mm[1], "wall_origin_mm[1]"))
    if not (0.0 <= model_extra_tolerance <= 1.0):
        raise ValueError("model_extra_tolerance must be in [0, 1]")
    if not (0.0 <= model_coverage_min <= 1.0):
        raise ValueError("model_coverage_min must be in [0, 1]")

    # Parse and validate the whole snapshot before touching out_dir.
    parsed = _parse_snapshot(snapshot, wall_id)
    digest = snapshot_digest(snapshot)
    width_mm = parsed["width_mm"]
    height_mm = parsed["height_mm"]
    time_sec = parsed["time_sec"]

    width_px = max(1, int(round(width_mm / texel)))
    height_px = max(1, int(round(height_mm / texel)))
    width_mm = width_px * texel
    height_mm = height_px * texel
    tile_px = max(1, int(round(tile_mm_req / texel)))
    overlap_px = max(0, int(round(overlap_req / texel)))
    tile_mm_resolved = tile_px * texel
    overlap_mm_resolved = overlap_px * texel
    tiles = _build_tiles(width_px, height_px, tile_px, overlap_px)
    layout = _layout_spec(wall_id, width_px, height_px, texel, tile_px, overlap_px, origin)

    out = Path(out_dir)
    if out.exists() and not out.is_dir():
        raise ValueError(f"out_dir is not a directory: {out}")

    previous_history: dict[str, Any] | None = None
    if use_history:
        loaded = _load_previous_history(out)
        if loaded is not None and _layout_compatible(loaded, layout):
            previous_history = loaded
    prev_segments: dict[str, Any] = (
        dict(previous_history.get("segments", {})) if previous_history else {}
    )
    prev_tiles: dict[str, Any] = (
        dict(previous_history.get("tiles", {})) if previous_history else {}
    )
    prev_export_count = int(previous_history.get("exportCount", 0)) if previous_history else 0

    # Build segments: stable IDs first (geometry + root + wall), then branches.
    segments: list[_Segment] = []
    for raw in parsed["raw_edges"]:
        wall_from = (origin[0] + raw.grid_from[0], origin[1] + height_mm - raw.grid_from[1])
        wall_to = (origin[0] + raw.grid_to[0], origin[1] + height_mm - raw.grid_to[1])
        segments.append(
            _Segment(
                segment_id=raw.segment_id,
                root=raw.root,
                raw_index=raw.raw_index,
                grid_from=raw.grid_from,
                grid_to=raw.grid_to,
                wall_from=wall_from,
                wall_to=wall_to,
                time_sec=raw.time_sec,
                opening_mm=raw.opening_mm,
                max_opening_mm=raw.max_opening_mm,
                length_mm=raw.length_mm,
                physical_key=raw.physical_key,
                root_key=raw.root_key,
            )
        )
    branches = _build_branches(wall_id, segments)

    # Freeze or create display centerlines / seeds; classify segment status.
    segment_stats = {"total": len(segments), "new": 0, "frozen": 0, "openingChanged": 0, "open": 0, "closed": 0}
    for seg in segments:
        history_entry = prev_segments.get(seg.segment_id)
        reused_centerline = False
        if isinstance(history_entry, Mapping) and history_entry.get("physicalKey") == seg.physical_key:
            frozen_points = history_entry.get("displayPointsMm")
            if _valid_points(frozen_points):
                seg.display_points_wall = [(float(p[0]), float(p[1])) for p in frozen_points]
                seg.display_refined = bool(history_entry.get("refined", False))
                seg.seed = int(history_entry.get("seed", _segment_seed(wall_id, seg.segment_id)))
                seg.frozen = True
                reused_centerline = True
        if not reused_centerline:
            seg.seed = _segment_seed(wall_id, seg.segment_id)
            if refine_centerline:
                seg.display_points_wall = _refine_centerline(
                    seg.wall_from, seg.wall_to, wall_id, seg.segment_id, amplitude
                )
                seg.display_refined = True
            else:
                seg.display_points_wall = [seg.wall_from, seg.wall_to]
                seg.display_refined = False
        if reused_centerline and isinstance(history_entry, Mapping):
            same_opening = history_entry.get("lastOpeningMm") == seg.opening_mm
            seg.status = "frozen" if same_opening else "opening_changed"
        else:
            seg.status = "new"
        segment_stats[seg.status if seg.status != "opening_changed" else "openingChanged"] += 1
        if seg.opening_mm > 0.0:
            segment_stats["open"] += 1
        else:
            segment_stats["closed"] += 1
        # Normalize precision before hashing/rendering so a restored frozen
        # centerline produces the exact same tile digest.
        seg.display_points_wall = [(_round(p[0]), _round(p[1])) for p in seg.display_points_wall]
        seg.img_points = [_wall_to_img(p, origin, texel, height_mm) for p in seg.display_points_wall]
        seg.bbox_px = _segment_image_bbox(seg.img_points, seg.opening_mm, texel, width_px, height_px)

    # Per-tile segment membership and segment address mapping.
    tile_members: dict[int, list[_Segment]] = {t.index: [] for t in tiles}
    for seg in segments:
        for tile in tiles:
            if _bbox_intersects_tile(seg.bbox_px, tile):
                tile_members[tile.index].append(seg)
                seg.addresses.append(tile)

    model_sig = _model_signature(texture_model)
    parent = out.parent
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".v43-staging-", dir=str(parent)))
    staged_tiles: list[str] = []
    tile_records: list[dict[str, Any]] = []
    history_tiles: dict[str, Any] = {}
    rewritten_tiles: list[int] = []
    reused_tiles: list[int] = []
    fallbacks: list[dict[str, Any]] = []

    try:
        (staging / "tiles").mkdir(parents=True, exist_ok=True)
        for tile in tiles:
            members = tile_members[tile.index]
            tile_digest = _tile_digest(
                tile, members, texel, model_sig, model_extra_tolerance, model_coverage_min
            )
            prev_tile = prev_tiles.get(str(tile.index))
            reusable = False
            if (
                previous_history is not None
                and isinstance(prev_tile, Mapping)
                and prev_tile.get("digest") == tile_digest
                and prev_tile.get("file") == tile.file_rel
            ):
                existing = out / tile.file_rel
                if existing.is_file() and _png_size(existing) == (tile.width_px, tile.height_px):
                    reusable = True

            if reusable:
                render_info = dict(prev_tile.get("render", {}))
                reused_tiles.append(tile.index)
                history_tiles[str(tile.index)] = {
                    "digest": tile_digest,
                    "file": tile.file_rel,
                    "render": render_info,
                }
            else:
                control = _render_tile_control(tile, members, texel)
                has_alpha = bool(np.any(control > 0.0))
                render_info: dict[str, Any] = {
                    "mode": "alpha_only",
                    "modelVersion": None,
                    "fallback": None,
                }
                rgb: np.ndarray | None = None
                alpha = control
                if has_alpha and texture_model is None:
                    render_info["fallback"] = "no_texture_model"
                    fallbacks.append({"tile": tile.index, "reason": "no_texture_model", "detail": None})
                elif has_alpha and texture_model is not None:
                    request = {
                        "schemaVersion": SCHEMA_VERSION,
                        "wallId": wall_id,
                        "snapshotTimeSec": time_sec,
                        "tileSeed": int(_sha(f"{wall_id}|tile|{tile.index}", 8), 16),
                        "tile": {
                            "index": tile.index,
                            "col": tile.col,
                            "row": tile.row,
                            "xMm": _round(tile.x0 * texel),
                            "yMm": _round((height_px - tile.y1) * texel),
                            "widthMm": _round(tile.width_px * texel),
                            "heightMm": _round(tile.height_px * texel),
                            "texelMm": texel,
                            "widthPx": tile.width_px,
                            "heightPx": tile.height_px,
                        },
                        "control": control.copy(),
                        "segments": [
                            {
                                "segmentId": s.segment_id,
                                "branchId": s.branch_id,
                                "root": s.root,
                                "currentOpeningMm": s.opening_mm,
                                "seed": s.seed,
                                "displayPointsMm": [[_round(p[0], 6), _round(p[1], 6)] for p in s.display_points_wall],
                            }
                            for s in sorted(members, key=lambda x: x.segment_id)
                        ],
                    }
                    modeled, reason, detail = _apply_texture_model(
                        texture_model, request, control, model_extra_tolerance, model_coverage_min
                    )
                    if modeled is None:
                        render_info["fallback"] = reason
                        fallbacks.append({"tile": tile.index, "reason": reason, "detail": detail})
                    else:
                        render_info = {
                            "mode": "texture_model",
                            "modelVersion": modeled["modelVersion"],
                            "fallback": None,
                        }
                        rgb = modeled["rgb"]
                        alpha = modeled["alpha"]
                if not has_alpha:
                    render_info["empty"] = True
                rgba = _alpha_to_rgba(alpha, rgb)
                staged_path = staging / tile.file_rel
                _save_rgba_png(staged_path, rgba)
                staged_tiles.append(tile.file_rel)
                rewritten_tiles.append(tile.index)
                history_tiles[str(tile.index)] = {
                    "digest": tile_digest,
                    "file": tile.file_rel,
                    "render": render_info,
                }

            tile_records.append(
                {
                    "index": tile.index,
                    "file": tile.file_rel,
                    "xMm": _round(tile.x0 * texel),
                    "yMm": _round((height_px - tile.y1) * texel),
                    "widthMm": _round(tile.width_px * texel),
                    "heightMm": _round(tile.height_px * texel),
                    "contentX": _round(tile.cx0 * texel),
                    "contentY": _round((height_px - tile.cy1) * texel),
                    "contentWidth": _round((tile.cx1 - tile.cx0) * texel),
                    "contentHeight": _round((tile.cy1 - tile.cy0) * texel),
                    "pixels": {
                        "x": tile.x0,
                        "y": tile.y0,
                        "width": tile.width_px,
                        "height": tile.height_px,
                        "contentX": tile.cx0,
                        "contentY": tile.cy0,
                        "contentWidth": tile.cx1 - tile.cx0,
                        "contentHeight": tile.cy1 - tile.cy0,
                    },
                    "render": dict(render_info),
                }
            )

        # Manifest segment entries (physical vs display kept separate).
        manifest_segments: list[dict[str, Any]] = []
        segment_index: dict[str, int] = {}
        for seg in segments:
            segment_index[seg.segment_id] = len(manifest_segments)
            addresses = []
            for tile in sorted(seg.addresses, key=lambda t: t.index):
                lx0 = max(seg.bbox_px[0], tile.x0) - tile.x0
                ly0 = max(seg.bbox_px[1], tile.y0) - tile.y0
                lx1 = min(seg.bbox_px[2], tile.x1) - tile.x0
                ly1 = min(seg.bbox_px[3], tile.y1) - tile.y0
                if lx1 <= lx0 or ly1 <= ly0:
                    continue
                addresses.append(
                    {
                        "tile": tile.index,
                        "file": tile.file_rel,
                        "wallId": wall_id,
                        "segmentId": seg.segment_id,
                        "branchId": seg.branch_id,
                        "pixelBBox": {
                            "x": lx0,
                            "y": ly0,
                            "width": lx1 - lx0,
                            "height": ly1 - ly0,
                            "origin": "top-left of tile PNG",
                        },
                        "contentOverlap": not (
                            tile.cx0 <= max(seg.bbox_px[0], tile.x0)
                            and tile.cy0 <= max(seg.bbox_px[1], tile.y0)
                            and min(seg.bbox_px[2], tile.x1) <= tile.cx1
                            and min(seg.bbox_px[3], tile.y1) <= tile.cy1
                        ),
                    }
                )
            manifest_segments.append(
                {
                    "segmentId": seg.segment_id,
                    "branchId": seg.branch_id,
                    "wallId": wall_id,
                    "root": seg.root,
                    "status": seg.status,
                    "displayFrozen": bool(seg.frozen),
                    "timeSec": _round(seg.time_sec, 9),
                    "currentOpeningMm": seg.opening_mm,
                    "maxOpeningMm": seg.max_opening_mm,
                    "lengthMm": _round(seg.length_mm, 9),
                    "seed": seg.seed,
                    "physical": {
                        "gridFromMm": [_round(seg.grid_from[0]), _round(seg.grid_from[1])],
                        "gridToMm": [_round(seg.grid_to[0]), _round(seg.grid_to[1])],
                        "fromMm": [_round(seg.wall_from[0]), _round(seg.wall_from[1])],
                        "toMm": [_round(seg.wall_to[0]), _round(seg.wall_to[1])],
                        "coordinates": "wall mm, +y up",
                    },
                    "display": {
                        "pointsMm": [[_round(p[0], 6), _round(p[1], 6)] for p in seg.display_points_wall],
                        "refined": bool(seg.display_refined),
                        "endpointsFixed": True,
                    },
                    "render": {
                        "state": "open" if seg.opening_mm > 0.0 else "closed",
                        "controlWidthMm": seg.opening_mm,
                        "controlAreaMm2": seg.opening_mm * seg.length_mm,
                        "usesMaxOpening": False,
                    },
                    "addresses": addresses,
                }
            )

        non_empty_records = [t for t in tile_records if not t["render"].get("empty")]
        render_modes = {t["render"].get("mode", "alpha_only") for t in non_empty_records}
        if not render_modes:
            global_mode = "alpha_only"
        elif render_modes == {"texture_model"}:
            global_mode = "texture_model"
        elif "texture_model" in render_modes:
            global_mode = "mixed"
        else:
            global_mode = "alpha_only"
        model_versions = sorted(
            {t["render"]["modelVersion"] for t in tile_records if t["render"].get("modelVersion")}
        )
        fallback_reasons = Counter(f["reason"] for f in fallbacks)
        common_fallback = (
            next(iter(fallback_reasons)) if len(fallback_reasons) == 1 and global_mode == "alpha_only" else None
        )
        render_summary = {
            "mode": global_mode,
            "control": (
                "current opening only; anti-aliased capsule coverage with subpixel alpha "
                "min(1, openingMm/texelMm)"
            ),
            "png": "RGBA8; fallback RGB=(0,0,0); texture_model supplies RGB subject to mask validation",
            "modelVersion": model_versions[0] if len(model_versions) == 1 else (model_versions or None),
            "fallbacks": fallbacks,
            "fallbackReasons": dict(sorted(fallback_reasons.items())),
            "fallbackReason": common_fallback,
        }

        manifest = {
            "schemaVersion": SCHEMA_VERSION,
            "timeSec": _round(time_sec, 9),
            "wallId": wall_id,
            "widthMm": _round(width_mm),
            "heightMm": _round(height_mm),
            "tiles": tile_records,
            "segments": manifest_segments,
            "tileMm": _round(tile_mm_resolved),
            "overlapMm": _round(overlap_mm_resolved),
            "texelMm": texel,
            "wallOriginMm": [_round(origin[0]), _round(origin[1])],
            "coordinates": {
                "wall": {
                    "x": "right",
                    "y": "up",
                    "units": "mm",
                    "origin": "bottom-left of exported patch plus wallOriginMm",
                },
                "snapshotGrid": {"x": "right", "y": "down", "units": "mm"},
                "mapping": "xWall = wallOriginXMm + xGrid; yWall = wallOriginYMm + heightMm - yGrid",
                "tile": {
                    "xMm": "left edge of full tile extent (wall x)",
                    "yMm": "bottom edge of full tile extent (wall y)",
                    "content": "non-overlapping owned region in wall mm; stitch wall from content only",
                    "pngOrigin": "top-left; column 0 = xMm, row 0 = yMm + heightMm",
                },
                "imageRows": "top-down (PNG standard)",
                "pixelFields": "tiles[].pixels are global top-down pixel coordinates",
            },
            "snapshot": {
                "version": parsed["version"],
                "timeSec": _round(time_sec, 9),
                "seed": parsed["seed"],
                "pressure": parsed["pressure"],
                "edgeCount": parsed["edge_count"],
                "digestFields": list(SNAPSHOT_DIGEST_FIELDS),
            },
            "snapshotDigest": digest,
            "centerline": {
                "refined": bool(refine_centerline),
                "method": "deterministic offline preview offset; endpoints fixed" if refine_centerline else "physical skeleton",
                "amplitudeMm": amplitude,
                "seedSource": "blake2b(wallId|segmentId)",
                "note": "display-only; physical skeleton preserved separately and never written back",
            },
            "render": render_summary,
            "branches": branches,
            "addressMapping": {
                "rule": (
                    "address = wallId + segmentId (or branchId); root is lineage metadata only and "
                    "never uniquely identifies a segment"
                ),
                "gridToWall": "xWall = wallOriginXMm + xGrid; yWall = wallOriginYMm + heightMm - yGrid",
                "segmentIndex": segment_index,
                "branchIndex": {b["branchId"]: i for i, b in enumerate(branches)},
            },
        }

        new_segments_history = dict(prev_segments)
        for seg in segments:
            new_segments_history[seg.segment_id] = {
                "physicalKey": seg.physical_key,
                "displayPointsMm": [[_round(p[0], 6), _round(p[1], 6)] for p in seg.display_points_wall],
                "refined": bool(seg.display_refined),
                "seed": seg.seed,
                "lastOpeningMm": seg.opening_mm,
                "lastMaxOpeningMm": seg.max_opening_mm,
                "lastSeenTimeSec": _round(time_sec, 9),
                "branchId": seg.branch_id,
                "root": seg.root,
            }
        history = {
            "schemaVersion": SCHEMA_VERSION,
            "layout": layout,
            "segments": new_segments_history,
            "tiles": history_tiles,
            "snapshot": {"timeSec": _round(time_sec, 9), "digest": digest},
            "exportCount": prev_export_count + 1,
        }

        (staging / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=False, default=_json_default) + "\n",
            encoding="utf-8",
        )
        (staging / "history.json").write_text(
            json.dumps(history, ensure_ascii=False, separators=(",", ":"), default=_json_default) + "\n",
            encoding="utf-8",
        )

        # Commit: move staged tiles first, then manifest, then history.
        out_tiles = out / "tiles"
        out_tiles.mkdir(parents=True, exist_ok=True)
        expected_tile_files = {t.file_rel for t in tiles}
        for rel in staged_tiles:
            os.replace(staging / rel, out / rel)
        # Remove stale tiles from an older layout (never part of new manifest).
        for existing in out_tiles.glob("*.png"):
            rel = f"tiles/{existing.name}"
            if rel not in expected_tile_files:
                try:
                    existing.unlink()
                except OSError:
                    pass
        os.replace(staging / "manifest.json", out / "manifest.json")
        os.replace(staging / "history.json", out / "history.json")
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    return {
        "schemaVersion": SCHEMA_VERSION,
        "wallId": wall_id,
        "outDir": str(out),
        "timeSec": _round(time_sec, 9),
        "snapshotDigest": digest,
        "snapshotVersion": parsed["version"],
        "widthMm": _round(width_mm),
        "heightMm": _round(height_mm),
        "params": {
            "wall_id": wall_id,
            "tile_mm": _round(tile_mm_resolved),
            "overlap_mm": _round(overlap_mm_resolved),
            "texel_mm": texel,
            "wall_origin_mm": [_round(origin[0]), _round(origin[1])],
            "refine_centerline": bool(refine_centerline),
            "refine_amplitude_mm": amplitude,
            "texture_model": model_sig,
            "model_extra_tolerance": model_extra_tolerance,
            "model_coverage_min": model_coverage_min,
            "use_history": bool(use_history),
        },
        "segments": segment_stats,
        "branches": len(branches),
        "tiles": {
            "total": len(tiles),
            "rewritten": rewritten_tiles,
            "reused": reused_tiles,
            "files": [t.file_rel for t in tiles],
        },
        "render": render_summary,
        "manifestPath": str(out / "manifest.json"),
        "historyPath": str(out / "history.json"),
        "historyUsed": bool(previous_history is not None),
    }


def _valid_points(value: Any) -> bool:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)) or len(value) < 2:
        return False
    for point in value:
        if isinstance(point, (str, bytes)) or not isinstance(point, Sequence) or len(point) != 2:
            return False
        if not _is_number(point[0]) or not _is_number(point[1]):
            return False
    return True


# ---------------------------------------------------------------------------
# Public API: read / restore / compose
# ---------------------------------------------------------------------------

def load_manifest(out_dir: str | os.PathLike[str]) -> dict[str, Any]:
    """Load and minimally validate ``manifest.json`` from a display cache."""
    path = Path(out_dir) / "manifest.json"
    if not path.is_file():
        raise FileNotFoundError(f"manifest not found: {path}")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    if manifest.get("schemaVersion") != SCHEMA_VERSION:
        raise ValueError(f"unsupported manifest schemaVersion {manifest.get('schemaVersion')!r}")
    for key in ("timeSec", "wallId", "widthMm", "heightMm", "tiles", "segments"):
        if key not in manifest:
            raise ValueError(f"manifest missing required field {key!r}")
    if not isinstance(manifest["tiles"], list) or not isinstance(manifest["segments"], list):
        raise ValueError("manifest tiles/segments must be lists")
    return manifest


def compose_wall(
    out_dir: str | os.PathLike[str],
    manifest: Mapping[str, Any] | None = None,
    *,
    verify_overlap: bool = False,
) -> dict[str, Any]:
    """Compose the full wall RGBA image from tile content regions.

    Also checks that content regions tile the wall exactly once and, when
    requested, that shared overlap pixels agree across control-only tiles.
    """
    out = Path(out_dir)
    manifest = load_manifest(out) if manifest is None else manifest
    texel = float(manifest["texelMm"])
    width_px = max(1, int(round(float(manifest["widthMm"]) / texel)))
    height_px = max(1, int(round(float(manifest["heightMm"]) / texel)))
    wall = np.zeros((height_px, width_px, 4), dtype=np.uint8)
    filled = np.zeros((height_px, width_px), dtype=np.uint8)
    tile_arrays: dict[int, np.ndarray] = {}
    tile_pixels: dict[int, dict[str, int]] = {}
    for tile in manifest["tiles"]:
        path = out / tile["file"]
        if not path.is_file():
            raise FileNotFoundError(f"tile file missing: {path}")
        img = _load_rgba_png(path)
        pixels = tile.get("pixels")
        if not isinstance(pixels, Mapping):
            pixels = _pixels_from_mm(tile, texel, height_px)
        width = int(pixels["width"])
        height = int(pixels["height"])
        if img.shape != (height, width, 4):
            raise ValueError(
                f"tile {tile.get('file')} shape {img.shape} does not match manifest {(height, width, 4)}"
            )
        tile_arrays[int(tile["index"])] = img
        tile_pixels[int(tile["index"])] = {
            "x": int(pixels["x"]),
            "y": int(pixels["y"]),
            "width": width,
            "height": height,
            "contentX": int(pixels["contentX"]),
            "contentY": int(pixels["contentY"]),
            "contentWidth": int(pixels["contentWidth"]),
            "contentHeight": int(pixels["contentHeight"]),
        }
        cx = int(pixels["contentX"])
        cy = int(pixels["contentY"])
        cw = int(pixels["contentWidth"])
        ch = int(pixels["contentHeight"])
        lx = cx - int(pixels["x"])
        ly = cy - int(pixels["y"])
        if lx < 0 or ly < 0 or lx + cw > width or ly + ch > height:
            raise ValueError(f"tile {tile.get('file')} content region outside tile image")
        if cx < 0 or cy < 0 or cx + cw > width_px or cy + ch > height_px:
            raise ValueError(f"tile {tile.get('file')} content region outside wall")
        crop = img[ly : ly + ch, lx : lx + cw]
        target = wall[cy : cy + ch, cx : cx + cw]
        target[...] = crop
        filled[cy : cy + ch, cx : cx + cw] += 1

    coverage_ok = bool(np.all(filled == 1))
    if not coverage_ok:
        raise ValueError("tile content regions do not cover the wall exactly once")

    overlap_consistent = None
    overlap_checked = 0
    overlap_skipped = 0
    overlap_total_overlap = 0
    if verify_overlap:
        renders = {int(t["index"]): str((t.get("render") or {}).get("mode", "alpha_only")) for t in manifest["tiles"]}
        ids = sorted(tile_arrays)
        consistent = True
        for i_pos, a in enumerate(ids):
            pa = tile_pixels[a]
            for b in ids[i_pos + 1 :]:
                pb = tile_pixels[b]
                x0 = max(pa["x"], pb["x"])
                y0 = max(pa["y"], pb["y"])
                x1 = min(pa["x"] + pa["width"], pb["x"] + pb["width"])
                y1 = min(pa["y"] + pa["height"], pb["y"] + pb["height"])
                if x1 <= x0 or y1 <= y0:
                    continue
                overlap_total_overlap += 1
                if renders.get(a) != "alpha_only" or renders.get(b) != "alpha_only":
                    overlap_skipped += 1
                    continue
                overlap_checked += 1
                sub_a = tile_arrays[a][
                    y0 - pa["y"] : y1 - pa["y"], x0 - pa["x"] : x1 - pa["x"]
                ]
                sub_b = tile_arrays[b][
                    y0 - pb["y"] : y1 - pb["y"], x0 - pb["x"] : x1 - pb["x"]
                ]
                if not np.array_equal(sub_a, sub_b):
                    consistent = False
        overlap_consistent = consistent

    return {
        "rgba": wall,
        "alpha": wall[:, :, 3].astype(np.float32) / 255.0,
        "texelMm": texel,
        "coverageOk": coverage_ok,
        "overlapConsistent": overlap_consistent,
        "overlapChecked": overlap_checked,
        "overlapSkipped": overlap_skipped,
        "overlapPairs": overlap_total_overlap,
    }


def _pixels_from_mm(tile: Mapping[str, Any], texel: float, height_px: int) -> dict[str, int]:
    x = int(round(float(tile["xMm"]) / texel))
    width = int(round(float(tile["widthMm"]) / texel))
    height = int(round(float(tile["heightMm"]) / texel))
    y = height_px - int(round(float(tile["yMm"]) / texel)) - height
    cx = int(round(float(tile["contentX"]) / texel))
    cwidth = int(round(float(tile["contentWidth"]) / texel))
    cheight = int(round(float(tile["contentHeight"]) / texel))
    cy = height_px - int(round(float(tile["contentY"]) / texel)) - cheight
    return {
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "contentX": cx,
        "contentY": cy,
        "contentWidth": cwidth,
        "contentHeight": cheight,
    }


def restore_display(
    out_dir: str | os.PathLike[str],
    snapshot: Mapping[str, Any] | None = None,
    *,
    verify_overlap: bool = True,
) -> dict[str, Any]:
    """Restore a display cache from disk (tiles + manifest) for Unity/CLI/tests.

    If ``snapshot`` is given, its physics digest must match the cache manifest;
    the snapshot object itself is never modified.  Returns the composed wall
    image, per-segment lookup, branches and overlap verification status.
    """
    out = Path(out_dir)
    manifest = load_manifest(out)
    if snapshot is not None:
        digest = snapshot_digest(snapshot)
        if digest != manifest.get("snapshotDigest"):
            raise ValueError(
                "snapshot does not match cached manifest: "
                f"digest {digest} != {manifest.get('snapshotDigest')}"
            )
    composed = compose_wall(out, manifest, verify_overlap=verify_overlap)
    history = None
    try:
        history_path = out / "history.json"
        if history_path.is_file():
            history = json.loads(history_path.read_text(encoding="utf-8"))
    except Exception:
        history = None
    return {
        "manifest": manifest,
        "history": history,
        "wallRgba": composed["rgba"],
        "wallAlpha": composed["alpha"],
        "texelMm": composed["texelMm"],
        "segments": {s["segmentId"]: s for s in manifest["segments"]},
        "branches": manifest.get("branches", []),
        "coverageOk": composed["coverageOk"],
        "overlapConsistent": composed["overlapConsistent"],
        "overlapChecked": composed["overlapChecked"],
        "overlapSkipped": composed["overlapSkipped"],
    }
