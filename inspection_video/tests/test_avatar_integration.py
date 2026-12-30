from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from inspection_video.avatar import LocalAlphaAvatarRenderer
from inspection_video.contracts import VideoContractError


FAKE = r'''
import argparse, json
from pathlib import Path
from PIL import Image
p=argparse.ArgumentParser()
p.add_argument("--wav"); p.add_argument("--out-dir"); p.add_argument("--fps",type=int)
p.add_argument("--width",type=int); p.add_argument("--height",type=int)
p.add_argument("--frames",type=int); p.add_argument("--duration",type=float)
a=p.parse_args(); out=Path(a.out_dir); out.mkdir()
mode = MODE
for i in range(a.frames + DELTA):
    im=Image.new(mode,(a.width,a.height),(40+i*20,90,140,0) if mode=="RGBA" else (40,90,140))
    if mode=="RGBA":
        im.putpixel((i % a.width, a.height//2),(220,150,120,255))
    im.save(out/("frame_%05d.png"%i))
if TAMPER: Path(a.wav).write_bytes(Path(a.wav).read_bytes()+b"x")
'''


class AvatarIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.wav = self.root / "same-narration.wav"
        self.wav.write_bytes(b"RIFF-test-narration-bytes")
        self.script = self.root / "fake_renderer.py"

    def tearDown(self):
        self.tmp.cleanup()

    def config(self, *, mode="RGBA", delta=0, tamper=False, fail=False, **extra):
        self.script.write_text(FAKE.replace("MODE", repr(mode)).replace("DELTA", str(delta)).replace("TAMPER", repr(tamper)), encoding="utf-8")
        command = [sys.executable, "-c", "raise SystemExit(2)"] if fail else [sys.executable, str(self.script)]
        cfg = {"command": command, "width": 32, "height": 32, "timeout_seconds": 10, "is_mock": False, **extra}
        path = self.root / "renderer.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        return path

    def test_renderer_receives_exact_wav_and_alpha_frames_are_verified(self):
        adapter = LocalAlphaAvatarRenderer(self.config())
        out = self.root / "avatar-out"
        original = self.wav.read_bytes()
        record = adapter.render(self.wav, out, fps=30, frames=3, duration=.1)
        self.assertEqual(record["frames"], 3)
        self.assertEqual(record["wav_sha256"], __import__("hashlib").sha256(original).hexdigest())
        self.assertEqual(self.wav.read_bytes(), original)
        self.assertTrue(Path(record["frame_pattern"]).name.endswith("%05d.png"))
        self.assertTrue(Path(record["record_path"]).is_file())
        self.assertFalse(record["is_mock"])

    def test_existing_output_is_never_overwritten(self):
        adapter = LocalAlphaAvatarRenderer(self.config())
        out = self.root / "existing"
        out.mkdir()
        with self.assertRaisesRegex(VideoContractError, "avatar_output_exists"):
            adapter.render(self.wav, out, fps=30, frames=1, duration=1/30)

    def test_opaque_or_missing_alpha_frames_fail(self):
        with self.assertRaisesRegex(VideoContractError, "avatar_frame_without_alpha"):
            LocalAlphaAvatarRenderer(self.config(mode="RGB")).render(self.wav, self.root / "bad-alpha", fps=30, frames=2, duration=2/30)

    def test_wrong_frame_count_fails(self):
        with self.assertRaisesRegex(VideoContractError, "avatar_frame_count_mismatch"):
            LocalAlphaAvatarRenderer(self.config(delta=-1)).render(self.wav, self.root / "short", fps=30, frames=2, duration=2/30)

    def test_renderer_failure_or_wav_change_is_a_hard_error(self):
        with self.assertRaisesRegex(VideoContractError, "avatar_renderer_failed"):
            LocalAlphaAvatarRenderer(self.config(fail=True)).render(self.wav, self.root / "crash", fps=30, frames=1, duration=1/30)
        with self.assertRaisesRegex(VideoContractError, "avatar_modified_source_wav"):
            LocalAlphaAvatarRenderer(self.config(tamper=True)).render(self.wav, self.root / "tamper", fps=30, frames=1, duration=1/30)


if __name__ == "__main__":
    unittest.main()
