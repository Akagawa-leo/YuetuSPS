import importlib.util
import unittest
from pathlib import Path

import cv2
import numpy as np

from perception.crack import CrackDetector
from perception.schema import result
from perception.service import build_state
from perception.water import WaterAdapter

ROOT = Path(__file__).resolve().parents[2]
MODEL = Path(__file__).resolve().parents[1] / 'models' / 'crack' / 'best.onnx'


class FakeSession:
    def __init__(self, output):
        self.output = output
        self.input = None

    def run(self, _, feed):
        self.input = feed['images']
        return [self.output]


class CrackTests(unittest.TestCase):
    def test_missing_model_and_invalid_input_are_honest(self):
        missing = CrackDetector()
        out = missing.analyze(np.zeros((20, 20, 3), dtype=np.uint8))
        self.assertEqual(out['status'], 'not_ready')
        self.assertEqual(out['reason'], 'model_missing')
        self.assertIsNone(out['detected'])
        self.assertIsNone(out['confidence'])
        self.assertEqual(missing.analyze(None)['status'], 'no_input')
        self.assertEqual(missing.analyze(np.zeros((2, 2), dtype=np.uint8))['status'], 'invalid_input')

    def test_fake_model_contract_scales_boxes_and_filters_confidence(self):
        detector = CrackDetector(input_size=640, conf_threshold=0.25, iou_threshold=0.45)
        raw = np.zeros((1, 5, 2), dtype=np.float32)
        # Input coordinates: [cx, cy, w, h, crack_score].
        raw[0, :, 0] = [320, 160, 100, 50, 0.90]
        raw[0, :, 1] = [100, 100, 20, 20, 0.10]
        session = FakeSession(raw)
        detector.session = session
        detector.input_name = 'images'
        # 1280 x 640 original: x doubles, y is unchanged.
        image = np.zeros((640, 1280, 3), dtype=np.uint8)
        out = detector.analyze(image)
        self.assertEqual(out['status'], 'ready')
        self.assertTrue(out['detected'])
        self.assertAlmostEqual(out['confidence'], 0.90)
        self.assertEqual(out['metrics']['num_detections'], 1)
        box = out['metrics']['detections'][0]
        self.assertEqual((box['x'], box['y'], box['width'], box['height']), (540, 135, 200, 50))
        self.assertEqual(box['class_name'], 'crack')
        self.assertEqual(session.input.shape, (1, 3, 640, 640))
        self.assertEqual(session.input.dtype, np.float32)
        self.assertGreaterEqual(float(session.input.min()), 0.0)
        self.assertLessEqual(float(session.input.max()), 1.0)
        self.assertIn('detections 1', out['metrics']['summary'])
        self.assertIn('max confidence 0.900', out['metrics']['summary'])

        # A real model run with no retained boxes is a ready negative, not not_ready.
        session.output = np.zeros((1, 5, 2), dtype=np.float32)
        none = detector.analyze(image)
        self.assertEqual(none['status'], 'ready')
        self.assertFalse(none['detected'])
        self.assertIsNone(none['confidence'])
        self.assertEqual(none['metrics']['detections'], [])
        self.assertEqual(detector.last_overlay, None)

    def test_invalid_model_output_is_reported_as_error(self):
        detector = CrackDetector()
        detector.session = FakeSession(np.zeros((1, 7, 3), dtype=np.float32))
        detector.input_name = 'images'
        out = detector.analyze(np.zeros((20, 20, 3), dtype=np.uint8))
        self.assertEqual(out['status'], 'error')
        self.assertEqual(out['reason'], 'inference_failed')
        self.assertIsNone(out['detected'])

    @unittest.skipUnless(importlib.util.find_spec('onnxruntime') and MODEL.is_file(),
                         'existing crack model or onnxruntime not installed')
    def test_existing_project_model_runs_on_project_texture(self):
        detector = CrackDetector(MODEL)
        self.assertIsNone(detector.load_error)
        image = cv2.imdecode(np.fromfile(str(ROOT / 'Assets' / 'Data' / 'Flaw' / 'Crack' / '裂缝12.png'), dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertIsNotNone(image)
        out = detector.analyze(image)
        self.assertEqual(out['status'], 'ready')
        self.assertIsInstance(out['detected'], bool)
        self.assertEqual(out['metrics']['model'], 'best.onnx')
        self.assertEqual(out['metrics']['original_shape'], list(image.shape[:2]))
        self.assertEqual(out['metrics']['num_detections'], len(out['metrics']['detections']))
        for box in out['metrics']['detections']:
            self.assertGreater(box['confidence'], 0.25)
            self.assertGreater(box['width'], 0)
            self.assertGreater(box['height'], 0)
            self.assertEqual(box['class_name'], 'crack')
        if out['detected']:
            self.assertIsInstance(out['confidence'], float)
            self.assertEqual(detector.last_overlay.shape, image.shape)
            self.assertFalse(np.array_equal(detector.last_overlay, image))
        else:
            self.assertIsNone(out['confidence'])

    def test_service_frame_combines_water_mask_and_crack_boxes(self):
        class MaskAdapter(WaterAdapter):
            def predict(self, image, **kwargs):
                mask = np.zeros(image.shape[:2], dtype=bool)
                mask[120:200, 250:400] = True
                return {'masks': [mask], 'confidences': [0.9]}

        state = build_state({'water': {'adapter': MaskAdapter()}})
        raw = np.zeros((1, 5, 1), dtype=np.float32)
        raw[0, :, 0] = [320, 160, 100, 50, 0.90]
        state.crack.session = FakeSession(raw)
        state.crack.input_name = 'images'
        meta = {'run_id': 'r', 'sample_id': 'f', 'timestamp_s': 1, 'clock_type': 'simulation',
                'position_m': 2, 'camera_id': 'Camera1', 'imaging_profile': 'p'}
        self.assertTrue(state.frame(np.full((640, 640, 3), 100, dtype=np.uint8), meta))
        results = {entry['type']: entry for entry in state.latest()['results']}
        self.assertEqual(results['water']['status'], 'ready')
        self.assertEqual(results['crack']['status'], 'ready')
        self.assertTrue(results['crack']['detected'])
        self.assertEqual(results['crack']['metrics']['detections'][0]['width'], 100)
        overlay = cv2.imdecode(np.frombuffer(state.visual_overlay(meta), np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(overlay.shape, (640, 640, 3))
        # Crack box border is drawn over the water tint (fixed orange BGR).
        self.assertEqual(tuple(int(v) for v in overlay[160, 270]), (0, 165, 255))
        # A different sample id cannot fetch the current overlay.
        self.assertIsNone(state.visual_overlay({**meta, 'sample_id': 'other'}))

    def test_schema_allows_crack_confidence_and_summary(self):
        value = result('crack', 'ready', detected=False, metrics={
            'num_detections': 0, 'detections': []})
        self.assertIsNone(value['confidence'])
        self.assertIn('detections 0', value['metrics']['summary'])


if __name__ == '__main__':
    unittest.main()
