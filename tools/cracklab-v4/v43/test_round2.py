import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from round2.common import (to_principal_frame, from_principal_frame, reconstruct,
                           self_intersection_count, enforce_physics, check_path,
                           earth_mover_1d, offset_autocorr, subsample_path)


class Round2PhysicsTests(unittest.TestCase):
    def test_principal_frame_round_trip(self):
        pts = np.array([[2., 3.], [5., 1.], [7., -2.]])
        local = to_principal_frame(pts, origin=(1., 2.), angle_rad=0.63)
        back = from_principal_frame(local, origin=(1., 2.), angle_rad=0.63)
        np.testing.assert_allclose(back, pts, atol=1e-12)

    def test_self_intersection_detects_loop_but_not_open_path(self):
        line = [[0, 0], [1, 0], [2, 0], [3, 0]]
        loop = [[0, 0], [3, 0], [3, 3], [0, 3], [0, -1], [3, -1]]
        self.assertEqual(self_intersection_count(line), 0)
        self.assertGreater(self_intersection_count(loop), 0)

    def test_constraint_preserves_endpoints_and_blocks_forbidden_zone(self):
        coarse = np.array([[2., 2.], [6., 2.], [10., 2.]])
        offsets = np.array([0., 50., 0.])  # wild out-of-bounds excursion
        fixed, info = enforce_physics(coarse, offsets, image_width=20, image_height=20)
        self.assertTrue(info['raw_violations'])
        self.assertTrue(info['repaired'])
        self.assertEqual(fixed[0], 0.0)
        self.assertEqual(fixed[-1], 0.0)
        self.assertEqual(check_path(reconstruct(coarse, fixed), coarse,
                                    image_width=20, image_height=20), [])
        forbidden = np.zeros((20, 20), dtype=bool)
        forbidden[0:4, :] = True  # blocks a reconstructed point pushed toward the top
        fixed2, info2 = enforce_physics(np.array([[8., 5.], [10., 5.], [12., 5.]]),
                                        np.array([0., -2., 0.]),
                                        image_width=20, image_height=20,
                                        forbidden_mask=forbidden)
        self.assertIn('enters_forbidden_mask', info2['raw_violations'])
        self.assertEqual(check_path(reconstruct(np.array([[8., 5.], [10., 5.], [12., 5.]]),
                                                fixed2),
                                    np.array([[8., 5.], [10., 5.], [12., 5.]]),
                                    image_width=20, image_height=20,
                                    forbidden_mask=forbidden), [])

    def test_distribution_and_autocorrelation_metrics(self):
        self.assertAlmostEqual(earth_mover_1d([0, 0, 0], [1, 1, 1]), 1.0)
        self.assertGreater(offset_autocorr([0, 1, 2, 3, 4, 5], 1), 0.8)
        self.assertEqual(len(subsample_path([[0, 0], [1, 0], [2, 0], [3, 0]], 2)), 3)


if __name__ == '__main__':
    unittest.main()
