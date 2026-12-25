import unittest

from perception.schema import capture_meta, envelope, result


class SchemaTests(unittest.TestCase):
    def test_non_ready_cannot_assert_detection_or_use_non_bool(self):
        for status, detected in [('not_ready', False), ('uncalibrated', True), ('error', True),
                                 ('ready', 1), ('ready', 'yes')]:
            with self.subTest(status=status, detected=detected):
                with self.assertRaises(ValueError):
                    result('sound', status, detected=detected)

    def test_ready_boolean_and_unknown_scores(self):
        value = result('sound', 'ready', detected=True)
        self.assertTrue(value['detected'])
        self.assertIsNone(value['anomaly_score'])
        self.assertIsNone(result('water', 'not_ready')['confidence'])
        self.assertIsNone(result('light', 'uncalibrated')['detected'])

    def test_independent_audio_capture_has_no_visual_fields(self):
        meta = capture_meta({'run_id': 'r', 'sample_id': 'a', 'clock_type': 'local_capture',
                             'timestamp_s': '0', 'camera_id': 'left', 'position_m': ''}, visual=False)
        self.assertEqual(meta['timestamp_s'], 0.0)
        self.assertIsNone(meta['position_m'])
        self.assertIsNone(meta['camera_id'])
        self.assertIsNone(meta['imaging_profile'])
        self.assertIsNone(envelope(None, [result('sound', 'not_ready')])['timestamp_s'])

    def test_invalid_metadata_does_not_coerce_or_truncate(self):
        base = {'run_id': 'r', 'sample_id': 'a', 'clock_type': 'simulation',
                'timestamp_s': '1', 'camera_id': 'left', 'imaging_profile': 'p'}
        for update in ({'clock_type': 'unknown'}, {'timestamp_s': float('inf')},
                       {'timestamp_s': True}, {'position_m': float('nan')}, {'camera_id': ''},
                       {'camera_id': 'x' * 129}, {'run_id': 1}):
            with self.subTest(update=update):
                with self.assertRaises(ValueError):
                    capture_meta(base | update, visual=True)


if __name__ == '__main__':
    unittest.main()
