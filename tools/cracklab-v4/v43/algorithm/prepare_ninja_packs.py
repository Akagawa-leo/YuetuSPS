"""Build compact per-class patch packs from DatasetNinja dacl10k archive.

The archive is not the official zip; it is the DatasetNinja conversion carrying
CC BY-NC 4.0 terms and the official 19 class names. Its train/val annotations
are labeled while test annotations are empty. Train remains train, validation
is used for checkpoint selection, and neither challenge test split is used.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from taxonomy import DACL10K_TARGET_LIST
from renderer_data import build_ninja_index, load_ninja_class_mask, load_ninja_rgb


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', required=True)
    p.add_argument('--output', required=True)
    p.add_argument('--class-ids', default='all', help='all or comma-separated official 0..18')
    p.add_argument('--max-train-images', type=int, default=160)
    p.add_argument('--max-val-images', type=int, default=80)
    p.add_argument('--crops-per-image', type=int, default=2)
    p.add_argument('--patch-size', type=int, default=128)
    p.add_argument('--seed', type=int, default=43)
    args = p.parse_args()
    root, out = Path(args.root), Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    index = build_ninja_index(root)
    class_ids = (list(range(19)) if args.class_ids == 'all'
                 else [int(x) for x in args.class_ids.split(',') if x.strip()])
    summary = []
    for cid in class_ids:
        name = DACL10K_TARGET_LIST[cid]
        rng = np.random.default_rng(args.seed + cid * 101)
        train_records = [r for r in index['records'] if r['split'] == 'train' and cid in r['boxes']]
        val_records = [r for r in index['records'] if r['split'] == 'val' and cid in r['boxes']]
        rng.shuffle(train_records)
        rng.shuffle(val_records)
        selected_train = train_records[:args.max_train_images]
        selected_val = val_records[:args.max_val_images]
        split_records = ([('train', r) for r in selected_train] +
                         [('val', r) for r in selected_val])
        images, masks, splits, groups, image_ids = [], [], [], [], []
        for split, rec in split_records:
            ann_path = Path(rec['annotation_path'])
            full_rgb = load_ninja_rgb(rec['image_path'], rec['shape'])
            h, w = full_rgb.shape[:2]
            if min(h, w) < args.patch_size:
                raise ValueError(f'Invalid image or annotation dimensions: {ann_path}')
            target, other, ann = load_ninja_class_mask(ann_path, name, w, h)
            valid = target
            pixels = np.argwhere(valid)
            if pixels.size == 0:
                continue
            size = min(args.patch_size, h, w)
            made = 0
            for _ in range(args.crops_per_image * 3):
                if made >= args.crops_per_image:
                    break
                y0, x0 = pixels[int(rng.integers(len(pixels)))]
                jy = int(rng.integers(-size // 3, size // 3 + 1))
                jx = int(rng.integers(-size // 3, size // 3 + 1))
                top = int(np.clip(y0 + jy - size // 2, 0, h - size))
                left = int(np.clip(x0 + jx - size // 2, 0, w - size))
                crop_mask = valid[top:top + size, left:left + size]
                if crop_mask.sum() < 5:
                    continue
                images.append(full_rgb[top:top + size, left:left + size])
                masks.append((crop_mask.astype(np.uint8) * 255))
                splits.append(split); groups.append(rec['image_id']); image_ids.append(rec['image_id'])
                made += 1
        if not images:
            print(json.dumps({'class_id': cid, 'name': name, 'patches': 0, 'skipped': True}))
            continue
        pack_path = out / f'dacl10k_{cid:02d}_{name}.npz'
        np.savez_compressed(pack_path, images=np.stack(images), masks=np.stack(masks),
                            splits=np.array(splits), groups=np.array(groups),
                            image_ids=np.array(image_ids))
        counts = {s: splits.count(s) for s in ('train', 'val', 'test')}
        meta = {'class_key': f'dacl10k:{cid}', 'class_id': cid, 'class_name': name,
                'dataset': 'dacl10k', 'source': 'DatasetNinja converted dacl10k tar (CC BY-NC 4.0)',
                'official_test_annotations': 'empty in archive; not used',
                'split_policy': 'train and validation retain archive membership; validation selects checkpoint',
                'attribution': 'https://github.com/phiyodr/dacl10k-toolkit',
                'license': 'https://creativecommons.org/licenses/by-nc/4.0/',
                'mask_policy': 'independent class polygons; keep cross-class overlaps',
                'counts': counts, 'patch_size': args.patch_size,
                'seed': args.seed, 'max_train_images': args.max_train_images,
                'max_val_images': args.max_val_images}
        Path(str(pack_path) + '.json').write_text(json.dumps(meta, indent=2), encoding='utf-8')
        summary.append({'class_id': cid, 'name': name, 'pack': str(pack_path), **counts})
        print(json.dumps(summary[-1]), flush=True)
    (out / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
