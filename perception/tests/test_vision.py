import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from perception.light import REFERENCE_VERSION, LightDetector
from perception.water import (
    WaterAdapter,
    WaterDetector,
    letterbox_map,
    letterbox_preprocess,
    map_mask_to_original,
    render_overlay,
    union_masks,
)


def bgr(shape=(40, 60), value=80):
    return np.full((shape[0], shape[1], 3), value, dtype=np.uint8)


def light_meta(**overrides):
    meta = {
        'run_id': 'run-1',
        'sample_id': 'frame-1',
        'timestamp_s': 1.0,
        'clock_type': 'simulation',
        'position_m': 10.0,
        'camera_id': 'left',
        'imaging_profile': 'tunnel-fixed',
    }
    meta.update(overrides)
    return meta


class FakeWaterAdapter(WaterAdapter):
    """Explicit test double: deterministic mask, no weights, no inference."""

    name = 'fake'

    def __init__(self, output):
        self.output = output
        self.prepared = None

    def infer(self, prepared_input):
        self.prepared = prepared_input
        return self.output

    def decode(self, outputs, *, mapping, original_shape=None,
               conf_threshold=0.25, mask_threshold=0.5):
        return outputs


class WaterTests(unittest.TestCase):
    def test_missing_model_is_not_ready_not_empty_no_water(self):
        detector = WaterDetector()
        out = detector.analyze(bgr())
        self.assertEqual(out['type'], 'water')
        self.assertEqual(out['status'], 'not_ready')
        self.assertEqual(out['reason'], 'model_missing')
        self.assertIsNone(out['detected'])
        self.assertIsNone(out['confidence'])
        self.assertFalse(out['is_test_fixture'])
        self.assertIsNone(detector.last_overlay)
        self.assertEqual(out['metrics']['original_shape'], [40, 60])
        self.assertEqual(out['metrics']['preprocess']['input_shape'], [640, 640])

        configured = WaterDetector(model_path='weights-missing.onnx').analyze(bgr())
        self.assertEqual(configured['status'], 'not_ready')
        self.assertEqual(configured['reason'], 'model_adapter_missing')
        self.assertIsNone(configured['detected'])

    def test_no_and_invalid_image(self):
        detector = WaterDetector()
        self.assertEqual(detector.analyze(None)['status'], 'no_input')
        self.assertEqual(detector.analyze(None)['reason'], 'no_image')
        self.assertEqual(detector.analyze(np.zeros((8, 8), dtype=np.uint8))['status'], 'invalid_input')
        self.assertEqual(detector.analyze(np.zeros((8, 8, 3), dtype=np.float32))['status'], 'invalid_input')

    def test_fixture_mask_requires_explicit_test_mode_and_computes_coverage(self):
        image = bgr((32, 48), 50)
        mask = np.zeros((32, 48), dtype=bool)
        mask[0:8, 0:12] = True  # 96 pixels of 1536 -> 1/16
        detector = WaterDetector()

        reject_no_mode = detector.analyze(image, fixture_mask=mask, test_mode=False)
        self.assertEqual(reject_no_mode['status'], 'invalid_input')
        self.assertEqual(reject_no_mode['reason'], 'test_mode_required')
        self.assertIsNone(reject_no_mode['detected'])

        reject_no_mask = detector.analyze(image, fixture_mask=None, test_mode=True)
        self.assertEqual(reject_no_mask['status'], 'invalid_input')
        self.assertEqual(reject_no_mask['reason'], 'fixture_mask_missing')

        wrong_shape = detector.analyze(image, fixture_mask=np.ones((4, 4), dtype=bool), test_mode=True)
        self.assertEqual(wrong_shape['status'], 'invalid_input')
        self.assertEqual(wrong_shape['reason'], 'fixture_mask_shape_mismatch')

        out = detector.analyze(image, fixture_mask=mask, test_mode=True)
        self.assertEqual(out['status'], 'ready')
        self.assertTrue(out['detected'])
        self.assertTrue(out['is_test_fixture'])
        self.assertIsNone(out['confidence'])
        self.assertEqual(out['metrics']['mask_area_px'], 96)
        self.assertEqual(out['metrics']['valid_pixels'], 32 * 48)
        self.assertAlmostEqual(out['metrics']['coverage'], 96 / (32 * 48))
        self.assertEqual(detector.last_overlay.shape, image.shape)
        self.assertFalse(np.array_equal(detector.last_overlay[0, 0], image[0, 0]))
        self.assertTrue(np.array_equal(detector.last_overlay[20, 30], image[20, 30]))
        np.testing.assert_array_equal(detector.last_mask, mask)

        empty = np.zeros((32, 48), dtype=bool)
        empty_out = detector.analyze(image, fixture_mask=empty, test_mode=True)
        self.assertEqual(empty_out['status'], 'ready')
        self.assertFalse(empty_out['detected'])
        self.assertEqual(empty_out['metrics']['coverage'], 0.0)
        self.assertIsNone(detector.last_overlay)

    def test_letterbox_mapping_and_mask_restoration_helpers(self):
        mapping = letterbox_map((80, 120), (64, 64))
        self.assertEqual(mapping['original_shape'], [80, 120])
        self.assertEqual(mapping['input_shape'], [64, 64])
        self.assertEqual(mapping['resized_shape'], [43, 64])
        self.assertEqual(mapping['pad_top'], 10)
        self.assertEqual(mapping['pad_left'], 0)
        image = bgr((80, 120), 30)
        padded, computed = letterbox_preprocess(image, (64, 64))
        self.assertEqual(padded.shape, (64, 64, 3))
        self.assertEqual(computed, mapping)
        self.assertTrue(np.all(padded[:10] == 114))

        input_mask = np.zeros((64, 64), dtype=bool)
        input_mask[10:10 + 43, 0:64] = True
        restored = map_mask_to_original(input_mask, mapping, threshold=0.5)
        self.assertEqual(restored.shape, (80, 120))
        self.assertTrue(restored.all())

        padding_only = np.zeros((64, 64), dtype=bool)
        padding_only[0:10, :] = True  # letterbox padding must be discarded
        self.assertFalse(map_mask_to_original(padding_only, mapping).any())

        half = np.zeros((64, 64), dtype=bool)
        half[10:10 + 21, 0:32] = True
        half_restored = map_mask_to_original(half, mapping)
        self.assertTrue(half_restored[0, 0])
        self.assertFalse(half_restored[-1, -1])
        self.assertAlmostEqual(half_restored.mean(), 0.25, delta=0.03)

        merged = union_masks([half, input_mask], shape=(64, 64))
        self.assertEqual(merged.shape, (64, 64))
        self.assertTrue(merged[10, 0])
        self.assertTrue(merged[50, 60])
        self.assertTrue(union_masks([], shape=(3, 4)).shape == (3, 4))
        self.assertFalse(union_masks([], shape=(3, 4)).any())
        with self.assertRaises(ValueError):
            union_masks([np.ones((2, 2), dtype=bool)], shape=(3, 3))

    def test_overlay_helper_preserves_unmasked_pixels(self):
        image = bgr((20, 20), 100)
        mask = np.zeros((20, 20), dtype=bool)
        mask[5:10, 5:10] = True
        overlay = render_overlay(image, mask, color=(0, 0, 255), alpha=0.5)
        self.assertEqual(overlay.shape, image.shape)
        self.assertTrue(np.array_equal(overlay[0, 0], image[0, 0]))
        self.assertFalse(np.array_equal(overlay[7, 7], image[7, 7]))

    def test_adapter_protocol_restores_original_coordinates_and_confidence(self):
        image = bgr((40, 60), 90)
        input_size = (64, 64)
        mapping = letterbox_map((40, 60), input_size)
        resized_h, resized_w = mapping['resized_shape']
        mask = np.zeros((64, 64), dtype=np.uint8)
        mask[mapping['pad_top']:mapping['pad_top'] + resized_h // 2,
             mapping['pad_left']:mapping['pad_left'] + resized_w // 2] = 1
        adapter = FakeWaterAdapter({'masks': [mask], 'confidences': [0.91]})
        detector = WaterDetector(adapter=adapter, input_size=input_size, conf_threshold=0.5)
        out = detector.analyze(image)
        self.assertEqual(out['status'], 'ready')
        self.assertTrue(out['detected'])
        self.assertFalse(out['is_test_fixture'])
        self.assertEqual(adapter.prepared.shape, (64, 64, 3))
        self.assertEqual(out['confidence'], 0.91)
        self.assertEqual(out['metrics']['source'], 'fake')
        self.assertEqual(out['metrics']['union_area_px'], out['metrics']['mask_area_px'])
        self.assertAlmostEqual(out['metrics']['coverage'], 0.25, delta=0.03)
        self.assertEqual(detector.last_overlay.shape, image.shape)
        self.assertIsNotNone(detector.last_mask)

        # Low confidence masks are filtered; an empty prediction is a real
        # ready "no water" result, unlike a missing model.
        low_adapter = FakeWaterAdapter({'masks': [mask], 'confidences': [0.1]})
        low = WaterDetector(adapter=low_adapter, input_size=input_size, conf_threshold=0.5).analyze(image)
        self.assertEqual(low['status'], 'ready')
        self.assertFalse(low['detected'])
        self.assertIsNone(low['confidence'])
        self.assertEqual(low['metrics']['num_masks'], 1)
        self.assertEqual(low['metrics']['num_kept_masks'], 0)

        empty = WaterDetector(adapter=FakeWaterAdapter({'masks': [], 'confidences': []}),
                              input_size=input_size).analyze(image)
        self.assertEqual(empty['status'], 'ready')
        self.assertFalse(empty['detected'])
        self.assertEqual(empty['metrics']['coverage'], 0.0)

    def test_adapter_failures_become_error_results(self):
        class Broken(WaterAdapter):
            def predict(self, image, **kwargs):
                raise RuntimeError('boom')

        out = WaterDetector(adapter=Broken()).analyze(bgr())
        self.assertEqual(out['status'], 'error')
        self.assertEqual(out['reason'], 'inference_failed')
        self.assertIsNone(out['detected'])

        bad_shape = FakeWaterAdapter({'masks': [np.ones((3, 5), dtype=bool)]})
        out = WaterDetector(adapter=bad_shape, input_size=(64, 64)).analyze(bgr((40, 60)))
        self.assertEqual(out['status'], 'error')
        self.assertEqual(out['reason'], 'invalid_adapter_output')


class LightTests(unittest.TestCase):
    def test_constructor_validation(self):
        with self.assertRaises(ValueError):
            LightDetector(grid=(0, 4))
        with self.assertRaises(ValueError):
            LightDetector(roi=(0.5, 0.0, 0.5, 1.0))
        with self.assertRaises(ValueError):
            LightDetector(dark_ratio=1.2, bright_ratio=1.5)
        with self.assertRaises(ValueError):
            LightDetector(consecutive_frames=0)
        with self.assertRaises(TypeError):
            LightDetector(unknown_option=1)
        detector = LightDetector(grid_rows=2, grid_cols=3, normalized_roi=(0.1, 0.2, 0.9, 0.8))
        self.assertEqual((detector.grid_rows, detector.grid_cols), (2, 3))
        self.assertEqual(detector.roi, [0.1, 0.2, 0.9, 0.8])

    def test_no_reference_reports_uncalibrated_with_observed_brightness(self):
        detector = LightDetector()
        out = detector.analyze(bgr((64, 64), 100), light_meta())
        self.assertEqual(out['type'], 'light')
        self.assertEqual(out['status'], 'uncalibrated')
        self.assertEqual(out['reason'], 'reference_missing')
        self.assertIsNone(out['detected'])
        self.assertAlmostEqual(out['metrics']['mean_brightness_0_255'], 100.0)
        self.assertFalse(out['metrics']['brightness_is_lux'])
        self.assertEqual(len(out['metrics']['cells']), 16)
        self.assertEqual(detector.references, [])

    def test_reference_collection_requires_explicit_confirmation_and_round_trips_json(self):
        detector = LightDetector(grid=(2, 2))
        image = bgr((32, 32), 120)
        meta = light_meta(timestamp_s=4.5)
        with self.assertRaises(ValueError):
            detector.record_reference(image, meta, normal_confirmed=False)
        with self.assertRaises(ValueError):
            detector.record_reference(image, light_meta(camera_id=None), normal_confirmed=True)
        with self.assertRaises(ValueError):
            detector.record_reference(None, meta, normal_confirmed=True)
        self.assertEqual(detector.references, [])

        record = detector.record_reference(image, meta, normal_confirmed=True)
        self.assertEqual(record['reference_version'], REFERENCE_VERSION)
        self.assertEqual(record['camera_id'], 'left')
        self.assertEqual(record['position_m'], 10.0)
        self.assertEqual(record['timestamp_s'], 4.5)
        self.assertEqual(len(record['cells']), 4)
        self.assertAlmostEqual(record['cells'][0]['mean_brightness'], 120.0)
        self.assertEqual(len(detector.references), 1)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'nested' / 'normals.json'
            detector.save_references(path)
            payload = json.loads(path.read_text(encoding='utf-8'))
            self.assertEqual(payload['reference_version'], REFERENCE_VERSION)
            self.assertEqual(payload['grid'], {'rows': 2, 'cols': 2})
            loaded = LightDetector(grid=(2, 2))
            loaded.load_references(path)
            self.assertEqual(len(loaded.references), 1)
            self.assertEqual(loaded.references[0]['cells'][0]['mean_brightness'], 120.0)
            out = loaded.analyze(image, meta)
            self.assertEqual(out['status'], 'ready')
            self.assertFalse(out['detected'])
            self.assertAlmostEqual(out['metrics']['relative_brightness'], 1.0, places=4)
            self.assertEqual(out['metrics']['reference_version'], REFERENCE_VERSION)

            payload['reference_version'] = 'future'
            path.write_text(json.dumps(payload), encoding='utf-8')
            with self.assertRaises(ValueError):
                LightDetector().load_references(path)

            # Normal analysis never mutates the reference list.
            loaded.analyze(bgr((32, 32), 200), light_meta(timestamp_s=5.0))
            self.assertEqual(len(loaded.references), 1)
            self.assertEqual(loaded.references[0]['mean_brightness_0_255'], 120.0)

        # Same location within step replaces; a distinct location appends.
        detector.record_reference(image, light_meta(position_m=10.1), normal_confirmed=True)
        self.assertEqual(len(detector.references), 1)
        detector.record_reference(image, light_meta(position_m=12.0), normal_confirmed=True)
        self.assertEqual(len(detector.references), 2)

    def test_dark_and_bright_need_consecutive_valid_frames_and_reset(self):
        detector = LightDetector(grid=(2, 2), consecutive_frames=3,
                                 position_tolerance_m=0.5)
        reference = bgr((40, 40), 100)
        detector.record_reference(reference, light_meta(), normal_confirmed=True)

        dark = bgr((40, 40), 50)
        for second in (2, 3):
            out = detector.analyze(dark, light_meta(timestamp_s=second))
            self.assertEqual(out['status'], 'ready')
            self.assertFalse(out['detected'])
            self.assertIsNone(out['metrics']['anomaly_state'])
            self.assertEqual(out['metrics']['confirmed_anomalies'], [])
        detected = detector.analyze(dark, light_meta(timestamp_s=4))
        self.assertEqual(detected['status'], 'ready')
        self.assertTrue(detected['detected'])
        self.assertEqual(detected['metrics']['anomaly_state'], 'relative_dark')
        self.assertEqual(detected['metrics']['anomaly_grid'],
                         [['relative_dark', 'relative_dark'],
                          ['relative_dark', 'relative_dark']])
        self.assertEqual(len(detected['metrics']['confirmed_anomalies']), 4)

        # Returning to normal clears the anomaly and streaks.
        normal = detector.analyze(reference, light_meta(timestamp_s=5))
        self.assertEqual(normal['status'], 'ready')
        self.assertFalse(normal['detected'])
        self.assertIsNone(normal['metrics']['anomaly_state'])

        # Bright anomaly also requires three consecutive frames.
        bright = bgr((40, 40), 150)
        for second in (6, 7):
            out = detector.analyze(bright, light_meta(timestamp_s=second))
            self.assertFalse(out['detected'])
        detected = detector.analyze(bright, light_meta(timestamp_s=8))
        self.assertTrue(detected['detected'])
        self.assertEqual(detected['metrics']['anomaly_state'], 'relative_bright')

        # Invalid observation resets the consecutive streak.
        for second in (9, 10):
            self.assertFalse(detector.analyze(dark, light_meta(timestamp_s=second))['detected'])
        invalid = detector.analyze(None, light_meta(timestamp_s=11))
        self.assertEqual(invalid['status'], 'no_input')
        for second in (12, 13):
            self.assertFalse(detector.analyze(dark, light_meta(timestamp_s=second))['detected'])
        self.assertTrue(detector.analyze(dark, light_meta(timestamp_s=14))['detected'])

    def test_strict_matching_by_camera_profile_location_resolution_roi_and_grid(self):
        detector = LightDetector(grid=(2, 2), position_tolerance_m=0.5,
                                 roi=(0.0, 0.0, 1.0, 1.0))
        reference = bgr((40, 40), 100)
        detector.record_reference(reference, light_meta(position_m=10.0), normal_confirmed=True)

        out = detector.analyze(reference, light_meta(position_m=10.6))
        self.assertEqual(out['status'], 'uncalibrated')
        self.assertEqual(out['reason'], 'position_out_of_tolerance')
        self.assertIsNone(out['detected'])
        self.assertAlmostEqual(out['metrics']['mean_brightness_0_255'], 100.0)

        out = detector.analyze(reference, light_meta(position_m=10.5))
        self.assertEqual(out['status'], 'ready')  # inclusive tolerance

        out = detector.analyze(reference, light_meta(camera_id='right'))
        self.assertEqual(out['status'], 'uncalibrated')
        self.assertEqual(out['reason'], 'camera_mismatch')

        out = detector.analyze(reference, light_meta(imaging_profile='other'))
        self.assertEqual(out['status'], 'uncalibrated')
        self.assertEqual(out['reason'], 'imaging_profile_mismatch')

        out = detector.analyze(bgr((40, 60), 100), light_meta())
        self.assertEqual(out['status'], 'uncalibrated')
        self.assertEqual(out['reason'], 'resolution_mismatch')

        out = detector.analyze(reference, {'run_id': 'r', 'sample_id': 's', 'timestamp_s': 2,
                                           'clock_type': 'simulation', 'position_m': 10.0,
                                           'camera_id': 'left'})
        self.assertEqual(out['status'], 'uncalibrated')
        self.assertEqual(out['reason'], 'meta_incomplete')
        self.assertIn('mean_brightness_0_255', out['metrics'])

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'refs.json'
            detector.save_references(path)

            different_roi = LightDetector(grid=(2, 2), roi=(0.1, 0.1, 0.9, 0.9))
            different_roi.load_references(path)
            out = different_roi.analyze(reference, light_meta())
            self.assertEqual(out['status'], 'uncalibrated')
            self.assertEqual(out['reason'], 'roi_mismatch')

            different_grid = LightDetector(grid=(4, 4), roi=(0.0, 0.0, 1.0, 1.0))
            different_grid.load_references(path)
            out = different_grid.analyze(reference, light_meta())
            self.assertEqual(out['status'], 'uncalibrated')
            self.assertEqual(out['reason'], 'grid_mismatch')

        # Nearest eligible location wins.
        detector.record_reference(bgr((40, 40), 80), light_meta(position_m=12.0), normal_confirmed=True)
        near_twelve = detector.analyze(bgr((40, 40), 80), light_meta(position_m=11.6))
        self.assertEqual(near_twelve['status'], 'ready')
        self.assertAlmostEqual(near_twelve['metrics']['position_error_m'], 0.4, places=6)
        self.assertEqual(near_twelve['metrics']['reference_position_m'], 12.0)

        # Changing time context (invalid frame) resets a pending streak.
        for second in (1, 2):
            detector.analyze(bgr((40, 40), 40), light_meta(position_m=10.0, timestamp_s=second))
        detector.analyze(None, light_meta(position_m=10.0, timestamp_s=3))
        for second in (4, 5):
            self.assertFalse(detector.analyze(
                bgr((40, 40), 40), light_meta(position_m=10.0, timestamp_s=second))['detected'])
        self.assertTrue(detector.analyze(
            bgr((40, 40), 40), light_meta(position_m=10.0, timestamp_s=6))['detected'])

    def test_roi_valid_pixels_and_distribution_metrics(self):
        image = np.zeros((40, 40, 3), dtype=np.uint8)
        image[:, :] = 20
        image[10:30, 10:30] = 200
        detector = LightDetector(grid=(2, 2), roi=(0.25, 0.25, 0.75, 0.75),
                                 min_valid_luminance=1.0)
        out = detector.analyze(image, light_meta())
        self.assertEqual(out['status'], 'uncalibrated')
        metrics = out['metrics']
        self.assertEqual(metrics['roi'], [0.25, 0.25, 0.75, 0.75])
        self.assertEqual(metrics['roi_pixel_count'], 400)
        self.assertEqual(metrics['valid_pixels'], 400)
        self.assertEqual(metrics['total_pixels'], 1600)
        self.assertAlmostEqual(metrics['valid_pixel_ratio'], 0.25)
        self.assertAlmostEqual(metrics['roi_valid_ratio'], 1.0)
        self.assertAlmostEqual(metrics['mean_brightness_0_255'], 200.0)
        self.assertAlmostEqual(metrics['median_brightness_0_255'], 200.0)
        self.assertAlmostEqual(metrics['p05_brightness_0_255'], 200.0)
        self.assertAlmostEqual(metrics['p95_brightness_0_255'], 200.0)
        self.assertEqual(len(metrics['cells']), 4)

        all_zero = bgr((20, 20), 0)
        zero_out = detector.analyze(all_zero, light_meta())
        self.assertEqual(zero_out['status'], 'uncalibrated')
        self.assertEqual(zero_out['reason'], 'no_valid_pixels')
        self.assertEqual(zero_out['metrics']['valid_pixels'], 0)

    def test_near_zero_reference_cells_are_not_ratio_judged(self):
        detector = LightDetector(grid=(1, 2), dark_ratio=0.8, bright_ratio=1.2,
                                 consecutive_frames=1, min_reference_brightness=1.0)
        reference = np.zeros((40, 40, 3), dtype=np.uint8)
        reference[:, 20:] = 100
        detector.record_reference(reference, light_meta(), normal_confirmed=True)

        current = np.zeros((40, 40, 3), dtype=np.uint8)
        current[:, 20:] = 150
        out = detector.analyze(current, light_meta(timestamp_s=2))
        self.assertEqual(out['status'], 'ready')
        self.assertTrue(out['detected'])
        self.assertEqual(out['metrics']['relative_grid'][0][0], None)
        self.assertAlmostEqual(out['metrics']['relative_grid'][0][1], 1.5, places=4)
        self.assertEqual(out['metrics']['anomaly_grid'],
                         [[None, 'relative_bright']])
        first_cell = out['metrics']['grid_cells'][0]
        self.assertEqual(first_cell['reason'], 'near_zero_reference')
        self.assertIsNone(first_cell['ratio'])
        self.assertEqual(out['metrics']['valid_cells'], 1)

        # All reference cells near zero -> no valid judgment possible.
        black_detector = LightDetector(grid=(1, 2), min_reference_brightness=1.0)
        black_detector.record_reference(
            np.zeros((20, 20, 3), dtype=np.uint8), light_meta(), normal_confirmed=True)
        out = black_detector.analyze(
            np.zeros((20, 20, 3), dtype=np.uint8), light_meta(timestamp_s=2))
        self.assertEqual(out['status'], 'uncalibrated')
        self.assertEqual(out['reason'], 'insufficient_valid_cells')
        self.assertIsNone(out['detected'])

    def test_unjudged_frame_clears_that_cells_streak(self):
        detector = LightDetector(grid=(1, 2), consecutive_frames=2,
                                 min_valid_luminance=1.0)
        reference = bgr((30, 30), 100)
        detector.record_reference(reference, light_meta(), normal_confirmed=True)

        dark_left = bgr((30, 30), 100)
        dark_left[:, :15] = 50
        out = detector.analyze(dark_left, light_meta(timestamp_s=2))
        self.assertFalse(out['detected'])
        self.assertEqual(out['metrics']['grid_cells'][0]['dark_streak'], 1)

        # Left cell is below min_valid_luminance -> unjudged, so its streak resets.
        unjudged_left = bgr((30, 30), 100)
        unjudged_left[:, :15] = 0
        out = detector.analyze(unjudged_left, light_meta(timestamp_s=3))
        self.assertEqual(out['status'], 'ready')
        self.assertFalse(out['detected'])
        self.assertEqual(out['metrics']['grid_cells'][0]['reason'],
                         'insufficient_current_pixels')
        self.assertEqual(out['metrics']['grid_cells'][0]['dark_streak'], 0)

        # A single dark frame after the gap must not confirm; the next one does.
        out = detector.analyze(dark_left, light_meta(timestamp_s=4))
        self.assertFalse(out['detected'])
        self.assertEqual(out['metrics']['grid_cells'][0]['dark_streak'], 1)
        out = detector.analyze(dark_left, light_meta(timestamp_s=5))
        self.assertTrue(out['detected'])
        self.assertEqual(out['metrics']['anomaly_grid'], [['relative_dark', None]])

    def test_invalid_meta_and_image_statuses(self):
        detector = LightDetector()
        self.assertEqual(detector.analyze(bgr(), 'not-a-dict')['reason'], 'invalid_meta')
        self.assertEqual(detector.analyze(np.zeros((4, 4), dtype=np.float32), light_meta())['status'],
                         'invalid_input')
        # A missing matching field reports observed brightness, not a judgment.
        out = detector.analyze(bgr(), {'run_id': 'r', 'sample_id': 's', 'timestamp_s': 1,
                                       'clock_type': 'simulation', 'camera_id': 'left',
                                       'imaging_profile': 'p', 'position_m': None})
        self.assertEqual(out['status'], 'uncalibrated')
        self.assertEqual(out['reason'], 'meta_incomplete')
        self.assertIsNotNone(out['metrics']['mean_brightness_0_255'])


if __name__ == '__main__':
    unittest.main()
