import json
import threading
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

import cv2
import numpy as np
from perception.service import build_state, make_server


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.state = build_state({})
        self.state.now = lambda: self.now
        self.server = make_server(self.state, 0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.opener = build_opener(ProxyHandler({}))
        self.meta = dict(run_id='r', sample_id='v1', timestamp_s=7, clock_type='simulation',
                         position_m=4, camera_id='right', imaging_profile='p')
        ok, png = cv2.imencode('.png', np.full((32, 48, 3), 80, dtype=np.uint8))
        self.assertTrue(ok)
        self.png = png.tobytes()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def call(self, path, query=None, data=None, mime=None, expected=200):
        url = self.base + path + ('?' + urlencode(query) if query else '')
        request = Request(url, data, headers=({'Content-Type': mime} if mime else {}))
        try:
            response = self.opener.open(request, timeout=2)
        except HTTPError as exc:
            response = exc
        with response:
            self.assertEqual(response.code, expected)
            return json.load(response)

    def test_health_no_input_frame_and_expiry(self):
        self.assertEqual(self.call('/health')['status'], 'ok')
        self.assertTrue(all(x['status'] == 'no_input' for x in self.call('/perception/latest')['results']))
        self.call('/perception/frame', self.meta, self.png, 'image/png', expected=202)
        out = self.call('/perception/latest', {'run_id': 'r'})
        self.assertEqual(out['sample_id'], 'v1')
        self.assertEqual(out['position_m'], 4)
        self.assertEqual([r['type'] for r in out['results']], ['water', 'light', 'sound', 'crack'])
        self.assertEqual([r['status'] for r in out['results']],
                         ['not_ready', 'uncalibrated', 'no_input', 'not_ready'])
        self.assertTrue(all(x['detected'] is None for x in out['results']))
        self.call('/perception/frame', self.meta, self.png, 'image/png', expected=409)
        self.call('/perception/water-overlay', {'run_id': 'r', 'sample_id': 'v1'}, expected=404)
        self.assertIsNone(self.call('/perception/latest', {'run_id': 'another'})['sample_id'])
        self.now += 6
        self.assertIsNone(self.call('/perception/latest')['sample_id'])

    def test_pcm_has_own_metadata_and_does_not_borrow_visual_pose(self):
        self.call('/perception/frame', self.meta, self.png, 'image/png', expected=202)
        audio_meta = dict(run_id='r', sample_id='pcm1', timestamp_s=2, clock_type='local_capture',
                          sample_rate=16000, channels=1)
        data = np.zeros(16000, dtype='<f4').tobytes()
        self.call('/perception/audio', audio_meta, data, 'application/octet-stream', expected=202)
        out = self.call('/perception/latest')
        sound = out['results'][2]
        self.assertEqual(out['timestamp_s'], 7)
        self.assertEqual(sound['sample']['window_start_s'], 2)
        self.assertEqual(sound['sample']['window_end_s'], 3)
        self.assertIsNone(sound['sample']['position_m'])
        self.assertIsNone(sound['anomaly_score'])
        self.assertEqual(sound['status'], 'not_ready')
        self.call('/perception/audio', audio_meta, data, 'application/octet-stream', expected=409)

    def test_frame_module_failure_does_not_stop_light(self):
        self.state.water.analyze = Mock(side_effect=RuntimeError('deliberate test'))
        with self.assertLogs('perception.service', level='ERROR'):
            self.call('/perception/frame', self.meta, self.png, 'image/png', expected=202)
        out = self.call('/perception/latest')
        self.assertEqual(out['results'][0]['status'], 'error')
        self.assertEqual(out['results'][1]['status'], 'uncalibrated')

    def test_invalid_capture_rejected_and_bad_image_visible(self):
        self.call('/perception/frame', {**self.meta, 'timestamp_s': 'nan'}, self.png, 'image/png', expected=400)
        self.call('/perception/frame', {**self.meta, 'is_test_fixture': 'true'}, self.png, 'image/png', expected=400)
        self.call('/perception/frame', self.meta, b'invalid', 'image/png', expected=202)
        out = self.call('/perception/latest')
        self.assertEqual([r['status'] for r in out['results'][:2]], ['invalid_input', 'invalid_input'])


if __name__ == '__main__':
    unittest.main()
