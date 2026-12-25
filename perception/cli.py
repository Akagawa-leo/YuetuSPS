"""Offline/manual capture and existing frame sharing helpers."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

import cv2
from .schema import capture_meta, envelope
from .service import build_state, compose_overlay, read_config


def publish_frame(frame, meta, port=8890):
    """Call on a copy of the unannotated BGR frame, off the original detector loop."""
    query = urlencode({key: value for key, value in capture_meta(meta, visual=True).items() if value is not None})
    ok, encoded = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise ValueError('JPEG encoding failed')
    request = Request(f'http://127.0.0.1:{int(port)}/perception/frame?{query}', encoded.tobytes(),
                      headers={'Content-Type': 'image/jpeg'}, method='POST')
    # Never route the loopback capture through a desktop HTTP proxy.
    with build_opener(ProxyHandler({})).open(request, timeout=2) as response:
        return json.load(response)


def _read_image(path):
    import numpy as np
    return cv2.imdecode(np.frombuffer(Path(path).read_bytes(), np.uint8), cv2.IMREAD_COLOR)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config')
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('image', 'record-reference'):
        sub = commands.add_parser(action)
        sub.add_argument('image')
        sub.add_argument('--position-m', type=float)
        sub.add_argument('--camera-id')
        sub.add_argument('--imaging-profile')
        sub.add_argument('--run-id', default='offline')
        sub.add_argument('--timestamp-s', type=float, default=0)
        if action == 'record-reference':
            sub.add_argument('--reference-file', required=True)
            sub.add_argument('--confirm-normal', action='store_true', required=True)
        else:
            sub.add_argument('--test-mask', help='explicit offline test fixture only')
            sub.add_argument('--overlay', help='PNG output for test or real masks')
    wav = commands.add_parser('wav')
    wav.add_argument('path')
    wav.add_argument('--run-id', default='offline-audio')
    args = parser.parse_args()
    state = build_state(read_config(args.config))
    if args.action == 'wav':
        for value in state.audio.iter_wav_results(args.path, run_id=args.run_id):
            print(json.dumps(envelope(None, [value]), ensure_ascii=False, allow_nan=False))
        return
    meta = capture_meta(dict(vars(args), sample_id=Path(args.image).name, clock_type='file_relative'), visual=True)
    image = _read_image(args.image)
    if args.action == 'record-reference':
        if image is None or any(meta[k] is None for k in ('position_m', 'camera_id', 'imaging_profile')):
            parser.error('reference requires a valid image, position, camera and imaging profile')
        if Path(args.reference_file).exists():
            state.light.load_references(args.reference_file)
        state.light.record_reference(image, meta, normal_confirmed=args.confirm_normal)
        state.light.save_references(args.reference_file)
        print(args.reference_file)
        return
    mask = None
    if args.test_mask:
        test_image = _read_image(args.test_mask)
        if test_image is None:
            parser.error('test mask could not be read')
        mask = test_image[:, :, 0] > 0
    water = state.water.analyze(image, fixture_mask=mask, test_mode=bool(args.test_mask))
    crack = state.crack.analyze(image)
    values = [water, state.light.analyze(image, meta), crack]
    print(json.dumps(envelope(meta, values), ensure_ascii=False, allow_nan=False))
    if args.overlay:
        candidate = compose_overlay(image, state.water, water, state.crack, crack)
        if candidate is not None:
            ok, encoded = cv2.imencode('.png', candidate)
            if not ok:
                raise ValueError('overlay encoding failed')
            Path(args.overlay).write_bytes(encoded.tobytes())


if __name__ == '__main__':
    main()
