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
from types import SimpleNamespace
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageOps

from taxonomy import TTD_CLASSES, DACL10K_CLASSES, DACL10K_TARGET_LIST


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
    annotation_format: str = 'ttd'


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
        if rec.annotation_format == 'ninja':
            size = json.loads(Path(rec.annotation_path).read_text(encoding='utf-8'))['size']
            full_rgb = load_ninja_rgb(rec.image_path, (size['height'], size['width']))
        else:
            with Image.open(rec.image_path) as im:
                full_rgb = np.asarray(im.convert('RGB'))
        if rec.annotation_path and rec.annotation_format == 'labelme':
            target, other, _ = load_labelme_class_mask(rec.annotation_path, rec.annotation_class_name,
                                                        full_rgb.shape[1], full_rgb.shape[0])
            # Keep the raw official class mask; other classes remain separate for provenance.
            raw = target.astype(np.uint8)
        elif rec.annotation_path and rec.annotation_format == 'ninja':
            target, other, _ = load_ninja_class_mask(rec.annotation_path, rec.annotation_class_name,
                                                      full_rgb.shape[1], full_rgb.shape[0])
            raw = target.astype(np.uint8)
        else:
            with Image.open(rec.mask_path) as im:
                raw = (np.asarray(im.convert('L')) == rec.class_id).astype(np.uint8)
        rgb = full_rgb[rec.y:rec.y + rec.size, rec.x:rec.x + rec.size]
        mask = raw[rec.y:rec.y + rec.size, rec.x:rec.x + rec.size].astype(np.float32)
        image = rgb.astype(np.float32) / 255.0
        return {'image': image, 'mask': mask, 'control': mask.copy(),
                'image_path': rec.image_path, 'split': rec.split, 'group': rec.group}


NINJA_TO_OFFICIAL = {
    'alligator crack': 'ACrack', 'bearing': 'Bearing', 'cavity': 'Cavity',
    'crack': 'Crack', 'drainage': 'Drainage', 'efflorescence': 'Efflorescence',
    'expansion joint': 'EJoint', 'exposed rebars': 'ExposedRebars', 'graffiti': 'Graffiti',
    'hollowareas': 'Hollowareas', 'joint tape': 'JTape', 'protective equipment': 'PEquipment',
    'restformwork': 'Restformwork', 'rockpocket': 'Rockpocket', 'rust': 'Rust',
    'spalling': 'Spalling', 'washouts/concrete corrosion': 'WConccor',
    'weathering': 'Weathering', 'wetspot': 'Wetspot',
}


def load_ninja_rgb(path, shape):
    """Use stored coordinates unless annotation dimensions require EXIF rotation."""
    h, w = shape
    with Image.open(path) as im:
        if im.size != (w, h):
            im = ImageOps.exif_transpose(im)
        if im.size != (w, h):
            raise ValueError(f'Image/annotation dimensions disagree: {path}')
        return np.asarray(im.convert('RGB'))


def load_ninja_class_mask(json_path, class_name, width=None, height=None):
    """DatasetNinja polygon JSON -> separate binary class masks."""
    ann = json.loads(Path(json_path).read_text(encoding='utf-8'))
    size = ann.get('size') or {}
    width = int(width or size.get('width'))
    height = int(height or size.get('height'))
    target = Image.new('1', (width, height), 0)
    other = Image.new('1', (width, height), 0)
    draw_t, draw_o = ImageDraw.Draw(target), ImageDraw.Draw(other)
    for obj in ann.get('objects', []):
        title = str(obj.get('classTitle', '')).strip().lower()
        canonical = NINJA_TO_OFFICIAL.get(title)
        if canonical is None:
            continue
        points = obj.get('points') or {}
        exterior = points.get('exterior') or []
        if len(exterior) < 3:
            continue
        polygon = [(float(x), float(y)) for x, y in exterior]
        holes = points.get('interior') or []
        if not holes:
            (draw_t if canonical == class_name else draw_o).polygon(polygon, fill=1)
            continue
        mask = Image.new('1', (width, height), 0)
        draw = ImageDraw.Draw(mask)
        draw.polygon(polygon, fill=1)
        for ring in holes:
            draw.polygon([(float(x), float(y)) for x, y in ring], fill=0)
        if canonical == class_name:
            target.paste(ImageChops.logical_or(target, mask))
        else:
            other.paste(ImageChops.logical_or(other, mask))
    return np.asarray(target, dtype=bool), np.asarray(other, dtype=bool), ann


def build_ninja_index(root, index_path=None):
    """One-pass index of DatasetNinja dacl10k annotations (official class titles)."""
    root = Path(root)
    classes = {name: idx for idx, name in enumerate(DACL10K_TARGET_LIST)}
    records = []
    for split_dir in ('train', 'val'):
        ann_dir = root / split_dir / 'ann'
        img_dir = root / split_dir / 'img'
        images = {p.name for p in img_dir.glob('*.jpg')}
        annotations = {p.stem: p for p in ann_dir.glob('*.jpg.json')}
        if images != annotations.keys() or not images:
            raise ValueError(f'Missing image/annotation pairs in {split_dir}')
        for image_id, ann_path in sorted(annotations.items()):
            ann = json.loads(ann_path.read_text(encoding='utf-8'))
            boxes = {}
            raw_titles = set()
            for obj in ann.get('objects', []):
                title = str(obj.get('classTitle', '')).strip().lower()
                name = NINJA_TO_OFFICIAL.get(title)
                if name is None or obj.get('geometryType') != 'polygon':
                    raise ValueError(f'Unsupported class or geometry in {ann_path}: {title}')
                pts = (obj.get('points') or {}).get('exterior') or []
                if len(pts) < 3:
                    continue
                xs, ys = [float(p[0]) for p in pts], [float(p[1]) for p in pts]
                size = ann.get('size') or {}
                w, h = int(size.get('width', 0)), int(size.get('height', 0))
                x0, y0 = max(0, int(min(xs))), max(0, int(min(ys)))
                x1, y1 = min(w, int(max(xs))), min(h, int(max(ys)))
                if x1 <= x0 or y1 <= y0:
                    continue
                boxes.setdefault(classes[name], []).append([x0, y0, x1, y1])
                raw_titles.add(title)
            records.append({
                'split': split_dir, 'image_path': str(img_dir / image_id), 'annotation_path': str(ann_path),
                'image_id': image_id,
                'raw_classes': sorted(raw_titles),
                'boxes': boxes,
                'shape': [int((ann.get('size') or {}).get('height', 0)),
                          int((ann.get('size') or {}).get('width', 0))],
            })
    index = {'source': 'dacl10k DatasetNinja converted archive, CC BY-NC 4.0',
             'classes': {str(i): name for i, name in enumerate(DACL10K_TARGET_LIST)},
             'records': records}
    if index_path:
        Path(index_path).write_text(json.dumps(index), encoding='utf-8')
    return index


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
                    if target[top:top + size, left:left + size].sum() < 5:
                        continue
                    self.records.append(PatchRecord(str(image_path), '', self.class_id, left, top,
                                                    size, mapping[split_dir.name], ann_path.stem,
                                                    ann_path.stem, str(ann_path), self.class_name, 'labelme'))
                    made += 1

    def split(self, name):
        return [r for r in self.records if r.split == name]

    def subset(self, name):
        return PatchSubset(self, [i for i, r in enumerate(self.records) if r.split == name])

    def __len__(self):
        return len(self.records)

    def __getitem__(self, index):
        return TTDPatchDataset.__getitem__(self, index)


class DatasetNinjaPatchDataset:
    """Per-class patches from the DatasetNinja dacl10k conversion (CC BY-NC 4.0)."""
    def __init__(self, root, class_id=0, patch_size=128, crops_per_image=4, seed=43,
                 split_names=('train', 'val')):
        if class_id not in DACL10K_CLASSES:
            raise ValueError('not an official dacl10k class id')
        self.root = Path(root)
        self.class_id = int(class_id)
        self.class_name = DACL10K_CLASSES[self.class_id]
        self.patch_size = int(patch_size)
        self.seed = int(seed)
        index = build_ninja_index(self.root)
        rng = np.random.default_rng(self.seed)
        self.records = []
        for entry in index.get('records', []):
            if entry['split'] not in split_names:
                continue
            boxes = entry['boxes'].get(self.class_id, [])
            if not boxes:
                continue
            image_path = Path(entry['image_path'])
            if not image_path.is_file():
                continue
            ann_path = Path(entry['annotation_path'])
            width, height = entry['shape'][1], entry['shape'][0]
            if width <= 0 or height <= 0:
                raise ValueError('invalid annotation size')
            target, other, _ = load_ninja_class_mask(ann_path, self.class_name, width, height)
            valid = target
            pixels = np.argwhere(valid)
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
                if valid[top:top + size, left:left + size].sum() < 5:
                    continue
                self.records.append(PatchRecord(str(image_path), '', self.class_id, left, top,
                                                size, entry['split'], entry['split'] + '/' + entry['image_id'],
                                                entry['image_id'], str(ann_path), self.class_name, 'ninja'))
                made += 1

    def split(self, name):
        return [r for r in self.records if r.split == name]

    def subset(self, name):
        return PatchSubset(self, [i for i, r in enumerate(self.records) if r.split == name])

    def __len__(self):
        return len(self.records)

    def __getitem__(self, index):
        return TTDPatchDataset.__getitem__(self, index)


class PackedPatchDataset:
    """Compact .npz patch pack produced by prepare_ninja_packs.py."""
    def __init__(self, path):
        path = Path(path)
        self.path = path
        meta_path = Path(str(path) + '.json')
        self.metadata = json.loads(meta_path.read_text(encoding='utf-8'))
        with np.load(path, allow_pickle=False) as data:
            self.images = data['images']
            self.masks = data['masks']
            self.splits = [str(x) for x in data['splits']]
            self.groups = [str(x) for x in data['groups']]
            self.image_ids = [str(x) for x in data['image_ids']]
        n = len(self.splits)
        size = int(self.metadata['patch_size'])
        if (self.images.shape != (n, size, size, 3) or self.masks.shape != (n, size, size)
                or len(self.groups) != n or len(self.image_ids) != n
                or self.images.dtype != np.uint8 or self.masks.dtype != np.uint8
                or np.any((self.masks != 0) & (self.masks != 255))
                or set(self.splits) != {'train', 'val'}
                or self.metadata['counts'] != {s: self.splits.count(s) for s in ('train', 'val', 'test')}):
            raise ValueError('corrupt patch pack')
        train_ids = {i for i, s in zip(self.image_ids, self.splits) if s == 'train'}
        val_ids = {i for i, s in zip(self.image_ids, self.splits) if s == 'val'}
        if train_ids & val_ids:
            raise ValueError('train/val image ID overlap in patch pack')
        self.records = [SimpleNamespace(split=s, group=g, image_path=i)
                        for s, g, i in zip(self.splits, self.groups, self.image_ids)]

    def split(self, name):
        return [r for r in self.records if r.split == name]

    def subset(self, name):
        return PatchSubset(self, [i for i, s in enumerate(self.splits) if s == name])

    def __len__(self):
        return len(self.splits)

    def __getitem__(self, index):
        image = self.images[index].astype(np.float32) / 255.0
        mask = self.masks[index].astype(np.float32) / 255.0
        return {'image': image, 'mask': mask, 'control': mask.copy(),
                'image_path': self.image_ids[index], 'split': self.splits[index],
                'group': self.groups[index]}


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
