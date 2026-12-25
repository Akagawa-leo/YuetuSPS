"""Per-class patch data for local pattern renderer training.

TTD reader uses official per-tunnel train/val/test CSV and indexed masks.
LabelMe polygon helper is provided for dacl10k official annotations; class
masks are always built separately per raw class and never merged.
"""
import csv
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from taxonomy import TTD_CLASSES, DACL10K_CLASSES


def ttd_mask_name(image_name):
    stem = Path(image_name).stem
    prefix, view = stem.rsplit('_', 1)
    return f'{prefix}_fuse_{view}_1band.png'


def load_labelme_class_mask(json_path, class_name, width=None, height=None):
    """Convert official dacl10k-style LabelMe polygons to separate class masks."""
    annotation = json.loads(Path(json_path).read_text(encoding='utf-8'))
    width = int(width or annotation['imageWidth'])
    height = int(height or annotation['imageHeight'])
    target = Image.new('1', (width, height), 0)
    other = Image.new('1', (width, height), 0)
    draw_t, draw_o = ImageDraw.Draw(target), ImageDraw.Draw(other)
    for shape in annotation.get('shapes', []):
        if shape.get('shape_type') != 'polygon':
            continue
        points = [(float(x), float(y)) for x, y in shape.get('points', [])]
        if len(points) < 3:
            continue
        if shape.get('label') == class_name:
            draw_t.polygon(points, fill=1)
        else:
            draw_o.polygon(points, fill=1)
    return np.asarray(target, dtype=bool), np.asarray(other, dtype=bool), annotation


@dataclass
class PatchRecord:
    image_path: str
    mask_path: str
    class_id: int
    x: int
    y: int
    size: int
    split: str
    group: str
    image_id: str
    annotation_path: str = None
    annotation_class_name: str = None


class TTDPatchDataset:
    """Deterministic crack/class-focused crops from official TTD split CSVs."""
    def __init__(self, root, class_id=40, patch_size=128, crops_per_image=4, seed=43,
                 limit_per_split=None):
        if class_id not in TTD_CLASSES:
            raise ValueError('not an official TTD class id')
        self.root = Path(root)
        self.class_id = int(class_id)
        self.patch_size = int(patch_size)
        self.seed = int(seed)
        self.records = []
        self._discover(crops_per_image)
        if limit_per_split:
            self.records = [r for r in self.records if r.split in limit_per_split][:sum(limit_per_split.values())]

    def _discover(self, crops_per_image):
        rng = np.random.default_rng(self.seed)
        model_dir = self.root / '2_model_input'
        for csv_path in sorted(model_dir.glob('T?_*.csv')):
            if csv_path.name.endswith('dataset_labels.csv'):
                continue
            parts = csv_path.stem.rsplit('_', 1)
            if len(parts) != 2 or parts[1] not in ('train', 'val', 'test'):
                continue
            split = parts[1]
            with csv_path.open(encoding='utf-8-sig', newline='') as f:
                rows = list(csv.DictReader(f))
            for row in rows:
                image_name = Path(row['filename']).name
                image_path = self.root / '3_img' / image_name
                mask_path = self.root / '3_mask' / ttd_mask_name(image_name)
                if not image_path.is_file() or not mask_path.is_file():
                    continue
                if mask_path.stat().st_size < 200:
                    continue
                with Image.open(mask_path) as mi:
                    arr = np.asarray(mi.convert('L'))
                target_pixels = np.argwhere(arr == self.class_id)
                if target_pixels.size == 0:
                    continue
                other_mask = (arr != 0) & (arr != self.class_id)
                h, w = arr.shape
                size = min(self.patch_size, h, w)
                made = 0
                for _ in range(crops_per_image * 3):
                    if made >= crops_per_image:
                        break
                    y0, x0 = target_pixels[int(rng.integers(len(target_pixels)))]
                    jy = int(rng.integers(-size // 3, size // 3 + 1))
                    jx = int(rng.integers(-size // 3, size // 3 + 1))
                    top = int(np.clip(y0 + jy - size // 2, 0, h - size))
                    left = int(np.clip(x0 + jx - size // 2, 0, w - size))
                    tgt = arr[top:top + size, left:left + size] == self.class_id
                    if tgt.sum() < 5:  # avoid nearly empty crops
                        continue
                    if other_mask[top:top + size, left:left + size].any():
                        continue
                    self.records.append(PatchRecord(str(image_path), str(mask_path), self.class_id,
                                                    left, top, size, split, csv_path.stem[:2], image_name))
                    made += 1

    def split(self, name):
        return [r for r in self.records if r.split == name]

    def subset(self, name):
        return PatchSubset(self, [i for i, r in enumerate(self.records) if r.split == name])

    def __len__(self):
        return len(self.records)

    def __getitem__(self, index):
        rec = self.records[index]
        with Image.open(rec.image_path) as im:
            full_rgb = np.asarray(im.convert('RGB'))
        if rec.annotation_path:
            target, other, _ = load_labelme_class_mask(rec.annotation_path, rec.annotation_class_name,
                                                        full_rgb.shape[1], full_rgb.shape[0])
            # Exclude pixels claimed by other annotated classes from this class mask.
            raw = (target & ~other).astype(np.uint8)
        else:
            with Image.open(rec.mask_path) as im:
                raw = (np.asarray(im.convert('L')) == rec.class_id).astype(np.uint8)
        rgb = full_rgb[rec.y:rec.y + rec.size, rec.x:rec.x + rec.size]
        mask = raw[rec.y:rec.y + rec.size, rec.x:rec.x + rec.size].astype(np.float32)
        image = rgb.astype(np.float32) / 255.0
        return {'image': image, 'mask': mask, 'control': mask.copy(),
                'image_path': rec.image_path, 'split': rec.split, 'group': rec.group}


class Dacl10kPatchDataset:
    """Per-class patches from official dacl10k LabelMe polygons (no class merging)."""
    def __init__(self, root, class_id=0, patch_size=128, crops_per_image=4, seed=43):
        if class_id not in DACL10K_CLASSES:
            raise ValueError('not an official dacl10k class id')
        self.root = Path(root)
        self.class_id = int(class_id)
        self.class_name = DACL10K_CLASSES[self.class_id]
        self.patch_size = int(patch_size)
        self.seed = int(seed)
        self.records = []
        rng = np.random.default_rng(self.seed)
        mapping = {'train': 'train', 'validation': 'val', 'testdev': 'test', 'testchallenge': 'test'}
        annotations_root = self.root / 'annotations'
        if not annotations_root.is_dir():
            raise FileNotFoundError('dacl10k annotations directory not found')
        for split_dir in sorted(annotations_root.iterdir()):
            if not split_dir.is_dir() or split_dir.name not in mapping:
                continue
            for ann_path in sorted(split_dir.glob('*.json')):
                ann = json.loads(ann_path.read_text(encoding='utf-8'))
                candidate = self.root / str(ann.get('imagePath', ''))
                image_path = candidate if candidate.is_file() else self.root / 'images' / split_dir.name / ann.get('imageName', '')
                if not image_path.is_file():
                    continue
                width, height = int(ann['imageWidth']), int(ann['imageHeight'])
                target, other, _ = load_labelme_class_mask(ann_path, self.class_name, width, height)
                pixels = np.argwhere(target)
                if pixels.size == 0:
                    continue
                size = min(self.patch_size, height, width)
                made = 0
                for _ in range(crops_per_image * 3):
                    if made >= crops_per_image:
                        break
                    y0, x0 = pixels[int(rng.integers(len(pixels)))]
                    jy = int(rng.integers(-size // 3, size // 3 + 1))
                    jx = int(rng.integers(-size // 3, size // 3 + 1))
                    top = int(np.clip(y0 + jy - size // 2, 0, height - size))
                    left = int(np.clip(x0 + jx - size // 2, 0, width - size))
                    if (target[top:top + size, left:left + size] & ~other[top:top + size, left:left + size]).sum() < 5:
                        continue
                    self.records.append(PatchRecord(str(image_path), '', self.class_id, left, top,
                                                    size, mapping[split_dir.name], ann_path.stem,
                                                    ann_path.stem, str(ann_path), self.class_name))
                    made += 1

    def split(self, name):
        return [r for r in self.records if r.split == name]

    def subset(self, name):
        return PatchSubset(self, [i for i, r in enumerate(self.records) if r.split == name])

    def __len__(self):
        return len(self.records)

    def __getitem__(self, index):
        return TTDPatchDataset.__getitem__(self, index)


class PatchSubset:
    def __init__(self, dataset, indices):
        self.dataset = dataset
        self.indices = list(indices)

    def __len__(self):
        return len(self.indices)

    def __getitem__(self, index):
        return self.dataset[self.indices[index]]


def count_by_split(dataset):
    out = {}
    for split in ('train', 'val', 'test'):
        rows = dataset.split(split)
        out[split] = {'patches': len(rows),
                      'images': len({r.image_path for r in rows}),
                      'groups': len({r.group for r in rows})}
    return out
