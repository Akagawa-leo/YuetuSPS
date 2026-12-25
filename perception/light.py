"""Relative tunnel-lighting observation with explicit normal reference records.

The detector converts a BGR frame to an OpenCV luminance channel, measures a
configurable grid (default 4 x 4) over an optional normalized rectangular ROI,
and compares those grid means with operator-recorded *normal* references for
the exact same camera, imaging profile, resolution, ROI and location.  Image
luma values are relative 0..255 brightness, never lux.  References are only
created through the separate explicit ``record_reference(..., normal_confirmed
=True)`` path; ordinary analysis never updates them.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
import numpy as np

from .schema import result

REFERENCE_VERSION = '1.0'
DEFAULT_GRID = (4, 4)
DEFAULT_POSITION_STEP_M = 0.5
DEFAULT_POSITION_TOLERANCE_M = 0.5
DEFAULT_DARK_RATIO = 0.8
DEFAULT_BRIGHT_RATIO = 1.2
DEFAULT_CONSECUTIVE_FRAMES = 3
DEFAULT_EPSILON = 1e-6
DEFAULT_MIN_REFERENCE_BRIGHTNESS = 1.0
DEFAULT_MIN_CELL_VALID_RATIO = 0.25


class LightInputError(ValueError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _finite_float(value, name=None):
    if isinstance(value, bool):
        if name:
            raise ValueError(f'{name} must be a finite number')
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        if name:
            raise ValueError(f'{name} must be a finite number')
        return None
    if not math.isfinite(parsed):
        if name:
            raise ValueError(f'{name} must be a finite number')
        return None
    return parsed


def _positive_int(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ValueError(f'{name} must be an integer')
    value = int(value)
    if value <= 0:
        raise ValueError(f'{name} must be positive')
    return value


def _validate_image(image):
    if image is None:
        raise LightInputError('no_image')
    try:
        array = np.asarray(image)
    except Exception as exc:
        raise LightInputError('invalid_image') from exc
    if array.size == 0:
        raise LightInputError('invalid_image')
    if array.dtype != np.uint8:
        raise LightInputError('invalid_image')
    if array.ndim == 2:
        return np.ascontiguousarray(array)
    if array.ndim == 3 and array.shape[2] == 3:
        return np.ascontiguousarray(array)
    raise LightInputError('invalid_image')


def _normalize_roi(roi):
    if roi is None:
        return None
    if isinstance(roi, (str, bytes)):
        raise ValueError('roi must be a normalized (x0, y0, x1, y1) rectangle')
    try:
        values = [float(x) for x in roi]
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('roi must be a normalized (x0, y0, x1, y1) rectangle') from exc
    if len(values) != 4 or not all(math.isfinite(x) for x in values):
        raise ValueError('roi must be a normalized (x0, y0, x1, y1) rectangle')
    x0, y0, x1, y1 = values
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        raise ValueError('roi must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1')
    return [x0, y0, x1, y1]


def _meta_fields(meta):
    """Extract only capture metadata; missing/invalid values become None."""
    if not isinstance(meta, dict):
        return None
    def text(key):
        value = meta.get(key)
        return value if isinstance(value, str) and value.strip() and len(value) <= 128 else None
    position = meta.get('position_m')
    if position == '':
        position = None
    return {
        'run_id': text('run_id'),
        'sample_id': text('sample_id'),
        'timestamp_s': _finite_float(meta.get('timestamp_s')),
        'clock_type': text('clock_type'),
        'position_m': _finite_float(position),
        'camera_id': text('camera_id'),
        'imaging_profile': text('imaging_profile'),
    }


def _roi_equal(left, right):
    if left is None or right is None:
        return left is None and right is None
    if len(left) != len(right):
        return False
    return all(abs(float(a) - float(b)) <= 1e-9 for a, b in zip(left, right))


class LightDetector:
    """Grid luminance statistics and strict reference-based relative lighting."""

    def __init__(self, *, grid=DEFAULT_GRID, grid_rows=None, grid_cols=None,
                 roi=None, normalized_roi=None,
                 position_tolerance_m=DEFAULT_POSITION_TOLERANCE_M,
                 position_step_m=DEFAULT_POSITION_STEP_M,
                 dark_ratio=DEFAULT_DARK_RATIO, bright_ratio=DEFAULT_BRIGHT_RATIO,
                 consecutive_frames=DEFAULT_CONSECUTIVE_FRAMES,
                 epsilon=DEFAULT_EPSILON,
                 min_reference_brightness=DEFAULT_MIN_REFERENCE_BRIGHTNESS,
                 min_cell_valid_ratio=DEFAULT_MIN_CELL_VALID_RATIO,
                 min_valid_luminance=0.0, max_valid_luminance=255.0,
                 reference_version=REFERENCE_VERSION, is_test_fixture=False,
                 **options):
        if options:
            raise TypeError(f'unknown light options: {", ".join(sorted(options))}')
        if grid_rows is not None or grid_cols is not None:
            current = tuple(grid) if not isinstance(grid, (int, np.integer)) else (grid, grid)
            if len(current) != 2:
                raise ValueError('grid must be a (rows, cols) pair')
            rows = grid_rows if grid_rows is not None else current[0]
            cols = grid_cols if grid_cols is not None else current[1]
        elif isinstance(grid, (int, np.integer)) and not isinstance(grid, bool):
            rows = cols = grid
        else:
            try:
                pair = list(grid)
            except TypeError as exc:
                raise ValueError('grid must be a (rows, cols) pair') from exc
            if len(pair) != 2:
                raise ValueError('grid must be a (rows, cols) pair')
            rows, cols = pair
        self.grid_rows = _positive_int(rows, 'grid_rows')
        self.grid_cols = _positive_int(cols, 'grid_cols')

        if roi is not None and normalized_roi is not None:
            raise ValueError('configure either roi or normalized_roi, not both')
        self.roi = _normalize_roi(normalized_roi if roi is None else roi)

        self.position_tolerance_m = _finite_float(position_tolerance_m, 'position_tolerance_m')
        if self.position_tolerance_m < 0:
            raise ValueError('position_tolerance_m must be non-negative')
        self.position_step_m = _finite_float(position_step_m, 'position_step_m')
        if self.position_step_m <= 0:
            raise ValueError('position_step_m must be positive')
        self.dark_ratio = _finite_float(dark_ratio, 'dark_ratio')
        self.bright_ratio = _finite_float(bright_ratio, 'bright_ratio')
        if not 0.0 < self.dark_ratio < 1.0 < self.bright_ratio:
            raise ValueError('require 0 < dark_ratio < 1 < bright_ratio')
        self.consecutive_frames = _positive_int(consecutive_frames, 'consecutive_frames')
        self.epsilon = _finite_float(epsilon, 'epsilon')
        if self.epsilon < 0:
            raise ValueError('epsilon must be non-negative')
        self.min_reference_brightness = _finite_float(
            min_reference_brightness, 'min_reference_brightness')
        if self.min_reference_brightness < 0:
            raise ValueError('min_reference_brightness must be non-negative')
        self.min_cell_valid_ratio = _finite_float(
            min_cell_valid_ratio, 'min_cell_valid_ratio')
        if not 0.0 <= self.min_cell_valid_ratio <= 1.0:
            raise ValueError('min_cell_valid_ratio must be within [0, 1]')
        self.min_valid_luminance = _finite_float(min_valid_luminance, 'min_valid_luminance')
        self.max_valid_luminance = _finite_float(max_valid_luminance, 'max_valid_luminance')
        if not (0.0 <= self.min_valid_luminance <= self.max_valid_luminance <= 255.0):
            raise ValueError('luminance bounds must satisfy 0 <= min <= max <= 255')
        if not isinstance(reference_version, str) or not reference_version.strip():
            raise ValueError('reference_version must be a non-empty string')
        self.reference_version = reference_version
        self.is_test_fixture = bool(is_test_fixture)

        self.references = []
        self.reset()

    # -- state ---------------------------------------------------------
    def reset(self):
        """Clear consecutive-frame hysteresis and context tracking."""
        self._dark_streaks = {}
        self._bright_streaks = {}
        self._context_key = None
        self._last_timestamp_s = None

    def _reset_streaks(self):
        self._dark_streaks = {}
        self._bright_streaks = {}

    # -- luminance measurement ----------------------------------------
    def _measure(self, image):
        array = _validate_image(image)
        if array.ndim == 3:
            luminance = cv2.cvtColor(array, cv2.COLOR_BGR2GRAY).astype(np.float64)
        else:
            luminance = array.astype(np.float64)
        height, width = luminance.shape
        if self.roi is None:
            x0, y0, x1, y1 = 0, 0, width, height
        else:
            x0 = int(math.floor(self.roi[0] * width))
            y0 = int(math.floor(self.roi[1] * height))
            x1 = int(math.ceil(self.roi[2] * width))
            y1 = int(math.ceil(self.roi[3] * height))
            x0, x1 = max(0, min(width, x0)), max(0, min(width, x1))
            y0, y1 = max(0, min(height, y0)), max(0, min(height, y1))
        if x1 <= x0 or y1 <= y0:
            raise LightInputError('empty_roi')
        roi_lum = luminance[y0:y1, x0:x1]
        valid = ((roi_lum >= self.min_valid_luminance)
                 & (roi_lum <= self.max_valid_luminance))
        total_pixels = int(height * width)
        roi_pixels = int(roi_lum.size)
        valid_values = roi_lum[valid]
        valid_count = int(valid_values.size)

        def stats(values):
            if values.size == 0:
                return {
                    'mean_brightness_0_255': None,
                    'std_brightness_0_255': None,
                    'median_brightness_0_255': None,
                    'p05_brightness_0_255': None,
                    'p95_brightness_0_255': None,
                    'min_brightness_0_255': None,
                    'max_brightness_0_255': None,
                }
            return {
                'mean_brightness_0_255': float(np.mean(values)),
                'std_brightness_0_255': float(np.std(values)),
                'median_brightness_0_255': float(np.median(values)),
                'p05_brightness_0_255': float(np.percentile(values, 5)),
                'p95_brightness_0_255': float(np.percentile(values, 95)),
                'min_brightness_0_255': float(np.min(values)),
                'max_brightness_0_255': float(np.max(values)),
            }

        frame_stats = stats(valid_values)
        roi_h, roi_w = roi_lum.shape
        row_edges = [int(round(i * roi_h / self.grid_rows)) for i in range(self.grid_rows + 1)]
        col_edges = [int(round(j * roi_w / self.grid_cols)) for j in range(self.grid_cols + 1)]
        cells = []
        for r in range(self.grid_rows):
            r0, r1 = row_edges[r], row_edges[r + 1]
            for c in range(self.grid_cols):
                c0, c1 = col_edges[c], col_edges[c + 1]
                cell_lum = roi_lum[r0:r1, c0:c1]
                cell_valid = valid[r0:r1, c0:c1]
                values = cell_lum[cell_valid]
                area = int(cell_lum.size)
                valid_pixels = int(values.size)
                cell_stats = stats(values)
                cell = {
                    'row': r,
                    'col': c,
                    'valid_pixels': valid_pixels,
                    'cell_pixels': area,
                    'valid_ratio': (float(valid_pixels) / float(area)) if area else 0.0,
                    'mean_brightness': cell_stats['mean_brightness_0_255'],
                    'std_brightness': cell_stats['std_brightness_0_255'],
                    'median_brightness': cell_stats['median_brightness_0_255'],
                    'min_brightness': cell_stats['min_brightness_0_255'],
                    'max_brightness': cell_stats['max_brightness_0_255'],
                }
                cells.append(cell)

        metrics = {
            'brightness_is_lux': False,
            'image_shape': [int(height), int(width)],
            'roi': list(self.roi) if self.roi is not None else None,
            'roi_pixels': [x0, y0, x1, y1],
            'grid_rows': self.grid_rows,
            'grid_cols': self.grid_cols,
            'grid': {'rows': self.grid_rows, 'cols': self.grid_cols},
            'cells': cells,
            'total_pixels': total_pixels,
            'roi_pixel_count': roi_pixels,
            'valid_pixels': valid_count,
            'valid_pixel_ratio': (float(valid_count) / float(total_pixels)) if total_pixels else 0.0,
            'roi_valid_ratio': (float(valid_count) / float(roi_pixels)) if roi_pixels else 0.0,
        }
        metrics.update(frame_stats)
        return metrics

    @staticmethod
    def _observed_only(metrics):
        return dict(metrics)

    # -- reference collection -----------------------------------------
    def _validate_record(self, record, index):
        if not isinstance(record, dict):
            raise ValueError(f'record {index} must be an object')
        camera = record.get('camera_id')
        profile = record.get('imaging_profile')
        if not isinstance(camera, str) or not camera.strip():
            raise ValueError(f'record {index} missing camera_id')
        if not isinstance(profile, str) or not profile.strip():
            raise ValueError(f'record {index} missing imaging_profile')
        position = record.get('position_m')
        if _finite_float(position) is None:
            raise ValueError(f'record {index} missing position_m')
        grid = record.get('grid')
        if isinstance(grid, dict):
            rows, cols = grid.get('rows'), grid.get('cols')
        else:
            rows, cols = record.get('grid_rows'), record.get('grid_cols')
        rows = _positive_int(rows, f'record {index} grid rows')
        cols = _positive_int(cols, f'record {index} grid cols')
        cells = record.get('cells')
        if not isinstance(cells, list) or not cells:
            raise ValueError(f'record {index} missing cells')
        seen = set()
        clean_cells = []
        for cell in cells:
            if not isinstance(cell, dict):
                raise ValueError(f'record {index} cell must be an object')
            row, col = cell.get('row'), cell.get('col')
            if (isinstance(row, bool) or isinstance(col, bool)
                    or not isinstance(row, (int, np.integer))
                    or not isinstance(col, (int, np.integer))):
                raise ValueError(f'record {index} cell row/col invalid')
            row, col = int(row), int(col)
            if not (0 <= row < rows and 0 <= col < cols) or (row, col) in seen:
                raise ValueError(f'record {index} cell row/col out of range or duplicate')
            seen.add((row, col))
            mean = cell.get('mean_brightness')
            if mean is not None:
                mean = _finite_float(mean, f'record {index} cell mean_brightness')
                if not 0.0 <= mean <= 255.0:
                    raise ValueError(f'record {index} cell mean_brightness out of range')
            # Operator-authored references may provide only a finite mean.
            # Missing validity metadata then means "explicit usable mean", while
            # files written by record_reference retain their measured counts.
            if 'valid_ratio' in cell and cell['valid_ratio'] is not None:
                valid_ratio = _finite_float(cell['valid_ratio'], f'record {index} cell valid_ratio')
                if not 0.0 <= valid_ratio <= 1.0:
                    raise ValueError(f'record {index} cell valid_ratio out of range')
            else:
                valid_ratio = 1.0 if mean is not None else 0.0
            valid_pixels = cell.get('valid_pixels')
            if valid_pixels is not None:
                if isinstance(valid_pixels, bool) or not isinstance(valid_pixels, (int, np.integer)):
                    raise ValueError(f'record {index} cell valid_pixels invalid')
                if int(valid_pixels) < 0:
                    raise ValueError(f'record {index} cell valid_pixels invalid')
                valid_pixels = int(valid_pixels)
            clean_cells.append({
                key: value for key, value in cell.items()
                if key not in ('row', 'col', 'mean_brightness', 'valid_ratio', 'valid_pixels')
            } | {
                'row': row,
                'col': col,
                'mean_brightness': mean,
                'valid_ratio': float(valid_ratio),
                'valid_pixels': valid_pixels,
            })
        clean = {key: value for key, value in record.items() if key != 'cells'}
        clean['reference_version'] = self.reference_version
        clean['camera_id'] = camera
        clean['imaging_profile'] = profile
        clean['position_m'] = _finite_float(position)
        clean['grid'] = {'rows': rows, 'cols': cols}
        clean['cells'] = clean_cells
        shape = record.get('image_shape')
        if shape is not None:
            if (not isinstance(shape, (list, tuple)) or len(shape) != 2
                    or any(isinstance(x, bool) or not isinstance(x, (int, np.integer))
                           or int(x) <= 0 for x in shape)):
                raise ValueError(f'record {index} image_shape invalid')
            clean['image_shape'] = [int(shape[0]), int(shape[1])]
        roi = record.get('roi')
        clean['roi'] = _normalize_roi(roi) if roi is not None else None
        timestamp = record.get('timestamp_s')
        clean['timestamp_s'] = _finite_float(timestamp) if timestamp is not None else None
        return clean

    def load_references(self, path):
        """Load an explicit reference JSON file (version checked)."""
        path = Path(path)
        with path.open(encoding='utf-8') as stream:
            obj = json.load(stream)
        if not isinstance(obj, dict):
            raise ValueError('reference file must be a JSON object')
        version = obj.get('reference_version', obj.get('version'))
        if version != self.reference_version:
            raise ValueError('reference_version mismatch')
        records = obj.get('records')
        if not isinstance(records, list):
            raise ValueError('reference file missing records list')
        self.references = [self._validate_record(record, i)
                           for i, record in enumerate(records)]
        self.reset()

    def save_references(self, path):
        """Write current references as versioned JSON."""
        path = Path(path)
        if path.parent and not path.parent.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            'reference_version': self.reference_version,
            'grid': {'rows': self.grid_rows, 'cols': self.grid_cols},
            'roi': list(self.roi) if self.roi is not None else None,
            'position_step_m': self.position_step_m,
            'records': self.references,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2),
                        encoding='utf-8')

    def record_reference(self, image, meta, *, normal_confirmed=False):
        """Explicitly record a normal-lighting grid baseline for one position."""
        if normal_confirmed is not True:
            raise ValueError('normal_confirmed must be True to record a reference')
        fields = _meta_fields(meta)
        if fields is None:
            raise ValueError('invalid meta')
        if (fields['camera_id'] is None or fields['imaging_profile'] is None
                or fields['position_m'] is None):
            raise ValueError('reference requires camera_id, imaging_profile and position_m')
        try:
            metrics = self._measure(image)
        except LightInputError as exc:
            raise ValueError(f'invalid image: {exc.reason}') from exc
        if metrics['valid_pixels'] <= 0:
            raise ValueError('no valid pixels in ROI')
        record = {
            'reference_version': self.reference_version,
            'camera_id': fields['camera_id'],
            'imaging_profile': fields['imaging_profile'],
            'position_m': fields['position_m'],
            'timestamp_s': fields['timestamp_s'],
            'clock_type': fields['clock_type'],
            'run_id': fields['run_id'],
            'sample_id': fields['sample_id'],
            'image_shape': list(metrics['image_shape']),
            'roi': list(self.roi) if self.roi is not None else None,
            'grid': {'rows': self.grid_rows, 'cols': self.grid_cols},
            'roi_pixel_count': metrics['roi_pixel_count'],
            'valid_pixels': metrics['valid_pixels'],
            'valid_pixel_ratio': metrics['valid_pixel_ratio'],
            'roi_valid_ratio': metrics['roi_valid_ratio'],
            'mean_brightness_0_255': metrics['mean_brightness_0_255'],
            'std_brightness_0_255': metrics['std_brightness_0_255'],
            'median_brightness_0_255': metrics['median_brightness_0_255'],
            'p05_brightness_0_255': metrics['p05_brightness_0_255'],
            'p95_brightness_0_255': metrics['p95_brightness_0_255'],
            'cells': [dict(cell) for cell in metrics['cells']],
        }
        # Replace an existing record for the same view/location within the
        # configured normal-capture position step; distinct locations remain.
        replaced = False
        for index, existing in enumerate(self.references):
            if (existing.get('camera_id') == record['camera_id']
                    and existing.get('imaging_profile') == record['imaging_profile']
                    and existing.get('image_shape') == record['image_shape']
                    and _roi_equal(existing.get('roi'), record['roi'])
                    and abs(float(existing['position_m']) - record['position_m'])
                    < self.position_step_m):
                self.references[index] = record
                replaced = True
                break
        if not replaced:
            self.references.append(record)
        self.reset()
        return record

    # -- matching ------------------------------------------------------
    def _match_reference(self, fields, metrics):
        if not self.references:
            return None, None, 'reference_missing', None
        camera = fields['camera_id']
        profile = fields['imaging_profile']
        position = fields['position_m']
        shape = metrics['image_shape']
        roi = metrics['roi']

        camera_matches = [r for r in self.references if r.get('camera_id') == camera]
        if not camera_matches:
            return None, None, 'camera_mismatch', None
        profile_matches = [r for r in camera_matches
                           if r.get('imaging_profile') == profile]
        if not profile_matches:
            return None, None, 'imaging_profile_mismatch', None
        grid_matches = [r for r in profile_matches
                        if r.get('grid') == {'rows': self.grid_rows, 'cols': self.grid_cols}]
        if not grid_matches:
            return None, None, 'grid_mismatch', None
        roi_matches = [r for r in grid_matches if _roi_equal(r.get('roi'), roi)]
        if not roi_matches:
            return None, None, 'roi_mismatch', None
        shape_matches = [r for r in roi_matches if r.get('image_shape') == shape]
        if not shape_matches:
            return None, None, 'resolution_mismatch', None
        distances = [abs(float(r['position_m']) - position) for r in shape_matches]
        eligible = [(d, i, r) for (d, i, r) in zip(distances, range(len(shape_matches)), shape_matches)
                    if d <= self.position_tolerance_m + 1e-9]
        if not eligible:
            nearest = min(distances) if distances else None
            return None, None, 'position_out_of_tolerance', nearest

        def sort_key(item):
            distance, index, record = item
            timestamp = _finite_float(record.get('timestamp_s'))
            return (distance, -(timestamp if timestamp is not None else -math.inf), index)

        distance, _, record = min(eligible, key=sort_key)
        return record, distance, None, distance

    # -- analysis ------------------------------------------------------
    def analyze(self, image, meta):
        """Analyze one image against strictly matched normal references."""
        if image is None:
            self.reset()
            return result('light', 'no_input', reason='no_image',
                          is_test_fixture=self.is_test_fixture)
        try:
            metrics = self._measure(image)
        except LightInputError as exc:
            self.reset()
            status = 'invalid_input'
            return result('light', status, reason=exc.reason,
                          is_test_fixture=self.is_test_fixture)
        fields = _meta_fields(meta)
        if fields is None:
            self.reset()
            return result('light', 'invalid_input', reason='invalid_meta',
                          metrics=metrics, is_test_fixture=self.is_test_fixture)

        if metrics['valid_pixels'] <= 0:
            self.reset()
            return result('light', 'uncalibrated', reason='no_valid_pixels',
                          metrics=self._observed_only(metrics),
                          is_test_fixture=self.is_test_fixture)
        if (fields['camera_id'] is None or fields['imaging_profile'] is None
                or fields['position_m'] is None):
            self.reset()
            return result('light', 'uncalibrated', reason='meta_incomplete',
                          metrics=self._observed_only(metrics),
                          is_test_fixture=self.is_test_fixture)

        record, distance, reason, nearest = self._match_reference(fields, metrics)
        if record is None:
            self.reset()
            observed = self._observed_only(metrics)
            if nearest is not None:
                observed['nearest_position_error_m'] = float(nearest)
            observed['reference_version'] = self.reference_version
            return result('light', 'uncalibrated', reason=reason, metrics=observed,
                          is_test_fixture=self.is_test_fixture)

        # Reset hysteresis when the capture/metadata/reference context changes.
        reference_key = (record.get('camera_id'), record.get('imaging_profile'),
                         record.get('position_m'), record.get('timestamp_s'),
                         record.get('sample_id'))
        context_key = (fields['run_id'], fields['clock_type'], fields['camera_id'],
                       fields['imaging_profile'], reference_key)
        if context_key != self._context_key:
            self._reset_streaks()
            self._context_key = context_key
        timestamp = fields['timestamp_s']
        if (timestamp is not None and self._last_timestamp_s is not None
                and timestamp < self._last_timestamp_s):
            self._reset_streaks()
        if timestamp is not None:
            self._last_timestamp_s = timestamp

        reference_cells = {(cell['row'], cell['col']): cell for cell in record['cells']}
        cell_results = []
        ratios = []
        relative_grid = [[None for _ in range(self.grid_cols)] for _ in range(self.grid_rows)]
        anomaly_grid = [[None for _ in range(self.grid_cols)] for _ in range(self.grid_rows)]
        confirmed_anomalies = []
        confirmed_dark = False
        confirmed_bright = False

        for cell in metrics['cells']:
            row, col = cell['row'], cell['col']
            ref_cell = reference_cells.get((row, col))
            entry = {
                'row': row,
                'col': col,
                'current_brightness_0_255': cell['mean_brightness'],
                'reference_brightness_0_255': None if ref_cell is None else ref_cell.get('mean_brightness'),
                'ratio': None,
                'raw_state': 'unjudged',
                'dark_streak': 0,
                'bright_streak': 0,
                'confirmed_anomaly': None,
                'reason': None,
            }
            current_mean = cell['mean_brightness']
            current_valid = (cell['valid_pixels'] > 0
                             and cell['valid_ratio'] >= self.min_cell_valid_ratio)
            key = (row, col)
            if ref_cell is None:
                entry['reason'] = 'reference_cell_missing'
                self._dark_streaks.pop(key, None)
                self._bright_streaks.pop(key, None)
            elif not current_valid or current_mean is None:
                entry['reason'] = 'insufficient_current_pixels'
                self._dark_streaks.pop(key, None)
                self._bright_streaks.pop(key, None)
            else:
                ref_mean = ref_cell.get('mean_brightness')
                ref_pixels = ref_cell.get('valid_pixels')
                ref_valid = ((ref_pixels is None or ref_pixels > 0)
                             and ref_cell.get('valid_ratio', 0.0) >= self.min_cell_valid_ratio)
                if not ref_valid or ref_mean is None:
                    entry['reason'] = 'insufficient_reference_pixels'
                    self._dark_streaks.pop(key, None)
                    self._bright_streaks.pop(key, None)
                elif ref_mean < self.min_reference_brightness:
                    entry['reason'] = 'near_zero_reference'
                    self._dark_streaks.pop(key, None)
                    self._bright_streaks.pop(key, None)
                else:
                    denominator = float(ref_mean) + self.epsilon
                    if denominator <= 0:
                        entry['reason'] = 'near_zero_reference'
                        self._dark_streaks.pop(key, None)
                        self._bright_streaks.pop(key, None)
                    else:
                        ratio = float(current_mean) / denominator
                        entry['ratio'] = ratio
                        ratios.append(ratio)
                        relative_grid[row][col] = ratio
                        dark = self._dark_streaks.get(key, 0)
                        bright = self._bright_streaks.get(key, 0)
                        if ratio < self.dark_ratio:
                            dark += 1
                            bright = 0
                            entry['raw_state'] = 'relative_dark'
                        elif ratio > self.bright_ratio:
                            bright += 1
                            dark = 0
                            entry['raw_state'] = 'relative_bright'
                        else:
                            dark = 0
                            bright = 0
                            entry['raw_state'] = 'normal'
                        self._dark_streaks[key] = dark
                        self._bright_streaks[key] = bright
                        entry['dark_streak'] = int(dark)
                        entry['bright_streak'] = int(bright)
                        confirmed = None
                        if dark >= self.consecutive_frames:
                            confirmed = 'relative_dark'
                            confirmed_dark = True
                        elif bright >= self.consecutive_frames:
                            confirmed = 'relative_bright'
                            confirmed_bright = True
                        if confirmed is not None:
                            entry['confirmed_anomaly'] = confirmed
                            anomaly_grid[row][col] = confirmed
                            confirmed_anomalies.append({
                                'row': row,
                                'col': col,
                                'anomaly': confirmed,
                                'ratio': ratio,
                            })
            cell_results.append(entry)

        if not ratios:
            self.reset()
            observed = self._observed_only(metrics)
            observed['reference_version'] = self.reference_version
            observed['reference_position_m'] = record.get('position_m')
            observed['reference_timestamp_s'] = record.get('timestamp_s')
            reasons = {entry['reason'] for entry in cell_results if entry['reason']}
            reason = ('insufficient_reference_pixels'
                      if reasons == {'insufficient_reference_pixels'}
                      else 'insufficient_valid_cells')
            return result('light', 'uncalibrated', reason=reason,
                          metrics=observed, is_test_fixture=self.is_test_fixture)

        relative_brightness = float(np.mean(ratios))
        detected = bool(confirmed_anomalies)
        anomaly_state = None
        if confirmed_dark and confirmed_bright:
            anomaly_state = 'mixed'
        elif confirmed_dark:
            anomaly_state = 'relative_dark'
        elif confirmed_bright:
            anomaly_state = 'relative_bright'
        metrics.update({
            'judgment_valid': True,
            'relative_brightness': relative_brightness,
            'relative_grid': relative_grid,
            'anomaly_grid': anomaly_grid,
            'grid_cells': cell_results,
            'valid_cells': len(ratios),
            'total_cells': self.grid_rows * self.grid_cols,
            'confirmed_anomalies': confirmed_anomalies,
            'anomaly_state': anomaly_state,
            'reference_version': self.reference_version,
            'reference_position_m': record.get('position_m'),
            'reference_timestamp_s': record.get('timestamp_s'),
            'position_error_m': float(distance),
            'dark_ratio': self.dark_ratio,
            'bright_ratio': self.bright_ratio,
            'consecutive_frames': self.consecutive_frames,
            'epsilon': self.epsilon,
        })
        return result('light', 'ready', detected=detected, reason=None, metrics=metrics,
                      is_test_fixture=self.is_test_fixture)
