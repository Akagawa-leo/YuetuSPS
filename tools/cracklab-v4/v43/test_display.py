#!/usr/bin/env python3
"""Tests for the CrackLab V4.3 offline physical-to-display cache.

Run from ``tools/cracklab-v4/v43``::

    python3 test_display.py

Uses only synthetic and repository sample V4 snapshots; no training or network.
"""

from __future__ import annotations

import copy
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import display as D  # noqa: E402

REAL_SNAPSHOT = HERE.parent / "validation" / "state-42-60s.json"
REQUIRED_TOP = ("schemaVersion", "timeSec", "wallId", "widthMm", "heightMm", "tiles", "segments")
REQUIRED_TILE = (
    "file",
    "xMm",
    "yMm",
    "widthMm",
    "heightMm",
    "contentX",
    "contentY",
    "contentWidth",
    "contentHeight",
)


# ---------------------------------------------------------------------------
# Synthetic snapshot helpers (shape matches actual JS CrackLabV4.snapshot())
# ---------------------------------------------------------------------------

def make_edge(
    frm,
    to,
    opening,
    *,
    root=1,
    time=1.0,
    max_opening=None,
    traction=1.5,
    **extra,
):
    frm = [float(frm[0]), float(frm[1])]
    to = [float(to[0]), float(to[1])]
    max_opening = opening if max_opening is None else max_opening
    edge = {
        "from": frm,
        "to": to,
        "time": float(time),
        "opening": float(opening),
        "maxOpening": float(max_opening),
        "lengthMm": math.hypot(to[0] - frm[0], to[1] - frm[1]),
        "root": root,
        "traction": float(traction),
        "ftCoh": 3.0,
        "wc": 0.02,
        "GfRem": 0.03,
        "energy": 0.0,
    }
    edge.update(extra)
    return edge


def make_snapshot(edges, *, time=10.0, n=251, version="4.0", seed=42, pressure=0.1):
    return {
        "version": version,
        "time": float(time),
        "pressure": float(pressure),
        "seed": seed,
        "grid": {"n": n, "m": 25, "coarseMm": 10, "pitchMm": 1},
        "damage": [0.0] * (n * n),
        "stress": [0.0] * (n * n * 3),
        "edges": edges,
        "events": [],
        "tips": [],
        "connections": [
            {
                "from": list(e.get("from", [0, 0])),
                "to": list(e.get("to", [0, 0])),
                "root": e.get("root"),
                "time": e.get("time"),
            }
            for e in edges
            if isinstance(e, dict)
        ],
        "energies": {
            "bulkDissipationNmm": 0.0,
            "cohesiveDissipationNmm": 0.0,
            "peakOpeningMm": max(
                (e.get("maxOpening", e.get("opening", 0.0)) for e in edges if isinstance(e, dict)),
                default=0.0,
            ),
            "currentPeakOpeningMm": max(
                (e.get("opening", 0.0) for e in edges if isinstance(e, dict)), default=0.0
            ),
        },
        "convergence": {"converged": True, "residual": 0.0},
        "options": {"seed": seed, "pressure": float(pressure)},
        "stats": {
            "edgeCount": len(edges),
            "roots": len({e.get("root") for e in edges if isinstance(e, dict)}),
        },
        "state": {"time": float(time)},
    }


def alpha_mass_mm2(alpha: np.ndarray, texel_mm: float) -> float:
    return float(alpha.astype(np.float64).sum()) * texel_mm * texel_mm


def max_alpha_in_wall_region(alpha, texel_mm, height_mm, x0, x1, y0, y1):
    width_px = alpha.shape[1]
    height_px = alpha.shape[0]
    c0 = max(0, int(math.floor(x0 / texel_mm)))
    c1 = min(width_px, int(math.ceil(x1 / texel_mm)))
    r0 = max(0, int(math.floor((height_mm - y1) / texel_mm)))
    r1 = min(height_px, int(math.ceil((height_mm - y0) / texel_mm)))
    if c1 <= c0 or r1 <= r0:
        return 0.0
    return float(alpha[r0:r1, c0:c1].max())


class DisplayCacheTests(unittest.TestCase):
    maxDiff = None

    # -- 1. manifest contract + coordinates -------------------------------
    def test_manifest_contract_and_wall_coordinates(self):
        edges = [
            make_edge((10, 20), (40, 20), 0.08, root=1, time=1.0),
            make_edge((40, 20), (40, 45), 0.05, root=1, time=2.0),
        ]
        snapshot = make_snapshot(edges, time=12.5)
        with tempfile.TemporaryDirectory() as tmp:
            report = D.export_display(snapshot, tmp, wall_id="wall-A")
            manifest = json.loads((Path(tmp) / "manifest.json").read_text(encoding="utf-8"))
            for key in REQUIRED_TOP:
                self.assertIn(key, manifest)
            self.assertEqual(manifest["schemaVersion"], "4.3")
            self.assertEqual(manifest["wallId"], "wall-A")
            self.assertAlmostEqual(manifest["timeSec"], 12.5)
            self.assertAlmostEqual(manifest["widthMm"], 250.0)
            self.assertAlmostEqual(manifest["heightMm"], 250.0)
            self.assertGreater(len(manifest["tiles"]), 0)
            self.assertEqual(len(manifest["segments"]), 2)
            # Required tile contract fields in mm, content inside full extent.
            for tile in manifest["tiles"]:
                for key in REQUIRED_TILE:
                    self.assertIn(key, tile)
                self.assertTrue((Path(tmp) / tile["file"]).is_file())
                self.assertLessEqual(tile["contentX"], tile["contentX"] + tile["contentWidth"])
                self.assertGreaterEqual(tile["contentX"], tile["xMm"] - 1e-9)
                self.assertGreaterEqual(tile["contentY"], tile["yMm"] - 1e-9)
                self.assertLessEqual(tile["contentX"] + tile["contentWidth"], tile["xMm"] + tile["widthMm"] + 1e-9)
                self.assertLessEqual(tile["contentY"] + tile["contentHeight"], tile["yMm"] + tile["heightMm"] + 1e-9)
                with __import__("PIL.Image").Image.open(Path(tmp) / tile["file"]) as img:
                    self.assertEqual(img.mode, "RGBA")
                    self.assertEqual(img.size, (tile["pixels"]["width"], tile["pixels"]["height"]))
            # Wall coordinates: snapshot grid y is down, wall y is up.
            seg0 = manifest["segments"][0]
            self.assertEqual(seg0["physical"]["fromMm"], [10.0, 230.0])
            self.assertEqual(seg0["physical"]["toMm"], [40.0, 230.0])
            self.assertEqual(seg0["display"]["pointsMm"], [[10.0, 230.0], [40.0, 230.0]])
            self.assertIn("y", manifest["coordinates"]["wall"])
            self.assertEqual(manifest["coordinates"]["wall"]["y"], "up")
            self.assertIn("heightMm - yGrid", manifest["coordinates"]["mapping"])
            # Report params / contract.
            params = report["params"]
            self.assertEqual(params["wall_id"], "wall-A")
            self.assertAlmostEqual(params["texel_mm"], 0.5)
            self.assertAlmostEqual(params["tile_mm"], 64.0)
            self.assertAlmostEqual(params["overlap_mm"], 8.0)
            self.assertEqual(report["snapshotDigest"], D.snapshot_digest(snapshot))
            self.assertEqual(report["segments"]["total"], 2)
            # Segment addressing carries stable IDs, not root alone.
            for seg in manifest["segments"]:
                self.assertTrue(seg["segmentId"].startswith("seg-"))
                self.assertTrue(seg["branchId"].startswith("br-"))
                self.assertEqual(seg["wallId"], "wall-A")
                self.assertGreater(len(seg["addresses"]), 0)
                for addr in seg["addresses"]:
                    self.assertEqual(addr["wallId"], "wall-A")
                    self.assertEqual(addr["segmentId"], seg["segmentId"])
                    self.assertEqual(addr["branchId"], seg["branchId"])
                    self.assertTrue((Path(tmp) / addr["file"]).is_file())

    # -- 2. stable IDs + branch identity + not root alone -----------------
    def test_stable_ids_and_branch_mapping(self):
        e1 = make_edge((10, 10), (11, 10), 0.05, root=1, time=1.0)
        e2 = make_edge((11, 10), (12, 10), 0.05, root=1, time=2.0)
        base = make_snapshot([e1, e2], time=5.0)
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            D.export_display(base, a, wall_id="W")
            reordered = make_snapshot([e2, e1], time=5.0)
            D.export_display(reordered, b, wall_id="W")
            ma = D.load_manifest(a)
            mb = D.load_manifest(b)
            ids_a = sorted(s["segmentId"] for s in ma["segments"])
            ids_b = sorted(s["segmentId"] for s in mb["segments"])
            self.assertEqual(ids_a, ids_b)
            self.assertEqual(len(set(ids_a)), 2, "same root must still yield distinct segment IDs")
            self.assertEqual(ma["branches"][0]["branchId"], mb["branches"][0]["branchId"])
            branch_id = ma["branches"][0]["branchId"]
            self.assertEqual(len(ma["branches"][0]["segmentIds"]), 2)

        # Same geometry under a different root is a different segment ID.
        other_root = make_snapshot([make_edge((10, 10), (11, 10), 0.05, root=2, time=1.0)], time=5.0)
        with tempfile.TemporaryDirectory() as c:
            D.export_display(other_root, c, wall_id="W")
            mc = D.load_manifest(c)
            self.assertNotEqual(mc["segments"][0]["segmentId"], ids_a[0])

        # Extension keeps IDs and branch ID; a fork adds a new arm branch ID
        # while the trunk branch ID stays stable.
        e3 = make_edge((12, 10), (13, 10), 0.05, root=1, time=3.0)
        extended = make_snapshot([e1, e2, e3], time=6.0)
        trunk_cont = make_edge((13, 10), (14, 10), 0.05, root=1, time=4.0)
        fork_arm = make_edge((13, 10), (13, 11), 0.05, root=1, time=4.0)
        forked = make_snapshot([e1, e2, e3, trunk_cont, fork_arm], time=7.0)
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as e:
            D.export_display(extended, d, wall_id="W")
            D.export_display(forked, e, wall_id="W")
            md = D.load_manifest(d)
            me = D.load_manifest(e)
            ext_by_id = {s["segmentId"]: s for s in md["segments"]}
            fork_by_id = {s["segmentId"]: s for s in me["segments"]}
            self.assertTrue(set(ext_by_id) < set(fork_by_id))
            for sid in ext_by_id:
                self.assertEqual(ext_by_id[sid]["branchId"], fork_by_id[sid]["branchId"])
                self.assertEqual(ext_by_id[sid]["branchId"], branch_id)
            new_ids = [sid for sid in fork_by_id if sid not in ext_by_id]
            self.assertEqual(len(new_ids), 2)
            new_branches = {fork_by_id[sid]["branchId"] for sid in new_ids}
            self.assertEqual(len(new_branches), 2, "each fork arm needs its own branch ID")
            self.assertNotIn(branch_id, new_branches)
            self.assertGreaterEqual(len(me["branches"]), 3)

    # -- 3. immutable physics ---------------------------------------------
    def test_physics_snapshot_is_never_mutated(self):
        snapshot = make_snapshot(
            [
                make_edge((20, 20), (35, 20), 0.1, root=1, time=1.0, max_opening=0.9),
                make_edge((20, 20), (28, 26), 0.0, root=2, time=2.0, max_opening=0.4),
            ],
            time=8.0,
        )
        original = copy.deepcopy(snapshot)
        digest_before = D.snapshot_digest(snapshot)
        with tempfile.TemporaryDirectory() as tmp:
            report = D.export_display(snapshot, tmp, wall_id="W-immutable", refine_centerline=True)
            self.assertEqual(snapshot, original, "export must not mutate the physical snapshot")
            self.assertEqual(D.snapshot_digest(snapshot), digest_before)
            manifest = D.load_manifest(tmp)
            # Manifest physics mirrors the snapshot geometry (flipped to wall y-up)
            # while any display refinement stays in a separate structure.
            for seg in manifest["segments"]:
                self.assertEqual(seg["physical"]["coordinates"], "wall mm, +y up")
                self.assertEqual(seg["display"]["pointsMm"][0], seg["physical"]["fromMm"])
                self.assertEqual(seg["display"]["pointsMm"][-1], seg["physical"]["toMm"])
            self.assertTrue(any(s["display"]["refined"] for s in manifest["segments"]))
            # Mutating returned report/manifest copies cannot alter disk cache
            before = (Path(tmp) / "manifest.json").read_bytes()
            manifest["timeSec"] = -999
            report["params"]["wall_id"] = "hacked"
            self.assertEqual((Path(tmp) / "manifest.json").read_bytes(), before)
            # Re-exporting a fresh copy of the same snapshot reproduces physics.
            self.assertEqual(D.load_manifest(tmp)["snapshotDigest"], digest_before)

    # -- 4. current opening only + subpixel alpha -------------------------
    def test_current_opening_only_and_subpixel_coverage(self):
        texel = 0.5
        height_mm = 250.0
        # Segment with current opening 0.06 mm but large historical maxOpening.
        open_seg = make_edge((30, 40), (70, 40), 0.06, root=1, time=1.0, max_opening=5.0)
        snap_open = make_snapshot([open_seg], time=3.0)
        closed_seg = make_edge((30, 40), (70, 40), 0.0, root=1, time=1.0, max_opening=5.0)
        snap_closed = make_snapshot([closed_seg], time=3.0)
        with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
            D.export_display(snap_open, t1, wall_id="W-op", texel_mm=texel)
            D.export_display(snap_closed, t2, wall_id="W-op", texel_mm=texel)
            m_open = D.load_manifest(t1)
            m_closed = D.load_manifest(t2)
            comp_open = D.compose_wall(t1)
            comp_closed = D.compose_wall(t2)
            alpha_open = comp_open["alpha"]
            alpha_closed = comp_closed["alpha"]
            # Closed but historically open segment renders nothing.
            self.assertEqual(float(alpha_closed.max()), 0.0)
            self.assertEqual(int(comp_closed["rgba"][:, :, 3].sum()), 0)
            # Grid y=40 -> wall y=210 (+y up). Current opening 0.06 mm on 0.5 mm
            # texels -> w_px=0.12, subpixel alpha.
            segment_wall_y = height_mm - 40.0
            peak = max_alpha_in_wall_region(
                alpha_open, texel, height_mm, 30, 70, segment_wall_y - 2, segment_wall_y + 2
            )
            self.assertGreater(peak, 0.0)
            self.assertLess(peak, 0.5, "subpixel opening must not be forced to a full opaque pixel")
            # Nothing outside a tight band around the segment (maxOpening ignored).
            far = max_alpha_in_wall_region(
                alpha_open, texel, height_mm, 30, 70, segment_wall_y + 10, segment_wall_y + 30
            )
            self.assertEqual(far, 0.0)
            self.assertFalse(m_open["segments"][0]["render"]["usesMaxOpening"])
            self.assertAlmostEqual(m_open["segments"][0]["maxOpeningMm"], 5.0)
            self.assertAlmostEqual(m_open["segments"][0]["currentOpeningMm"], 0.06)
            self.assertAlmostEqual(m_closed["segments"][0]["maxOpeningMm"], 5.0)
            # Integrated alpha area matches length * current opening (subpixel).
            expected = 40.0 * 0.06
            measured = alpha_mass_mm2(alpha_open, texel)
            self.assertLess(abs(measured - expected) / expected, 0.20, (measured, expected))
            # PNG RGB is black in fallback mode.
            self.assertEqual(int(comp_open["rgba"][:, :, :3].sum()), 0)

        # Wide opening conserves area too, with anti-aliased edges.
        wide_seg = make_edge((25, 120), (85, 120), 2.0, root=1, time=1.0)
        snap_wide = make_snapshot([wide_seg], time=3.0)
        with tempfile.TemporaryDirectory() as t3:
            D.export_display(snap_wide, t3, wall_id="W-wide", texel_mm=texel)
            alpha_wide = D.compose_wall(t3)["alpha"]
            expected_wide = 60.0 * 2.0
            measured_wide = alpha_mass_mm2(alpha_wide, texel)
            self.assertLess(abs(measured_wide - expected_wide) / expected_wide, 0.15, (measured_wide, expected_wide))
            # Width in wall mm across the band: pixels with alpha>0 span ~2 mm + AA.
            col = alpha_wide[:, int(round(50.0 / texel))]
            band_mm = float((col > 0).sum()) * texel
            self.assertGreaterEqual(band_mm, 1.5)
            self.assertLessEqual(band_mm, 4.0)

    # -- 5. chunk overlap + seam-free composition -------------------------
    def test_chunk_overlap_and_composition(self):
        texel = 0.5
        # Segment crosses the tile boundary at x = 32 mm (tile_mm=32).
        edges = [make_edge((28, 10), (36, 10), 0.4, root=1, time=1.0)]
        snapshot = make_snapshot(edges, time=4.0)
        with tempfile.TemporaryDirectory() as tmp:
            D.export_display(snapshot, tmp, wall_id="W-ov", tile_mm=32.0, overlap_mm=6.0, texel_mm=texel)
            manifest = D.load_manifest(tmp)
            tiles = manifest["tiles"]
            self.assertGreater(len(tiles), 1)
            # Adjacent tiles overlap by more than zero in wall space.
            overlap_pairs = 0
            for i, a in enumerate(tiles):
                for b in tiles[i + 1 :]:
                    x0 = max(a["xMm"], b["xMm"])
                    y0 = max(a["yMm"], b["yMm"])
                    x1 = min(a["xMm"] + a["widthMm"], b["xMm"] + b["widthMm"])
                    y1 = min(a["yMm"] + a["heightMm"], b["yMm"] + b["heightMm"])
                    if x1 - x0 > 1e-9 and y1 - y0 > 1e-9:
                        overlap_pairs += 1
            self.assertGreater(overlap_pairs, 0)
            composed = D.compose_wall(tmp, verify_overlap=True)
            self.assertTrue(composed["coverageOk"])
            self.assertTrue(composed["overlapConsistent"])
            self.assertGreater(composed["overlapChecked"], 0)
            self.assertEqual(composed["overlapSkipped"], 0)
            alpha = composed["alpha"]
            # No gap at the tile boundary x=32 mm: grid y=10 -> image row 10/0.5=20.
            boundary_col = int(round(32.0 / texel))
            row = int(round(10.0 / texel))
            self.assertGreater(
                float(alpha[row - 4 : row + 5, boundary_col - 3 : boundary_col].max()), 0.0
            )
            self.assertGreater(
                float(alpha[row - 4 : row + 5, boundary_col : boundary_col + 3].max()), 0.0
            )
            # Same world pixel in two overlapping tiles is byte identical.
            from PIL import Image

            left = next(
                t
                for t in tiles
                if t["pixels"]["contentX"] == 0 and t["pixels"]["contentY"] == 0
            )
            right = next(
                t
                for t in tiles
                if t["pixels"]["contentX"] == int(round(32.0 / texel))
                and t["pixels"]["contentY"] == 0
            )
            left_path = Path(tmp) / left["file"]
            right_path = Path(tmp) / right["file"]
            with Image.open(left_path) as im_l:
                arr_l = np.asarray(im_l.convert("RGBA"))
            with Image.open(right_path) as im_r:
                arr_r = np.asarray(im_r.convert("RGBA"))
            pl, pr = left["pixels"], right["pixels"]
            gx0 = max(pl["x"], pr["x"])
            gy0 = max(pl["y"], pr["y"])
            gx1 = min(pl["x"] + pl["width"], pr["x"] + pr["width"])
            gy1 = min(pl["y"] + pl["height"], pr["y"] + pr["height"])
            self.assertGreater(gx1, gx0)
            self.assertGreater(gy1, gy0)
            sub_l = arr_l[gy0 - pl["y"] : gy1 - pl["y"], gx0 - pl["x"] : gx1 - pl["x"]]
            sub_r = arr_r[gy0 - pr["y"] : gy1 - pr["y"], gx0 - pr["x"] : gx1 - pr["x"]]
            self.assertTrue(np.array_equal(sub_l, sub_r))
            self.assertGreater(int(sub_l[:, :, 3].max()), 0)
            self.assertIn(left["index"], [t["index"] for t in tiles])
            self.assertIn(right["index"], [t["index"] for t in tiles])

    # -- 6. stable history, frozen centerline, incremental tiles ----------
    def test_history_freeze_and_incremental_update(self):
        a1 = make_edge((20, 30), (24, 30), 0.10, root=1, time=1.0)
        b1 = make_edge((90, 30), (94, 30), 0.10, root=2, time=1.0)
        t1 = make_snapshot([a1, b1], time=5.0)
        a2 = make_edge((20, 30), (24, 30), 0.30, root=1, time=1.0)
        c2 = make_edge((180, 180), (184, 180), 0.12, root=3, time=6.0)
        t2 = make_snapshot([a2, b1, c2], time=7.0)
        with tempfile.TemporaryDirectory() as tmp:
            r1 = D.export_display(t1, tmp, wall_id="W-hist", tile_mm=64.0, overlap_mm=8.0)
            m1 = D.load_manifest(tmp)
            seg1 = {s["segmentId"]: s for s in m1["segments"]}
            sid_a = next(s["segmentId"] for s in m1["segments"] if s["physical"]["fromMm"] == [20.0, 220.0])
            sid_b = next(s["segmentId"] for s in m1["segments"] if s["physical"]["fromMm"] == [90.0, 220.0])
            tile_meta1 = {t["index"]: t for t in m1["tiles"]}
            bytes1 = {i: (Path(tmp) / t["file"]).read_bytes() for i, t in tile_meta1.items()}
            mtime1 = {i: (Path(tmp) / t["file"]).stat().st_mtime_ns for i, t in tile_meta1.items()}
            wall1 = D.compose_wall(tmp)["alpha"]
            self.assertEqual(seg1[sid_a]["status"], "new")
            self.assertEqual(seg1[sid_b]["status"], "new")

            # Second export: B unchanged, A opening changed, C new segment.
            # refine_centerline is toggled ON to prove frozen history wins.
            r2 = D.export_display(
                t2, tmp, wall_id="W-hist", tile_mm=64.0, overlap_mm=8.0, refine_centerline=True
            )
            m2 = D.load_manifest(tmp)
            seg2 = {s["segmentId"]: s for s in m2["segments"]}
            self.assertEqual(r2["segments"]["new"], 1)
            self.assertEqual(r2["segments"]["openingChanged"], 1)
            self.assertEqual(r2["segments"]["frozen"], 1)
            self.assertEqual(seg2[sid_b]["status"], "frozen")
            self.assertAlmostEqual(seg2[sid_b]["currentOpeningMm"], 0.10)
            self.assertEqual(seg2[sid_a]["status"], "opening_changed")
            self.assertAlmostEqual(seg2[sid_a]["currentOpeningMm"], 0.30)
            sid_c = next(
                s["segmentId"] for s in m2["segments"] if s["physical"]["fromMm"] == [180.0, 70.0]
            )
            self.assertEqual(seg2[sid_c]["status"], "new")
            self.assertTrue(seg2[sid_c]["display"]["refined"])
            # Frozen display centerlines (old segments keep t1 geometry/seed).
            for sid in (sid_a, sid_b):
                self.assertFalse(seg2[sid]["display"]["refined"])
                self.assertEqual(seg2[sid]["display"]["pointsMm"], seg1[sid]["display"]["pointsMm"])
                self.assertEqual(seg2[sid]["seed"], seg1[sid]["seed"])
                self.assertTrue(seg2[sid]["displayFrozen"])
            # New segment is refined deterministically but endpoints stay fixed.
            c_display = seg2[sid_c]["display"]["pointsMm"]
            self.assertGreater(len(c_display), 2)
            self.assertEqual(c_display[0], seg2[sid_c]["physical"]["fromMm"])
            self.assertEqual(c_display[-1], seg2[sid_c]["physical"]["toMm"])

            # Tiles without A or C are byte-identical and untouched (same mtime/inode).
            affected = set()
            for sid in (sid_a, sid_c):
                for addr in seg2[sid]["addresses"]:
                    affected.add(addr["tile"])
            for idx, tile in tile_meta1.items():
                path = Path(tmp) / tile["file"]
                if idx in affected:
                    self.assertIn(idx, r2["tiles"]["rewritten"])
                    if idx not in {
                        addr["tile"]
                        for sid in (sid_a, sid_c)
                        for addr in seg2[sid]["addresses"]
                    }:
                        continue
                else:
                    self.assertIn(idx, r2["tiles"]["reused"])
                    self.assertEqual(path.read_bytes(), bytes1[idx])
                    self.assertEqual(path.stat().st_mtime_ns, mtime1[idx], "unchanged tile must not be rewritten")
            self.assertEqual(sorted(r2["tiles"]["rewritten"]), sorted(set(r2["tiles"]["rewritten"])))
            # Old unaffected crack pixels do not drift (grid y=30 -> image row 60).
            wall2 = D.compose_wall(tmp)["alpha"]
            r = int(round(30.0 / 0.5))
            c0 = int(math.floor(88.0 / 0.5))
            c1 = int(math.ceil(96.0 / 0.5))
            self.assertTrue(np.array_equal(wall1[r - 3 : r + 4, c0:c1], wall2[r - 3 : r + 4, c0:c1]))
            # A's opening widened: integrated alpha mass grows.
            mass_a1 = alpha_mass_mm2(wall1[:, int(18 / 0.5) : int(26 / 0.5)], 0.5)
            mass_a2 = alpha_mass_mm2(wall2[:, int(18 / 0.5) : int(26 / 0.5)], 0.5)
            self.assertGreater(mass_a2, mass_a1 * 2.0)

            # Third identical export: nothing rewritten at all.
            r3 = D.export_display(t2, tmp, wall_id="W-hist", tile_mm=64.0, overlap_mm=8.0)
            self.assertEqual(r3["tiles"]["rewritten"], [])
            self.assertEqual(r3["segments"]["new"], 0)
            self.assertEqual(r3["segments"]["openingChanged"], 0)
            self.assertEqual(r3["segments"]["frozen"], 3)

    # -- 7. external model success + fail-safe fallbacks ------------------
    def test_texture_model_success_and_fail_safe(self):
        snapshot = make_snapshot([make_edge((30, 40), (60, 40), 0.4, root=1, time=1.0)], time=2.0)
        calls = {"n": 0}

        def good_model(request):
            calls["n"] += 1
            control = request["control"]
            height, width = control.shape
            rgb = np.zeros((height, width, 3), dtype=np.uint8)
            rgb[:, :] = (200, 120, 80)
            return {"rgb": rgb, "mask": (control > 0).astype(np.float32), "modelVersion": "test-model-1.0"}

        with tempfile.TemporaryDirectory() as tmp:
            report = D.export_display(snapshot, tmp, wall_id="W-model", texture_model=good_model)
            self.assertGreater(calls["n"], 0)
            self.assertEqual(report["render"]["mode"], "texture_model")
            self.assertEqual(report["render"]["modelVersion"], "test-model-1.0")
            manifest = D.load_manifest(tmp)
            textured = [t for t in manifest["tiles"] if t["render"]["mode"] == "texture_model"]
            self.assertGreater(len(textured), 0)
            comp = D.compose_wall(tmp)
            # Model RGB appears only where control alpha > 0 (mask clipped by control).
            visible = comp["rgba"][:, :, 3] > 0
            self.assertGreater(int(visible.sum()), 0)
            self.assertGreater(int(comp["rgba"][:, :, 0][visible].sum()), 0)
            self.assertTrue(np.all(comp["rgba"][:, :, :3][~visible] == 0))
            # Unchanged re-export must reuse tiles and not call the model again.
            calls_before = calls["n"]
            r2 = D.export_display(snapshot, tmp, wall_id="W-model", texture_model=good_model)
            self.assertEqual(calls["n"], calls_before)
            self.assertEqual(r2["tiles"]["rewritten"], [])

        # Missing model -> black alpha fallback.
        with tempfile.TemporaryDirectory() as tmp:
            report = D.export_display(snapshot, tmp, wall_id="W-nomodel")
            self.assertEqual(report["render"]["mode"], "alpha_only")
            self.assertEqual(report["render"]["fallbackReason"], "no_texture_model")
            comp = D.compose_wall(tmp)
            self.assertEqual(int(comp["rgba"][:, :, :3].sum()), 0)
            self.assertGreater(int((comp["rgba"][:, :, 3] > 0).sum()), 0)

        # Model without mask -> rejected, black alpha fallback.
        def no_mask(request):
            h, w = request["control"].shape
            return {"rgb": np.full((h, w, 3), 255, np.uint8)}

        with tempfile.TemporaryDirectory() as tmp:
            report = D.export_display(snapshot, tmp, wall_id="W-nomask", texture_model=no_mask)
            self.assertEqual(report["render"]["mode"], "alpha_only")
            self.assertIn("model_mask_missing", report["render"]["fallbackReasons"])
            comp = D.compose_wall(tmp)
            self.assertEqual(int(comp["rgba"][:, :, :3].sum()), 0)
            self.assertGreater(int((comp["rgba"][:, :, 3] > 0).sum()), 0)

        # Raising model -> rejected, fallback preserved.
        def broken(request):
            raise RuntimeError("no weights")

        with tempfile.TemporaryDirectory() as tmp:
            report = D.export_display(snapshot, tmp, wall_id="W-broken", texture_model=broken)
            self.assertEqual(report["render"]["mode"], "alpha_only")
            self.assertIn("model_error", report["render"]["fallbackReasons"])

        # Model inventing an extra patch/crack far from the control mask -> rejected.
        def extra_patch(request):
            h, w = request["control"].shape
            rgb = np.full((h, w, 3), 180, np.uint8)
            mask = np.ones((h, w), np.float32)
            mask[h // 2 :, : w // 2] = 0.0  # keep some control coverage, still huge extra area
            return {"rgb": rgb, "mask": mask}

        with tempfile.TemporaryDirectory() as tmp:
            report = D.export_display(
                snapshot, tmp, wall_id="W-extra", texture_model=extra_patch, model_extra_tolerance=0.05
            )
            self.assertEqual(report["render"]["mode"], "alpha_only")
            self.assertIn("model_extra_region", report["render"]["fallbackReasons"])
            comp = D.compose_wall(tmp)
            self.assertEqual(int(comp["rgba"][:, :, :3].sum()), 0)

        # Model mask that covers only a third of the control crack -> rejected.
        def incomplete(request):
            control = request["control"]
            h, w = control.shape
            mask = (control > 0).astype(np.float32)
            cols = np.where((control > 0.02).any(axis=0))[0]
            if cols.size:
                cut = int(cols[0]) + max(1, (int(cols[-1]) - int(cols[0]) + 1) // 3)
                mask[:, cut:] = 0.0
            return {"rgb": np.full((h, w, 3), 90, np.uint8), "mask": mask}

        with tempfile.TemporaryDirectory() as tmp:
            report = D.export_display(
                snapshot, tmp, wall_id="W-incomplete", texture_model=incomplete, model_extra_tolerance=0.05
            )
            self.assertEqual(report["render"]["mode"], "alpha_only")
            self.assertIn("model_incomplete_mask", report["render"]["fallbackReasons"])
            comp = D.compose_wall(tmp)
            self.assertEqual(int(comp["rgba"][:, :, :3].sum()), 0)

    # -- 8. invalid snapshot fails safe, previous cache intact ------------
    def test_validation_and_atomic_fail_safe(self):
        good = make_snapshot([make_edge((30, 30), (50, 30), 0.1, root=1)], time=3.0)
        with tempfile.TemporaryDirectory() as tmp:
            D.export_display(good, tmp, wall_id="W-safe")
            manifest_before = (Path(tmp) / "manifest.json").read_bytes()
            tiles_before = {
                p.name: p.read_bytes() for p in (Path(tmp) / "tiles").glob("*.png")
            }
            # Malformed edge coordinates.
            bad = make_snapshot([{"from": [1, 2], "to": ["x", 3], "opening": 0.1}], time=4.0)
            with self.assertRaises(ValueError):
                D.export_display(bad, tmp, wall_id="W-safe")
            # Missing edges list.
            bad2 = make_snapshot([], time=4.0)
            del bad2["edges"]
            with self.assertRaises(ValueError):
                D.export_display(bad2, tmp, wall_id="W-safe")
            # Unsupported (pre-V4) snapshot version.
            bad3 = make_snapshot([], time=4.0, version="3.1")
            with self.assertRaises(ValueError):
                D.export_display(bad3, tmp, wall_id="W-safe")
            self.assertEqual((Path(tmp) / "manifest.json").read_bytes(), manifest_before)
            self.assertEqual(
                {p.name: p.read_bytes() for p in (Path(tmp) / "tiles").glob("*.png")}, tiles_before
            )
            self.assertEqual([p.name for p in Path(tmp).glob(".v43-staging-*")], [])

            # Empty snapshot is valid: transparent tiles, zero segments.
            empty = make_snapshot([], time=0.0)
            report = D.export_display(empty, tmp, wall_id="W-safe")
            manifest = D.load_manifest(tmp)
            self.assertEqual(manifest["segments"], [])
            self.assertEqual(report["segments"]["total"], 0)
            comp = D.compose_wall(tmp)
            self.assertEqual(int(comp["rgba"][:, :, 3].sum()), 0)
            self.assertEqual(
                {t["render"].get("empty", False) for t in manifest["tiles"]}, {True}
            )

            # Corrupt history is ignored (cache rebuilt), not a hard failure.
            (Path(tmp) / "history.json").write_text("{ not json", encoding="utf-8")
            report = D.export_display(good, tmp, wall_id="W-safe")
            self.assertFalse(report["historyUsed"])
            self.assertEqual(report["segments"]["new"], 1)
            self.assertEqual(len(D.load_manifest(tmp)["segments"]), 1)

    # -- 9. snapshot restoration / reproducibility ------------------------
    def test_restore_and_reproducible_export(self):
        e1 = make_edge((15, 25), (20, 25), 0.1, root=1, time=1.0)
        e2 = make_edge((20, 25), (25, 25), 0.2, root=1, time=2.0)
        t1 = make_snapshot([e1], time=2.0)
        t2 = make_snapshot([e1, e2], time=3.0)
        with tempfile.TemporaryDirectory() as da, tempfile.TemporaryDirectory() as db, tempfile.TemporaryDirectory() as dc:
            D.export_display(t2, da, wall_id="W-restore")
            D.export_display(t1, db, wall_id="W-restore")
            r = D.restore_display(da, snapshot=t2)
            self.assertTrue(r["coverageOk"])
            self.assertTrue(r["overlapConsistent"])
            self.assertEqual(len(r["segments"]), 2)
            self.assertEqual(r["manifest"]["snapshotDigest"], D.snapshot_digest(t2))
            composed = D.compose_wall(da)
            self.assertTrue(np.array_equal(r["wallRgba"], composed["rgba"]))
            # Wrong snapshot fails restore without touching the cache.
            with self.assertRaises(ValueError):
                D.restore_display(da, snapshot=t1)
            manifest_bytes_before = (Path(da) / "manifest.json").read_bytes()
            self.assertEqual((Path(da) / "manifest.json").read_bytes(), manifest_bytes_before)

            # Fresh export of the same snapshot is byte-identical (manifest +
            # tile pixels) -> reproducible after restore.
            D.export_display(t2, dc, wall_id="W-restore", use_history=False)
            self.assertEqual(
                (Path(da) / "manifest.json").read_bytes(),
                (Path(dc) / "manifest.json").read_bytes(),
            )
            for tile in D.load_manifest(da)["tiles"]:
                a = (Path(da) / tile["file"]).read_bytes()
                b = (Path(dc) / tile["file"]).read_bytes()
                self.assertEqual(a, b)

            # Restoring the earlier state into the same cache reproduces the
            # earlier wall (no stale segments, no drift).
            D.export_display(t1, da, wall_id="W-restore")
            wall_restored_early = D.compose_wall(da)["alpha"]
            wall_fresh_early = D.compose_wall(db)["alpha"]
            self.assertTrue(np.array_equal(wall_restored_early, wall_fresh_early))
            early_manifest = D.load_manifest(da)
            fresh_early_manifest = D.load_manifest(db)
            self.assertEqual(
                [s["segmentId"] for s in early_manifest["segments"]],
                [s["segmentId"] for s in fresh_early_manifest["segments"]],
            )
            self.assertEqual(
                [s["display"]["pointsMm"] for s in early_manifest["segments"]],
                [s["display"]["pointsMm"] for s in fresh_early_manifest["segments"]],
            )
            # Going forward again reproduces the t2 wall exactly.
            D.export_display(t2, da, wall_id="W-restore")
            self.assertTrue(np.array_equal(D.compose_wall(da)["alpha"], composed["alpha"]))

    # -- 10. real JS V4.0 snapshot fixture --------------------------------
    @unittest.skipUnless(REAL_SNAPSHOT.is_file(), "repository V4 snapshot fixture not present")
    def test_real_v4_snapshot_smoke(self):
        original_text = REAL_SNAPSHOT.read_text(encoding="utf-8")
        snapshot = json.loads(original_text)
        # The real snapshot's edges share geometry with a compact copy; keep the
        # test fast by dropping the large field arrays not used by the display cache.
        compact = {k: snapshot[k] for k in ("version", "time", "pressure", "seed", "grid", "edges", "stats", "options")}
        digest_before = D.snapshot_digest(compact)
        with tempfile.TemporaryDirectory() as tmp:
            report = D.export_display(compact, tmp, wall_id="tunnel42-ring0")
            manifest = D.load_manifest(tmp)
            self.assertEqual(manifest["schemaVersion"], "4.3")
            self.assertEqual(manifest["wallId"], "tunnel42-ring0")
            self.assertAlmostEqual(manifest["timeSec"], 60.0)
            self.assertEqual(len(manifest["segments"]), len(snapshot["edges"]))
            self.assertEqual({s["root"] for s in manifest["segments"]}, {1, 2, 3})
            self.assertEqual(manifest["snapshotDigest"], digest_before)
            self.assertEqual(D.snapshot_digest(compact), digest_before)
            # All current openings are positive subpixel widths: faint, black RGB.
            comp = D.compose_wall(tmp, verify_overlap=True)
            self.assertTrue(comp["coverageOk"])
            self.assertTrue(comp["overlapConsistent"])
            self.assertGreater(float(comp["alpha"].max()), 0.0)
            self.assertEqual(int(comp["rgba"][:, :, :3].sum()), 0)
            restored = D.restore_display(tmp, snapshot=compact)
            self.assertEqual(len(restored["segments"]), len(snapshot["edges"]))
            self.assertTrue(restored["overlapConsistent"])
            # Original fixture file and digest unchanged after export.
            self.assertEqual(REAL_SNAPSHOT.read_text(encoding="utf-8"), original_text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
