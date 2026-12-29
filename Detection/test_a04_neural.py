"""A04 standalone neural regression tests (zero reliance on wall-change)."""
import os
import sys
import unittest
from pathlib import Path
import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import patrol_runtime

os.environ["YUETU_PATROL_CUDA"] = "1" if patrol_runtime.configure() else "0"
from ttd_side import SideModel
from wall_change import REF, read_image


class TestA04StandaloneNeural(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.side = SideModel()

    def test_model_contract(self):
        self.assertTrue(self.side.is_rgb)
        self.assertEqual(self.side.roi_size, 384)
        self.assertGreaterEqual(self.side.rules["crack"]["threshold"], 0.5)
        self.assertGreaterEqual(self.side.rules["seepage"]["threshold"], 0.5)

    def test_zero_fp_across_all_194_clean_tunnel_walls(self):
        if not REF.is_dir():
            self.skipTest("WallReference directory not present")
        canvas = np.zeros((540, 960, 3), dtype=np.uint8)
        fps = []
        for ch in (1, 2):
            for i in range(97):
                bgr = read_image(REF / f"2-{ch}-{i}.png")
                canvas[50:490, 280:680] = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                boxes = list(self.side.detect(canvas))
                if boxes:
                    fps.append((ch, i, boxes))
        self.assertEqual(fps, [], f"Unexpected clean-wall neural FPs: {fps[:5]}")

    def test_zero_fp_on_shifted_clean_field_stops(self):
        snap = REF.parent / "D01-D08" / "baseline-20261229" / "field_stops"
        if not snap.is_dir():
            self.skipTest("Field snapshot not present")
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
            for cname in ("Left", "Right"):
                rgb = cv2.cvtColor(read_image(snap / sid / f"trigger-{cname}.png"), cv2.COLOR_BGR2RGB)
                boxes = list(self.side.detect(rgb))
                self.assertEqual(boxes, [], f"False positive on clean {sid} {cname}: {boxes}")

    def test_early_seepage_and_coupled_defects_without_reference(self):
        samples = REF.parent / "A03" / "samples"
        if not samples.is_dir():
            self.skipTest("Optional A03 samples not present")
        for fname in ("m002_day2_z36.00.png", "m002_day2_z36.23.png", "m002_day3_z36.00.png", "w001_day3_z30.00.png"):
            rgb = cv2.cvtColor(read_image(samples / fname), cv2.COLOR_BGR2RGB)
            boxes = list(self.side.detect(rgb))
            self.assertTrue(any(b["label"] == "seepage" and b["score"] >= 0.7 for b in boxes),
                            f"Standalone neural missed {fname}: {boxes}")
        clean_rgb = cv2.cvtColor(read_image(samples / "clean_left_offgrid_z14.23.png"), cv2.COLOR_BGR2RGB)
        self.assertEqual(list(self.side.detect(clean_rgb)), [])


if __name__ == "__main__":
    unittest.main()
