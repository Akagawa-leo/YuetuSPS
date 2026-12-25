import json
import unittest
from pathlib import Path

import numpy as np

from perception.audio import (
    FEATURE_VERSION,
    AudioDetector,
    AudioStream,
    FeatureNormalizer,
    ScoringAdapter,
)
from perception.schema import result


SAMPLE_RATE = 16000
WAV_FIXTURE = Path(__file__).resolve().parents[2] / 'Assets' / 'Data' / 'Sound' / 'fan.wav'


def tone(seconds=1.0, rate=SAMPLE_RATE, frequency=440.0, amplitude=0.2):
    t = np.arange(int(round(seconds * rate)), dtype=np.float64) / rate
    return amplitude * np.sin(2.0 * np.pi * frequency * t)


def tone_meta(**overrides):
    meta = {
        'run_id': 'audio-run',
        'sample_id': 'chunk-1',
        'timestamp_s': 2.0,
        'clock_type': 'simulation',
        'position_m': 12.5,
    }
    meta.update(overrides)
    return meta


class FixedAdapter(ScoringAdapter):
    """Explicit test double: no weights, no fitting, deterministic output."""

    def __init__(self, score, feature_dim, feature_version=FEATURE_VERSION):
        super().__init__(feature_version=feature_version, feature_dim=feature_dim)
        self.value = score
        self.seen = None

    def score(self, feature_vector):
        self.seen = np.asarray(feature_vector, dtype=np.float64)
        return self.value


class AudioFeatureTests(unittest.TestCase):
    def test_silence_is_distinguished_and_has_no_score(self):
        detector = AudioDetector()
        out = detector.analyze_window(np.zeros(SAMPLE_RATE), SAMPLE_RATE, tone_meta(position_m=None))
        self.assertEqual(out['type'], 'sound')
        self.assertEqual(out['status'], 'not_ready')
        self.assertEqual(out['reason'], 'silent')
        self.assertIsNone(out['detected'])
        self.assertIsNone(out['anomaly_score'])
        self.assertTrue(out['metrics']['silent'])
        self.assertEqual(out['metrics']['rms'], 0.0)
        self.assertIsNone(out['metrics']['rms_dbfs'])
        self.assertEqual(out['sample']['window_start_s'], 2.0)
        self.assertEqual(out['sample']['window_end_s'], 3.0)
        self.assertIsNone(out['sample']['position_m'])

    def test_features_are_finite_versioned_and_json_safe(self):
        detector = AudioDetector()
        signal = tone()
        out = detector.analyze_window(signal, SAMPLE_RATE, tone_meta())
        self.assertEqual(out['status'], 'not_ready')
        self.assertEqual(out['reason'], 'model_missing')
        self.assertIsNone(out['detected'])
        self.assertIsNone(out['anomaly_score'])
        metrics = out['metrics']
        self.assertFalse(metrics['silent'])
        self.assertEqual(metrics['feature_version'], FEATURE_VERSION)
        self.assertEqual(metrics['feature_dim'], 1 + 40 + 13)
        self.assertEqual(len(metrics['feature_vector']), 1 + 40 + 13)
        self.assertEqual(len(metrics['log_mel_mean']), 40)
        self.assertEqual(len(metrics['mfcc_mean']), 13)
        self.assertTrue(all(np.isfinite(metrics['feature_vector'])))
        self.assertAlmostEqual(metrics['rms'], 0.2 / np.sqrt(2), places=3)
        self.assertAlmostEqual(metrics['rms'], metrics['feature_vector'][0])
        self.assertGreater(metrics['frame_count'], 1)
        self.assertTrue(np.isfinite(metrics['rms_dbfs']))
        json.dumps(result('sound', 'not_ready', metrics=metrics), allow_nan=False)
        json.dumps(out, allow_nan=False)
        repeat = detector.analyze_window(signal, SAMPLE_RATE, tone_meta())
        self.assertEqual(out['metrics']['feature_vector'], repeat['metrics']['feature_vector'])

    def test_configurable_dimensions_and_resampling(self):
        detector = AudioDetector(sample_rate=8000, window_s=0.5, hop_s=0.25,
                                 n_mels=8, n_mfcc=4)
        signal = tone(seconds=0.5, rate=4000, frequency=300.0)
        out = detector.analyze_window(signal, 4000, tone_meta(timestamp_s=0))
        self.assertEqual(out['status'], 'not_ready')
        self.assertEqual(out['metrics']['feature_dim'], 1 + 8 + 4)
        self.assertEqual(len(out['metrics']['log_mel_mean']), 8)
        self.assertEqual(len(out['metrics']['mfcc_mean']), 4)
        self.assertAlmostEqual(out['metrics']['duration_s'], 0.5, places=3)
        self.assertEqual(out['sample']['window_start_s'], 0.0)
        self.assertAlmostEqual(out['sample']['window_end_s'], 0.5, places=3)

    def test_multichannel_is_mixed_and_metadata_nulls_preserved(self):
        detector = AudioDetector(n_mels=4, n_mfcc=2)
        mono = tone()
        stereo = np.column_stack((mono, mono))
        out = detector.analyze_window(stereo, SAMPLE_RATE,
                                      {'run_id': 'r', 'sample_id': 's', 'clock_type': 'local_capture'})
        self.assertEqual(out['status'], 'not_ready')
        self.assertIsNone(out['sample']['position_m'])
        self.assertIsNone(out['sample']['window_start_s'])
        self.assertIsNone(out['sample']['window_end_s'])
        self.assertEqual(out['metrics']['feature_dim'], 1 + 4 + 2)

    def test_no_input_and_invalid_input_statuses(self):
        detector = AudioDetector()
        out = detector.analyze_window(None, SAMPLE_RATE, tone_meta())
        self.assertEqual(out['status'], 'no_input')
        self.assertEqual(out['reason'], 'no_audio')
        self.assertIsNone(out['sample']['window_start_s'])
        self.assertEqual(detector.analyze_window(np.array([]), SAMPLE_RATE, tone_meta())['status'], 'no_input')
        nan_signal = np.zeros(160, dtype=np.float64)
        nan_signal[3] = np.nan
        self.assertEqual(detector.analyze_window(nan_signal, SAMPLE_RATE, tone_meta())['reason'],
                         'non_finite_samples')
        self.assertEqual(detector.analyze_window(nan_signal, SAMPLE_RATE, tone_meta())['status'],
                         'invalid_input')
        loud = np.full(160, 1.5)
        out = detector.analyze_window(loud, SAMPLE_RATE, tone_meta())
        self.assertEqual(out['status'], 'invalid_input')
        self.assertEqual(out['reason'], 'samples_out_of_range')
        out = detector.analyze_window(np.ones(160), 0, tone_meta())
        self.assertEqual(out['status'], 'invalid_input')
        self.assertEqual(out['reason'], 'invalid_sample_rate')
        out = detector.analyze_window(np.ones((4, 4, 4)), SAMPLE_RATE, tone_meta())
        self.assertEqual(out['status'], 'invalid_input')
        self.assertEqual(out['reason'], 'invalid_shape')


class AudioScoringTests(unittest.TestCase):
    def test_explicit_adapter_normalizer_and_threshold(self):
        dim = 1 + 4 + 2
        adapter = FixedAdapter(0.75, dim)
        normalizer = FeatureNormalizer(np.zeros(dim), np.full(dim, 2.0))
        detector = AudioDetector(n_mels=4, n_mfcc=2, scoring_adapter=adapter,
                                 normalizer=normalizer, threshold=0.5, is_test_fixture=True)
        out = detector.analyze_window(tone(), SAMPLE_RATE, tone_meta())
        self.assertEqual(out['status'], 'ready')
        self.assertTrue(out['detected'])
        self.assertEqual(out['anomaly_score'], 0.75)
        self.assertTrue(out['is_test_fixture'])
        self.assertTrue(out['metrics']['normalized'])
        self.assertEqual(out['metrics']['threshold'], 0.5)
        self.assertEqual(adapter.seen.shape, (dim,))
        self.assertEqual(out['reason'], None)
        # Normalizer is applied before scoring.
        np.testing.assert_allclose(adapter.seen, np.asarray(out['metrics']['feature_vector']) / 2.0)

        below = AudioDetector(n_mels=4, n_mfcc=2, scoring_adapter=FixedAdapter(0.1, dim),
                              threshold=0.5).analyze_window(tone(), SAMPLE_RATE, tone_meta())
        self.assertEqual(below['status'], 'ready')
        self.assertFalse(below['detected'])
        self.assertEqual(below['anomaly_score'], 0.1)

    def test_missing_or_incompatible_model_and_threshold_never_fake_a_score(self):
        out = AudioDetector(threshold=0.5).analyze_window(tone(), SAMPLE_RATE, tone_meta())
        self.assertEqual(out['status'], 'not_ready')
        self.assertEqual(out['reason'], 'model_missing')
        self.assertIsNone(out['anomaly_score'])
        self.assertIsNone(out['detected'])
        self.assertIn('feature_vector', out['metrics'])

        dim = 1 + 4 + 2
        out = AudioDetector(n_mels=4, n_mfcc=2, scoring_adapter=FixedAdapter(0.5, dim)).analyze_window(
            tone(), SAMPLE_RATE, tone_meta())
        self.assertEqual(out['status'], 'uncalibrated')
        self.assertEqual(out['reason'], 'threshold_missing')
        self.assertIsNone(out['anomaly_score'])

        wrong_dim = FixedAdapter(0.5, dim + 1)
        out = AudioDetector(n_mels=4, n_mfcc=2, scoring_adapter=wrong_dim, threshold=0.5).analyze_window(
            tone(), SAMPLE_RATE, tone_meta())
        self.assertEqual(out['status'], 'not_ready')
        self.assertEqual(out['reason'], 'model_incompatible')
        self.assertIsNone(wrong_dim.seen)
        self.assertIsNone(out['anomaly_score'])

        wrong_version = FixedAdapter(0.5, dim, feature_version='future')
        out = AudioDetector(n_mels=4, n_mfcc=2, scoring_adapter=wrong_version, threshold=0.5).analyze_window(
            tone(), SAMPLE_RATE, tone_meta())
        self.assertEqual(out['reason'], 'model_incompatible')

        bad_normalizer = FeatureNormalizer(np.zeros(dim), np.ones(dim), feature_version='future')
        out = AudioDetector(n_mels=4, n_mfcc=2, scoring_adapter=FixedAdapter(0.5, dim),
                            normalizer=bad_normalizer, threshold=0.5).analyze_window(
            tone(), SAMPLE_RATE, tone_meta())
        self.assertEqual(out['status'], 'uncalibrated')
        self.assertEqual(out['reason'], 'normalizer_incompatible')
        self.assertIsNone(out['anomaly_score'])

    def test_silence_is_not_scored_even_with_ready_model(self):
        dim = 1 + 4 + 2
        adapter = FixedAdapter(9.0, dim)
        detector = AudioDetector(n_mels=4, n_mfcc=2, scoring_adapter=adapter, threshold=0.5)
        out = detector.analyze_window(np.zeros(SAMPLE_RATE), SAMPLE_RATE, tone_meta())
        self.assertEqual(out['status'], 'not_ready')
        self.assertEqual(out['reason'], 'silent')
        self.assertIsNone(out['anomaly_score'])
        self.assertIsNone(adapter.seen)

    def test_normalizer_validation_and_loading_json(self):
        with self.assertRaises(ValueError):
            FeatureNormalizer([0.0], [0.0])
        with self.assertRaises(ValueError):
            FeatureNormalizer([0.0, np.nan], [1.0, 1.0])
        import tempfile
        obj = {'mean': [0.0, 1.0], 'std': [2.0, 2.0], 'feature_version': FEATURE_VERSION,
               'feature_dim': 2}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'normalizer.json'
            path.write_text(json.dumps(obj), encoding='utf-8')
            loaded = FeatureNormalizer.load(path)
            self.assertEqual(loaded.feature_dim, 2)
            np.testing.assert_allclose(loaded.transform([2.0, 3.0]), [1.0, 1.0])


class AudioStreamTests(unittest.TestCase):
    def test_chunk_buffering_overlap_and_metadata(self):
        detector = AudioDetector(window_s=1.0, hop_s=0.5, n_mels=4, n_mfcc=2)
        stream = AudioStream(detector)
        chunk = tone(seconds=0.5)
        self.assertEqual(stream.push(chunk, SAMPLE_RATE, tone_meta(sample_id='c0', timestamp_s=0.0)), [])
        first = stream.push(chunk, SAMPLE_RATE, tone_meta(sample_id='c1', timestamp_s=0.5))
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]['status'], 'not_ready')
        self.assertEqual(first[0]['sample']['window_start_s'], 0.0)
        self.assertEqual(first[0]['sample']['window_end_s'], 1.0)
        self.assertEqual(first[0]['sample']['sample_id'], 'c0')
        self.assertEqual(first[0]['sample']['run_id'], 'audio-run')
        self.assertAlmostEqual(first[0]['metrics']['rms'], 0.2 / np.sqrt(2), places=3)
        second = stream.push(chunk, SAMPLE_RATE, tone_meta(sample_id='c2', timestamp_s=1.0))
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0]['sample']['window_start_s'], 0.5)
        self.assertEqual(second[0]['sample']['window_end_s'], 1.5)
        self.assertEqual(second[0]['sample']['sample_id'], 'c1')
        third = stream.push(chunk, SAMPLE_RATE, tone_meta(sample_id='c3', timestamp_s=1.5))
        self.assertEqual(len(third), 1)
        self.assertEqual(third[0]['sample']['window_start_s'], 1.0)
        self.assertEqual(third[0]['sample']['window_end_s'], 2.0)
        self.assertEqual(third[0]['sample']['sample_id'], 'c2')

        # A duplicate small overlap is trimmed instead of duplicated.
        duplicate = stream.push(chunk, SAMPLE_RATE, tone_meta(sample_id='c4', timestamp_s=1.5))
        self.assertEqual(duplicate, [])
        after_overlap = stream.push(chunk, SAMPLE_RATE, tone_meta(sample_id='c5', timestamp_s=2.0))
        self.assertEqual(len(after_overlap), 1)
        self.assertEqual(after_overlap[0]['sample']['window_start_s'], 1.5)
        self.assertEqual(after_overlap[0]['sample']['window_end_s'], 2.5)

    def test_stream_resamples_and_resets_on_run_change(self):
        detector = AudioDetector(n_mels=4, n_mfcc=2)
        stream = AudioStream(detector)
        half = tone(seconds=0.5, rate=8000)
        self.assertEqual(stream.push(half, 8000, tone_meta(timestamp_s=5.0)), [])
        results = stream.push(half, 8000, tone_meta(timestamp_s=5.5))
        self.assertEqual(len(results), 1)
        self.assertAlmostEqual(results[0]['sample']['window_start_s'], 5.0, places=3)
        self.assertAlmostEqual(results[0]['sample']['window_end_s'], 6.0, places=3)
        self.assertEqual(len(results[0]['metrics']['log_mel_mean']), 4)

        # Changing run_id starts a clean buffer and cannot mix old samples.
        self.assertEqual(stream.push(half, 8000, tone_meta(run_id='other', timestamp_s=0.0)), [])
        new = stream.push(half, 8000, tone_meta(run_id='other', timestamp_s=0.5))
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0]['sample']['run_id'], 'other')
        self.assertAlmostEqual(new[0]['sample']['window_start_s'], 0.0, places=3)

    def test_stream_invalid_chunk_is_reported(self):
        stream = AudioStream(AudioDetector(n_mels=4, n_mfcc=2))
        bad = stream.push(np.array([np.nan, 0.1]), SAMPLE_RATE, tone_meta())
        self.assertEqual(len(bad), 1)
        self.assertEqual(bad[0]['status'], 'invalid_input')
        self.assertIsNone(bad[0]['anomaly_score'])


class AudioWavTests(unittest.TestCase):
    def test_missing_wav_is_invalid_without_creating_audio(self):
        detector = AudioDetector()
        results = list(detector.iter_wav_results('/nonexistent/does-not-exist.wav', run_id='r'))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['status'], 'invalid_input')
        self.assertEqual(results[0]['reason'], 'wav_unreadable')

    @unittest.skipUnless(WAV_FIXTURE.is_file(), 'existing authorized WAV fixture not present')
    def test_existing_wav_fixture_windows(self):
        detector = AudioDetector(n_mels=16, n_mfcc=6)
        results = list(detector.iter_wav_results(WAV_FIXTURE, run_id='wav-run'))
        self.assertGreaterEqual(len(results), 1)
        first = results[0]
        self.assertEqual(first['type'], 'sound')
        self.assertEqual(first['status'], 'not_ready')
        self.assertIsNone(first['anomaly_score'])
        self.assertFalse(first['is_test_fixture'])
        self.assertEqual(first['sample']['run_id'], 'wav-run')
        self.assertEqual(first['sample']['clock_type'], 'file_relative')
        self.assertEqual(first['sample']['window_start_s'], 0.0)
        self.assertAlmostEqual(first['sample']['window_end_s'], 1.0, places=3)
        self.assertIsNone(first['sample']['position_m'])
        self.assertEqual(first['metrics']['feature_dim'], 1 + 16 + 6)
        self.assertTrue(all(np.isfinite(first['metrics']['feature_vector'])))
        self.assertFalse(first['metrics']['silent'])

    @unittest.skipUnless(WAV_FIXTURE.is_file(), 'existing authorized WAV fixture not present')
    def test_existing_wav_fixture_respects_window_and_hop(self):
        detector = AudioDetector(window_s=0.5, hop_s=0.25, n_mels=4, n_mfcc=2)
        results = list(detector.iter_wav_results(WAV_FIXTURE, run_id='wav-run', position_m=3))
        # 10 second fixture: windows every 0.25 s until 9.5 s.
        self.assertEqual(len(results), 39)
        self.assertAlmostEqual(results[1]['sample']['window_start_s'], 0.25, places=3)
        self.assertAlmostEqual(results[1]['sample']['window_end_s'], 0.75, places=3)
        self.assertAlmostEqual(results[-1]['sample']['window_start_s'], 9.5, places=3)
        self.assertAlmostEqual(results[-1]['sample']['window_end_s'], 10.0, places=3)
        self.assertEqual(results[1]['sample']['position_m'], 3.0)


class AudioContractTests(unittest.TestCase):
    def test_detector_has_no_training_entry_point(self):
        self.assertFalse(hasattr(AudioDetector, 'fit'))
        self.assertFalse(hasattr(AudioDetector, 'train'))
        self.assertFalse(hasattr(ScoringAdapter, 'fit'))


if __name__ == '__main__':
    unittest.main()
