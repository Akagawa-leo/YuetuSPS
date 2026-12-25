"""Official dataset/class separation for V4.3 rendering training.

A training unit is always (dataset, raw class id). Similar names in different
datasets never share a model, mask, split or renderer.
"""
from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np

TTD_CLASSES = {40: 'Crack', 160: 'Water', 200: 'Leaching'}
DACL10K_TARGET_LIST = (
    'Crack', 'ACrack', 'Wetspot', 'Efflorescence', 'Rust', 'Rockpocket',
    'Hollowareas', 'Cavity', 'Spalling', 'Graffiti', 'Weathering',
    'Restformwork', 'ExposedRebars', 'Bearing', 'EJoint', 'Drainage',
    'PEquipment', 'JTape', 'WConccor',
)
DACL10K_CLASSES = {index: name for index, name in enumerate(DACL10K_TARGET_LIST)}
SUPPORTED = {
    'tack_tunnel_data': {'classes': TTD_CLASSES, 'split_names': {'train': 'train', 'val': 'val', 'test': 'test'}},
    'dacl10k': {'classes': DACL10K_CLASSES, 'split_names': {'train': 'train', 'validation': 'val', 'testdev': 'test', 'testchallenge': 'test'}},
}


@dataclass(frozen=True)
class ClassKey:
    dataset: str
    raw_id: int
    name: str

    @property
    def key(self) -> str:
        return f'{self.dataset}:{self.raw_id}'


def class_key(dataset: str, raw_id: int) -> ClassKey:
    if dataset not in SUPPORTED:
        raise ValueError(f'unsupported dataset {dataset!r}; only official TTD/dacl10k')
    try:
        raw_id = int(raw_id)
    except (TypeError, ValueError) as exc:
        raise ValueError('raw class id must be an integer') from exc
    classes = SUPPORTED[dataset]['classes']
    if raw_id not in classes:
        raise ValueError(f'raw class id {raw_id} not in official {dataset} taxonomy')
    return ClassKey(dataset, raw_id, classes[raw_id])


def per_class_samples(dataset: str, records: list[dict[str, Any]]) -> dict[ClassKey, list[dict[str, Any]]]:
    """Split multi-label records into independent per-class training records.

    Input record: ``dataset, image_id, split, group, image_path, masks`` where
    ``masks`` maps raw class id to a 2-D boolean mask. Original split strings
    must be present; no implicit resplitting or cross-class mask merging.
    Only positive per-class masks are emitted as rendering samples, while the
    original labels are retained in provenance.
    """
    if dataset not in SUPPORTED:
        raise ValueError('unsupported dataset')
    valid_splits = set(SUPPORTED[dataset]['split_names'])
    output: dict[ClassKey, list[dict[str, Any]]] = {}
    seen_images: dict[str, str] = {}
    for record in records:
        if record.get('dataset', dataset) != dataset:
            raise ValueError('mixed datasets in one training unit')
        image_id, split, group = record.get('image_id'), record.get('split'), record.get('group')
        if not image_id or not group or split not in valid_splits:
            raise ValueError('sample requires image_id, official split and group')
        normalized = SUPPORTED[dataset]['split_names'][split]
        if image_id in seen_images and seen_images[image_id] != normalized:
            raise ValueError(f'same image {image_id} appears in multiple splits')
        seen_images[image_id] = normalized
        masks = record.get('masks') or {}
        if not masks:
            raise ValueError('record requires per-class masks')
        for raw_id, name in SUPPORTED[dataset]['classes'].items():
            mask = masks.get(raw_id, masks.get(str(raw_id)))
            if mask is None:
                continue  # unlabelled / absent is unknown, not negative
            array = np.asarray(mask)
            if array.ndim != 2:
                raise ValueError('each class mask must be a separate 2-D array')
            if not bool(array.any()):
                continue
            ck = class_key(dataset, raw_id)
            output.setdefault(ck, []).append({
                'dataset': dataset, 'raw_class_id': raw_id, 'class_name': name,
                'class_key': ck.key, 'image_id': image_id, 'split': normalized,
                'source_split': split, 'group': str(group),
                'image_path': record.get('image_path'),
                'mask': array.astype(bool, copy=True),
                'raw_labels_present': sorted(str(x) for x in masks if np.asarray(masks[x]).any()),
            })
    return output


def split_of(dataset: str, raw_split: str) -> str:
    table = SUPPORTED[dataset]['split_names']
    if raw_split not in table:
        raise ValueError(f'unknown official split {raw_split!r} for {dataset}')
    return table[raw_split]
