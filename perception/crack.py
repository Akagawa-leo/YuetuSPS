"""Crack detection adapter for the project's existing Ultralytics ONNX model.

This is the detection program originally shipped in the source archive as
``FlawRecognition/Recognition.py``: RGB stretch-resize to 640, /255, CHW,
box confidence filtering and NMS. The capture-card loop and drawing are not
started here; callers supply already-sampled BGR frames. The model is a
single-class object detector (input ``[1, 3, 640, 640]``, output
``[1, 4 + classes, anchors]``), not a segmentation model.
"""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

from .schema import result


class CrackInputError(ValueError):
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


def _threshold(value, name):
    if isinstance(value, bool):
        raise ValueError(f'{name} must be within [0, 1]')
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f'{name} must be within [0, 1]') from exc
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f'{name} must be within [0, 1]')
    return value


def _validate_image(image):
    if image is None:
        raise CrackInputError('no_image')
    try:
        array = np.asarray(image)
    except Exception as exc:
        raise CrackInputError('invalid_image') from exc
    if (array.ndim != 3 or array.shape[2] != 3 or array.shape[0] <= 0
            or array.shape[1] <= 0 or array.dtype != np.uint8):
        raise CrackInputError('invalid_image')
    return np.ascontiguousarray(array)


class CrackDetector:
    """Run the existing crack detector ONNX model and return structured boxes."""

    def __init__(self, model_path=None, *, conf_threshold=0.25, iou_threshold=0.45,
                 input_size=640, class_names=('crack',), providers=None,
                 intra_op_num_threads=None, **options):
        if options:
            raise TypeError(f'unknown crack options: {", ".join(sorted(options))}')
        self.model_path = str(model_path) if model_path not in (None, '') else None
        self.conf_threshold = _threshold(conf_threshold, 'conf_threshold')
        self.iou_threshold = _threshold(iou_threshold, 'iou_threshold')
        self.input_size = _positive_int(input_size, 'input_size')
        if isinstance(class_names, (str, bytes)):
            raise ValueError('class_names must be a sequence of names')
        names = tuple(class_names)
        if not names or any(not isinstance(name, str) or not name for name in names):
            raise ValueError('class_names must contain non-empty strings')
        self.class_names = names
        if providers is not None:
            if isinstance(providers, (str, bytes)):
                raise ValueError('providers must be a sequence')
            providers = [name if isinstance(name, tuple) else str(name) for name in providers]
            if not providers:
                raise ValueError('providers must not be empty')
        self.providers = providers
        if intra_op_num_threads is not None:
            intra_op_num_threads = _positive_int(intra_op_num_threads, 'intra_op_num_threads')
        self.intra_op_num_threads = intra_op_num_threads
        self.session = None
        self.input_name = None
        self.load_error = None
        self.last_detections = []
        self.last_overlay = None
        if self.model_path is None:
            self.load_error = 'model_missing'
        else:
            self._load()

    def _load(self):
        path = Path(self.model_path)
        if not path.is_file():
            self.load_error = 'model_missing'
            return
        try:
            import onnxruntime as ort
        except ImportError:
            self.load_error = 'inference_dependency_missing'
            return
        try:
            available = ort.get_available_providers()
            providers = self.providers
            if providers is None:
                providers = ([name for name in ('CUDAExecutionProvider', 'CPUExecutionProvider')
                              if name in available] or ['CPUExecutionProvider'])
            options = ort.SessionOptions()
            if self.intra_op_num_threads is not None:
                options.intra_op_num_threads = self.intra_op_num_threads
            session = ort.InferenceSession(str(path), sess_options=options, providers=providers)
            inputs = session.get_inputs()
            if len(inputs) < 1:
                raise ValueError('model has no inputs')
            self.session = session
            self.input_name = inputs[0].name
        except Exception:
            self.session = None
            self.input_name = None
            self.load_error = 'model_load_failed'

    def _clear_last(self):
        self.last_detections = []
        self.last_overlay = None

    def preprocess(self, image):
        """Match Recognition.py: RGB resize (no letterbox), /255, NCHW."""
        array = _validate_image(image)
        height, width = array.shape[:2]
        resized = cv2.resize(array, (self.input_size, self.input_size),
                             interpolation=cv2.INTER_LINEAR)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        blob = rgb.astype(np.float32) / 255.0
        blob = np.ascontiguousarray(np.transpose(blob, (2, 0, 1))[None, :, :, :])
        mapping = {
            'method': 'stretch_resize',
            'original_shape': [int(height), int(width)],
            'input_shape': [self.input_size, self.input_size],
            'scale_x': float(width) / self.input_size,
            'scale_y': float(height) / self.input_size,
        }
        return blob, mapping

    def _decode(self, output, original_shape):
        """Decode YOLO detection ``[1, 4+classes, anchors]`` and apply NMS."""
        height, width = original_shape
        array = np.asarray(output, dtype=np.float64)
        if array.ndim != 3 or array.shape[0] != 1:
            raise ValueError('expected output shape [1, channels, anchors]')
        channels = 4 + len(self.class_names)
        if array.shape[1] == channels:
            predictions = array[0].T
        elif array.shape[2] == channels:
            predictions = array[0]
        else:
            raise ValueError('unexpected model channel count or class mapping')
        if not np.isfinite(predictions).all():
            raise ValueError('non-finite model output')
        boxes = predictions[:, :4]
        class_scores = predictions[:, 4:]
        class_ids = np.argmax(class_scores, axis=1)
        confidences = np.max(class_scores, axis=1)
        scale_x = float(width) / self.input_size
        scale_y = float(height) / self.input_size

        rects = []
        scores = []
        labels = []
        for index in np.nonzero(confidences > self.conf_threshold)[0]:
            cx, cy, box_w, box_h = boxes[index]
            cx, cy, box_w, box_h = cx * scale_x, cy * scale_y, box_w * scale_x, box_h * scale_y
            if not all(math.isfinite(float(v)) for v in (cx, cy, box_w, box_h)):
                raise ValueError('invalid box values')
            x = int(cx - box_w / 2)
            y = int(cy - box_h / 2)
            w = int(box_w)
            h = int(box_h)
            if w <= 0 or h <= 0:
                continue
            rects.append([x, y, w, h])
            scores.append(float(confidences[index]))
            labels.append(int(class_ids[index]))
        if not rects:
            return []
        indices = cv2.dnn.NMSBoxes(rects, scores, float(self.conf_threshold),
                                   float(self.iou_threshold))
        selected = np.asarray(indices).reshape(-1) if indices is not None else []
        detections = []
        for i in selected:
            index = int(i)
            x, y, w, h = rects[index]
            class_id = labels[index]
            detections.append({
                'x': int(x), 'y': int(y), 'width': int(w), 'height': int(h),
                'confidence': float(scores[index]), 'class_id': int(class_id),
                'class_name': self.class_names[class_id],
            })
        detections.sort(key=lambda box: (-box['confidence'], box['x'], box['y']))
        return detections

    def render_overlay(self, image, boxes=None):
        """Draw detection boxes on a copy of the original BGR frame."""
        array = _validate_image(image)
        overlay = array.copy()
        boxes = self.last_detections if boxes is None else boxes
        for box in boxes or []:
            x, y, w, h = (int(box['x']), int(box['y']), int(box['width']), int(box['height']))
            color = (0, 165, 255)  # BGR orange, fixed for reproducible displays
            cv2.rectangle(overlay, (x, y), (x + w, y + h), color, 2)
            label = f"{box.get('class_name', 'crack')} {float(box.get('confidence', 0.0)):.2f}"
            cv2.putText(overlay, label, (max(0, x), max(12, y - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)
        return overlay

    def analyze(self, image):
        """Analyze one BGR frame and return a schema ``crack`` result."""
        self._clear_last()
        try:
            array = _validate_image(image)
        except CrackInputError as exc:
            status = 'no_input' if exc.reason == 'no_image' else 'invalid_input'
            return result('crack', status, reason=exc.reason)
        original_shape = (int(array.shape[0]), int(array.shape[1]))
        base_metrics = {
            'model': Path(self.model_path).name if self.model_path else None,
            'input_shape': [self.input_size, self.input_size],
            'original_shape': list(original_shape),
            'conf_threshold': self.conf_threshold,
            'iou_threshold': self.iou_threshold,
            'class_names': list(self.class_names),
        }
        if self.session is None:
            reason = self.load_error or 'model_missing'
            base_metrics['model_configured'] = self.model_path is not None
            return result('crack', 'not_ready', reason=reason, metrics=base_metrics)

        try:
            prepared, mapping = self.preprocess(array)
            outputs = self.session.run(None, {self.input_name: prepared})
            if not outputs:
                raise ValueError('model returned no outputs')
            detections = self._decode(outputs[0], original_shape)
        except Exception:
            return result('crack', 'error', reason='inference_failed', metrics=base_metrics)

        base_metrics.update({
            'preprocess': mapping,
            'detections': detections,
            'num_detections': len(detections),
        })
        if detections:
            self.last_detections = [dict(box) for box in detections]
            self.last_overlay = self.render_overlay(array, detections)
        confidence = max((box['confidence'] for box in detections), default=None)
        return result('crack', 'ready', detected=bool(detections), confidence=confidence,
                      metrics=base_metrics)
