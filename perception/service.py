"""Opt-in, loopback-only transport for separately sampled vision and sound."""
import argparse
import json
import logging
import math
import os
from collections import OrderedDict
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit

# Cap decoded image dimensions before OpenCV initializes its codecs.
os.environ.setdefault('OPENCV_IO_MAX_IMAGE_PIXELS', str(4096 * 4096))
import cv2
import numpy as np

from .audio import AudioDetector, AudioStream
from .crack import CrackDetector
from .light import LightDetector
from .schema import SCHEMA_VERSION, capture_meta, envelope, result
from .water import WaterDetector

LOG = logging.getLogger(__name__)
FRAME_LIMIT = 4 * 1024 * 1024
AUDIO_LIMIT = 512 * 1024


def observe(kind, analyze):
    try:
        return analyze()
    except Exception:
        LOG.exception('%s module failed', kind)
        return result(kind, 'error', reason='module_failed')


def compose_overlay(image, water, water_result, crack, crack_result):
    """Return one original-coordinate overlay with water mask and crack boxes."""
    base = None
    if water_result.get('status') == 'ready':
        base = getattr(water, 'last_overlay', None)
    boxes = (crack_result.get('metrics') or {}).get('detections') or []
    if crack_result.get('status') == 'ready' and boxes and crack is not None:
        target = image if base is None else base
        return crack.render_overlay(target, boxes)
    return base


class PerceptionState:
    def __init__(self, water, light, audio, *, crack=None, stale_s=5.0, now=monotonic, joint=None, overlays=True):
        if not isinstance(stale_s, (float, int)) or not math.isfinite(stale_s) or stale_s <= 0:
            raise ValueError('stale_s must be finite and positive')
        self.water, self.light, self.audio = water, light, audio
        self.crack = CrackDetector() if crack is None else crack
        self.stale_s, self.now = stale_s, now
        self.vision_lock, self.audio_lock, self.state_lock = Lock(), Lock(), Lock()
        self.frames = self.sounds = self.overlay = None
        self.joint, self.overlays = joint, overlays
        self.streams = OrderedDict()
        self.lights = {}
        self.audio_stream = None
        self.audio_key = None
        self.audio_received = None
        self.last_audio_end = None

    def frame(self, image, meta):
        with self.vision_lock:
            with self.state_lock:
                key = (meta['run_id'], meta.get('camera_id'))
                previous_frame = self.streams.get(key, (None, None))[0]
            if key not in self.lights:
                self.lights[key] = self.light if not self.lights else deepcopy(self.light)
                if self.lights[key] is not self.light:
                    self.lights[key].analyze(None, meta)
            light = self.lights[key]
            received = self.now()
            if previous_frame:
                previous_at, previous, _, _ = previous_frame
                if received - previous_at > self.stale_s:
                    observe('light', lambda: light.analyze(None, meta))
                elif (all(meta[k] == previous[k] for k in ('run_id', 'clock_type', 'camera_id'))
                      and meta['timestamp_s'] <= previous['timestamp_s']):
                    return False
            overlay = None
            if image is None:
                values = [result(kind, 'invalid_input', reason='image_decode_failed') for kind in ('water', 'light')]
                crack_result = result('crack', 'invalid_input', reason='image_decode_failed')
                # Let lighting reset its consecutive-frame rule on an invalid observation.
                observe('light', lambda: light.analyze(None, meta))
            else:
                if self.joint:
                    try:
                        water, crack_result = self.joint.analyze(image,self.water,self.crack)
                    except Exception:
                        LOG.exception('joint inference failed')
                        water, crack_result = [result(k,'error',reason='joint_failed') for k in ('water','crack')]
                else:
                    water = observe('water', lambda: self.water.analyze(image))
                    crack_result = observe('crack', lambda: self.crack.analyze(image))
                values = [water, observe('light', lambda: light.analyze(image, meta))]
                try:
                    candidate = compose_overlay(image, self.water, water, self.crack, crack_result)
                    if self.overlays and candidate is not None:
                        ok, encoded = cv2.imencode('.png', candidate)
                        if ok:
                            overlay = encoded.tobytes()
                except Exception:
                    LOG.exception('could not encode visual overlay')
            with self.state_lock:
                self.frames = (received, meta, values, crack_result)
                self.overlay = overlay
                self.streams[key] = (self.frames, overlay)
                self.streams.move_to_end(key)
                while len(self.streams)>12:
                    self.lights.pop(self.streams.popitem(last=False)[0], None)
        return True

    def pcm(self, samples, rate, meta):
        with self.audio_lock:
            received = self.now()
            key = (meta['run_id'], meta['clock_type'])
            if (key == self.audio_key and self.audio_received is not None
                    and received - self.audio_received <= self.stale_s and self.last_audio_end is not None
                    and meta['timestamp_s'] < self.last_audio_end - 2 / rate):
                return False
            if (key != self.audio_key or self.audio_received is None
                    or received - self.audio_received > self.stale_s):
                self.audio_stream = AudioStream(self.audio)
                self.audio_key = key
                with self.state_lock:
                    self.sounds = None
            if self.last_audio_end is not None and meta['timestamp_s'] > self.last_audio_end + 2 / rate:
                with self.state_lock:
                    self.sounds = None
            self.audio_received = received
            self.last_audio_end = meta['timestamp_s'] + len(samples) / rate
            try:
                windows = list(self.audio_stream.push(samples, rate, meta))
            except Exception:
                LOG.exception('sound module failed')
                self.audio_stream = AudioStream(self.audio)
                windows = [result('sound', 'error', reason='module_failed', sample={
                    **meta, 'window_start_s': None, 'window_end_s': None})]
            if windows:
                with self.state_lock:
                    self.sounds = (received, meta['run_id'], windows[-1])
        return True

    def _select(self, run_id, camera_id=None, sample_id=None):
        for frame, overlay in reversed(self.streams.values()):
            meta=frame[1]
            if ((run_id is None or meta['run_id']==run_id) and
                (camera_id is None or meta.get('camera_id')==camera_id) and
                (sample_id is None or meta['sample_id']==sample_id)):
                return frame,overlay
        return None,None

    def latest(self, run_id=None, camera_id=None, sample_id=None):
        with self.state_lock:
            now = self.now()
            frame,_ = self._select(run_id,camera_id,sample_id)
            sound = self.sounds
            if not frame or now - frame[0] > self.stale_s or (run_id and frame[1]['run_id'] != run_id):
                meta, values = None, [result(k, 'no_input', reason='no_recent_frame') for k in ('water', 'light')]
                crack_result = result('crack', 'no_input', reason='no_recent_frame')
            else:
                _, meta, values, crack_result = frame
            requested_run = run_id or (meta and meta['run_id'])
            if (sound and now - sound[0] <= self.stale_s
                    and (requested_run is None or requested_run == sound[1])):
                audio_result = sound[2]
            else:
                audio_result = result('sound', 'no_input', reason='no_recent_audio_window', sample=None)
            return envelope(meta, [*values, audio_result, crack_result])

    def visual_overlay(self, identity):
        with self.state_lock:
            frame,overlay=self._select(identity.get('run_id'),identity.get('camera_id'),identity.get('sample_id'))
            if not frame or self.now() - frame[0] > self.stale_s:
                return None
            meta = frame[1]
            if any(identity.get(key) != meta[key] for key in ('run_id', 'sample_id')):
                return None
            return overlay


def _query(query):
    parsed = parse_qs(query, keep_blank_values=True, max_num_fields=16)
    if any(len(v) != 1 for v in parsed.values()):
        raise ValueError('duplicate query parameter')
    return {k: v[0] for k, v in parsed.items()}


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(5)
        super().setup()

    def reply(self, code, body, mime='application/json'):
        if mime == 'application/json':
            body = json.dumps(body, allow_nan=False, separators=(',', ':')).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', mime)
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        route = urlsplit(self.path)
        try:
            query = _query(route.query)
        except ValueError as exc:
            self.reply(400, {'error': str(exc)})
            return
        if route.path == '/health':
            self.reply(200, {'status': 'ok', 'schema_version': SCHEMA_VERSION})
        elif route.path == '/perception/latest':
            self.reply(200, self.server.state.latest(query.get('run_id'),query.get('camera_id'),query.get('sample_id')))
        elif route.path in ('/perception/overlay', '/perception/water-overlay'):
            overlay = self.server.state.visual_overlay(query)
            if overlay is None:
                self.reply(404, {'error': 'overlay_unavailable'})
            else:
                self.reply(200, overlay, 'image/png')
        else:
            self.reply(404, {'error': 'unknown_route'})

    def _drain_small_body(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if 0 < size <= 65536:
                self.rfile.read(size)
        except Exception:
            pass

    def do_POST(self):
        route = urlsplit(self.path)
        visual = route.path == '/perception/frame'
        if not visual and route.path != '/perception/audio':
            self._drain_small_body()
            self.reply(404, {'error': 'unknown_route'})
            return
        types = ('image/jpeg', 'image/png') if visual else ('application/octet-stream',)
        if self.headers.get_content_type() not in types:
            self._drain_small_body()
            self.reply(415, {'error': 'unsupported_content_type'})
            return
        body_read = False
        try:
            query = _query(route.query)
            if 'is_test_fixture' in query:
                raise ValueError('test fixtures are offline only')
            meta = capture_meta(query, visual=visual)
            size = int(self.headers.get('Content-Length', '0'))
            if size <= 0:
                raise ValueError('missing payload')
            if size > (FRAME_LIMIT if visual else AUDIO_LIMIT):
                self.reply(413, {'error': 'payload_too_large'})
                return
            if not visual:
                rate, channels = int(query['sample_rate']), int(query['channels'])
                if not 8000 <= rate <= 192000 or not 1 <= channels <= 8 or size % (4 * channels):
                    raise ValueError('invalid PCM format')
                if size // (4 * channels) > rate:
                    raise ValueError('send no more than one second of PCM per request')
            payload = self.rfile.read(size)
            body_read = True
            if len(payload) != size:
                raise ValueError('truncated payload')
            if visual:
                png = payload.startswith(b'\x89PNG\r\n\x1a\n')
                jpeg = payload.startswith(b'\xff\xd8\xff')
                image = None
                if (png and types[1] == self.headers.get_content_type()) or (jpeg and types[0] == self.headers.get_content_type()):
                    try:
                        image = cv2.imdecode(np.frombuffer(payload, np.uint8), cv2.IMREAD_COLOR)
                    except cv2.error:
                        pass
                accepted = self.server.state.frame(image, meta)
            else:
                samples = np.frombuffer(payload, dtype='<f4').reshape(-1, channels)
                if not np.isfinite(samples).all() or np.max(np.abs(samples)) > 1.0:
                    raise ValueError('PCM must be finite and normalized to [-1, 1]')
                accepted = self.server.state.pcm(samples, rate, meta)
        except TimeoutError:
            self.reply(408, {'error': 'request_timeout'})
            return
        except (ValueError, KeyError) as exc:
            if not body_read:
                self._drain_small_body()
            self.reply(400, {'error': str(exc)})
            return
        self.reply(202 if accepted else 409, {'accepted': accepted, 'sample_id': meta['sample_id']})

    def log_message(self, fmt, *args):
        LOG.debug(fmt, *args)


def build_state(config):
    if config.get('profile')=='v2':
        from .joint import make_state
        return make_state(config)
    light_config = dict(config.get('light', {}))
    reference = light_config.pop('reference_file', None)
    light = LightDetector(**light_config)
    if reference:
        light.load_references(reference)
    return PerceptionState(WaterDetector(**config.get('water', {})), light,
                           AudioDetector(**config.get('audio', {})),
                           crack=CrackDetector(**config.get('crack', {})),
                           stale_s=config.get('stale_s', 5.0))


def read_config(path):
    if not path:
        return {}
    with open(path, encoding='utf-8') as stream:
        obj = json.load(stream)
    if not isinstance(obj, dict):
        raise ValueError('config must be a JSON object')
    return obj


def make_server(state, port=8890):
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.state = state
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8890)
    parser.add_argument('--config')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    with make_server(build_state(read_config(args.config)), args.port) as server:
        LOG.info('Perception V1 at http://127.0.0.1:%d', server.server_port)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
