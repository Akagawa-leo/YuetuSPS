import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

try:
    from .evaluate import compare
    from .shape import features, partition
except ImportError:
    from evaluate import compare
    from shape import features, partition


def pair(split='train', group='section', image='photo'):
    return dict(split=split, dataset='dacl10k', group=group, image_id=image, units='px',
                coarse_xy=[[0, 0], [1, 0], [2, 0]], offsets=[0.0, 0.4, 0.0])


class ShapeDataTests(unittest.TestCase):
    def test_curvature_features_are_rotation_and_translation_invariant(self):
        shape = [[0, 0], [1, 0], [1, 1]]
        translated = [[8-y, 4+x] for x,y in shape]
        np.testing.assert_allclose(features(shape), features(translated), atol=1e-12)
        with self.assertRaises(ValueError):
            features([[0, 0], [0, 0]])

    def test_group_and_photo_leakage_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'leakage'):
            partition([pair(), pair('val', image='other')])
        with self.assertRaisesRegex(ValueError, 'leakage'):
            partition([pair(), pair('val', group='different')])
        self.assertEqual(len(partition([pair(), pair('test','different','other')])['test']), 1)
        official = pair('val', image='other')
        official['source_split'] = 'validation'
        official_train = pair()
        official_train['source_split'] = 'train'
        self.assertEqual(len(partition([official_train, official])['val']), 1)


class IndependentEvaluationTests(unittest.TestCase):
    def test_shifted_mask_has_exact_and_tolerant_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            control, visible = Path(tmp)/'control.png', Path(tmp)/'visible.png'
            expected = np.zeros((10,10),dtype=np.uint8)
            expected[2:8,4] = 255
            observed = np.zeros_like(expected)
            observed[2:8,5] = 255
            Image.fromarray(expected).save(control)
            Image.fromarray(observed).save(visible)
            stats = compare(control,visible,1,1)
            self.assertEqual(stats['iou'], 0)
            self.assertEqual(stats['control_pixel_recall_within_radius'], 1)
            self.assertEqual(stats['observed_pixel_precision_within_radius'], 1)
            with self.assertRaises(ValueError):
                compare(control,control,1,1)
