import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from algorithm.taxonomy import class_key, per_class_samples, SUPPORTED
from algorithm.stage1_trend import (TrendMapperRegistry, PhysicalTrend,
                                    physical_trend_from_manifest, map_physical_trend,
                                    reconstruct)
from algorithm.stage2_render import (DeterministicWidthRenderer, PatternRendererRegistry,
                                     composite_patch, render_trend_bundle,
                                     width_control_for_tile)


def manifest():
    return {
        'wallId': 'wall-A', 'widthMm': 20, 'heightMm': 20, 'texelMm': 0.5,
        'timeSec': 2.0, 'snapshotDigest': 'synthetic-test',
        'segments': [
            {'segmentId': 's1', 'branchId': 'b1', 'root': 1, 'timeSec': 1.0,
             'currentOpeningMm': 0.5, 'classKey': 'tack_tunnel_data:40',
             'physical': {'fromMm': [2.0, 10.0], 'toMm': [5.0, 10.0]}},
            {'segmentId': 's2', 'branchId': 'b1', 'root': 1, 'timeSec': 1.5,
             'currentOpeningMm': 0.5, 'classKey': 'tack_tunnel_data:40',
             'physical': {'fromMm': [5.0, 10.0], 'toMm': [8.0, 10.0]}},
        ],
    }


class FakeMapper:
    class_key = 'tack_tunnel_data:40'

    def __init__(self, offsets=None, key=None):
        if key is not None:
            self.class_key = key
        self.offsets = offsets

    def map(self, points, branch):
        return np.array([0.0, 1.0, 0.0]) if self.offsets is None else self.offsets


class TaxonomyTests(unittest.TestCase):
    def test_dataset_and_class_units_are_never_merged(self):
        a = np.zeros((4, 4), dtype=bool); a[1, 1] = True
        b = np.zeros((4, 4), dtype=bool); b[2, 2] = True
        records = [{
            'dataset': 'tack_tunnel_data', 'image_id': 'TA_1', 'split': 'train',
            'group': 'TA', 'masks': {40: a, 160: b},
        }]
        out = per_class_samples('tack_tunnel_data', records)
        self.assertEqual(set(out), {class_key('tack_tunnel_data', 40),
                                    class_key('tack_tunnel_data', 160)})
        crack = out[class_key('tack_tunnel_data', 40)][0]
        water = out[class_key('tack_tunnel_data', 160)][0]
        self.assertEqual(crack['split'], 'train')
        self.assertEqual(water['class_name'], 'Water')
        self.assertEqual(crack['raw_labels_present'], ['160', '40'])
        self.assertNotEqual(crack['image_id'], water['image_id'] + ':merged')
        with self.assertRaises(ValueError):
            class_key('dacl10k', 40)  # TTD id does not leak into dacl10k
        self.assertEqual(len(SUPPORTED['dacl10k']['classes']), 19)

    def test_official_split_conflict_is_rejected(self):
        m = np.ones((2, 2), dtype=bool)
        records = [{'image_id': 'x', 'split': 'train', 'group': 'g', 'masks': {40: m}},
                   {'image_id': 'x', 'split': 'val', 'group': 'g', 'masks': {40: m}}]
        with self.assertRaises(ValueError):
            per_class_samples('tack_tunnel_data', records)


class StageOneTests(unittest.TestCase):
    def test_manifest_is_read_only_and_mapper_preserves_endpoints_and_opening(self):
        raw = manifest()
        before = json.dumps(raw)
        trend = physical_trend_from_manifest(raw)
        self.assertEqual(len(trend.branches), 1)
        self.assertEqual(trend.branches[0].openings_mm, [0.5, 0.5])
        registry = TrendMapperRegistry()
        registry.register('tack_tunnel_data:40', FakeMapper())
        display = map_physical_trend(trend, registry)
        branch = display.branches[0]
        self.assertEqual(branch.segment_ids, ['s1', 's2'])
        self.assertEqual(branch.opening_mm, [0.5, 0.5])
        np.testing.assert_allclose(branch.display_points_mm[0], [2., 10.])
        np.testing.assert_allclose(branch.display_points_mm[-1], [8., 10.])
        self.assertGreater(branch.display_points_mm[1][1], 10.0)
        self.assertEqual(json.dumps(raw), before)

    def test_identity_fallback_and_class_mismatch_guard(self):
        trend = physical_trend_from_manifest(manifest())
        registry = TrendMapperRegistry()
        with self.assertRaises(ValueError):
            registry.register('tack_tunnel_data:160', FakeMapper(key='tack_tunnel_data:40'))
        display = map_physical_trend(trend, registry)
        np.testing.assert_allclose(display.branches[0].display_points_mm,
                                   trend.branches[0].points_mm)

    def test_wild_mapper_offset_is_shrunk_by_physics(self):
        trend = physical_trend_from_manifest(manifest())
        registry = TrendMapperRegistry()
        registry.register('tack_tunnel_data:40', FakeMapper(np.array([0., 100., 0.])))
        display = map_physical_trend(trend, registry)
        b = display.branches[0]
        self.assertTrue(b.constraint['repaired'])
        self.assertLessEqual(abs(float(b.offsets_mm[1])), 1.0)
        self.assertEqual(float(b.offsets_mm[0]), 0.0)


class StageTwoTests(unittest.TestCase):
    def setUp(self):
        trend = physical_trend_from_manifest(manifest())
        self.trend = map_physical_trend(trend, TrendMapperRegistry())
        self.tile = {'xMm': 0.0, 'yMm': 0.0, 'widthMm': 20.0, 'heightMm': 20.0}

    def test_subpixel_opening_area_and_zero_opening(self):
        control = width_control_for_tile(self.trend, 'tack_tunnel_data:40', self.tile)
        area_mm2 = float(control.sum()) * self.trend.texel_mm ** 2
        expected = 2 * (3.0 * 0.5)  # length 6 mm, opening 0.5 mm
        self.assertGreater(control.max(), 0.0)
        self.assertAlmostEqual(area_mm2, expected, delta=0.4 * expected)
        self.trend.branches[0].opening_mm = [0.0, 0.0]
        self.assertEqual(float(width_control_for_tile(self.trend, 'tack_tunnel_data:40', self.tile).max()), 0.0)

    def test_renderer_registry_requires_approved_and_exact_class(self):
        reg = PatternRendererRegistry()
        with self.assertRaises(ValueError):
            reg.register(FakeRenderer())
        reg.register(FakeRenderer(), approved=True)
        renderer, source = reg.resolve('tack_tunnel_data:40')
        self.assertIsInstance(renderer, FakeRenderer)
        other, source_other = reg.resolve('tack_tunnel_data:160')
        self.assertEqual(source_other, 'deterministic')
        self.assertNotEqual(renderer.class_key, other.class_key)

    def test_pattern_validation_rejects_extra_region_and_accepts_local(self):
        control = width_control_for_tile(self.trend, 'tack_tunnel_data:40', self.tile)
        shape = control.shape
        rgba = np.zeros((*shape, 4), dtype=np.uint8)
        rgba[..., 0] = 25; rgba[..., 1] = 25; rgba[..., 2] = 25
        rgba[..., 3] = (control > 0).astype(np.uint8) * 255
        good, ok, reason, stats = composite_patch(control, rgba)
        self.assertTrue(ok, reason)
        outside = rgba.copy()
        outside[0:3, 0:3, 3] = 255
        bad, ok2, reason2, stats2 = composite_patch(control, outside)
        self.assertFalse(ok2)
        self.assertEqual(reason2, 'extra_visible_region')
        self.assertEqual(int(bad[..., 3].max()), 0)

    def test_bundle_fallback_png_and_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            reg = PatternRendererRegistry()
            result = render_trend_bundle(self.trend, folder, reg, tile_mm=8.0, overlap_mm=2.0)
            manifest_file = Path(folder) / 'manifest.json'
            self.assertTrue(manifest_file.exists())
            data = json.loads(manifest_file.read_text())
            self.assertEqual(data['schemaVersion'], '4.3')
            self.assertTrue(data['tiles'])
            used = 0
            for tile in data['tiles']:
                with Image.open(Path(folder) / tile['file']) as image:
                    self.assertEqual(image.mode, 'RGBA')
                    self.assertEqual(image.size, (tile['pixels']['width'], tile['pixels']['height']))
                if tile['classes']:
                    used += 1
                    self.assertIn('tack_tunnel_data:40', tile['classes'])
            self.assertGreater(used, 0)


class FakeRenderer:
    class_key = 'tack_tunnel_data:40'
    approved = False

    def render(self, request):
        alpha = request['control_alpha']
        rgba = np.zeros((*alpha.shape, 4), dtype=np.uint8)
        rgba[..., 0] = 10; rgba[..., 1] = 20; rgba[..., 2] = 30
        rgba[..., 3] = np.where(alpha > 0, 180, 0).astype(np.uint8)
        return {'rgba': rgba, 'modelVersion': 'synthetic-test', 'classKey': self.class_key}


class RendererDataTests(unittest.TestCase):
    def test_labelme_masks_keep_classes_separate_and_output_patches(self):
        from algorithm.renderer_data import load_labelme_class_mask, Dacl10kPatchDataset
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'images' / 'train').mkdir(parents=True)
            (root / 'annotations' / 'train').mkdir(parents=True)
            Image.new('RGB', (64, 64), (120, 100, 90)).save(root / 'images' / 'train' / 'sample.jpg')
            ann = {'imageWidth': 64, 'imageHeight': 64, 'imageName': 'sample.jpg',
                   'imagePath': 'images/train/sample.jpg', 'split': 'train',
                   'shapes': [{'label': 'Crack', 'shape_type': 'polygon',
                               'points': [[10, 10], [50, 10], [50, 20], [10, 20]]},
                              {'label': 'Rust', 'shape_type': 'polygon',
                               'points': [[30, 10], [50, 10], [50, 20], [30, 20]]}]}
            (root / 'annotations' / 'train' / 'sample.json').write_text(json.dumps(ann))
            target, other, _ = load_labelme_class_mask(root / 'annotations' / 'train' / 'sample.json', 'Crack')
            self.assertTrue(target[15, 20])
            self.assertTrue(other[15, 40])
            dataset = Dacl10kPatchDataset(root, class_id=0, patch_size=32, crops_per_image=1)
            self.assertGreater(len(dataset), 0)
            patch = dataset[0]
            self.assertEqual(patch['image'].shape, (32, 32, 3))
            self.assertEqual(patch['mask'].shape, (32, 32))


class RendererModelTests(unittest.TestCase):
    @unittest.skipUnless(__import__('importlib').util.find_spec('torch'), 'torch not installed locally')
    def test_lightweight_renderer_preserves_physical_alpha_and_class(self):
        from algorithm.renderer_model import make_model, TrainedPatternRenderer
        model = make_model(4).eval()
        renderer = TrainedPatternRenderer(model, 'tack_tunnel_data:40', 'synthetic', approved=True)
        control = np.zeros((16, 16), dtype=np.float32)
        control[8, 3:12] = 0.05
        out = renderer.render({'class_key': 'tack_tunnel_data:40', 'control_alpha': control})
        self.assertEqual(out['classKey'], 'tack_tunnel_data:40')
        np.testing.assert_array_equal(out['rgba'][..., 3],
                                      np.round(control * 255).astype(np.uint8))
        with self.assertRaises(ValueError):
            renderer.render({'class_key': 'tack_tunnel_data:160', 'control_alpha': control})


if __name__ == '__main__':
    unittest.main()
