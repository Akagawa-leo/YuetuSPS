"""Regression checks using only captured images and the clean reference library."""
from pathlib import Path
import unittest
import base64
from unittest.mock import patch
import numpy as np
from wall_change import REF, WallReference, read_image


class TestReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.models = {c: WallReference(c) for c in (1, 2)}

    def test_clean(self):
        for model in self.models.values():
            for f in model.frames:
                boxes, info, _ = model.detect_with_info(f)
                self.assertEqual(boxes, [])
                self.assertEqual(info["status"], "registered_clean")
                self.assertEqual(info["dx"], 0)

    def test_visible_mask_keeps_gap_and_ignores_unchanged_joint(self):
        ref = np.full((440, 400, 3), 85, np.uint8)
        ref[180:192] = 4
        ref[:, 202:204] = 9
        current = ref.copy()
        current[142:180, 199:202] = 10
        current[192:224, 199:202] = 10
        model = self.models[1]
        with patch.object(model, "match_aligned", return_value=dict(dx=0, ref=ref)):
            boxes, _, _ = model.detect_with_info(current)
        self.assertEqual(len(boxes), 1)
        box = boxes[0]
        self.assertEqual((box["x"], box["y"], box["w"], box["h"]), (479, 192, 3, 82))
        bits = np.unpackbits(np.frombuffer(base64.b64decode(box["visibleBits"]), np.uint8))
        pixels = bits[:box["w"] * box["h"]].reshape(box["h"], box["w"])
        self.assertEqual(int(pixels.sum()), box["changePx"])
        self.assertEqual(box["changePx"], 210)
        self.assertFalse(pixels[38:50].any())
        self.assertFalse(box["cropEdge"])

    def test_visible_mask_shifted_alignment_and_crop_edge(self):
        ref = np.full((440, 400, 3), 85, np.uint8)
        model = self.models[1]
        for dx in (10, -10):
            current = ref.copy()
            current[140:200, 198:201] = 10
            with patch.object(model, "match_aligned", return_value=dict(dx=dx, ref=ref)):
                boxes, info, _ = model.detect_with_info(current)
            self.assertEqual(info["status"], "registered_change")
            self.assertEqual(len(boxes), 1)
            box = boxes[0]
            self.assertEqual((box["x"], box["y"], box["w"], box["h"]), (478, 190, 3, 60))
            bits = np.unpackbits(np.frombuffer(base64.b64decode(box["visibleBits"]), np.uint8))
            pixels = bits[:box["w"] * box["h"]].reshape(box["h"], box["w"])
            self.assertEqual(int(pixels.sum()), box["changePx"])
            self.assertFalse(box["cropEdge"])

        # Crack touching the top ROI boundary must be flagged as cropEdge=True.
        edge_current = ref.copy()
        edge_current[0:50, 198:201] = 10
        with patch.object(model, "match_aligned", return_value=dict(dx=0, ref=ref)):
            boxes, _, _ = model.detect_with_info(edge_current)
        self.assertEqual(len(boxes), 1)
        self.assertTrue(boxes[0]["cropEdge"])
        self.assertIn("visibleBits", boxes[0])

        # Seepage boxes must not emit crack visibleBits.
        wet_current = ref.copy()
        wet_current[160:180, 190:210] = (92, 76, 78)
        with patch.object(model, "match_aligned", return_value=dict(dx=0, ref=ref)):
            boxes, _, _ = model.detect_with_info(wet_current)
        self.assertTrue(any(b["label"] == "seepage" for b in boxes))
        for b in boxes:
            if b["label"] == "seepage":
                self.assertNotIn("visibleBits", b)

    def test_unknown_view(self):
        for model in self.models.values():
            boxes, info, _ = model.detect_with_info(model.frames[0] * 0)
            self.assertIsNone(boxes)
            self.assertEqual(info["status"], "registration_failed")

    def test_missing_reference_dir(self):
        self.assertFalse(WallReference.is_available(REF.parent / "_nonexistent_wall_ref_for_test"))
        self.assertTrue(WallReference.is_available())

    def test_side_views(self):
        # Calibration probe, separate from the 82631 evaluation run.
        folder = REF.parent / "验证记录" / "Random30-73127-12" / "probe"
        if not folder.is_dir():
            self.skipTest("Optional calibration probe folder not present")
        for camera, i, label in [(1, 60, "crack"), (1, 75, "seepage"), (2, 61, "crack"), (2, 41, "seepage")]:
            image = read_image(folder / f"30-{camera}-{i}.png")
            boxes = self.models[camera].detect(image)
            self.assertTrue(any(b["label"] == label and abs(b["x"] + b["w"] / 2 - 480) <= 56 for b in boxes))

    def test_shifted_field_samples(self):
        # D04/D07: off-grid non-half-metre captures from live interactive patrol (forward and returning).
        snap = REF.parent / "D01-D08" / "baseline-20261229" / "field_stops"
        if not snap.is_dir():
            self.skipTest("Field snapshot not present")
        # Front camera view must fail side-wall registration cleanly.
        front_roi = read_image(snap / "20261229-105532-585-2fc33e8e" / "trigger-Front.png")[50:490, 280:680]
        boxes, info, _ = self.models[2].detect_with_info(front_roi)
        self.assertIsNone(boxes)
        self.assertEqual(info["status"], "registration_failed")

        # Clean off-grid vertical ring-joint stops must register cleanly with zero wall-change false positives.
        clean_stops = [
            "20261229-105532-585-2fc33e8e",
            "20261229-105556-336-f9dfb7ac",
            "20261229-105608-141-0ebf4990",
            "20261229-105613-694-f1f90a27",
            "20261229-105619-350-a614257e",
            "20261229-105633-336-8663ee54",
            "20261229-105635-778-5d5e5c27",
            "20261229-105639-419-6f971978",
            "20261229-105642-512-e7b5bd4a",
        ]
        for sid in clean_stops:
            for ch, cname in ((1, "Left"), (2, "Right")):
                roi = read_image(snap / sid / f"trigger-{cname}.png")[50:490, 280:680]
                boxes, info, _ = self.models[ch].detect_with_info(roi)
                self.assertEqual(boxes, [], f"Unexpected wall-change on {sid} {cname}: {boxes}")
                self.assertEqual(info["status"], "registered_clean", f"Failed registration on {sid} {cname}: {info}")

        # Real C001 crack on shifted return stop 105629 must register and detect the crack on both trigger & stopped.
        for kind in ("trigger", "stopped"):
            roi = read_image(snap / "20261229-105629-075-02855d0e" / f"{kind}-Right.png")[50:490, 280:680]
            boxes, info, _ = self.models[2].detect_with_info(roi)
            self.assertEqual(info["status"], "registered_change")
            self.assertTrue(any(b["label"] == "crack" and b["score"] >= 0.8 for b in boxes), f"Missed C001 on {kind}")

        # Real CL-001 hairline crack on 105544 must show genuine dark change pixels inside the ttd-sim box.
        roi_cl = read_image(snap / "20261229-105544-527-a911e46f" / "trigger-Right.png")[50:490, 280:680]
        _, info_cl, masks_cl = self.models[2].detect_with_info(roi_cl)
        self.assertIn(info_cl["status"], ("registered_clean", "registered_change"))
        px = WallReference.count_change_pixels(masks_cl, "crack", 369, 188, 8, 55)
        self.assertGreaterEqual(px, 10)
        # Dry crack stops must never produce false seepage detections.
        for sid in ("20261229-105629-075-02855d0e", "20261229-105544-527-a911e46f"):
            for kind in ("trigger", "stopped"):
                for ch, cname in ((1, "Left"), (2, "Right")):
                    roi = read_image(snap / sid / f"{kind}-{cname}.png")[50:490, 280:680]
                    boxes, _, _ = self.models[ch].detect_with_info(roi)
                    self.assertFalse(any(b["label"] == "seepage" for b in (boxes or [])),
                                     f"Dry crack {sid} {kind}-{cname} triggered false seepage: {boxes}")

    def test_early_small_seepage_m002(self):
        # A03: early-onset small-area seepage (M002 Day 2 behind left cables, on-grid & off-grid,
        # plus W001 Day 3 onset) must be detected while keeping clean off-grid wall strictly zero-FP.
        samples = REF.parent / "A03" / "samples"
        if not samples.is_dir():
            self.skipTest("Optional A03 sample folder not present")
        # M002 Day 2 onset (z=35.5, 35.73 off-grid, 36.0, 36.23 off-grid, 36.5) on Left wall
        for fname in (
            "m002_day2_z35.50.png",
            "m002_day2_z35.73.png",
            "m002_day2_z36.00.png",
            "m002_day2_z36.23.png",
            "m002_day2_z36.50.png",
        ):
            roi = read_image(samples / fname)[50:490, 280:680]
            boxes, info, _ = self.models[1].detect_with_info(roi)
            self.assertEqual(info["status"], "registered_change", f"{fname}: {info}")
            seep = [b for b in boxes if b["label"] == "seepage"]
            self.assertEqual(len(seep), 1, f"{fname} expected 1 early seepage box, got {boxes}")
            self.assertGreaterEqual(seep[0]["changePx"], 18, f"{fname}: {seep[0]}")

        # W001 Day 3 exact onset (Right wall z=30.0m)
        roi_w = read_image(samples / "w001_day3_z30.00.png")[50:490, 280:680]
        boxes_w, info_w, _ = self.models[2].detect_with_info(roi_w)
        self.assertEqual(info_w["status"], "registered_change", f"w001_day3: {info_w}")
        self.assertTrue(any(b["label"] == "seepage" for b in boxes_w), f"Missed early W001: {boxes_w}")

        # Clean off-grid Left cable wall negative control must stay registered_clean with 0 boxes
        roi_clean = read_image(samples / "clean_left_offgrid_z14.23.png")[50:490, 280:680]
        boxes_c, info_c, _ = self.models[1].detect_with_info(roi_clean)
        self.assertEqual(boxes_c, [], f"False positive on clean off-grid left wall: {boxes_c}")
        self.assertEqual(info_c["status"], "registered_clean")


if __name__ == "__main__":
    unittest.main()
