"""Experimental V4.3 model B: offline localized ControlNet appearance interface.

This module implements the *interface*, localized width-control rendering,
independent acceptance checks and deterministic fallback. It does not download
weights or data, and it does not train a model. ``trained`` and
``production_ready`` are therefore always reported as ``False``.

Simulation pipeline (all offline):
  1. Convert physical crack segments and current opening (mm) to a subpixel
     width-control map using an explicit wall texel density (pixels/mm).
     Historical ``maxOpening`` is deliberately ignored.
  2. Choose an explicit local base-model directory and a local ControlNet
     directory (or inject a mock backend). Diffusers/PyTorch are optional and
     only imported when a real local pipeline is requested.
  3. Accept a generated result only when an independent visible mask (measured
     from the generated output, never the control map itself) satisfies the
     tolerance/recall/precision/area criteria and stays inside the physical
     support (and outside forbidden zones).
  4. Composite only inside the localized physical support. Every pixel and
     alpha value outside that support is kept byte-for-byte from the source.
     Rejected or unavailable generations fall back to rendering the width
     control map itself.

The real model is untrained in this repository; CLI/API output is preview-only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
from PIL import Image

try:  # package import (python -m ...) and standalone script import
    from .evaluate import expand as _expand_mask
except ImportError:  # pragma: no cover - exercised by standalone test invocation
    from evaluate import expand as _expand_mask


SCHEMA_VERSION = 'cracklab-v43-appearance-v1'
MODEL_NAME = 'experimental-model-b-controlnet-local'
EXPERIMENTAL = True
TRAINED = False
APPROVED_FOR_PRODUCTION = False
ALLOWED_DATASETS = ('dacl10k', 'TTD')
DEFAULT_PROMPT = (
    'fine hairline crack on a concrete tunnel lining surface, realistic local '
    'texture, keep surrounding concrete and joints'
)
DEFAULT_NEGATIVE_PROMPT = (
    'extra cracks, water stain, efflorescence, rust, spalling, text, watermark, '
    'blurry, oversaturated lighting, shadows'
)
FALLBACK_COLOR = (38, 17, 12)
DEFAULT_ACCEPTANCE = {
    'radius_px': 1,
    'threshold': 1,
    'min_recall': 0.9,
    'min_precision': 0.9,
    'min_area_ratio': 0.33,
    'max_area_ratio': 3.0,
}

TRAINING_HANDOFF = """\
CrackLab V4.3 model B training handoff (NOT EXECUTED in this repository)
=======================================================================
Status: interface + fixtures only; no weights, data or training results exist
here. Never mark an untrained checkpoint, mock fixture or fallback render as a
completed model.

Allowed data only:
  * dacl10k: keep all 13 official defect classes and 6 component classes.
    Read polygons/overlaps from official annotations without collapsing labels.
  * TACK Tunnel Data (TTD): keep official crack/leaching/water-intrusion
    annotations. Extract per-crack skeletons only from traceable masks.
  * Keep dataset name + original class ID as identity. Never merge similarly
    named classes/datasets. Unlabelled classes remain unknown, not negative.
  * Keep official train/val/test splits. Without them, split by tunnel or
    original survey section before cropping. Keep adjacent frames, slices of
    one photo and smoothing variants in the same group.

Training pairs (model B):
  1. Pair each real photo with its official masks and real centerlines.
  2. Train on the real photo as target and a width/control map derived from the
     real centerline and available mask as conditioning. Mask out or exclude
     regions carrying other official defect labels for the crack-body stage.
  3. Multi-class conditioning is an offline experiment using original
     multi-label masks plus separate spatial masks; a class name alone cannot
     place a patch. No new texture class or manual class-selection step.
  4. Width maps use observed pixel/relative scale when no physical scale is
     documented. Do not infer millimetre opening from annotated line width.

Local training configuration:
  * Use explicit local base-model and ControlNet directories, a fixed seed and
    offline-only loading (local_files_only=True, no hub downloads).
  * Save checkpoints, config, dataset manifest, seed, runtime and GPU memory
    outside version control; only the interface/config schema belongs in git.
  * Train with the original resolution/scale and group-isolated splits.

Acceptance before enabling (must be measured, not assumed):
  * Compare independent visible masks from generated outputs against the
    control map with a stated pixel tolerance/scale. Never compare a control
    map with itself. Check tolerance IoU, break rate, extra branches and width
    deviation; keep failed inputs, outputs and reasons.
  * Verify physical snapshots are untouched, no unrequested defect is added,
    and pixels/alpha outside the physical support remain unchanged.
  * Run A/B/C/D comparisons on held-out real tunnel samples, including blind
    realism checks. Parameter outputs remain experimental until these pass.
"""


class BackendUnavailable(RuntimeError):
    """The optional local diffusion backend cannot be used offline."""


def _validate_local_files_only(local_files_only: bool) -> None:
    if local_files_only is not True:
        raise ValueError('local_files_only must be True; remote downloads are disabled')


def _local_directory(value: Any, name: str) -> Path:
    if value is None or str(value).strip() == '':
        raise ValueError(f'{name} must be an explicit local directory')
    text = str(value).strip()
    if '://' in text or text.startswith(('hf:', 'huggingface:')):
        raise ValueError(f'{name} must be a local directory, not a remote identifier: {text}')
    path = Path(text).expanduser()
    if not path.is_dir():
        raise ValueError(f'{name} must be an existing local directory: {path}')
    return path.resolve()


def validate_local_model_paths(base_model_dir: Any, controlnet_dir: Any) -> tuple[Path, Path]:
    """Validate explicit local directories; hub IDs/URLs are rejected."""
    return (
        _local_directory(base_model_dir, 'base_model_dir'),
        _local_directory(controlnet_dir, 'controlnet_dir'),
    )


def _import_optional(name: str):
    try:
        return __import__(name, fromlist=['*'])
    except ImportError as exc:
        raise BackendUnavailable(
            f'optional dependency {name!r} is not installed; the local diffusers '
            'backend is unavailable. Install it separately and point to local '
            'base-model and ControlNet directories, or supply a mock backend.'
        ) from exc


def load_controlnet_pipeline(
    base_model_dir: Any,
    controlnet_dir: Any,
    *,
    device: str = 'cpu',
    local_files_only: bool = True,
):
    """Load a local Stable Diffusion + ControlNet pipeline without downloads.

    Both model inputs must be existing local directories. Diffusers and PyTorch
    are imported lazily so the rest of this module works without them.
    """
    _validate_local_files_only(local_files_only)
    base_dir, control_dir = validate_local_model_paths(base_model_dir, controlnet_dir)
    torch = _import_optional('torch')
    diffusers = _import_optional('diffusers')
    controlnet_cls = getattr(diffusers, 'ControlNetModel', None)
    pipeline_cls = getattr(diffusers, 'StableDiffusionControlNetPipeline', None)
    if controlnet_cls is None or pipeline_cls is None:
        raise BackendUnavailable(
            'diffusers is installed but lacks ControlNetModel or '
            'StableDiffusionControlNetPipeline'
        )
    try:
        torch_dtype = getattr(torch, 'float32')
        controlnet = controlnet_cls.from_pretrained(
            str(control_dir),
            local_files_only=True,
            torch_dtype=torch_dtype,
        )
        pipeline = pipeline_cls.from_pretrained(
            str(base_dir),
            controlnet=controlnet,
            local_files_only=True,
            torch_dtype=torch_dtype,
        )
        pipeline = pipeline.to(torch.device(device))
    except Exception as exc:  # keep a clear offline/local failure message
        raise BackendUnavailable(f'could not load local ControlNet pipeline: {exc}') from exc
    return pipeline


def controlnet_backend(
    base_model_dir: Any,
    controlnet_dir: Any,
    *,
    prompt: str = DEFAULT_PROMPT,
    negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
    steps: int = 20,
    guidance_scale: float = 5.0,
    controlnet_conditioning_scale: float = 1.0,
    device: str = 'cpu',
    pipeline=None,
):
    """Build a backend callable for :func:`run_localized` using local weights."""
    base_dir, control_dir = validate_local_model_paths(base_model_dir, controlnet_dir)

    def backend(*, control, support, seed, source):  # support/source kept for backend contract
        del support, source
        return {
            'image': generate_controlnet_image(
                control,
                base_model_dir=base_dir,
                controlnet_dir=control_dir,
                prompt=prompt,
                negative_prompt=negative_prompt,
                seed=seed,
                steps=steps,
                guidance_scale=guidance_scale,
                controlnet_conditioning_scale=controlnet_conditioning_scale,
                device=device,
                pipeline=pipeline,
            )
        }

    return backend


def _coverage_array(control: Any) -> np.ndarray:
    arr = np.asarray(control)
    if arr.ndim != 2:
        raise ValueError('control must be a 2-D pixel map')
    if arr.dtype == bool:
        cov = arr.astype(np.float32)
    elif np.issubdtype(arr.dtype, np.integer):
        if arr.size and (arr.min() < 0 or arr.max() > 255):
            raise ValueError('integer control values must be in 0..255')
        cov = arr.astype(np.float32) / 255.0
    else:
        cov = arr.astype(np.float32)
        if not np.isfinite(cov).all():
            raise ValueError('control must contain finite values')
        if cov.size and (cov.min() < -1e-6 or cov.max() > 1.0 + 1e-6):
            raise ValueError('float control values must be in 0..1')
    if not np.isfinite(cov).all():
        raise ValueError('control must contain finite values')
    return np.clip(cov, 0.0, 1.0)


def _control_uint8(control: Any) -> np.ndarray:
    cov = _coverage_array(control)
    return np.rint(cov * 255.0).astype(np.uint8)


def _edge_value(edge: Any, *names: str):
    for name in names:
        if isinstance(edge, Mapping) and name in edge:
            return edge[name]
        if hasattr(edge, name):
            return getattr(edge, name)
    raise ValueError(f'edge missing required field {names[0]!r}')


def _point(value: Any, label: str) -> tuple[float, float]:
    if not isinstance(value, (list, tuple, np.ndarray)) or len(value) != 2:
        raise ValueError(f'{label} must be an XY pair')
    x, y = float(value[0]), float(value[1])
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError(f'{label} must be finite')
    return x, y


def render_width_control(
    edges: Sequence[Any],
    size: int | tuple[int, int],
    pixels_per_mm: float,
    origin_mm: tuple[float, float] = (0.0, 0.0),
    *,
    coverage_scale: float = 1.0,
) -> np.ndarray:
    """Render an anti-aliased width control map from physical crack segments.

    ``edges`` contain ``from``, ``to`` coordinates in millimetres and current
    ``opening``/``openingMm`` in millimetres. ``size`` is ``(height, width)`` or
    a square integer. ``pixels_per_mm`` is the explicit wall texel density.
    Only current opening is used; historical ``maxOpening`` is ignored.

    Returns float32 coverage in [0, 1]. Subpixel openings keep proportional
    faint coverage instead of being forced to a full one-pixel line.
    """
    if isinstance(size, (int, np.integer)):
        height = width = int(size)
    else:
        if len(size) != 2:
            raise ValueError('size must be an integer or (height, width)')
        height, width = int(size[0]), int(size[1])
    if height <= 0 or width <= 0:
        raise ValueError('size must be positive')
    px_per_mm = float(pixels_per_mm)
    if not math.isfinite(px_per_mm) or px_per_mm <= 0:
        raise ValueError('pixels_per_mm must be finite and positive')
    origin = _point(origin_mm, 'origin_mm')
    scale = float(coverage_scale)
    if not math.isfinite(scale) or scale < 0:
        raise ValueError('coverage_scale must be finite and non-negative')

    coverage = np.zeros((height, width), dtype=np.float32)
    for edge in edges:
        p0 = _point(_edge_value(edge, 'from'), 'edge.from')
        p1 = _point(_edge_value(edge, 'to'), 'edge.to')
        opening = float(_edge_value(edge, 'opening', 'openingMm'))
        if not math.isfinite(opening) or opening < 0:
            raise ValueError('edge opening must be finite and non-negative')
        if opening == 0:
            continue
        width_px = opening * px_per_mm
        if width_px <= 0 or not math.isfinite(width_px):
            continue
        x0, y0 = (p0[0] - origin[0]) * px_per_mm, (p0[1] - origin[1]) * px_per_mm
        x1, y1 = (p1[0] - origin[0]) * px_per_mm, (p1[1] - origin[1]) * px_per_mm
        pad = max(width_px * 0.5 + 0.5, 1.0) + 0.5
        left = max(0, int(math.floor(min(x0, x1) - pad)))
        right = min(width, int(math.ceil(max(x0, x1) + pad)) + 1)
        top = max(0, int(math.floor(min(y0, y1) - pad)))
        bottom = min(height, int(math.ceil(max(y0, y1) + pad)) + 1)
        if left >= right or top >= bottom:
            continue
        xs = (np.arange(left, right, dtype=np.float64) + 0.5)[None, :]
        ys = (np.arange(top, bottom, dtype=np.float64) + 0.5)[:, None]
        dx, dy = x1 - x0, y1 - y0
        length_sq = dx * dx + dy * dy
        if length_sq == 0.0:
            dist = np.hypot(xs - x0, ys - y0)
        else:
            t = np.clip(((xs - x0) * dx + (ys - y0) * dy) / length_sq, 0.0, 1.0)
            dist = np.hypot(xs - (x0 + t * dx), ys - (y0 + t * dy))
        if width_px >= 1.0:
            # Pixel-centre signed-distance approximation of a capsule stroke;
            # integrated perpendicular coverage equals width_px.
            cov = np.clip(width_px * 0.5 + 0.5 - dist, 0.0, 1.0)
        else:
            # Subpixel stroke: one-pixel anti-aliased footprint scaled by width,
            # conserving approximate physical coverage instead of inventing 1 px.
            cov = width_px * np.clip(1.0 - dist, 0.0, 1.0)
        cov *= scale
        coverage[top:bottom, left:right] = np.maximum(
            coverage[top:bottom, left:right], cov.astype(np.float32)
        )
    return np.clip(coverage, 0.0, 1.0)


def control_from_snapshot(
    snapshot: Mapping[str, Any],
    size: int | tuple[int, int],
    pixels_per_mm: float,
    origin_mm: tuple[float, float] = (0.0, 0.0),
) -> np.ndarray:
    """Extract current-opening width control from a V4 physical snapshot."""
    if not isinstance(snapshot, Mapping) or not isinstance(snapshot.get('edges'), list):
        raise ValueError('snapshot must contain an edges list')
    return render_width_control(
        snapshot['edges'], size, pixels_per_mm, origin_mm
    )


def _binary_mask(value: Any, name: str, threshold: int = 1) -> tuple[np.ndarray, Path | None]:
    path = None
    if isinstance(value, (str, Path)):
        path = Path(value).resolve()
        if not path.is_file():
            raise ValueError(f'{name} image does not exist: {path}')
        with Image.open(path) as src:
            channel = src.getchannel('A') if 'A' in src.getbands() else src.convert('L')
            arr = np.asarray(channel)
    else:
        arr = np.asarray(value)
    if arr.ndim == 3:
        if arr.shape[2] == 4:
            arr = arr[..., 3]
        elif arr.shape[2] == 1:
            arr = arr[..., 0]
        else:
            raise ValueError(f'{name} must be a 2-D mask or RGBA alpha')
    if arr.ndim != 2:
        raise ValueError(f'{name} must be a 2-D mask')
    if arr.dtype == bool:
        return arr.copy(), path
    if np.issubdtype(arr.dtype, np.integer):
        if arr.size and (arr.min() < 0 or arr.max() > 255):
            raise ValueError(f'{name} integer mask values must be in 0..255')
        return arr >= int(threshold), path
    vals = arr.astype(np.float32)
    if not np.isfinite(vals).all():
        raise ValueError(f'{name} must contain finite values')
    # Float masks are coverage in 0..1; apply the same 1..255 threshold scale.
    return vals * 255.0 >= float(threshold), path


def physical_support(control: Any, margin_px: int = 2) -> np.ndarray:
    """Return the localized physical edit support around the width control."""
    if not isinstance(margin_px, (int, np.integer)) or not 0 <= int(margin_px) <= 64:
        raise ValueError('margin_px must be an integer in 0..64')
    cov = _coverage_array(control)
    base = cov > 0
    if not base.any():
        return base
    return np.asarray(_expand_mask(base, int(margin_px)), dtype=bool)


def _as_rgba(image: Any, name: str) -> np.ndarray:
    if isinstance(image, Image.Image):
        arr = np.asarray(image.convert('RGBA'), dtype=np.uint8)
        return arr.copy()
    arr = np.asarray(image)
    if arr.ndim == 2:
        arr = np.repeat(arr[..., None], 3, axis=2)
    if arr.ndim != 3 or arr.shape[2] not in (3, 4):
        raise ValueError(f'{name} must be HxW, HxWx3 or HxWx4')
    if arr.dtype != np.uint8:
        vals = arr.astype(np.float64)
        if not np.isfinite(vals).all():
            raise ValueError(f'{name} must contain finite values')
        if vals.size and vals.min() >= 0 and vals.max() <= 1:
            vals = vals * 255.0
        arr = np.clip(np.rint(vals), 0, 255).astype(np.uint8)
    if arr.shape[2] == 3:
        alpha = np.full(arr.shape[:2] + (1,), 255, dtype=np.uint8)
        arr = np.concatenate((arr, alpha), axis=2)
    return np.ascontiguousarray(arr, dtype=np.uint8)


def fallback_layer(
    control: Any,
    *,
    color: tuple[int, int, int] = FALLBACK_COLOR,
    opacity: float = 1.0,
) -> np.ndarray:
    """Render the width control map itself as an RGBA crack overlay."""
    if not math.isfinite(float(opacity)) or not 0.0 <= float(opacity) <= 1.0:
        raise ValueError('opacity must be in 0..1')
    cov = _coverage_array(control)
    if len(color) != 3 or any(not 0 <= int(c) <= 255 for c in color):
        raise ValueError('color must be an RGB triple in 0..255')
    layer = np.empty(cov.shape + (4,), dtype=np.uint8)
    layer[..., 0], layer[..., 1], layer[..., 2] = (int(c) for c in color)
    layer[..., 3] = np.rint(np.clip(cov * float(opacity), 0.0, 1.0) * 255.0).astype(np.uint8)
    return layer


def composite_preserving_support(source: Any, layer: Any, support: Any) -> np.ndarray:
    """Composite ``layer`` over ``source`` only inside ``support``.

    Outside ``support`` every RGBA value (including alpha) is copied verbatim
    from the source. Inside support standard source-over compositing is used.
    """
    src = _as_rgba(source, 'source')
    lay = _as_rgba(layer, 'layer')
    sup = np.asarray(support)
    if sup.ndim != 2 or sup.shape != src.shape[:2]:
        raise ValueError('support must be a 2-D mask matching source')
    if sup.dtype != bool:
        sup = sup > 0
    if not np.array_equal(src.shape, lay.shape):
        raise ValueError('source and layer must have identical RGBA shapes')
    out = src.copy()
    if not sup.any():
        return out

    src_px = src[sup].astype(np.float32) / 255.0
    lay_px = lay[sup].astype(np.float32) / 255.0
    sa = src_px[:, 3:4]
    la = lay_px[:, 3:4]
    out_a = la + sa * (1.0 - la)
    safe_a = np.where(out_a > 0, out_a, 1.0)
    out_rgb = (lay_px[:, :3] * la + src_px[:, :3] * sa * (1.0 - la)) / safe_a
    blended = np.empty_like(src_px)
    blended[:, :3] = np.clip(out_rgb, 0.0, 1.0)
    blended[:, 3:4] = np.clip(out_a, 0.0, 1.0)
    out[sup] = np.rint(blended * 255.0).astype(np.uint8)

    # Defensive invariant: preserving everything outside support is mandatory.
    if not np.array_equal(out[~sup], src[~sup]):
        raise AssertionError('composite modified pixels outside physical support')
    return out


def visible_mask_from_alpha(image: Any, threshold: int = 1) -> np.ndarray:
    """Measure a visible mask from generated alpha; independent of control."""
    if not 1 <= int(threshold) <= 255:
        raise ValueError('threshold must be in 1..255')
    if isinstance(image, Image.Image):
        if 'A' not in image.getbands():
            raise ValueError('image has no alpha channel; independent visible mask required')
        arr = np.asarray(image.getchannel('A'))
    else:
        arr = np.asarray(image)
        if arr.ndim != 3 or arr.shape[2] != 4:
            raise ValueError('image has no alpha channel; independent visible mask required')
        arr = arr[..., 3]
    if np.issubdtype(arr.dtype, np.floating):
        arr = arr * 255.0
    return arr >= int(threshold)


def visible_mask_from_difference(
    reference: Any,
    candidate: Any,
    *,
    threshold: int = 12,
) -> np.ndarray:
    """Measure candidate changes against a source image; never reads control."""
    if not 1 <= int(threshold) <= 255:
        raise ValueError('threshold must be in 1..255')
    ref = _as_rgba(reference, 'reference')
    cand = _as_rgba(candidate, 'candidate')
    if ref.shape != cand.shape:
        raise ValueError('reference and candidate must be pixel-aligned')
    delta = np.abs(cand[..., :3].astype(np.int16) - ref[..., :3].astype(np.int16))
    alpha_delta = np.abs(
        cand[..., 3].astype(np.int16) - ref[..., 3].astype(np.int16)
    )
    return np.maximum(delta.max(axis=2), alpha_delta) >= int(threshold)


def _mask_source_check(
    control: Any,
    visible_mask: Any,
    control_path: Path | None,
    visible_path: Path | None,
    control_bin: np.ndarray,
    visible_bin: np.ndarray,
) -> str | None:
    if visible_mask is None:
        return 'missing_independent_visible_mask'
    if control_path is not None and visible_path is not None:
        if control_path == visible_path:
            return 'control_used_as_visible_mask'
    if isinstance(control, np.ndarray) and isinstance(visible_mask, np.ndarray):
        if control is visible_mask:
            return 'control_used_as_visible_mask'
    # An exact copy of the control mask is indistinguishable from self-comparison.
    if control_bin.shape == visible_bin.shape and np.array_equal(control_bin, visible_bin):
        return 'control_used_as_visible_mask'
    return None


def assess_candidate(
    control: Any,
    visible_mask: Any,
    *,
    support: Any = None,
    forbidden_mask: Any = None,
    thresholds: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply localized, independent-mask acceptance criteria.

    ``visible_mask`` is mandatory and must be measured from the generated output
    (or supplied externally), not copied from or pointing to the control map.
    Missing/self-comparison masks are rejected with ``accepted == False``.
    """
    params = dict(DEFAULT_ACCEPTANCE)
    if thresholds:
        unknown = set(thresholds) - set(params)
        if unknown:
            raise ValueError(f'unknown acceptance parameters: {sorted(unknown)}')
        params.update(thresholds)
    radius = int(params['radius_px'])
    threshold = int(params['threshold'])
    if not 0 <= radius <= 32:
        raise ValueError('radius_px must be in 0..32')
    if not 1 <= threshold <= 255:
        raise ValueError('threshold must be in 1..255')
    for key in ('min_recall', 'min_precision', 'min_area_ratio', 'max_area_ratio'):
        val = float(params[key])
        if not math.isfinite(val) or val < 0:
            raise ValueError(f'{key} must be finite and non-negative')
    if float(params['max_area_ratio']) < float(params['min_area_ratio']):
        raise ValueError('max_area_ratio must be >= min_area_ratio')

    control_arr = np.asarray(control)
    control_bin, control_path = _binary_mask(control_arr, 'control', threshold)
    if not control_bin.any():
        raise ValueError('control mask is empty; cannot accept a localized output')

    reasons: list[str] = []
    visible_bin = np.zeros_like(control_bin)
    visible_path = None
    if visible_mask is not None:
        visible_bin, visible_path = _binary_mask(visible_mask, 'visible_mask', threshold)
        if visible_bin.shape != control_bin.shape:
            raise ValueError('control and visible mask must share the same pixel grid')

    independence_reason = _mask_source_check(
        control_arr, visible_mask, control_path, visible_path, control_bin, visible_bin
    )
    if independence_reason:
        reasons.append(independence_reason)

    if support is None:
        support_bin = physical_support(control_bin, margin_px=2)
        support_source = 'derived_physical_support'
    else:
        support_bin, _ = _binary_mask(support, 'support', threshold=1)
        if support_bin.shape != control_bin.shape:
            raise ValueError('support must match control shape')
        support_source = 'explicit'

    forbidden_bin = None
    if forbidden_mask is not None:
        forbidden_bin, _ = _binary_mask(forbidden_mask, 'forbidden_mask', threshold=1)
        if forbidden_bin.shape != control_bin.shape:
            raise ValueError('forbidden_mask must match control shape')

    control_outside_support = int((control_bin & ~support_bin).sum())
    visible_outside_support = int((visible_bin & ~support_bin).sum())
    forbidden_hits = (
        int((visible_bin & forbidden_bin).sum()) if forbidden_bin is not None else 0
    )
    control_pixels = int(control_bin.sum())
    observed_pixels = int(visible_bin.sum())

    if not support_bin.any():
        reasons.append('empty_support')
    if control_outside_support:
        reasons.append('control_outside_support')
    if not visible_bin.any():
        reasons.append('no_visible_pixels')
    if visible_outside_support:
        reasons.append('visible_outside_support')
    if forbidden_hits:
        reasons.append('visible_in_forbidden_zone')

    missing = extra = common = union = 0
    recall = precision = area_ratio = None
    iou = None
    if observed_pixels and not independence_reason:
        expanded_visible = np.asarray(_expand_mask(visible_bin, radius), dtype=bool)
        expanded_control = np.asarray(_expand_mask(control_bin, radius), dtype=bool)
        missing = int((control_bin & ~expanded_visible).sum())
        extra = int((visible_bin & ~expanded_control).sum())
        common = int((control_bin & visible_bin).sum())
        union = int((control_bin | visible_bin).sum())
        recall = 1.0 - missing / control_pixels
        precision = 1.0 - extra / observed_pixels
        area_ratio = observed_pixels / control_pixels
        iou = common / union if union else None
        if recall < float(params['min_recall']):
            reasons.append('recall_below_minimum')
        if precision < float(params['min_precision']):
            reasons.append('precision_below_minimum')
        if not (float(params['min_area_ratio']) <= area_ratio <= float(params['max_area_ratio'])):
            reasons.append('area_ratio_out_of_range')

    return {
        'schema': SCHEMA_VERSION,
        'model': MODEL_NAME,
        'accepted': not reasons,
        'reasons': reasons,
        'independent_visible_mask': bool(
            visible_mask is not None and independence_reason is None
        ),
        'visible_mask_source': 'external_or_generated' if visible_mask is not None else None,
        'support_source': support_source,
        'criteria': {
            'radius_px': radius,
            'threshold': threshold,
            'min_recall': float(params['min_recall']),
            'min_precision': float(params['min_precision']),
            'min_area_ratio': float(params['min_area_ratio']),
            'max_area_ratio': float(params['max_area_ratio']),
        },
        'metrics': {
            'control_pixels': control_pixels,
            'observed_pixels': observed_pixels,
            'support_pixels': int(support_bin.sum()),
            'iou': iou,
            'control_pixel_recall_within_radius': recall,
            'observed_pixel_precision_within_radius': precision,
            'observed_to_control_area_ratio': area_ratio,
            'missing_pixels_outside_tolerance': missing,
            'extra_pixels_outside_tolerance': extra,
            'visible_pixels_outside_support': visible_outside_support,
            'control_pixels_outside_support': control_outside_support,
            'visible_pixels_in_forbidden_zone': forbidden_hits,
        },
        'trained': TRAINED,
        'approved_for_production': APPROVED_FOR_PRODUCTION,
    }


def local_seed(base_seed: int, wall_block_id: Any, segment_ids: Sequence[Any] = ()) -> int:
    """Derive a stable per-block/segment seed for time-consistent regeneration."""
    if not isinstance(base_seed, (int, np.integer)) or int(base_seed) < 0:
        raise ValueError('base_seed must be a non-negative integer')
    if wall_block_id is None or str(wall_block_id) == '':
        raise ValueError('wall_block_id is required')
    segments = ','.join(str(x) for x in sorted(str(s) for s in segment_ids))
    payload = f'{MODEL_NAME}|{int(base_seed)}|{wall_block_id}|{segments}'
    digest = hashlib.sha256(payload.encode('utf-8')).digest()
    return int.from_bytes(digest[:4], 'big') & 0x7FFFFFFF


def generate_controlnet_image(
    control: Any,
    *,
    base_model_dir: Any,
    controlnet_dir: Any,
    prompt: str = DEFAULT_PROMPT,
    negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
    seed: int = 43,
    steps: int = 20,
    guidance_scale: float = 5.0,
    controlnet_conditioning_scale: float = 1.0,
    device: str = 'cpu',
    pipeline=None,
    local_files_only: bool = True,
) -> np.ndarray:
    """Run one fixed-seed local ControlNet generation (RGB uint8 array).

    No visible mask is invented here; the caller/localizer must measure the
    generated visible mask independently from the output or alpha channel.
    """
    _validate_local_files_only(local_files_only)
    base_dir, control_dir = validate_local_model_paths(base_model_dir, controlnet_dir)
    if not isinstance(seed, (int, np.integer)) or int(seed) < 0:
        raise ValueError('seed must be a non-negative integer')
    if int(steps) < 1:
        raise ValueError('steps must be positive')
    for name, value in (
        ('guidance_scale', guidance_scale),
        ('controlnet_conditioning_scale', controlnet_conditioning_scale),
    ):
        if not math.isfinite(float(value)):
            raise ValueError(f'{name} must be finite')

    if pipeline is None:
        pipeline = load_controlnet_pipeline(
            base_dir, control_dir, device=device, local_files_only=True
        )
    torch = _import_optional('torch')
    try:
        generator = torch.Generator(device='cpu').manual_seed(int(seed))
        if hasattr(torch, 'manual_seed'):
            torch.manual_seed(int(seed))
    except Exception as exc:
        raise BackendUnavailable(f'could not create fixed-seed generator: {exc}') from exc

    control_image = Image.fromarray(_control_uint8(control)).convert('RGB')
    try:
        result = pipeline(
            prompt=prompt,
            negative_prompt=negative_prompt,
            image=control_image,
            num_inference_steps=int(steps),
            guidance_scale=float(guidance_scale),
            controlnet_conditioning_scale=float(controlnet_conditioning_scale),
            generator=generator,
        )
        images = getattr(result, 'images', None)
        if images is None and isinstance(result, Mapping):
            images = result.get('images')
        if not images:
            raise RuntimeError('pipeline returned no images')
        image = images[0]
        if isinstance(image, Image.Image):
            arr = np.asarray(image.convert('RGB'), dtype=np.uint8)
        else:
            arr = np.asarray(image)
            if arr.ndim != 3 or arr.shape[2] not in (3, 4):
                raise RuntimeError('pipeline returned non-image output')
            arr = _as_rgba(arr, 'pipeline_image')[..., :3].copy()
    except BackendUnavailable:
        raise
    except Exception as exc:
        raise BackendUnavailable(f'local ControlNet generation failed: {exc}') from exc
    return arr


def _default_backend_runner(
    control: np.ndarray,
    *,
    source: np.ndarray,
    support: np.ndarray,
    seed: int,
    backend=None,
    base_model_dir: Any = None,
    controlnet_dir: Any = None,
    prompt: str,
    negative_prompt: str,
    steps: int,
    guidance_scale: float,
    controlnet_conditioning_scale: float,
    device: str,
    pipeline=None,
):
    if backend is None:
        if base_model_dir is None or controlnet_dir is None:
            raise BackendUnavailable(
                'no backend configured; provide explicit local base_model_dir and '
                'controlnet_dir or inject a mock backend'
            )
        backend = controlnet_backend(
            base_model_dir,
            controlnet_dir,
            prompt=prompt,
            negative_prompt=negative_prompt,
            steps=steps,
            guidance_scale=guidance_scale,
            controlnet_conditioning_scale=controlnet_conditioning_scale,
            device=device,
            pipeline=pipeline,
        )
    return backend(control=control, support=support, seed=seed, source=source)


def _normalize_candidate(candidate: Any) -> tuple[np.ndarray, Any, bool]:
    if isinstance(candidate, Mapping):
        if 'image' not in candidate:
            raise ValueError("backend result mapping must contain an 'image' entry")
        image = candidate['image']
        visible = candidate.get('visible_mask')
    else:
        image, visible = candidate, None
    arr = np.asarray(image)
    had_alpha = (
        isinstance(image, Image.Image) and 'A' in image.getbands()
    ) or (arr.ndim == 3 and arr.shape[2] == 4)
    rgba = _as_rgba(image, 'candidate')
    return rgba, visible, had_alpha


def run_localized(
    source: Any,
    control: Any,
    *,
    backend=None,
    base_model_dir: Any = None,
    controlnet_dir: Any = None,
    support: Any = None,
    forbidden_mask: Any = None,
    visible_mask: Any = None,
    seed: int = 43,
    thresholds: Mapping[str, Any] | None = None,
    fallback: bool = True,
    prompt: str = DEFAULT_PROMPT,
    negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
    steps: int = 20,
    guidance_scale: float = 5.0,
    controlnet_conditioning_scale: float = 1.0,
    device: str = 'cpu',
    pipeline=None,
    difference_threshold: int = 12,
) -> dict[str, Any]:
    """Generate or fall back to deterministic width-control rendering.

    Returns ``{'image', 'layer', 'support', 'control', 'visible_mask',
    'report'}`` where ``image`` is the RGBA composite and ``report`` is
    JSON-serializable. Pixels/alpha outside the physical support always equal
    the source exactly.
    """
    src = _as_rgba(source, 'source')
    cov = _coverage_array(control)
    if src.shape[:2] != cov.shape:
        raise ValueError('source and control must share the same pixel grid')
    if not isinstance(seed, (int, np.integer)) or int(seed) < 0:
        raise ValueError('seed must be a non-negative integer')
    seed = int(seed)

    support_arr = (
        physical_support(cov, margin_px=2)
        if support is None
        else _binary_mask(support, 'support', threshold=1)[0]
    )
    if support_arr.shape != cov.shape:
        raise ValueError('support must match control shape')

    reasons: list[str] = []
    candidate = None
    active_visible = visible_mask
    visible_source = 'caller' if visible_mask is not None else None
    try:
        candidate = _default_backend_runner(
            cov,
            source=src,
            support=support_arr,
            seed=seed,
            backend=backend,
            base_model_dir=base_model_dir,
            controlnet_dir=controlnet_dir,
            prompt=prompt,
            negative_prompt=negative_prompt,
            steps=steps,
            guidance_scale=guidance_scale,
            controlnet_conditioning_scale=controlnet_conditioning_scale,
            device=device,
            pipeline=pipeline,
        )
    except BackendUnavailable as exc:
        reasons.append(f'backend_unavailable: {exc}')
    except (OSError, ValueError, RuntimeError) as exc:
        # A broken generation is a rejected candidate, never a silent success.
        reasons.append(f'generation_failed: {exc}')

    layer = None
    acceptance = None
    status = 'fallback_width_control'
    accepted = False
    if candidate is not None:
        try:
            rgba, visible_from_result, had_alpha = _normalize_candidate(candidate)
            if rgba.shape != src.shape:
                raise ValueError('generated candidate must match source pixel grid')
            if active_visible is None:
                active_visible = visible_from_result
                if active_visible is not None:
                    visible_source = 'backend_visible_mask'
            if active_visible is None:
                if had_alpha:
                    active_visible = visible_mask_from_alpha(rgba)
                    visible_source = 'generated_alpha'
                else:
                    active_visible = visible_mask_from_difference(
                        src, rgba, threshold=difference_threshold
                    )
                    visible_source = 'generated_vs_source_difference'
            acceptance = assess_candidate(
                cov,
                active_visible,
                support=support_arr,
                forbidden_mask=forbidden_mask,
                thresholds=thresholds,
            )
            acceptance['visible_mask_source'] = visible_source
            accepted = bool(acceptance['accepted'])
            if accepted:
                # If the candidate has no own transparency, restrict edits to
                # the independently measured visible region inside support.
                if not had_alpha:
                    gen_layer = rgba.copy()
                    vis_bin = _binary_mask(active_visible, 'visible_mask', 1)[0]
                    gen_layer[..., 3] = np.where(vis_bin & support_arr, 255, 0).astype(np.uint8)
                else:
                    gen_layer = rgba
                layer = gen_layer
                status = 'accepted_generation'
            else:
                reasons.extend(acceptance['reasons'])
        except (ValueError, AssertionError) as exc:
            reasons.append(f'rejected_candidate: {exc}')
            active_visible = visible_mask
            acceptance = None
            accepted = False

    if accepted:
        image = composite_preserving_support(src, layer, support_arr)
    else:
        status = 'fallback_width_control' if fallback else 'rejected'
        layer = fallback_layer(cov)
        if fallback:
            image = composite_preserving_support(src, layer, support_arr)
        else:
            image = src.copy()
    # Report rejections once even if both backend and acceptance added reasons.
    unique_reasons = list(dict.fromkeys(reasons))
    changed_outside = int(
        np.any(image[~support_arr] != src[~support_arr], axis=-1).sum()
    ) if (~support_arr).any() else 0
    report = {
        'schema': SCHEMA_VERSION,
        'model': MODEL_NAME,
        'experimental': EXPERIMENTAL,
        'trained': TRAINED,
        'production_ready': APPROVED_FOR_PRODUCTION,
        'status': status,
        'accepted': accepted,
        'fallback_used': bool(not accepted and fallback),
        'reasons': unique_reasons,
        'acceptance': acceptance,
        'visible_mask_source': visible_source,
        'seed': seed,
        'support_pixels': int(support_arr.sum()),
        'pixels_changed_outside_support': changed_outside,
        'alpha_preserved_outside_support': changed_outside == 0,
        'note': (
            'Experimental offline model-B interface only. No weights are bundled '
            'or trained here; fallback renders the physical width control map and '
            'is not an approved production result.'
        ),
    }
    if changed_outside:
        raise AssertionError('localized output modified pixels outside support')
    return {
        'image': image,
        'layer': layer,
        'support': support_arr,
        'control': cov,
        'visible_mask': (
            _binary_mask(active_visible, 'visible_mask', 1)[0]
            if active_visible is not None
            else np.zeros_like(support_arr, dtype=bool)
        ),
        'report': report,
    }


def training_handoff_config(
    base_model_dir: Any,
    controlnet_dir: Any,
    output_dir: Any,
    datasets: Sequence[Mapping[str, Any]],
    *,
    seed: int = 43,
) -> dict[str, Any]:
    """Validate and return an explicit offline training handoff config.

    This prepares configuration only; it never starts training or downloads
    data/weights, and it marks the model as untrained.
    """
    base_dir, control_dir = validate_local_model_paths(base_model_dir, controlnet_dir)
    if output_dir is None or str(output_dir).strip() == '':
        raise ValueError('output_dir is required')
    out_text = str(output_dir).strip()
    if '://' in out_text or out_text.startswith(('hf:', 'huggingface:')):
        raise ValueError('output_dir must be a local path')
    if not isinstance(seed, (int, np.integer)) or int(seed) < 0:
        raise ValueError('seed must be a non-negative integer')
    if not isinstance(datasets, (list, tuple)) or not datasets:
        raise ValueError('datasets must be a non-empty sequence')

    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in datasets:
        if not isinstance(entry, Mapping):
            raise ValueError('each dataset entry must be a mapping')
        name = entry.get('name')
        root = entry.get('root')
        if name not in ALLOWED_DATASETS:
            raise ValueError(
                f'dataset {name!r} is not allowed; only {ALLOWED_DATASETS} are in scope'
            )
        if name in seen:
            raise ValueError(f'duplicate dataset entry {name!r}')
        if root is None or str(root).strip() == '':
            raise ValueError(f'dataset {name!r} requires a local root path')
        root_text = str(root).strip()
        if '://' in root_text or root_text.startswith(('hf:', 'huggingface:')):
            raise ValueError(f'dataset {name!r} root must be local, not remote: {root_text}')
        seen.add(name)
        splits = entry.get('splits', ('train', 'val', 'test'))
        if not splits or any(s not in ('train', 'val', 'test') for s in splits):
            raise ValueError('dataset splits must be among train/val/test')
        normalized.append(
            {
                'name': name,
                'root': str(Path(root_text).expanduser()),
                'splits': list(splits),
                'preserve_official_categories': True,
                'preserve_official_class_ids': True,
                'preserve_official_masks': True,
                'preserve_official_splits': True,
                'merge_similarly_named_datasets': False,
                'unknown_classes_are_not_negative': True,
            }
        )
    return {
        'schema': SCHEMA_VERSION,
        'model': MODEL_NAME,
        'experimental': True,
        'training_executed': False,
        'trained': TRAINED,
        'approved_for_production': APPROVED_FOR_PRODUCTION,
        'base_model_dir': str(base_dir),
        'controlnet_dir': str(control_dir),
        'output_dir': str(Path(out_text).expanduser()),
        'datasets': normalized,
        'seed': int(seed),
        'local_files_only': True,
        'allow_downloads': False,
        'width_control': {
            'source': 'physical_current_opening_mm',
            'ignore_historical_max_opening': True,
            'pixels_per_mm_required': True,
            'antialiased_subpixel_coverage': True,
        },
        'acceptance': {
            **DEFAULT_ACCEPTANCE,
            'require_independent_visible_mask': True,
            'reject_control_self_comparison': True,
            'preserve_pixels_and_alpha_outside_support': True,
            'fallback_to_width_control': True,
        },
        'handoff': TRAINING_HANDOFF,
    }


def _load_report_mask(path: str) -> np.ndarray:
    with Image.open(path) as src:
        channel = src.getchannel('A') if 'A' in src.getbands() else src.convert('L')
        return np.asarray(channel)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    accept = sub.add_parser('accept', help='evaluate independent visible mask against control')
    accept.add_argument('control')
    accept.add_argument('visible')
    accept.add_argument('--support')
    accept.add_argument('--radius-px', type=int, default=DEFAULT_ACCEPTANCE['radius_px'])
    accept.add_argument('--threshold', type=int, default=DEFAULT_ACCEPTANCE['threshold'])
    accept.add_argument('--min-recall', type=float, default=DEFAULT_ACCEPTANCE['min_recall'])
    accept.add_argument('--min-precision', type=float, default=DEFAULT_ACCEPTANCE['min_precision'])

    handoff = sub.add_parser('handoff', help='print offline training handoff documentation')
    handoff.add_argument('--json', action='store_true', help='print JSON template requirements')

    args = parser.parse_args()
    if args.command == 'handoff':
        if args.json:
            print(
                json.dumps(
                    {
                        'schema': SCHEMA_VERSION,
                        'model': MODEL_NAME,
                        'trained': TRAINED,
                        'approved_for_production': APPROVED_FOR_PRODUCTION,
                        'allowed_datasets': list(ALLOWED_DATASETS),
                        'local_files_only': True,
                        'allow_downloads': False,
                        'handoff': TRAINING_HANDOFF,
                    },
                    indent=2,
                )
            )
        else:
            print(TRAINING_HANDOFF)
        return
    if args.command == 'accept':
        report = assess_candidate(
            _load_report_mask(args.control),
            _load_report_mask(args.visible),
            support=_load_report_mask(args.support) if args.support else None,
            thresholds={
                'radius_px': args.radius_px,
                'threshold': args.threshold,
                'min_recall': args.min_recall,
                'min_precision': args.min_precision,
            },
        )
        print(json.dumps(report, indent=2, allow_nan=False))
        if not report['accepted']:
            raise SystemExit(1)


if __name__ == '__main__':
    main()
