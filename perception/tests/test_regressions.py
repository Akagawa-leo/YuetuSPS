import json
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

import cv2
import numpy as np

from perception.audio import AudioDetector, AudioStream
from perception.light import LightDetector
from perception.schema import result
from perception.service import PerceptionState, build_state, make_server
from perception.water import WaterAdapter, WaterDetector


def bgr(shape, value):
    return np.full((*shape, 3), value, dtype=np.uint8)


def wav(rate, channels, bits, block_align, frames, *, extensible=False, valid_bits=None, fmt_tag=1):
    if extensible:
        valid = bits if valid_bits is None else valid_bits
        fmt = struct.pack('<HHIIHHHHI', 0xFFFE, channels, rate, rate * block_align,
                          block_align, bits, 22, valid, 3)
        fmt += bytes.fromhex('0100000000001000800000aa00389b71')
    else:
        fmt = struct.pack('<HHIIHH', fmt_tag, channels, rate, rate * block_align, block_align, bits)
    def chunk(tag, payload):
        return tag + struct.pack('<I', len(payload)) + payload + (b'\0' if len(payload) % 2 else b'')
    body = b'WAVE' + chunk(b'fmt ', fmt) + chunk(b'data', frames)
    return b'RIFF' + struct.pack('<I', len(body)) + body


class SignalTests(unittest.TestCase):
    def test_decimation_band_limits_unity_rate_audio(self):
        rate = 48000
        time = np.arange(rate) / rate
        detector = AudioDetector(is_test_fixture=True)
        meta = {'run_id': 'r', 'sample_id': 's', 'clock_type': 'local_capture', 'timestamp_s': 0}
        low = detector.analyze_window(0.2 * np.sin(2 * np.pi * 1000 * time), rate, meta)
        high = detector.analyze_window(0.2 * np.sin(2 * np.pi * 12000 * time), rate, meta)
        alias_near_2k = detector.analyze_window(0.2 * np.sin(2 * np.pi * 18000 * time), rate, meta)
        for out in (low, high, alias_near_2k):
            self.assertEqual(out['status'], 'not_ready')
            self.assertEqual(out['metrics']['feature_version'], 'v1')
        self.assertLess(max(high['metrics']['log_mel_mean']),
                        max(low['metrics']['log_mel_mean']) - 15)
        self.assertLess(max(alias_near_2k['metrics']['log_mel_mean']),
                        max(low['metrics']['log_mel_mean']) - 15)

    def test_wav_24bit_multichannel_and_reject_padded_containers(self):
        rate = 16000
        detector = AudioDetector()
        # Valid packed 24-bit mono: 0.25 full scale sine.
        points = np.sin(2 * np.pi * 100 * np.arange(rate) / rate) * 0.25
        values = np.round(points * 8388607).astype(np.int32)
        raw = b''.join(struct.pack('<i', int(v))[:3] for v in values)
        # Valid packed 16-bit stereo: constant +0.5 and +0.25 -> mono +0.375.
        stereo = np.column_stack((np.full(rate, 16384, dtype='<i2'), np.full(rate, 8192, dtype='<i2')))
        with tempfile.TemporaryDirectory() as folder:
            packed = Path(folder) / 'packed24.wav'
            packed.write_bytes(wav(rate, 1, 24, 3, raw))
            result24 = list(detector.iter_wav_results(packed))
            self.assertEqual(len(result24), 1)
            self.assertEqual(result24[0]['status'], 'not_ready')
            self.assertAlmostEqual(result24[0]['metrics']['rms'], 0.25 / np.sqrt(2), delta=0.002)

            multi = Path(folder) / 'stereo.wav'
            multi.write_bytes(wav(rate, 2, 16, 4, stereo.tobytes()))
            result_stereo = list(detector.iter_wav_results(multi))
            self.assertEqual(len(result_stereo), 1)
            self.assertAlmostEqual(result_stereo[0]['metrics']['rms'], 0.375, delta=0.001)

            # A 24-bit sample in a 32-bit padded container must not be decoded
            # as packed 32-bit data or silently stretched.
            padded = Path(folder) / 'padded.wav'
            padded.write_bytes(wav(rate, 1, 24, 4, values.astype('<i4').tobytes()))
            refused = list(detector.iter_wav_results(padded))
            self.assertEqual(refused[0]['status'], 'invalid_input')
            self.assertEqual(refused[0]['reason'], 'wav_unreadable')

            extensible = Path(folder) / 'extensible.wav'
            extensible.write_bytes(wav(rate, 1, 32, 4, values.astype('<i4').tobytes(),
                                       extensible=True, valid_bits=24))
            refused = list(detector.iter_wav_results(extensible))
            self.assertEqual(refused[0]['status'], 'invalid_input')
            self.assertEqual(refused[0]['reason'], 'wav_unreadable')


class ReferenceAndSummaryTests(unittest.TestCase):
    def test_hand_authored_reference_schema_accepts_cell_means(self):
        reference = {'reference_version': '1.0', 'records': [{
            'camera_id': 'left', 'imaging_profile': 'p', 'position_m': 5.0,
            'image_shape': [20, 20], 'grid': {'rows': 2, 'cols': 2},
            'cells': [{'row': r, 'col': c, 'mean_brightness': 100}
                      for r in range(2) for c in range(2)],
        }]}
        meta = {'run_id': 'r', 'sample_id': 's', 'timestamp_s': 2,
                'clock_type': 'simulation', 'position_m': 5.2,
                'camera_id': 'left', 'imaging_profile': 'p'}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'manual.json'
            path.write_text(json.dumps(reference), encoding='utf-8')
            detector = LightDetector(grid=(2, 2))
            detector.load_references(path)
            out = detector.analyze(bgr((20, 20), 100), meta)
            self.assertEqual(out['status'], 'ready')
            self.assertFalse(out['detected'])
            self.assertAlmostEqual(out['metrics']['relative_brightness'], 1.0)
            self.assertTrue(out['metrics']['summary'].startswith('brightness 100.0/255'))
            self.assertIn('relative 1.000', out['metrics']['summary'])
            self.assertIn('confirmed grid anomalies 0', out['metrics']['summary'])
            self.assertIn('valid cells 4/4', out['metrics']['summary'])

        # Explicitly zero valid pixels in every reference cell is unusable and
        # reports a specific reason rather than silently judging.
        for cell in reference['records'][0]['cells']:
            cell['valid_pixels'] = 0
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'invalid.json'
            path.write_text(json.dumps(reference), encoding='utf-8')
            detector = LightDetector(grid=(2, 2))
            detector.load_references(path)
            out = detector.analyze(bgr((20, 20), 100), meta)
            self.assertEqual(out['status'], 'uncalibrated')
            self.assertEqual(out['reason'], 'insufficient_reference_pixels')

    def test_result_summaries_surface_actionable_metrics_without_scores_when_unknown(self):
        water = result('water', 'ready', detected=True, metrics={
            'coverage': 0.125, 'mask_area_px': 50, 'valid_pixels': 400, 'confidence': None})
        self.assertIn('coverage 12.5%', water['metrics']['summary'])
        self.assertIn('area 50/400 px', water['metrics']['summary'])
        sound = result('sound', 'not_ready', metrics={'rms_dbfs': -36.3, 'feature_dim': 54})
        self.assertIn('rms -36.3 dBFS', sound['metrics']['summary'])
        self.assertIsNone(sound['anomaly_score'])
        self.assertNotIn('threshold', sound['metrics']['summary'])
        scored = result('sound', 'ready', detected=False, anomaly_score=0.4,
                        metrics={'rms_dbfs': -30.0, 'feature_dim': 54, 'threshold': 0.7})
        self.assertIn('threshold 0.7', scored['metrics']['summary'])
        self.assertEqual(scored['anomaly_score'], 0.4)


class ServiceRegressionTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0

    def test_ready_water_overlay_and_summary_identity_staleness(self):
        class Half(WaterAdapter):
            name = 'test-only-adapter'

            def predict(self, image, **kwargs):
                mask = np.zeros(image.shape[:2], dtype=bool)
                mask[:image.shape[0] // 2, :image.shape[1] // 2] = True
                return {'masks': [mask], 'confidences': [0.9]}

        state = build_state({'water': {'adapter': Half()}})
        state.now = lambda: self.now
        server = make_server(state, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        opener = build_opener(ProxyHandler({}))
        base = f'http://127.0.0.1:{server.server_port}'
        meta = {'run_id': 'r', 'sample_id': 'f1', 'timestamp_s': 1, 'clock_type': 'simulation',
                'camera_id': 'left', 'imaging_profile': 'p'}
        ok, encoded = cv2.imencode('.png', bgr((20, 20), 80))
        self.assertTrue(ok)
        try:
            request = Request(base + '/perception/frame?' + urlencode(meta), encoded.tobytes(),
                              {'Content-Type': 'image/png'})
            with opener.open(request, timeout=2) as response:
                self.assertEqual(response.status, 202)
            with opener.open(base + '/perception/latest?' + urlencode({'run_id': 'r'}), timeout=2) as response:
                water = json.load(response)['results'][0]
            self.assertEqual(water['status'], 'ready')
            self.assertTrue(water['detected'])
            self.assertIn('coverage 25.0%', water['metrics']['summary'])
            with opener.open(base + '/perception/water-overlay?' + urlencode(
                    {'run_id': 'r', 'sample_id': 'f1'}), timeout=2) as response:
                self.assertEqual(response.headers.get_content_type(), 'image/png')
                overlay = cv2.imdecode(np.frombuffer(response.read(), np.uint8), cv2.IMREAD_COLOR)
            self.assertEqual(overlay.shape, (20, 20, 3))
            with self.assertRaises(HTTPError) as caught:
                opener.open(base + '/perception/water-overlay?' + urlencode(
                    {'run_id': 'r', 'sample_id': 'wrong'}), timeout=2)
            self.assertEqual(caught.exception.code, 404)
            self.now += 6
            with self.assertRaises(HTTPError) as caught:
                opener.open(base + '/perception/water-overlay?' + urlencode(
                    {'run_id': 'r', 'sample_id': 'f1'}), timeout=2)
            self.assertEqual(caught.exception.code, 404)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_frame_outage_resets_light_consecutive_valid_frames(self):
        state = build_state({})
        state.now = lambda: self.now
        meta = {'run_id': 'r', 'sample_id': 's', 'timestamp_s': 0, 'clock_type': 'simulation',
                'position_m': 5, 'camera_id': 'left', 'imaging_profile': 'p'}
        reference = bgr((20, 20), 100)
        dark = bgr((20, 20), 40)
        state.light.record_reference(reference, {**meta, 'timestamp_s': 0}, normal_confirmed=True)
        for timestamp in (1, 2):
            self.assertTrue(state.frame(dark, {**meta, 'sample_id': f'f{timestamp}', 'timestamp_s': timestamp}))
            light = state.latest()['results'][1]
            self.assertFalse(light['detected'])
            self.assertEqual(light['metrics']['grid_cells'][0]['dark_streak'], timestamp)
        self.now += 6
        self.assertTrue(state.frame(dark, {**meta, 'sample_id': 'f3', 'timestamp_s': 3}))
        light = state.latest()['results'][1]
        self.assertEqual(light['status'], 'ready')
        self.assertFalse(light['detected'])
        self.assertEqual(light['metrics']['grid_cells'][0]['dark_streak'], 1)

    def test_audio_gap_clears_old_window_and_staleness_recreates_stream(self):
        state = build_state({})
        state.now = lambda: self.now
        rate = 16000
        meta = {'run_id': 'r', 'sample_id': 'a0', 'timestamp_s': 0, 'clock_type': 'local_capture'}
        self.assertTrue(state.pcm(np.zeros(rate, dtype='<f4'), rate, meta))
        self.assertEqual(state.latest()['results'][2]['status'], 'not_ready')  # silent, not no_input
        old_stream = state.audio_stream
        # A timestamp gap clears the previous window; a partial new chunk cannot show it again.
        self.assertTrue(state.pcm(np.zeros(rate // 4, dtype='<f4'), rate,
                                  {**meta, 'sample_id': 'a1', 'timestamp_s': 2.0}))
        sound = state.latest()['results'][2]
        self.assertEqual(sound['status'], 'no_input')
        self.assertEqual(sound['reason'], 'no_recent_audio_window')
        self.now += 6
        self.assertEqual(state.latest()['results'][2]['status'], 'no_input')
        self.assertTrue(state.pcm(np.zeros(rate // 4, dtype='<f4'), rate,
                                  {**meta, 'sample_id': 'a2', 'timestamp_s': 2.25}))
        self.assertIsNot(state.audio_stream, old_stream)
        self.assertIsInstance(state.audio_stream, AudioStream)


if __name__ == '__main__':
    unittest.main()
