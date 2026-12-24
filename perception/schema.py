"""Result and capture-metadata contract shared by the V1 modules."""
import math

SCHEMA_VERSION = '1.0'
TYPES = ('crack', 'water', 'light', 'sound')
STATUSES = ('ready', 'not_ready', 'uncalibrated', 'no_input', 'invalid_input', 'error')
CLOCKS = ('local_capture', 'simulation', 'file_relative')
FIELDS = ('run_id', 'sample_id', 'timestamp_s', 'clock_type', 'position_m', 'camera_id', 'imaging_profile')


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _summary(kind, status, metrics):
    """Short, display-safe values for status panels; never invents a score."""
    parts = []
    if kind == 'water':
        if _number(metrics.get('coverage')):
            parts.append(f"coverage {metrics['coverage'] * 100:.1f}%")
        if _number(metrics.get('mask_area_px')) and _number(metrics.get('valid_pixels')):
            parts.append(f"area {metrics['mask_area_px']}/{metrics['valid_pixels']} px")
        if _number(metrics.get('confidence')):
            parts.append(f"confidence {metrics['confidence']:.3f}")
    elif kind == 'crack':
        if _number(metrics.get('num_detections')):
            parts.append(f"detections {int(metrics['num_detections'])}")
        detections = metrics.get('detections')
        if isinstance(detections, list) and detections:
            scores = [box.get('confidence') for box in detections
                      if isinstance(box, dict) and _number(box.get('confidence'))]
            if scores:
                parts.append(f"max confidence {max(scores):.3f}")
    elif kind == 'light':
        if _number(metrics.get('mean_brightness_0_255')):
            parts.append(f"brightness {metrics['mean_brightness_0_255']:.1f}/255")
        if status == 'ready':
            if _number(metrics.get('relative_brightness')):
                parts.append(f"relative {metrics['relative_brightness']:.3f}")
            anomalies = metrics.get('confirmed_anomalies')
            if isinstance(anomalies, list):
                parts.append(f"confirmed grid anomalies {len(anomalies)}")
            if _number(metrics.get('valid_cells')) and _number(metrics.get('total_cells')):
                parts.append(f"valid cells {int(metrics['valid_cells'])}/{int(metrics['total_cells'])}")
    elif kind == 'sound' and metrics:
        rms = metrics.get('rms')
        if _number(metrics.get('rms_dbfs')):
            parts.append(f"rms {metrics['rms_dbfs']:.1f} dBFS")
        elif _number(rms):
            parts.append(f"rms {rms:.5f}")
        if _number(metrics.get('feature_dim')):
            parts.append(f"features {int(metrics['feature_dim'])}D")
        if status == 'ready' and _number(metrics.get('threshold')):
            parts.append(f"threshold {metrics['threshold']:.5g}")
    return '; '.join(parts)


def result(kind, status, *, detected=None, reason=None, metrics=None, is_test_fixture=False, **extras):
    if kind not in TYPES or status not in STATUSES:
        raise ValueError('unknown module or status')
    if detected is not None and (status != 'ready' or not isinstance(detected, bool)):
        raise ValueError('detected must be null or a boolean from a ready module')
    defaults = {'crack': {'confidence': None}, 'water': {'confidence': None},
                'light': {}, 'sound': {'anomaly_score': None}}
    data = dict(metrics or {})
    summary = _summary(kind, status, data)
    if summary:
        data.setdefault('summary', summary)
    return dict(type=kind, status=status, detected=detected, reason=reason, metrics=data,
                is_test_fixture=bool(is_test_fixture), **(defaults[kind] | extras))


def capture_meta(values, *, visual):
    out = dict.fromkeys(FIELDS)
    for field in ('run_id', 'sample_id', 'clock_type', 'camera_id', 'imaging_profile'):
        if not visual and field in ('camera_id', 'imaging_profile'):
            continue
        value = values.get(field)
        if value is None and field in ('camera_id', 'imaging_profile'):
            continue
        if not isinstance(value, str) or not value.strip() or len(value) > 128:
            raise ValueError(f'invalid {field}')
        out[field] = value
    if out['clock_type'] not in CLOCKS:
        raise ValueError('unknown clock_type')
    for field in ('timestamp_s', 'position_m'):
        value = values.get(field)
        if field == 'position_m' and (value is None or value == ''):
            continue
        if isinstance(value, bool):
            raise ValueError(f'invalid {field}')
        try:
            value = float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f'invalid {field}') from exc
        if not math.isfinite(value) or (field == 'timestamp_s' and value < 0):
            raise ValueError(f'invalid {field}')
        out[field] = value
    return out


def envelope(vision_meta, values):
    values = list(values)
    return {'schema_version': SCHEMA_VERSION, **(vision_meta or dict.fromkeys(FIELDS)), 'results': values,
            'is_test_fixture': any(value.get('is_test_fixture', False) for value in values)}
