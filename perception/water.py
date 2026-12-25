"""Water-segmentation frame work: preprocessing, mask post-processing and overlay.

No model weights, no training and no bundled inference runtime live here.  A
configured ``WaterAdapter`` supplies model-specific preprocessing/inference/
decoding; this module owns the shape contract, letterbox geometry, mask union,
coordinate restoration, coverage statistics and overlay rendering.  Missing
models are reported as ``not_ready`` rather than as an empty "no water" mask.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from .schema import result

DEFAULT_INPUT_SIZE = (640, 640)  # (height, width)
DEFAULT_PAD_VALUE = 114
DEFAULT_CONF_THRESHOLD = 0.25
DEFAULT_MASK_THRESHOLD = 0.5
DEFAULT_OVERLAY_ALPHA = 0.45


class WaterInputError(ValueError):
    """Invalid image/fixture input with a stable reason code."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _positive_int(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ValueError(f'{name} must be an integer')
    value = int(value)
    if value <= 0:
        raise ValueError(f'{name} must be positive')
    return value


def _pair(value, name):
    if isinstance(value, (str, bytes)):
        raise ValueError(f'{name} must be a pair')
    try:
        items = list(value)
    except TypeError as exc:
        raise ValueError(f'{name} must be a pair') from exc
    if len(items) != 2:
        raise ValueError(f'{name} must be a pair')
    return _positive_int(items[0], name), _positive_int(items[1], name)


def _unit_float(value, name):
    if isinstance(value, bool):
        raise ValueError(f'{name} must be a number')
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f'{name} must be a number') from exc
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f'{name} must be within [0, 1]')
    return value


def validate_image(image):
    """Return a contiguous uint8 BGR image or raise :class:`WaterInputError`."""
    if image is None:
        raise WaterInputError('no_image')
    try:
        array = np.asarray(image)
    except Exception as exc:
        raise WaterInputError('invalid_image') from exc
    if array.ndim != 3 or array.shape[2] != 3 or array.shape[0] <= 0 or array.shape[1] <= 0:
        raise WaterInputError('invalid_image')
    if array.dtype != np.uint8:
        raise WaterInputError('invalid_image')
    return np.ascontiguousarray(array)


def _mask_boolean(mask, threshold=DEFAULT_MASK_THRESHOLD):
    """Convert a 2-D boolean/numeric mask to a fresh boolean array."""
    try:
        array = np.asarray(mask)
    except Exception as exc:
        raise ValueError('mask is not an array') from exc
    if array.ndim == 3 and array.shape[2] == 1:
        array = array[:, :, 0]
    elif array.ndim == 3 and array.shape[0] == 1:
        array = array[0]
    if array.ndim != 2 or array.shape[0] <= 0 or array.shape[1] <= 0:
        raise ValueError('mask must be a non-empty 2-D array')
    if array.dtype == np.bool_:
        return array.copy()
    if not np.issubdtype(array.dtype, np.number):
        raise ValueError('mask must be boolean or numeric')
    if not np.isfinite(array.astype(np.float64)).all():
        raise ValueError('mask contains non-finite values')
    return array.astype(np.float64) >= float(threshold)


def letterbox_map(original_shape, input_size=DEFAULT_INPUT_SIZE):
    """Return JSON-safe letterbox geometry mapping original shape to input shape.

    Shapes are ``(height, width)`` pairs.  The mapping is keyed by both shapes
    (``original_shape`` and ``input_shape``) and records scale and padding so
    masks in input coordinates can be restored without guessing.
    """
    orig_h, orig_w = _pair(original_shape, 'original_shape')
    in_h, in_w = _pair(input_size, 'input_size')
    scale = min(float(in_w) / float(orig_w), float(in_h) / float(orig_h))
    resized_w = max(1, min(in_w, int(round(orig_w * scale))))
    resized_h = max(1, min(in_h, int(round(orig_h * scale))))
    pad_left = (in_w - resized_w) // 2
    pad_top = (in_h - resized_h) // 2
    pad_right = in_w - resized_w - pad_left
    pad_bottom = in_h - resized_h - pad_top
    return {
        'method': 'letterbox',
        'original_shape': [orig_h, orig_w],
        'input_shape': [in_h, in_w],
        'resized_shape': [resized_h, resized_w],
        'scale': float(scale),
        'pad_left': int(pad_left),
        'pad_top': int(pad_top),
        'pad_right': int(pad_right),
        'pad_bottom': int(pad_bottom),
        'pad_x': int(pad_left),
        'pad_y': int(pad_top),
    }


def letterbox_preprocess(image, input_size=DEFAULT_INPUT_SIZE, *, pad_value=DEFAULT_PAD_VALUE):
    """Resize with aspect preservation and pad to ``input_size``.

    Returns ``(letterboxed_uint8_image, mapping)``.
    """
    array = validate_image(image)
    if isinstance(pad_value, bool) or not isinstance(pad_value, (int, np.integer)):
        raise ValueError('pad_value must be an integer')
    if not 0 <= int(pad_value) <= 255:
        raise ValueError('pad_value must be within [0, 255]')
    mapping = letterbox_map(array.shape[:2], input_size)
    resized_h, resized_w = mapping['resized_shape']
    resized = cv2.resize(array, (resized_w, resized_h), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((mapping['input_shape'][0], mapping['input_shape'][1], 3),
                     int(pad_value), dtype=np.uint8)
    top, left = mapping['pad_top'], mapping['pad_left']
    canvas[top:top + resized_h, left:left + resized_w] = resized
    return canvas, mapping


def map_mask_to_original(mask, mapping, original_shape=None, *, threshold=DEFAULT_MASK_THRESHOLD):
    """Restore a mask given in model/letterbox coordinates to original pixels."""
    if not isinstance(mapping, dict):
        raise ValueError('mapping must be a dict from letterbox_map')
    try:
        orig_h, orig_w = _pair(mapping.get('original_shape'), 'mapping.original_shape')
        in_h, in_w = _pair(mapping.get('input_shape'), 'mapping.input_shape')
        resized_h, resized_w = _pair(mapping.get('resized_shape'), 'mapping.resized_shape')
        pad_left = int(mapping['pad_left'])
        pad_top = int(mapping['pad_top'])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError('invalid letterbox mapping') from exc
    if original_shape is not None:
        orig_h, orig_w = _pair(original_shape, 'original_shape')
    binary = _mask_boolean(mask, threshold)
    if binary.shape == (orig_h, orig_w):
        return binary
    if binary.shape == (in_h, in_w):
        cropped = binary[pad_top:pad_top + resized_h, pad_left:pad_left + resized_w]
        if cropped.shape != (resized_h, resized_w):
            raise ValueError('mapping padding exceeds mask bounds')
        if cropped.shape == (orig_h, orig_w):
            return cropped.copy()
        restored = cv2.resize(cropped.astype(np.uint8), (orig_w, orig_h),
                              interpolation=cv2.INTER_NEAREST)
        return restored.astype(bool)
    if binary.shape == (resized_h, resized_w):
        restored = cv2.resize(binary.astype(np.uint8), (orig_w, orig_h),
                              interpolation=cv2.INTER_NEAREST)
        return restored.astype(bool)
    raise ValueError('mask shape does not match mapping')


def union_masks(masks, shape=None, *, threshold=DEFAULT_MASK_THRESHOLD):
    """Boolean OR of masks, keyed to one explicit target ``shape``.

    ``masks`` may be one 2-D array, a stacked ``(N, H, W)`` array or an iterable
    of 2-D arrays.  An empty collection requires ``shape`` and yields zeros.
    """
    target = None if shape is None else _pair(shape, 'shape')
    if masks is None:
        items = []
    elif isinstance(masks, np.ndarray):
        if masks.ndim == 2:
            items = [masks]
        elif masks.ndim == 3:
            items = [masks[i] for i in range(masks.shape[0])]
        else:
            raise ValueError('mask array must have rank 2 or 3')
    else:
        try:
            items = list(masks)
        except TypeError as exc:
            raise ValueError('masks must be an array or iterable') from exc
    union = None
    for item in items:
        current = _mask_boolean(item, threshold)
        if target is None:
            target = current.shape
            union = current.copy()
            continue
        if current.shape != target:
            raise ValueError('mask shape does not match target shape')
        if union is None:
            union = np.zeros(target, dtype=bool)
        union |= current
    if union is None:
        if target is None:
            raise ValueError('shape is required when masks are empty')
        union = np.zeros(target, dtype=bool)
    return union


def render_overlay(image, mask, *, color=(0, 0, 255), alpha=DEFAULT_OVERLAY_ALPHA):
    """Return a BGR copy of ``image`` with ``mask`` tinted and outlined."""
    array = validate_image(image)
    binary = _mask_boolean(mask, 0.5)
    if binary.shape != array.shape[:2]:
        raise ValueError('mask shape must match image')
    alpha = _unit_float(alpha, 'alpha')
    try:
        blue, green, red = [int(c) for c in color]
    except (TypeError, ValueError) as exc:
        raise ValueError('color must be a BGR triple') from exc
    if any(not 0 <= c <= 255 for c in (blue, green, red)):
        raise ValueError('color values must be within [0, 255]')
    overlay = array.copy()
    if not binary.any():
        return overlay
    tint = np.empty_like(array)
    tint[:] = (blue, green, red)
    blended = cv2.addWeighted(array, 1.0 - alpha, tint, alpha, 0.0)
    overlay[binary] = blended[binary]
    contours, _ = cv2.findContours(binary.astype(np.uint8), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    if contours:
        cv2.drawContours(overlay, contours, -1, (blue, green, red), 1)
    return overlay


class WaterAdapter:
    """Protocol for model-specific water segmentation (no weights bundled).

    Subclasses either implement ``preprocess`` + ``infer`` + ``decode`` or
    override :meth:`predict` directly.  Masks returned by ``decode`` normally
    live in letterbox input coordinates and are restored to the original image
    by :class:`WaterDetector`; an already-restored original-size mask is also
    accepted.  ``decode`` may return an array, a list of arrays, or a dict with
    ``masks`` and optional per-mask ``confidences``.
    """

    name = 'custom'
    input_size = DEFAULT_INPUT_SIZE

    def preprocess(self, image, *, input_size=None):
        size = self.input_size if input_size is None else input_size
        return letterbox_preprocess(image, size)

    def infer(self, prepared_input):
        raise NotImplementedError('water adapter must implement infer() or predict()')

    def decode(self, outputs, *, mapping, original_shape=None,
               conf_threshold=DEFAULT_CONF_THRESHOLD, mask_threshold=DEFAULT_MASK_THRESHOLD):
        raise NotImplementedError('water adapter must implement decode() or predict()')

    def predict(self, image, *, input_size=None, mapping=None,
                conf_threshold=DEFAULT_CONF_THRESHOLD, mask_threshold=DEFAULT_MASK_THRESHOLD):
        prepared, computed_mapping = self.preprocess(image, input_size=input_size)
        active_mapping = computed_mapping if isinstance(computed_mapping, dict) else mapping
        if active_mapping is None:
            active_mapping = letterbox_map(image.shape[:2], input_size or self.input_size)
        original_shape = tuple(active_mapping['original_shape'])
        outputs = self.infer(prepared)
        return self.decode(outputs, mapping=active_mapping, original_shape=original_shape,
                           conf_threshold=conf_threshold, mask_threshold=mask_threshold)


def _parse_prediction(raw):
    """Normalize adapter output into ``(mask_list, confidence_list_or_None)``."""
    confidences = None
    if isinstance(raw, dict):
        masks = raw.get('masks', raw.get('mask'))
        if masks is None:
            raise ValueError('prediction dict has no masks')
        confidences = raw.get('confidences', raw.get('confidence', raw.get('scores')))
    else:
        masks = raw
    if isinstance(masks, np.ndarray):
        if masks.ndim == 2:
            mask_list = [masks]
        elif masks.ndim == 3:
            mask_list = [masks[i] for i in range(masks.shape[0])]
        else:
            raise ValueError('prediction masks must have rank 2 or 3')
    elif isinstance(masks, (list, tuple)):
        mask_list = list(masks)
    else:
        raise ValueError('unsupported prediction mask type')

    if confidences is not None:
        if isinstance(confidences, bool):
            raise ValueError('invalid confidence')
        if isinstance(confidences, (int, float, np.number)):
            value = float(confidences)
            if not math.isfinite(value):
                raise ValueError('non-finite confidence')
            conf_list = [value] * len(mask_list) if mask_list else []
        else:
            try:
                conf_array = np.asarray(confidences, dtype=np.float64).reshape(-1)
            except (TypeError, ValueError) as exc:
                raise ValueError('invalid confidences') from exc
            if conf_array.size != len(mask_list):
                raise ValueError('confidence count does not match mask count')
            if not np.isfinite(conf_array).all():
                raise ValueError('non-finite confidence')
            conf_list = [float(x) for x in conf_array]
    else:
        conf_list = None
    return mask_list, conf_list


class WaterDetector:
    """Water-mask post-processing boundary with an injectable model adapter."""

    def __init__(self, model_path=None, adapter=None, *, input_size=DEFAULT_INPUT_SIZE,
                 conf_threshold=DEFAULT_CONF_THRESHOLD, mask_threshold=DEFAULT_MASK_THRESHOLD,
                 overlay_alpha=DEFAULT_OVERLAY_ALPHA, **options):
        if options:
            raise TypeError(f'unknown water options: {", ".join(sorted(options))}')
        self.model_path = model_path
        self.adapter = adapter
        self.input_size = _pair(input_size, 'input_size')
        self.conf_threshold = _unit_float(conf_threshold, 'conf_threshold')
        self.mask_threshold = _unit_float(mask_threshold, 'mask_threshold')
        self.overlay_alpha = _unit_float(overlay_alpha, 'overlay_alpha')
        self.last_overlay = None
        self.last_mask = None
        self.last_mapping = None

    def _clear_last(self):
        self.last_overlay = None
        self.last_mask = None
        self.last_mapping = None

    def _base_metrics(self, original_shape, mapping, source):
        return {
            'original_shape': [int(original_shape[0]), int(original_shape[1])],
            'preprocess': mapping,
            'letterbox': mapping,
            'input_shape': list(mapping['input_shape']),
            'source': source,
            'model_configured': bool(self.model_path),
            'conf_threshold': self.conf_threshold,
            'mask_threshold': self.mask_threshold,
        }

    def _run_adapter(self, image, original_shape, mapping):
        adapter = self.adapter
        if callable(getattr(adapter, 'predict', None)):
            raw = adapter.predict(image, input_size=self.input_size, mapping=mapping,
                                  conf_threshold=self.conf_threshold,
                                  mask_threshold=self.mask_threshold)
            return raw, mapping
        preprocess = getattr(adapter, 'preprocess', None)
        decode = getattr(adapter, 'decode', None)
        if not callable(preprocess) or not callable(decode):
            raise TypeError('adapter must provide predict() or preprocess() and decode()')
        prepared_result = preprocess(image, input_size=self.input_size)
        active_mapping = mapping
        if isinstance(prepared_result, tuple) and len(prepared_result) == 2:
            prepared, candidate_mapping = prepared_result
            if isinstance(candidate_mapping, dict) and 'input_shape' in candidate_mapping:
                active_mapping = candidate_mapping
        else:
            prepared = prepared_result
        infer = getattr(adapter, 'infer', None)
        outputs = infer(prepared) if callable(infer) else prepared
        raw = decode(outputs, mapping=active_mapping, original_shape=original_shape,
                     conf_threshold=self.conf_threshold, mask_threshold=self.mask_threshold)
        return raw, active_mapping

    def _finish(self, original_shape, mapping, masks, confidences, source, is_test_fixture,
                total_masks=None):
        """Restore masks, union them, compute coverage and build rich metrics."""
        orig_h, orig_w = original_shape
        restored = []
        kept_conf = []
        for index, mask in enumerate(masks):
            current = _mask_boolean(mask, self.mask_threshold)
            if current.shape == (orig_h, orig_w):
                fixed = current
            elif current.shape in (tuple(mapping['input_shape']), tuple(mapping['resized_shape'])):
                fixed = map_mask_to_original(current, mapping, original_shape,
                                             threshold=self.mask_threshold)
            else:
                raise ValueError('mask shape does not match original or model input')
            restored.append(fixed)
            if confidences is not None:
                kept_conf.append(float(confidences[index]))
        union = union_masks(restored, shape=original_shape,
                            threshold=self.mask_threshold)
        area = int(union.sum())
        valid_pixels = int(orig_h * orig_w)
        coverage = float(area) / float(valid_pixels) if valid_pixels else 0.0
        confidence = max(kept_conf) if kept_conf else None
        metrics = self._base_metrics(original_shape, mapping, source)
        metrics.update({
            'num_masks': int(len(masks) if total_masks is None else total_masks),
            'num_kept_masks': int(len(restored)),
            'mask_area_px': area,
            'union_area_px': area,
            'valid_pixels': valid_pixels,
            'coverage': coverage,
            'confidence': confidence,
        })
        self.last_mask = union.copy() if area > 0 else None
        return union, metrics, confidence

    def analyze(self, image, *, fixture_mask=None, test_mode=False):
        """Analyze one BGR image and return a schema ``water`` result."""
        self._clear_last()
        test_mode = bool(test_mode)
        if test_mode and fixture_mask is None:
            return result('water', 'invalid_input', reason='fixture_mask_missing')
        if fixture_mask is not None and not test_mode:
            return result('water', 'invalid_input', reason='test_mode_required')

        try:
            array = validate_image(image)
        except WaterInputError as exc:
            status = 'no_input' if exc.reason == 'no_image' else 'invalid_input'
            return result('water', status, reason=exc.reason)

        original_shape = (int(array.shape[0]), int(array.shape[1]))
        mapping = letterbox_map(original_shape, self.input_size)
        self.last_mapping = mapping

        if test_mode:
            try:
                raw_mask = _mask_boolean(fixture_mask, self.mask_threshold)
            except Exception:
                return result('water', 'invalid_input', reason='invalid_fixture_mask')
            if raw_mask.shape == original_shape:
                restored = raw_mask
            elif raw_mask.shape in (tuple(mapping['input_shape']),
                                    tuple(mapping['resized_shape'])):
                restored = map_mask_to_original(raw_mask, mapping, original_shape,
                                                threshold=self.mask_threshold)
            else:
                return result('water', 'invalid_input', reason='fixture_mask_shape_mismatch')
            area = int(restored.sum())
            valid_pixels = int(original_shape[0] * original_shape[1])
            coverage = float(area) / float(valid_pixels) if valid_pixels else 0.0
            metrics = self._base_metrics(original_shape, mapping, 'fixture')
            metrics.update({
                'num_masks': 1,
                'num_kept_masks': 1,
                'mask_area_px': area,
                'union_area_px': area,
                'valid_pixels': valid_pixels,
                'coverage': coverage,
                'confidence': None,
            })
            if area > 0:
                self.last_mask = restored
                self.last_overlay = render_overlay(array, restored, alpha=self.overlay_alpha)
            return result('water', 'ready', detected=bool(area > 0), reason=None,
                          metrics=metrics, is_test_fixture=True)

        if self.adapter is None:
            reason = 'model_adapter_missing' if self.model_path else 'model_missing'
            metrics = self._base_metrics(original_shape, mapping, 'none')
            return result('water', 'not_ready', reason=reason, metrics=metrics)

        source = str(getattr(self.adapter, 'name', None) or type(self.adapter).__name__)
        try:
            raw, active_mapping = self._run_adapter(array, original_shape, mapping)
            mapping = active_mapping
            self.last_mapping = mapping
        except Exception:
            return result('water', 'error', reason='inference_failed',
                          metrics=self._base_metrics(original_shape, mapping, source))
        try:
            mask_list, conf_list = _parse_prediction(raw)
            masks = []
            confidences = []
            for index, mask in enumerate(mask_list):
                confidence = None if conf_list is None else conf_list[index]
                if confidence is not None and confidence < self.conf_threshold:
                    continue
                masks.append(mask)
                if confidence is not None:
                    confidences.append(confidence)
            confidences_arg = confidences if conf_list is not None else None
            union, metrics, confidence = self._finish(
                original_shape, mapping, masks, confidences_arg, source, False,
                total_masks=len(mask_list))
        except Exception:
            return result('water', 'error', reason='invalid_adapter_output',
                          metrics=self._base_metrics(original_shape, mapping, source))
        if union.any():
            try:
                self.last_overlay = render_overlay(array, union, alpha=self.overlay_alpha)
            except Exception:
                self.last_overlay = None
        metrics['source'] = source
        return result('water', 'ready', detected=bool(union.any()), reason=None,
                      confidence=confidence, metrics=metrics, is_test_fixture=False)


# Clear aliases for users integrating preprocessing helpers directly.
compute_letterbox_mapping = letterbox_map
letterbox = letterbox_preprocess
restore_mask_to_original = map_mask_to_original
make_overlay = render_overlay
