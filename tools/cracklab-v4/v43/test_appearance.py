import unittest

import numpy as np

from appearance import assess_candidate, composite_preserving_support, physical_support


class AppearanceContractTests(unittest.TestCase):
    def test_independent_mask_required_and_extra_region_rejected(self):
        control = np.zeros((24, 24), dtype=np.uint8)
        control[7:17, 12] = 255
        self.assertFalse(assess_candidate(control, control)['accepted'])
        self.assertFalse(assess_candidate(control, None)['accepted'])
        distant = np.zeros_like(control)
        distant[7:17, 2] = 255
        self.assertFalse(assess_candidate(control, distant)['accepted'])
        nearby = np.zeros_like(control)
        nearby[7:17, 13] = 255
        self.assertTrue(assess_candidate(control, nearby)['accepted'])

    def test_alpha_composite_preserves_source_outside_support(self):
        control = np.zeros((24, 24), dtype=np.uint8)
        control[7:17, 12] = 255
        support = physical_support(control)
        source = np.full((24, 24, 4), 100, dtype=np.uint8)
        layer = np.full_like(source, 255)
        output = composite_preserving_support(source, layer, support)
        np.testing.assert_array_equal(output[~support], source[~support])
        self.assertFalse(np.array_equal(output[support], source[support]))
