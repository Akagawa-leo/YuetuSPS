"""V4.3 official-data preparation (dacl10k / TACK Tunnel Data) and shape-pair export.

This module is deliberately self-contained and offline: it verifies local official
annotation formats (COCO polygon JSON, indexed PNG masks, YOLO segmentation txt),
requires an explicit source taxonomy / crack-label mapping, preserves raw labels,
raw IDs, official splits and groups (and multi-label overlap), extracts skeleton
paths, builds coarse/fine training pairs, and writes a quality report.

Pair interface (JSONL or JSON) consumed by ``shape.py`` (and ``train_shape.py``)::

    {
      "schema": "cracklab-v43-pairs/1",
      "dataset": "dacl10k" | "tack_tunnel_data",
      "image_id": "original-image-id",
      "group": "tunnel/section/source-group-id",
      "split": "train" | "val" | "test",
      "source_split": "train" | "validation" | "test" (original string),
      "path_id": "image:path:0#smooth",
      "parent_path_id": "image:path:0",
      "variant": "smooth" | "grid",
      "closed": false,
      "units": "px",
      "coarse_xy": [[x, y], ...],
      "fine_xy": [[x, y], ...],
      "offsets": [float, ...],           # same length as coarse_xy
      "fine_arclength_px": [float, ...],
      "scale_px": 2.0,                   # mean coarse_xy segment length (px)
      "anchors": {"start_index": 0, "end_index": N-1, ...},
      "raw_label_ids": [int|str, ...],
      "raw_label_names": [str, ...],
      "image_width": W, "image_height": H
    }

Coordinates are image pixels (origin top-left, x right, y down, pixel centers on
the integer grid). For an open path the coarse endpoints are fixed to the true
skeleton endpoints and ``offsets[0] == offsets[-1] == 0``. Signed offset
convention: left normal ``n = (-ty, tx)`` of the coarse unit tangent, and
``offset = dot(fine - coarse, n)`` (equivalently positive to the left of the
travel direction looking along increasing index in image coordinates).

Absent raw labels are marked unknown, never negative. Width / offset units are
pixels only: without a verified physical scale no millimetre opening is inferred.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image, ImageDraw

PAIR_SCHEMA = "cracklab-v43-pairs/1"
MANIFEST_SCHEMA = "cracklab-v43-dataset/1"
QUALITY_SCHEMA = "cracklab-v43-quality/1"
NORMAL_CONVENTION = "left normal (-ty, tx); offset = dot(fine - coarse, n)"
COORDINATE_SYSTEM = "image pixels, origin top-left, x right, y down, pixel centers"

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
VALID_SPLITS = {"train", "val", "test"}

DEFAULT_CONFIG: dict[str, Any] = {
    "fine_step_px": 2.0,
    "coarse_step_px": 10.0,
    "grid_step_px": 10.0,
    "sample_step_px": 2.0,
    "smoothing_iterations": 2,
    "simplify_tolerance_px": 0.75,
    "min_path_pixels": 4,
    "min_path_length_px": 8.0,
    "min_mask_pixels": 10,
    "min_pair_points": 4,
    "max_line_thickness_px": 4.0,
    "exclude_other_damage_from_line_mask": True,
    "max_turn_deg": 150.0,
    "max_offset_px": None,  # computed from coarse_step when None
    "offset_ambiguity_px": 0.75,
    "variants": ["smooth", "grid"],
    "split_ratios": [0.70, 0.15, 0.15],
    "split_seed": 43,
    "overlay_limit": 20,
    "export_masks": False,
}


class DatasetFormatError(ValueError):
    """Input does not match the declared official format or explicit mapping."""


class DataLeakageError(ValueError):
    """Group / image / source-slice leaked across train/val/test splits."""


# ---------------------------------------------------------------------------
# small IO helpers
# ---------------------------------------------------------------------------


def _read_json(path: str | Path) -> Any:
    try:
        with Path(path).open(encoding="utf-8") as handle:
            return json.load(handle)
    except json.JSONDecodeError as exc:
        raise DatasetFormatError(f"invalid JSON in {path}: {exc}") from exc


def _write_json(path: str | Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _write_jsonl(path: str | Path, rows: Iterable[dict[str, Any]]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


def _as_float_pair(value: Any, where: str) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise DatasetFormatError(f"{where}: expected [x, y] pair")
    x, y = value
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (x, y)):
        raise DatasetFormatError(f"{where}: non-finite coordinate")
    return float(x), float(y)


def _file_stem_for_group(path: str | Path) -> str:
    stem = Path(path).stem
    # Strip smoothing/augmentation variants first, then adjacent-frame / tile / slice numbering.
    stem = re.sub(
        r"[-_.](smooth|blur|aug|augmented|variant|jitter|bright|dark)[-_]?\d*$",
        "",
        stem,
        flags=re.IGNORECASE,
    )
    stripped = re.sub(r"[-_.]?(frame|img|image|slice|tile|f)?[-_.]?\d+$", "", stem, flags=re.IGNORECASE)
    return stripped or stem


# ---------------------------------------------------------------------------
# taxonomy handling
# ---------------------------------------------------------------------------


def load_taxonomy(path: str | Path) -> dict[str, Any]:
    """Load an explicit source taxonomy mapping.

    Expected JSON object with ``labels`` list entries ``{id, name, kind}`` where
    ``kind`` is ``damage`` | ``component`` | ``other``. Optional keys:
    ``dataset``, ``version``, ``crack_label_ids``, ``region_label_ids``,
    ``expected_counts`` (e.g. ``{"damage": 13, "component": 6}``), ``source``.
    Raw ids and names are preserved verbatim; this function never invents labels.
    """
    data = _read_json(path)
    if not isinstance(data, dict):
        raise DatasetFormatError("taxonomy file must be a JSON object")
    labels = data.get("labels")
    if not isinstance(labels, list) or not labels:
        raise DatasetFormatError("taxonomy requires a non-empty 'labels' list")
    seen_ids: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for idx, entry in enumerate(labels):
        if not isinstance(entry, dict):
            raise DatasetFormatError(f"taxonomy labels[{idx}] must be an object")
        if "id" not in entry or "name" not in entry or "kind" not in entry:
            raise DatasetFormatError(f"taxonomy labels[{idx}] requires id, name, kind")
        raw_id = entry["id"]
        name = entry["name"]
        kind = entry["kind"]
        if not isinstance(name, str) or not name:
            raise DatasetFormatError(f"taxonomy labels[{idx}].name must be a non-empty string")
        if kind not in {"damage", "component", "other"}:
            raise DatasetFormatError(f"taxonomy labels[{idx}].kind must be damage|component|other")
        key = str(raw_id)
        if key in seen_ids:
            raise DatasetFormatError(f"duplicate taxonomy raw id: {raw_id!r}")
        seen_ids.add(key)
        out = dict(entry)
        out["id"] = raw_id
        out["name"] = name
        out["kind"] = kind
        cleaned.append(out)
    counts = Counter(item["kind"] for item in cleaned)
    expected = data.get("expected_counts")
    if expected is not None:
        if not isinstance(expected, dict):
            raise DatasetFormatError("taxonomy expected_counts must be an object")
        for kind, count in expected.items():
            if counts.get(kind, 0) != count:
                raise DatasetFormatError(
                    f"taxonomy count mismatch for {kind}: expected {count}, got {counts.get(kind, 0)}"
                )
    for field in ("crack_label_ids", "region_label_ids"):
        if field in data and data[field] is not None:
            if not isinstance(data[field], list):
                raise DatasetFormatError(f"taxonomy {field} must be a list")
            for raw_id in data[field]:
                if str(raw_id) not in seen_ids:
                    raise DatasetFormatError(f"taxonomy {field} references unknown id {raw_id!r}")
    return {
        **data,
        "labels": cleaned,
        "_by_key": {str(item["id"]): item for item in cleaned},
    }


def _taxonomy_from_source(source_labels: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a raw-label inventory directly from source metadata (no guessing)."""
    labels: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in source_labels:
        raw_id = entry["id"]
        key = str(raw_id)
        if key in seen:
            raise DatasetFormatError(f"duplicate source label id {raw_id!r}")
        seen.add(key)
        kind_hint = entry.get("kind")
        if kind_hint not in {"damage", "component", "other"}:
            supercat = str(entry.get("supercategory", "")).lower()
            kind_hint = supercat if supercat in {"damage", "component"} else "other"
        labels.append(
            {
                "id": raw_id,
                "name": entry["name"],
                "kind": kind_hint,
                **({"supercategory": entry["supercategory"]} if "supercategory" in entry else {}),
            }
        )
    return {
        "dataset": None,
        "version": None,
        "labels": labels,
        "mapping_verified": False,
        "_by_key": {str(item["id"]): item for item in labels},
    }


def resolve_taxonomy(
    source_labels: list[dict[str, Any]],
    taxonomy_path: str | Path | None = None,
    crack_label_ids: Iterable[Any] | None = None,
    crack_label_names: Iterable[str] | None = None,
    region_label_ids: Iterable[Any] | None = None,
) -> dict[str, Any]:
    """Verify source labels against an explicit taxonomy and crack/region mapping.

    * If ``taxonomy_path`` is given, every source label id/name must match the
      explicit taxonomy exactly (no renaming, no invented labels). Extra
      taxonomy entries are allowed (e.g. official 19-class list).
    * If it is omitted, raw labels are preserved from source metadata and the
      mapping is marked unverified; crack ids must then be passed explicitly.
    """
    if taxonomy_path is not None:
        taxonomy = load_taxonomy(taxonomy_path)
        by_key = taxonomy["_by_key"]
        for source in source_labels:
            key = str(source["id"])
            if key not in by_key:
                raise DatasetFormatError(
                    f"source label id {source['id']!r} ({source['name']!r}) missing from explicit taxonomy"
                )
            tax = by_key[key]
            if tax["name"] != source["name"]:
                raise DatasetFormatError(
                    f"source label {source['id']!r} name {source['name']!r} != taxonomy name {tax['name']!r}"
                )
            if source.get("kind") in {"damage", "component", "other"} and source["kind"] != tax["kind"]:
                raise DatasetFormatError(
                    f"source label {source['id']!r} kind {source['kind']!r} != taxonomy kind {tax['kind']!r}"
                )
            src_super = source.get("supercategory")
            if src_super is not None and tax.get("supercategory") is not None and str(src_super) != str(tax["supercategory"]):
                raise DatasetFormatError(
                    f"source label {source['id']!r} supercategory {src_super!r} != taxonomy {tax['supercategory']!r}"
                )
        taxonomy["mapping_verified"] = True
    else:
        taxonomy = _taxonomy_from_source(source_labels)
        by_key = taxonomy["_by_key"]

    def _resolve_ids(ids: Iterable[Any] | None, where: str) -> list[str]:
        out: list[str] = []
        for raw in ids or []:
            key = str(raw)
            if key not in by_key:
                raise DatasetFormatError(f"{where} references label id {raw!r} not present in taxonomy")
            if key not in out:
                out.append(key)
        return out

    cli_crack = _resolve_ids(crack_label_ids, "crack_label_ids")
    if crack_label_names:
        by_name = {item["name"]: str(item["id"]) for item in taxonomy["labels"]}
        for name in crack_label_names:
            if name not in by_name:
                raise DatasetFormatError(f"crack label name {name!r} not present in source taxonomy")
            if by_name[name] not in cli_crack:
                cli_crack.append(by_name[name])

    taxonomy_crack = _resolve_ids(taxonomy.get("crack_label_ids"), "taxonomy crack_label_ids")
    if cli_crack and taxonomy_crack and set(cli_crack) != set(taxonomy_crack):
        raise DatasetFormatError(
            "conflicting crack label mappings between taxonomy and CLI; keep one explicit mapping"
        )
    crack_keys = cli_crack or taxonomy_crack
    if crack_keys:
        for key in crack_keys:
            if by_key[key]["kind"] != "damage":
                if taxonomy_path is None and by_key[key]["kind"] == "other":
                    # Source format (e.g. YOLO names) may carry no kind metadata;
                    # the explicit crack mapping declares this raw label as a damage class.
                    by_key[key]["kind"] = "damage"
                    by_key[key]["kind_inferred_from_explicit_crack_mapping"] = True
                else:
                    raise DatasetFormatError(f"crack label {by_key[key]['name']!r} must have kind 'damage'")

    cli_region = _resolve_ids(region_label_ids, "region_label_ids")
    tax_region = _resolve_ids(taxonomy.get("region_label_ids"), "taxonomy region_label_ids")
    if cli_region and tax_region and set(cli_region) != set(tax_region):
        raise DatasetFormatError("conflicting region label mappings between taxonomy and CLI")
    region_keys = cli_region or tax_region

    taxonomy["crack_label_keys"] = crack_keys
    taxonomy["region_label_keys"] = region_keys
    taxonomy["crack_mapping_verified"] = bool(crack_keys) and bool(taxonomy.get("mapping_verified"))
    return taxonomy


def _public_taxonomy(taxonomy: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in taxonomy.items() if not k.startswith("_")}


# ---------------------------------------------------------------------------
# official format loaders
# ---------------------------------------------------------------------------


def _split_aliases_map() -> dict[str, str]:
    return {
        "train": "train",
        "training": "train",
        "val": "val",
        "valid": "val",
        "validation": "val",
        "test": "test",
        "testing": "test",
    }


def _resolve_split_string(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().lower()
    aliases = _split_aliases_map()
    if text not in aliases:
        raise DatasetFormatError(f"unrecognized split value {raw!r}; use train/val/validation/test")
    return aliases[text]


def _split_token_from_names(names: Iterable[str]) -> str | None:
    """Return the original alias token if names contain exactly one split token."""
    aliases = _split_aliases_map()
    hits: list[str] = []
    for name in names:
        for token in re.split(r"[-_.\s]+", str(name).strip().lower()):
            if token in aliases and token not in hits:
                hits.append(token)
    if not hits:
        return None
    normalized = {aliases[token] for token in hits}
    if len(normalized) > 1:
        # e.g. a combined "train_val_test" annotation file: do not guess a split.
        return None
    return hits[0]


def _split_token_from_path(path: Path) -> str | None:
    token = _split_token_from_names([path.stem])
    if token is not None:
        return token
    return _split_token_from_names([path.parent.name])


def _image_size_and_path(
    image_path: Path,
    fallback_width: int | None,
    fallback_height: int | None,
) -> tuple[int, int, bool]:
    if image_path.is_file():
        try:
            with Image.open(image_path) as image:
                width, height = image.size
        except Exception as exc:  # pragma: no cover - corrupted image path
            raise DatasetFormatError(f"cannot read image {image_path}: {exc}") from exc
        if fallback_width and fallback_height and (width != fallback_width or height != fallback_height):
            raise DatasetFormatError(
                f"image metadata size {fallback_width}x{fallback_height} != actual {width}x{height} for {image_path}"
            )
        return width, height, True
    if fallback_width and fallback_height:
        return int(fallback_width), int(fallback_height), False
    raise DatasetFormatError(f"image missing and no width/height metadata: {image_path}")


def load_coco(
    annotation_paths: str | Path | Iterable[str | Path],
    dataset: str,
    images_root: str | Path | None = None,
    version: str | None = None,
    split_map: dict[str, Any] | None = None,
    group_map: dict[str, Any] | None = None,
    default_split: str | None = None,
) -> dict[str, Any]:
    """Load official COCO polygon JSON annotations without collapsing labels."""
    if isinstance(annotation_paths, (str, Path)):
        raw_paths = [Path(annotation_paths)]
    else:
        raw_paths = [Path(p) for p in annotation_paths]
    expanded: list[Path] = []
    for path in raw_paths:
        if path.is_dir():
            candidates = sorted(
                p for p in path.glob("*.json") if p.is_file() and _looks_like_coco(p)
            )
            if not candidates:
                raise DatasetFormatError(f"no COCO JSON files found in {path}")
            expanded.extend(candidates)
        else:
            expanded.append(path)
    if not expanded:
        raise DatasetFormatError("no COCO annotation files provided")

    split_map = split_map or {}
    group_map = group_map or {}
    root = Path(images_root) if images_root is not None else None
    categories: dict[str, dict[str, Any]] = {}
    samples: list[dict[str, Any]] = []
    seen_images: dict[str, Path] = {}
    annotation_rejections: list[dict[str, Any]] = []

    for ann_path in expanded:
        data = _read_json(ann_path)
        if not isinstance(data, dict):
            raise DatasetFormatError(f"{ann_path}: COCO JSON must be an object")
        for required in ("images", "annotations", "categories"):
            if not isinstance(data.get(required), list):
                raise DatasetFormatError(f"{ann_path}: COCO format requires list '{required}'")
        local_cats: dict[str, dict[str, Any]] = {}
        for cat in data["categories"]:
            if not isinstance(cat, dict) or "id" not in cat or "name" not in cat:
                raise DatasetFormatError(f"{ann_path}: category requires id and name")
            if not isinstance(cat["name"], str) or not cat["name"]:
                raise DatasetFormatError(f"{ann_path}: category name must be non-empty string")
            key = str(cat["id"])
            if key in local_cats:
                raise DatasetFormatError(f"{ann_path}: duplicate category id {cat['id']!r}")
            local_cats[key] = cat
            if key in categories and categories[key]["name"] != cat["name"]:
                raise DatasetFormatError(f"inconsistent category {cat['id']!r} across COCO files")
            categories.setdefault(key, cat)

        anns_by_image: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for ann in data["annotations"]:
            if not isinstance(ann, dict):
                raise DatasetFormatError(f"{ann_path}: annotation must be an object")
            if "image_id" not in ann or "category_id" not in ann:
                raise DatasetFormatError(f"{ann_path}: annotation requires image_id and category_id")
            img_key = str(ann["image_id"])
            cat_key = str(ann["category_id"])
            if cat_key not in local_cats:
                raise DatasetFormatError(f"{ann_path}: annotation references unknown category {ann['category_id']!r}")
            anns_by_image[img_key].append(ann)

        file_split_token = _split_token_from_path(ann_path)
        for image in data["images"]:
            if not isinstance(image, dict) or "id" not in image or "file_name" not in image:
                raise DatasetFormatError(f"{ann_path}: COCO image requires id and file_name")
            raw_image_id = image["id"]
            image_id = str(raw_image_id)
            if image_id in seen_images:
                raise DataLeakageError(f"image id {raw_image_id!r} appears in multiple COCO files")
            seen_images[image_id] = ann_path
            file_name = str(image["file_name"])
            if root is not None:
                image_path = root / file_name
                if not image_path.is_file():
                    candidate = root / Path(file_name).name
                    if candidate.is_file():
                        image_path = candidate
            else:
                image_path = ann_path.parent / file_name
                if not image_path.is_file():
                    candidate = ann_path.parent / "images" / file_name
                    if candidate.is_file():
                        image_path = candidate
                    else:
                        candidate = ann_path.parent / "images" / Path(file_name).name
                        if candidate.is_file():
                            image_path = candidate
            width, height, available = _image_size_and_path(
                image_path, image.get("width"), image.get("height")
            )
            source_split_raw = (
                image.get("split")
                or split_map.get(image_id)
                or split_map.get(file_name)
                or file_split_token
                or default_split
            )
            split_norm = _resolve_split_string(source_split_raw) if source_split_raw is not None else None
            group_hint = group_map.get(image_id) or group_map.get(file_name)
            if group_hint is None:
                for field in (
                    "group",
                    "tunnel",
                    "tunnel_id",
                    "section",
                    "section_id",
                    "inspection_id",
                    "sequence_id",
                    "source_image",
                    "slice_id",
                ):
                    if image.get(field) not in (None, ""):
                        group_hint = image[field]
                        break
            annotations: list[dict[str, Any]] = []
            for ann in anns_by_image.get(image_id, []):
                cat = local_cats[str(ann["category_id"])]
                entry: dict[str, Any] = {
                    "label_id": cat["id"],
                    "label_name": cat["name"],
                }
                if "iscrowd" in ann:
                    entry["iscrowd"] = ann["iscrowd"]
                seg = ann.get("segmentation")
                polygons: list[list[tuple[float, float]]] = []
                reject_reason = None
                if isinstance(seg, dict):
                    reject_reason = "rle_segmentation_unsupported"
                elif isinstance(seg, list) and seg:
                    for poly_idx, poly in enumerate(seg):
                        if not isinstance(poly, list) or len(poly) < 6 or len(poly) % 2 != 0:
                            reject_reason = "invalid_polygon"
                            break
                        pts: list[tuple[float, float]] = []
                        ok = True
                        for pos in range(0, len(poly), 2):
                            x, y = poly[pos], poly[pos + 1]
                            if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (x, y)):
                                ok = False
                                break
                            if x < -1.0 or y < -1.0 or x > width + 1.0 or y > height + 1.0:
                                ok = False
                                break
                            pts.append((float(x), float(y)))
                        if not ok:
                            reject_reason = "polygon_out_of_bounds_or_nonfinite"
                            break
                        polygons.append(pts)
                elif "bbox" in ann:
                    reject_reason = "bbox_only_no_mask"
                else:
                    reject_reason = "missing_segmentation"
                if reject_reason:
                    annotation_rejections.append(
                        {"image_id": image_id, "label_id": cat["id"], "reason": reject_reason}
                    )
                    entry["rejected_reason"] = reject_reason
                    if "bbox" in ann:
                        entry["bbox"] = ann["bbox"]
                else:
                    entry["polygons"] = polygons
                annotations.append(entry)
            samples.append(
                {
                    "image_id": image_id,
                    "raw_image_id": raw_image_id,
                    "file_name": file_name,
                    "image_path": str(image_path),
                    "width": width,
                    "height": height,
                    "image_available": available,
                    "source_split": source_split_raw,
                    "split": split_norm,
                    "group_hint": str(group_hint) if group_hint is not None else None,
                    "mask_mode": "polygons",
                    "annotations": annotations,
                    "metadata": {
                        k: image[k]
                        for k in image
                        if k not in {"id", "file_name", "width", "height"}
                    },
                }
            )

    source_labels = [
        {
            "id": cat["id"],
            "name": cat["name"],
            **({"supercategory": cat["supercategory"]} if "supercategory" in cat else {}),
        }
        for cat in sorted(categories.values(), key=lambda c: str(c["id"]))
    ]
    return {
        "dataset": dataset,
        "version": version,
        "format": "coco_polygon_json",
        "samples": samples,
        "source_labels": source_labels,
        "annotation_rejections": annotation_rejections,
        "notes": [],
    }


def load_index_masks(
    masks_dir: str | Path,
    images_dir: str | Path,
    label_map_path: str | Path,
    dataset: str,
    version: str | None = None,
    splits_path: str | Path | None = None,
    groups_path: str | Path | None = None,
    default_split: str | None = None,
) -> dict[str, Any]:
    """Load an indexed-label PNG mask directory with explicit label-id mapping."""
    masks_dir = Path(masks_dir)
    images_dir = Path(images_dir)
    if not masks_dir.is_dir():
        raise DatasetFormatError(f"mask directory not found: {masks_dir}")
    if not images_dir.is_dir():
        raise DatasetFormatError(f"image directory not found: {images_dir}")
    label_data = _read_json(label_map_path)
    if isinstance(label_data, dict) and isinstance(label_data.get("labels"), list):
        raw_labels = label_data["labels"]
    elif isinstance(label_data, dict):
        raw_labels = []
        for key, value in label_data.items():
            if isinstance(value, dict):
                raw_labels.append({"id": value.get("id", key), "name": value.get("name"), "kind": value.get("kind")})
            else:
                raw_labels.append({"id": key, "name": value, "kind": "other"})
    else:
        raise DatasetFormatError("label map must be a JSON object or {'labels': [...]}")
    labels: list[dict[str, Any]] = []
    for entry in raw_labels:
        if not isinstance(entry, dict) or "id" not in entry or "name" not in entry:
            raise DatasetFormatError("index mask label map requires id and name for each label")
        if str(entry["id"]) == "0":
            raise DatasetFormatError("index mask value 0 is reserved for background")
        if not isinstance(entry["name"], str) or not entry["name"]:
            raise DatasetFormatError("index mask label name must be a non-empty string")
        kind = entry.get("kind")
        if kind not in {"damage", "component", "other"}:
            supercat = str(entry.get("supercategory", "")).lower()
            kind = supercat if supercat in {"damage", "component"} else "other"
        labels.append({**entry, "kind": kind})
    by_key = {str(item["id"]): item for item in labels}
    splits_map = _read_json(splits_path) if splits_path else {}
    groups_map = _read_json(groups_path) if groups_path else {}
    if not isinstance(splits_map, dict) or not isinstance(groups_map, dict):
        raise DatasetFormatError("splits/groups mapping JSON must be objects")

    sample: list[dict[str, Any]] = []
    image_files = sorted(
        p for p in images_dir.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
    )
    for image_path in image_files:
        rel = image_path.relative_to(images_dir)
        nested = rel.parent != Path(".")
        stem = image_path.stem
        image_id = rel.with_suffix("").as_posix() if nested else stem
        file_name = rel.as_posix() if nested else image_path.name
        mask_path = None
        for candidate in (
            masks_dir / rel,
            (masks_dir / rel).with_suffix(".png"),
            masks_dir / image_path.name,
        ):
            if candidate.is_file() and candidate.suffix.lower() in IMAGE_SUFFIXES:
                mask_path = candidate
                break
        if mask_path is None:
            mask_candidates = sorted(masks_dir.glob(f"{stem}.*"))
            mask_path = next((p for p in mask_candidates if p.suffix.lower() in IMAGE_SUFFIXES), None)
        width, height, available = _image_size_and_path(image_path, None, None)
        nested_split_token = _split_token_from_names(rel.parent.parts) if nested else None
        source_split_raw = (
            splits_map.get(image_id)
            or splits_map.get(file_name)
            or splits_map.get(stem)
            or splits_map.get(image_path.name)
            or nested_split_token
            or default_split
        )
        split_norm = _resolve_split_string(source_split_raw) if source_split_raw is not None else None
        group_hint = (
            groups_map.get(image_id)
            or groups_map.get(file_name)
            or groups_map.get(stem)
            or groups_map.get(image_path.name)
        )
        if mask_path is None:
            sample.append(
                {
                    "image_id": image_id,
                    "raw_image_id": image_id,
                    "file_name": file_name,
                    "image_path": str(image_path),
                    "width": width,
                    "height": height,
                    "image_available": available,
                    "source_split": source_split_raw,
                    "split": split_norm,
                    "group_hint": str(group_hint) if group_hint is not None else None,
                    "mask_mode": "index_mask",
                    "mask_path": None,
                    "annotations": [],
                    "load_error": "missing_mask_file",
                }
            )
            continue
        with Image.open(mask_path) as mask_img:
            arr = np.asarray(mask_img)
        if arr.ndim != 2:
            raise DatasetFormatError(f"index mask must be single-channel 2D: {mask_path}")
        if arr.shape != (height, width):
            raise DatasetFormatError(
                f"mask size {arr.shape[1]}x{arr.shape[0]} != image size {width}x{height} for {stem}"
            )
        unique_values = sorted(int(v) for v in np.unique(arr) if int(v) != 0)
        for value in unique_values:
            if str(value) not in by_key:
                raise DatasetFormatError(
                    f"mask {mask_path} contains unmapped raw label id {value}; explicit label map required"
                )
        annotations = [
            {"label_id": by_key[str(v)]["id"], "label_name": by_key[str(v)]["name"], "mask_value": v}
            for v in unique_values
        ]
        sample.append(
            {
                "image_id": image_id,
                "raw_image_id": image_id,
                "file_name": file_name,
                "image_path": str(image_path),
                "width": width,
                "height": height,
                "image_available": available,
                "source_split": source_split_raw,
                "split": split_norm,
                "group_hint": str(group_hint) if group_hint is not None else None,
                "mask_mode": "index_mask",
                "mask_path": str(mask_path),
                "annotations": annotations,
                "metadata": {"label_map_source": str(label_map_path)},
            }
        )
    return {
        "dataset": dataset,
        "version": version,
        "format": "indexed_png_mask",
        "samples": sample,
        "source_labels": [{"id": item["id"], "name": item["name"], "kind": item["kind"]} for item in labels],
        "annotation_rejections": [],
        "notes": [],
    }


def _parse_yolo_yaml(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    try:  # PyYAML is optional; fall back to the small parser below.
        import yaml  # type: ignore

        loaded = yaml.safe_load(text)
        if isinstance(loaded, dict):
            return loaded
    except Exception:
        pass
    result: dict[str, Any] = {}
    current: str | None = None
    names_items: list[tuple[int, str]] = []
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line.startswith((" ", "\t")):
            key, _, value = line.partition(":")
            current = key.strip()
            value = value.strip()
            if current == "names":
                if value.startswith("[") and value.endswith("]"):
                    inner = value[1:-1].strip()
                    result["names"] = [
                        part.strip().strip("'\"") for part in inner.split(",") if part.strip()
                    ] if inner else []
                elif value:
                    result["names"] = value.strip("'\"")
                else:
                    result["names"] = []
            elif value:
                result[current] = value.strip("'\"")
        else:
            stripped = line.strip()
            if current == "names":
                if stripped.startswith("-"):
                    result.setdefault("names", []).append(stripped[1:].strip().strip("'\""))
                elif ":" in stripped:
                    idx, _, name = stripped.partition(":")
                    names_items.append((int(idx.strip()), name.strip().strip("'\"")))
    if names_items:
        mapping = dict(names_items)
        result["names"] = [mapping[i] for i in sorted(mapping)]
    return result


def load_yolo(
    input_path: str | Path,
    dataset: str,
    version: str | None = None,
    class_names: list[str] | None = None,
    split_map: dict[str, Any] | None = None,
    group_map: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Load YOLO segmentation txt format with official names/split directories."""
    input_path = Path(input_path)
    if input_path.is_dir():
        yaml_path = next((p for p in (input_path / "data.yaml", input_path / "dataset.yaml") if p.is_file()), None)
        base_dir = input_path
        if yaml_path is None and class_names is None:
            raise DatasetFormatError("YOLO input requires data.yaml/dataset.yaml or explicit class_names")
    else:
        yaml_path = input_path
        base_dir = input_path.parent
    yaml_data = _parse_yolo_yaml(yaml_path) if yaml_path else {}
    names_value = class_names if class_names is not None else yaml_data.get("names")
    if isinstance(names_value, dict):
        names = [names_value[k] for k in sorted(names_value, key=lambda v: int(v))]
    elif isinstance(names_value, list):
        names = [str(n) for n in names_value]
    else:
        raise DatasetFormatError("YOLO class names must be a list or indexed mapping from official metadata")
    if not names or any(not n for n in names):
        raise DatasetFormatError("YOLO class names must be non-empty")
    data_root = Path(str(yaml_data.get("path", ".")))
    if not data_root.is_absolute():
        data_root = (base_dir / data_root).resolve()
    split_map = split_map or {}
    group_map = group_map or {}
    split_keys = [("train", ["train"]), ("val", ["val", "valid", "validation"]), ("test", ["test"])]
    samples: list[dict[str, Any]] = []
    annotation_rejections: list[dict[str, Any]] = []
    for norm_split, keys in split_keys:
        split_loc = None
        for key in keys:
            if key in yaml_data and yaml_data[key]:
                split_loc = str(yaml_data[key])
                break
        if split_loc is None:
            continue
        loc_path = Path(split_loc)
        if not loc_path.is_absolute():
            loc_path = data_root / loc_path
        image_paths: list[Path] = []
        if loc_path.is_file() and loc_path.suffix.lower() == ".txt":
            for line in loc_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    p = Path(line.strip())
                    image_paths.append(p if p.is_absolute() else data_root / p)
        elif loc_path.is_dir():
            image_paths = sorted(
                p for p in loc_path.rglob("*") if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
            )
        else:
            raise DatasetFormatError(f"YOLO split path not found: {loc_path}")
        for image_path in image_paths:
            width, height, available = _image_size_and_path(image_path, None, None)
            stem = image_path.stem
            source_split_raw = split_map.get(stem) or split_map.get(image_path.name) or norm_split
            split_norm = _resolve_split_string(source_split_raw)
            group_hint = group_map.get(stem) or group_map.get(image_path.name)
            label_path = _yolo_label_path(image_path, loc_path, data_root)
            annotations: list[dict[str, Any]] = []
            load_error = None
            if label_path is None or not label_path.is_file():
                load_error = "missing_label_file"
            else:
                for line_no, line in enumerate(label_path.read_text(encoding="utf-8").splitlines(), 1):
                    if not line.strip():
                        continue
                    parts = line.split()
                    try:
                        cls_idx = int(float(parts[0]))
                        values = [float(v) for v in parts[1:]]
                    except ValueError:
                        annotation_rejections.append(
                            {"image_id": stem, "line": line_no, "reason": "invalid_yolo_line"}
                        )
                        continue
                    if cls_idx < 0 or cls_idx >= len(names):
                        raise DatasetFormatError(
                            f"{label_path}:{line_no}: class index {cls_idx} out of range for {len(names)} classes"
                        )
                    if not all(math.isfinite(v) and -1e-6 <= v <= 1.0 + 1e-6 for v in values):
                        annotation_rejections.append(
                            {"image_id": stem, "line": line_no, "reason": "normalized_coord_out_of_range"}
                        )
                        continue
                    entry: dict[str, Any] = {"label_id": cls_idx, "label_name": names[cls_idx]}
                    if len(values) == 4:
                        entry["rejected_reason"] = "bbox_only_no_mask"
                        entry["bbox_xyxy_normalized"] = values
                        annotation_rejections.append(
                            {"image_id": stem, "line": line_no, "reason": "bbox_only_no_mask"}
                        )
                    elif len(values) >= 6 and len(values) % 2 == 0:
                        polygon = []
                        for pos in range(0, len(values), 2):
                            polygon.append((values[pos] * width, values[pos + 1] * height))
                        entry["polygons"] = [polygon]
                    else:
                        entry["rejected_reason"] = "invalid_yolo_segmentation"
                        annotation_rejections.append(
                            {"image_id": stem, "line": line_no, "reason": "invalid_yolo_segmentation"}
                        )
                    annotations.append(entry)
            samples.append(
                {
                    "image_id": stem,
                    "raw_image_id": stem,
                    "file_name": image_path.name,
                    "image_path": str(image_path),
                    "width": width,
                    "height": height,
                    "image_available": available,
                    "source_split": source_split_raw,
                    "split": split_norm,
                    "group_hint": str(group_hint) if group_hint is not None else None,
                    "mask_mode": "polygons",
                    "annotations": annotations,
                    "load_error": load_error,
                    "metadata": {"label_path": str(label_path) if label_path else None},
                }
            )
    if not samples:
        raise DatasetFormatError("no YOLO images found under declared split paths")
    return {
        "dataset": dataset,
        "version": version,
        "format": "yolo_segmentation_txt",
        "samples": samples,
        "source_labels": [{"id": idx, "name": name} for idx, name in enumerate(names)],
        "annotation_rejections": annotation_rejections,
        "notes": [],
    }


def _yolo_label_path(image_path: Path, loc_path: Path, data_root: Path) -> Path | None:
    parts = list(image_path.parts)
    for idx in range(len(parts) - 1, -1, -1):
        if parts[idx] == "images":
            parts[idx] = "labels"
            candidate = Path(*parts).with_suffix(".txt")
            if candidate.is_file():
                return candidate
    try:
        rel = image_path.relative_to(data_root)
    except ValueError:
        rel = Path(image_path.name)
    return (data_root / "labels" / rel).with_suffix(".txt")


def _merge_loaded(loaded: dict[str, Any], source: dict[str, Any]) -> None:
    loaded["samples"].extend(source["samples"])
    loaded["annotation_rejections"].extend(source["annotation_rejections"])
    existing = {str(x["id"]): x for x in loaded["source_labels"]}
    for entry in source["source_labels"]:
        key = str(entry["id"])
        if key in existing and existing[key]["name"] != entry["name"]:
            raise DatasetFormatError(f"inconsistent source label {entry['id']!r} across annotation files")
        existing.setdefault(key, entry)
    loaded["source_labels"] = [existing[k] for k in sorted(existing, key=str)]


def load_dataset(
    dataset: str,
    input_path: str | Path,
    fmt: str = "auto",
    images_root: str | Path | None = None,
    masks_dir: str | Path | None = None,
    label_map_path: str | Path | None = None,
    version: str | None = None,
    split_map: str | Path | dict[str, Any] | None = None,
    group_map: str | Path | dict[str, Any] | None = None,
    class_names: list[str] | None = None,
    default_split: str | None = None,
) -> dict[str, Any]:
    """Dispatch to a verified official-format loader. No silent guessing."""
    if not dataset:
        raise DatasetFormatError("dataset name is required and preserved verbatim")
    if split_map is not None and not isinstance(split_map, dict):
        split_map = _read_json(split_map)
    if group_map is not None and not isinstance(group_map, dict):
        group_map = _read_json(group_map)
    input_path = Path(input_path)
    chosen = fmt.lower()
    if chosen == "auto":
        if masks_dir is not None or label_map_path is not None:
            chosen = "index_mask"
        elif input_path.is_dir():
            if (input_path / "data.yaml").is_file() or (input_path / "dataset.yaml").is_file():
                chosen = "yolo"
            else:
                json_candidates = [p for p in input_path.glob("*.json")]
                if any(_looks_like_coco(p) for p in json_candidates):
                    chosen = "coco"
                else:
                    raise DatasetFormatError(
                        f"cannot verify format of directory {input_path}; pass --format explicitly"
                    )
        elif input_path.suffix.lower() == ".json":
            if not _looks_like_coco(input_path):
                raise DatasetFormatError(f"{input_path} does not match COCO images/annotations/categories format")
            chosen = "coco"
        elif input_path.name in {"data.yaml", "dataset.yaml"} or input_path.suffix.lower() in {".yaml", ".yml"}:
            chosen = "yolo"
        else:
            raise DatasetFormatError(f"cannot verify input format for {input_path}")
    if chosen == "coco":
        return load_coco(
            input_path,
            dataset,
            images_root=images_root,
            version=version,
            split_map=split_map,
            group_map=group_map,
            default_split=default_split,
        )
    if chosen == "index_mask":
        if masks_dir is None or images_root is None or label_map_path is None:
            raise DatasetFormatError("index_mask requires --masks, --images and --label-map")
        splits_path = split_map if isinstance(split_map, (str, Path)) else None
        groups_path = group_map if isinstance(group_map, (str, Path)) else None
        loaded = load_index_masks(
            masks_dir,
            images_root,
            label_map_path,
            dataset,
            version=version,
            splits_path=splits_path,
            groups_path=groups_path,
            default_split=default_split,
        )
        if isinstance(split_map, dict):
            for sample in loaded["samples"]:
                if sample["split"] is None:
                    raw = split_map.get(sample["image_id"]) or split_map.get(sample["file_name"])
                    if raw is not None:
                        sample["source_split"] = raw
                        sample["split"] = _resolve_split_string(raw)
        if isinstance(group_map, dict):
            for sample in loaded["samples"]:
                if sample.get("group_hint") is None:
                    raw_group = group_map.get(sample["image_id"]) or group_map.get(sample["file_name"])
                    if raw_group is not None:
                        sample["group_hint"] = str(raw_group)
        return loaded
    if chosen == "yolo":
        return load_yolo(
            input_path,
            dataset,
            version=version,
            class_names=class_names,
            split_map=split_map,
            group_map=group_map,
        )
    raise DatasetFormatError(f"unsupported format {fmt!r}")


def _looks_like_coco(path: Path) -> bool:
    try:
        data = _read_json(path)
    except Exception:
        return False
    return (
        isinstance(data, dict)
        and isinstance(data.get("images"), list)
        and isinstance(data.get("annotations"), list)
        and isinstance(data.get("categories"), list)
    )


# ---------------------------------------------------------------------------
# groups / splits (official preserved, otherwise grouped before processing)
# ---------------------------------------------------------------------------


def resolve_splits_and_groups(
    loaded: dict[str, Any],
    split_ratios: Iterable[float] = (0.70, 0.15, 0.15),
    split_seed: int = 43,
    allow_official_group_overlap: bool = False,
) -> dict[str, Any]:
    samples = loaded["samples"]
    for sample in samples:
        group_hint = sample.get("group_hint")
        if group_hint:
            sample["group"] = str(group_hint)
            sample["group_source"] = "explicit"
        else:
            parent = Path(sample.get("file_name") or sample["image_id"]).parent.name
            base = _file_stem_for_group(sample.get("file_name") or sample["image_id"])
            sample["group"] = f"{parent}/{base}" if parent and parent != "." else base
            sample["group_source"] = "filename_heuristic"

    raw_splits = [sample.get("source_split") for sample in samples]
    present = [s for s in raw_splits if s is not None]
    if present and len(present) != len(samples):
        raise DatasetFormatError(
            "partial official split metadata: some samples have splits and others do not; provide a complete split map"
        )
    split_source = "official" if present else "grouped_group_hash"
    if present:
        for sample in samples:
            normalized = _resolve_split_string(sample["source_split"])
            sample["split"] = normalized
    else:
        ratios = [float(r) for r in split_ratios]
        if len(ratios) != 3 or any(r < 0 for r in ratios) or abs(sum(ratios)) < 1e-9:
            raise ValueError("split_ratios must be three non-negative values")
        total = sum(ratios)
        ratios = [r / total for r in ratios]
        groups = sorted({sample["group"] for sample in samples})
        group_split: dict[str, str] = {}
        for group in groups:
            digest = hashlib.sha1(f"{loaded['dataset']}:{group}:{split_seed}".encode("utf-8")).hexdigest()
            value = int(digest[:12], 16) / float(16**12)
            if value < ratios[0]:
                split = "train"
            elif value < ratios[0] + ratios[1]:
                split = "val"
            else:
                split = "test"
            group_split[group] = split
        for sample in samples:
            sample["source_split"] = None
            sample["split"] = group_split[sample["group"]]

    # Enforce no leakage: a group/image/source slice may only live in one split.
    group_splits: dict[str, set[str]] = defaultdict(set)
    image_splits: dict[str, set[str]] = defaultdict(set)
    for sample in samples:
        group_splits[sample["group"]].add(sample["split"])
        image_splits[sample["image_id"]].add(sample["split"])
    group_violations = [
        {"group": group, "splits": sorted(splits)}
        for group, splits in group_splits.items() if len(splits) > 1
    ]
    image_violations = [
        {"image_id": image_id, "splits": sorted(splits)}
        for image_id, splits in image_splits.items() if len(splits) > 1
    ]
    if image_violations or (group_violations and not (present and allow_official_group_overlap)):
        raise DataLeakageError(
            f"split leakage detected (same group/image in multiple splits): "
            f"{(image_violations + group_violations)[:5]}"
        )
    return {
        "split_source": split_source,
        "official_group_overlap_allowed": bool(group_violations and present and allow_official_group_overlap),
        "group_overlap_violations": group_violations,
        "group_source": sorted({sample["group_source"] for sample in samples}),
        "group_count": len(group_splits),
        "groups_per_split": {
            split: len({s["group"] for s in samples if s["split"] == split})
            for split in sorted(VALID_SPLITS)
        },
        "group_split_map": {
            group: (next(iter(splits)) if len(splits) == 1 else "multiple")
            for group, splits in sorted(group_splits.items())
        },
    }


# ---------------------------------------------------------------------------
# skeletonization + path tracing
# ---------------------------------------------------------------------------


def thin_mask(mask: np.ndarray) -> np.ndarray:
    """Zhang-Suen thinning to a single-pixel skeleton (preserves loops/junctions)."""
    img = (np.asarray(mask, dtype=bool)).astype(np.uint8)
    if img.ndim != 2:
        raise ValueError("thin_mask expects a 2D boolean mask")
    while True:
        changed = False
        for step in (0, 1):
            padded = np.pad(img, 1, mode="constant")
            p2 = padded[:-2, 1:-1]
            p3 = padded[:-2, 2:]
            p4 = padded[1:-1, 2:]
            p5 = padded[2:, 2:]
            p6 = padded[2:, 1:-1]
            p7 = padded[2:, :-2]
            p8 = padded[1:-1, :-2]
            p9 = padded[:-2, :-2]
            neighbors = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            seq = [p2, p3, p4, p5, p6, p7, p8, p9, p2]
            transitions = np.zeros_like(img, dtype=np.uint8)
            for idx in range(8):
                transitions += ((seq[idx] == 0) & (seq[idx + 1] == 1)).astype(np.uint8)
            if step == 0:
                cond = (
                    (img == 1)
                    & (neighbors >= 2)
                    & (neighbors <= 6)
                    & (transitions == 1)
                    & ((p2 * p4 * p6) == 0)
                    & ((p4 * p6 * p8) == 0)
                )
            else:
                cond = (
                    (img == 1)
                    & (neighbors >= 2)
                    & (neighbors <= 6)
                    & (transitions == 1)
                    & ((p2 * p4 * p8) == 0)
                    & ((p2 * p6 * p8) == 0)
                )
            if cond.any():
                img[cond] = 0
                changed = True
        if not changed:
            break
    return img.astype(bool)


def _skeleton_adjacency(skeleton: np.ndarray) -> dict[tuple[int, int], set[tuple[int, int]]]:
    ys, xs = np.nonzero(skeleton)
    points = {(int(y), int(x)) for y, x in zip(ys, xs)}
    adjacency: dict[tuple[int, int], set[tuple[int, int]]] = {p: set() for p in points}
    for y, x in points:
        for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
            q = (y + dy, x + dx)
            if q not in points:
                continue
            if dy and dx:
                # Prune redundant diagonal triangle when an orthogonal link exists.
                if (y + dy, x) in points or (y, x + dx) in points:
                    continue
            adjacency[(y, x)].add(q)
            adjacency[q].add((y, x))
    return adjacency


def trace_skeleton_paths(skeleton: np.ndarray) -> list[dict[str, Any]]:
    """Trace single-pixel skeleton into paths split at endpoints/junctions.

    Returns dicts with pixel coordinate lists in (x, y) order, ``closed`` flag
    and endpoint node metadata. Junction nodes are shared across branched paths.
    """
    adjacency = _skeleton_adjacency(np.asarray(skeleton, dtype=bool))
    if not adjacency:
        return []
    degree = {p: len(nbs) for p, nbs in adjacency.items()}
    special = {p for p, deg in degree.items() if deg != 2}
    visited: set[frozenset[tuple[int, int]]] = set()
    raw_paths: list[dict[str, Any]] = []

    def node_id(p: tuple[int, int]) -> str:
        return f"px:{p[1]}:{p[0]}"

    # Open paths between special nodes (endpoints / junctions).
    for start in sorted(special):
        for nb in sorted(adjacency[start]):
            edge = frozenset((start, nb))
            if edge in visited:
                continue
            visited.add(edge)
            seq = [start]
            prev, cur = start, nb
            while True:
                seq.append(cur)
                if cur in special:
                    break
                candidates = [q for q in adjacency[cur] if q != prev]
                if not candidates:
                    break
                nxt = candidates[0]
                next_edge = frozenset((cur, nxt))
                if next_edge in visited:
                    break
                visited.add(next_edge)
                prev, cur = cur, nxt
            closed = seq[0] == seq[-1] and len(seq) > 2
            unique = seq[:-1] if closed else seq
            raw_paths.append(
                {
                    "pixels_yx": unique,
                    "closed": closed,
                    "start_node": node_id(seq[0]),
                    "end_node": node_id(seq[-1]),
                    "junction_nodes": sorted(
                        {
                            node_id(p)
                            for p in (seq[0], seq[-1], *unique)
                            if degree.get(p, 0) > 2
                        }
                    ),
                }
            )

    # Remaining pure cycles (every pixel degree 2).
    for start in sorted(p for p, deg in degree.items() if deg == 2):
        incident = [frozenset((start, nb)) for nb in adjacency[start]]
        if all(edge in visited for edge in incident):
            continue
        first_nb = next(nb for nb in sorted(adjacency[start]) if frozenset((start, nb)) not in visited)
        edge = frozenset((start, first_nb))
        visited.add(edge)
        seq = [start, first_nb]
        prev, cur = start, first_nb
        closed = False
        while True:
            candidates = [q for q in adjacency[cur] if q != prev]
            if not candidates:
                break
            nxt = candidates[0]
            next_edge = frozenset((cur, nxt))
            if next_edge in visited:
                closed = nxt == start
                break
            visited.add(next_edge)
            seq.append(nxt)
            prev, cur = cur, nxt
            if nxt == start:
                closed = True
                break
        if closed:
            unique = seq[:-1] if seq[-1] == start else seq
            raw_paths.append(
                {
                    "pixels_yx": unique,
                    "closed": True,
                    "start_node": node_id(start),
                    "end_node": node_id(start),
                    "junction_nodes": [],
                }
            )
    # Deterministic ordering, convert to (x, y) float lists.
    raw_paths.sort(key=lambda item: (item["pixels_yx"][0][1], item["pixels_yx"][0][0], len(item["pixels_yx"])))
    for path in raw_paths:
        path["xy"] = [[float(x), float(y)] for y, x in path["pixels_yx"]]
        path.pop("pixels_yx")
    return raw_paths


# ---------------------------------------------------------------------------
# arc-length, simplification and coarse/fine alignment
# ---------------------------------------------------------------------------


def polyline_arclength(xy: list[list[float]] | np.ndarray, closed: bool = False) -> tuple[np.ndarray, float]:
    pts = np.asarray(xy, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2 or len(pts) < 2:
        raise ValueError("polyline requires at least two 2D points")
    if closed:
        deltas = np.diff(np.vstack([pts, pts[:1]]), axis=0)
    else:
        deltas = np.diff(pts, axis=0)
    seg_lengths = np.hypot(deltas[:, 0], deltas[:, 1])
    cumulative = np.concatenate([[0.0], np.cumsum(seg_lengths)])
    return cumulative, float(cumulative[-1])


def resample_polyline(
    xy: list[list[float]] | np.ndarray, step: float, closed: bool = False
) -> list[list[float]]:
    """Equidistant arclength resampling. Closed loops repeat the start at the end."""
    if step <= 0:
        raise ValueError("resampling step must be positive")
    pts = np.asarray(xy, dtype=float)
    cumulative, total = polyline_arclength(pts, closed=closed)
    if total <= 0:
        raise ValueError("polyline has zero length")
    if closed:
        pts_full = np.vstack([pts, pts[:1]])
    else:
        pts_full = pts
    segments = max(1, int(round(total / step)))
    sample_s = np.linspace(0.0, total, segments + 1)
    out: list[list[float]] = []
    seg_idx = 0
    for s in sample_s:
        while seg_idx < len(pts_full) - 2 and s > cumulative[seg_idx + 1] + 1e-12:
            seg_idx += 1
        s0, s1 = cumulative[seg_idx], cumulative[seg_idx + 1]
        if s1 - s0 <= 1e-12:
            point = pts_full[seg_idx]
        else:
            t = min(1.0, max(0.0, (s - s0) / (s1 - s0)))
            point = pts_full[seg_idx] * (1.0 - t) + pts_full[seg_idx + 1] * t
        out.append([float(point[0]), float(point[1])])
    if closed:
        out[-1] = [float(out[0][0]), float(out[0][1])]
    return out


def smooth_polyline(
    xy: list[list[float]] | np.ndarray, iterations: int = 2, closed: bool = False
) -> list[list[float]]:
    pts = np.asarray(xy, dtype=float).copy()
    if len(pts) < 3 or iterations <= 0:
        return pts.tolist()
    anchor = pts[0].copy()
    for _ in range(iterations):
        if closed:
            prev_pts = np.roll(pts, 1, axis=0)
            next_pts = np.roll(pts, -1, axis=0)
            pts = 0.5 * pts + 0.25 * (prev_pts + next_pts)
            pts[0] = anchor
        else:
            new_pts = pts.copy()
            new_pts[1:-1] = 0.5 * pts[1:-1] + 0.25 * (pts[:-2] + pts[2:])
            pts = new_pts
    if closed:
        pts[-1] = pts[0]
    return pts.tolist()


def _douglas_peucker_indices(pts: np.ndarray, tolerance: float) -> list[int]:
    if len(pts) <= 2:
        return list(range(len(pts)))
    keep = np.zeros(len(pts), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        start, end = stack.pop()
        if end <= start + 1:
            continue
        a, b = pts[start], pts[end]
        ab = b - a
        ab_len = float(np.hypot(*ab))
        if ab_len <= 1e-12:
            dists = np.hypot(pts[start + 1 : end, 0] - a[0], pts[start + 1 : end, 1] - a[1])
        else:
            rel = pts[start + 1 : end] - a
            dists = np.abs(ab[0] * rel[:, 1] - ab[1] * rel[:, 0]) / ab_len
        if dists.size:
            idx = int(np.argmax(dists))
            if dists[idx] > tolerance:
                split = start + 1 + idx
                keep[split] = True
                stack.append((start, split))
                stack.append((split, end))
    return [int(i) for i in np.nonzero(keep)[0]]


def simplify_polyline(
    xy: list[list[float]] | np.ndarray, tolerance: float, closed: bool = False
) -> list[list[float]]:
    pts = np.asarray(xy, dtype=float)
    if tolerance < 0:
        raise ValueError("simplify tolerance must be non-negative")
    if closed:
        unique = pts[:-1] if len(pts) > 1 and np.allclose(pts[0], pts[-1]) else pts
        if len(unique) <= 4:
            return [*unique.tolist(), unique[0].tolist()]
        distances = np.hypot(unique[:, 0] - unique[0, 0], unique[:, 1] - unique[0, 1])
        far = int(np.argmax(distances))
        if far == 0:
            return [*unique.tolist(), unique[0].tolist()]
        first = [unique[i] for i in _douglas_peucker_indices(unique[: far + 1], tolerance)]
        second_seq = np.vstack([unique[far:], unique[:1]])
        second_idx = _douglas_peucker_indices(second_seq, tolerance)
        second = [second_seq[i] for i in second_idx[1:]]
        merged = first + second
        if not np.allclose(merged[0], merged[-1]):
            merged.append(merged[0])
        return [p.tolist() for p in merged]
    idx = _douglas_peucker_indices(pts, tolerance)
    return [pts[i].tolist() for i in idx]


def polyline_vertex_normals(xy: list[list[float]] | np.ndarray, closed: bool = False) -> np.ndarray:
    """Unit left normals (-ty, tx) of a polyline (open: endpoints use single segment)."""
    pts = np.asarray(xy, dtype=float)
    n = len(pts)
    if n < 2:
        raise ValueError("need at least two points for normals")
    if closed and np.allclose(pts[0], pts[-1]):
        unique = pts[:-1]
        closing_dup = True
    else:
        unique = pts
        closing_dup = False
    m = len(unique)
    normals = np.zeros((m, 2), dtype=float)

    def _unit(v: np.ndarray) -> np.ndarray:
        length = float(np.hypot(v[0], v[1]))
        if length <= 1e-12:
            return np.array([1.0, 0.0])
        return v / length

    if m == 2:
        tangent = _unit(unique[1] - unique[0])
        for i in range(2):
            normals[i] = (-tangent[1], tangent[0])
    else:
        for i in range(m):
            if closed or closing_dup:
                prev_p = unique[(i - 1) % m]
                next_p = unique[(i + 1) % m]
            else:
                prev_p = unique[max(0, i - 1)]
                next_p = unique[min(m - 1, i + 1)]
            incoming = _unit(unique[i] - prev_p) if np.hypot(*(unique[i] - prev_p)) > 1e-12 else _unit(next_p - unique[i])
            outgoing = _unit(next_p - unique[i]) if np.hypot(*(next_p - unique[i])) > 1e-12 else incoming
            tangent = _unit(incoming + outgoing)
            normals[i] = (-tangent[1], tangent[0])
    if closing_dup:
        normals = np.vstack([normals, normals[:1]])
    return normals


def _unit_tangent(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    delta = b - a
    length = float(np.hypot(delta[0], delta[1]))
    if length <= 1e-12:
        return np.array([1.0, 0.0])
    return delta / length


def _max_turn_angle_deg(xy: list[list[float]] | np.ndarray, closed: bool = False) -> float:
    pts = np.asarray(xy, dtype=float)
    if closed and len(pts) > 1 and np.allclose(pts[0], pts[-1]):
        pts = pts[:-1]
    n = len(pts)
    if n < 3:
        return 0.0
    max_turn = 0.0
    indices = range(n) if closed else range(1, n - 1)
    for i in indices:
        prev_p = pts[(i - 1) % n]
        next_p = pts[(i + 1) % n]
        t1 = _unit_tangent(prev_p, pts[i])
        t2 = _unit_tangent(pts[i], next_p)
        dot = float(np.clip(t1[0] * t2[0] + t1[1] * t2[1], -1.0, 1.0))
        angle = math.degrees(math.acos(dot))
        max_turn = max(max_turn, angle)
    return max_turn


def _ray_intersections(
    origin: np.ndarray, normal: np.ndarray, poly: np.ndarray, cumulative: np.ndarray, max_distance: float
) -> list[dict[str, float]]:
    hits: list[dict[str, float]] = []
    for seg_idx in range(len(poly) - 1):
        a, b = poly[seg_idx], poly[seg_idx + 1]
        d = b - a
        seg_len = float(np.hypot(d[0], d[1]))
        if seg_len <= 1e-12:
            continue
        denom = normal[0] * d[1] - normal[1] * d[0]
        if abs(denom) <= 1e-12:
            continue
        rel = a - origin
        t = (rel[0] * d[1] - rel[1] * d[0]) / denom
        u = (rel[0] * normal[1] - rel[1] * normal[0]) / denom
        if -1e-9 <= u <= 1.0 + 1e-9 and abs(t) <= max_distance:
            hits.append(
                {
                    "t": float(t),
                    "s": float(cumulative[seg_idx] + np.clip(u, 0.0, 1.0) * seg_len),
                    "seg": float(seg_idx),
                }
            )
    return hits


def align_coarse_to_fine(
    coarse_xy: list[list[float]],
    fine_curve: list[list[float]],
    closed: bool,
    max_offset_px: float,
    ambiguity_px: float,
) -> dict[str, Any]:
    """Project each coarse sample along its left normal onto the fine polyline.

    ``fine_curve`` is a dense polyline (closed loops repeat the start at the end).
    Returns aligned fine points, signed offsets, fine arclengths, or a rejection.
    """
    coarse = np.asarray(coarse_xy, dtype=float)
    fine = np.asarray(fine_curve, dtype=float)
    if len(coarse) < 2 or len(fine) < 2:
        return {"ok": False, "reason": "path_too_short_for_alignment"}
    normals = polyline_vertex_normals(coarse, closed=closed)
    cumulative, total = polyline_arclength(fine, closed=False)
    offsets: list[float] = []
    fine_xy: list[list[float]] = []
    fine_s: list[float] = []
    prev_s = -1e-9
    last_index = len(coarse) - 1
    for i in range(len(coarse)):
        if not closed and (i == 0 or i == last_index):
            offsets.append(0.0)
            fine_xy.append([float(coarse[i][0]), float(coarse[i][1])])
            fine_s.append(0.0 if i == 0 else float(total))
            continue
        if closed and (i == 0 or i == last_index):
            offsets.append(0.0)
            fine_xy.append([float(coarse[i][0]), float(coarse[i][1])])
            fine_s.append(0.0 if i == 0 else float(total))
            prev_s = 0.0 if i == 0 else prev_s
            continue
        hits = _ray_intersections(coarse[i], normals[i], fine, cumulative, max_offset_px)
        if not hits:
            return {"ok": False, "reason": "no_normal_correspondence"}
        hits.sort(key=lambda h: abs(h["t"]))
        best = hits[0]
        for other in hits[1:]:
            if abs(other["t"]) <= abs(best["t"]) + ambiguity_px:
                if abs(other["s"] - best["s"]) > 1.0:
                    return {"ok": False, "reason": "ambiguous_correspondence_sharp_bend"}
        if closed:
            s_val = best["s"]
            if s_val < prev_s - 1e-6:
                return {"ok": False, "reason": "nonmonotonic_correspondence"}
            prev_s = s_val
        else:
            if best["s"] < prev_s - 1e-6:
                return {"ok": False, "reason": "nonmonotonic_correspondence"}
            if best["s"] > total + 1e-6:
                return {"ok": False, "reason": "nonmonotonic_correspondence"}
            prev_s = best["s"]
        if abs(best["t"]) > max_offset_px + 1e-9:
            return {"ok": False, "reason": "offset_exceeds_limit"}
        offsets.append(float(best["t"]))
        fine_xy.append(
            [
                float(coarse[i][0] + best["t"] * normals[i][0]),
                float(coarse[i][1] + best["t"] * normals[i][1]),
            ]
        )
        fine_s.append(float(best["s"]))
    if not closed:
        offsets[0] = offsets[-1] = 0.0
        fine_xy[0] = [float(coarse[0][0]), float(coarse[0][1])]
        fine_xy[-1] = [float(coarse[-1][0]), float(coarse[-1][1])]
        fine_s[0] = 0.0
        fine_s[-1] = float(total)
    else:
        offsets[0] = offsets[-1] = 0.0
        fine_xy[0] = [float(coarse[0][0]), float(coarse[0][1])]
        fine_xy[-1] = [float(coarse[0][0]), float(coarse[0][1])]
        fine_s[0] = 0.0
        fine_s[-1] = float(total)
    return {
        "ok": True,
        "offsets": offsets,
        "fine_xy": fine_xy,
        "fine_arclength_px": fine_s,
        "normals": normals,
    }


def build_pairs_for_path(
    path_xy: list[list[float]],
    closed: bool,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build coarse/fine pairs for one traced skeleton path (one per variant)."""
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    fine_step = float(cfg["fine_step_px"])
    sample_step = float(cfg["sample_step_px"])
    coarse_step = float(cfg["coarse_step_px"])
    grid_step = float(cfg["grid_step_px"])
    max_offset = cfg["max_offset_px"]
    if max_offset is None:
        max_offset = max(12.0, 2.5 * max(coarse_step, grid_step))
    max_offset = float(max_offset)
    if fine_step <= 0 or sample_step <= 0 or coarse_step <= 0 or grid_step <= 0:
        raise ValueError("resampling steps must be positive")
    results: list[dict[str, Any]] = []
    try:
        path_len = polyline_arclength(path_xy, closed=closed)[1]
    except ValueError:
        return [{"ok": False, "variant": "smooth", "reason": "degenerate_path"}]
    if path_len < float(cfg["min_path_length_px"]):
        return [{"ok": False, "variant": "smooth", "reason": "path_too_short"}]

    fine_dense = resample_polyline(path_xy, fine_step, closed=closed)
    for variant in cfg["variants"]:
        if variant == "smooth":
            base = smooth_polyline(path_xy, int(cfg["smoothing_iterations"]), closed=closed)
            simplified = simplify_polyline(base, float(cfg["simplify_tolerance_px"]), closed=closed)
            coarse_curve = resample_polyline(simplified, coarse_step, closed=closed)
            coarse_vertices = len(simplified) - (1 if closed and len(simplified) > 1 and simplified[0] == simplified[-1] else 0)
        elif variant == "grid":
            coarse_curve = resample_polyline(path_xy, grid_step, closed=closed)
            coarse_vertices = len(coarse_curve)
        else:
            raise ValueError(f"unknown coarse variant {variant!r}")
        if polyline_arclength(coarse_curve, closed=closed)[1] < float(cfg["min_path_length_px"]):
            results.append({"ok": False, "variant": variant, "reason": "coarse_path_too_short"})
            continue
        max_turn = _max_turn_angle_deg(coarse_curve, closed=closed)
        if max_turn > float(cfg["max_turn_deg"]):
            results.append(
                {
                    "ok": False,
                    "variant": variant,
                    "reason": "sharp_bend_rejected",
                    "max_turn_deg": max_turn,
                }
            )
            continue
        coarse_xy = resample_polyline(coarse_curve, sample_step, closed=closed)
        if len(coarse_xy) < int(cfg["min_pair_points"]):
            results.append({"ok": False, "variant": variant, "reason": "path_too_short"})
            continue
        aligned = align_coarse_to_fine(
            coarse_xy,
            fine_dense,
            closed=closed,
            max_offset_px=max_offset,
            ambiguity_px=float(cfg["offset_ambiguity_px"]),
        )
        if not aligned["ok"]:
            results.append({"ok": False, "variant": variant, "reason": aligned["reason"]})
            continue
        coarse_arr = np.asarray(coarse_xy, dtype=float)
        segment_lengths = np.hypot(np.diff(coarse_arr[:, 0]), np.diff(coarse_arr[:, 1]))
        scale_px = float(segment_lengths.mean()) if segment_lengths.size else sample_step
        results.append(
            {
                "ok": True,
                "variant": variant,
                "closed": bool(closed),
                "coarse_xy": [[float(x), float(y)] for x, y in coarse_xy],
                "fine_xy": aligned["fine_xy"],
                "offsets": aligned["offsets"],
                "fine_arclength_px": aligned["fine_arclength_px"],
                "scale_px": scale_px,
                "coarse_grid_step_px": float(coarse_step if variant == "smooth" else grid_step),
                "coarse_vertex_count": int(coarse_vertices),
                "simplify_tolerance_px": float(cfg["simplify_tolerance_px"]) if variant == "smooth" else 0.0,
                "smoothing_iterations": int(cfg["smoothing_iterations"]) if variant == "smooth" else 0,
                "max_turn_deg": max_turn,
            }
        )
    return results


# ---------------------------------------------------------------------------
# sample analysis: masks, overlap, quality, pairs
# ---------------------------------------------------------------------------


def _rasterize_polygons(
    polygons: list[list[tuple[float, float]]], width: int, height: int
) -> np.ndarray:
    canvas = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(canvas)
    for polygon in polygons:
        if len(polygon) >= 3:
            draw.polygon([(float(x), float(y)) for x, y in polygon], fill=255)
    return np.asarray(canvas) > 0


def _build_sample_masks(
    sample: dict[str, Any], taxonomy: dict[str, Any], loaded: dict[str, Any]
) -> dict[str, np.ndarray]:
    width, height = int(sample["width"]), int(sample["height"])
    masks: dict[str, np.ndarray] = {}
    by_key = taxonomy["_by_key"]
    if sample["mask_mode"] == "index_mask":
        mask_path = sample.get("mask_path")
        if mask_path is None:
            return masks
        arr = np.asarray(Image.open(mask_path))
        if arr.ndim != 2:
            raise DatasetFormatError(f"index mask is not 2D: {mask_path}")
        if arr.shape != (height, width):
            raise DatasetFormatError(f"mask dimensions mismatch for {sample['image_id']}")
        for value in sorted(int(v) for v in np.unique(arr) if int(v) != 0):
            key = str(value)
            if key not in by_key:
                raise DatasetFormatError(
                    f"sample {sample['image_id']}: mask value {value} not in explicit label mapping"
                )
            masks[key] = (arr == value)
        return masks
    grouped: dict[str, list[list[tuple[float, float]]]] = defaultdict(list)
    for ann in sample["annotations"]:
        key = str(ann["label_id"])
        if key not in by_key:
            raise DatasetFormatError(f"sample {sample['image_id']}: unknown raw label id {ann['label_id']!r}")
        for polygon in ann.get("polygons", []):
            grouped[key].append(polygon)
    for key, polygons in grouped.items():
        if polygons:
            masks[key] = _rasterize_polygons(polygons, width, height)
    return masks


def _empty_masks() -> dict[str, Any]:
    return {
        "images": {
            "total": 0,
            "usable": 0,
            "image_file_available": 0,
            "region_reference": 0,
            "line_supervision": 0,
        },
        "paths": {
            "extracted": 0,
            "pairs": 0,
            "pairs_by_variant": Counter(),
            "rejected": Counter(),
        },
        "splits": default_splits_counter(),
        "rejection_reasons": Counter(),
        "annotation_rejections": Counter(),
    }


def default_splits_counter() -> dict[str, dict[str, int]]:
    return {
        split: {"images": 0, "groups": 0, "paths": 0, "pairs": 0}
        for split in ("train", "val", "test")
    }


def _add_counter(target: Counter, key: str, amount: int = 1) -> None:
    target[key] += amount


def analyze_sample(
    sample: dict[str, Any],
    taxonomy: dict[str, Any],
    loaded: dict[str, Any],
    config: dict[str, Any],
) -> dict[str, Any]:
    """Extract masks, overlap statistics, skeleton paths and training pairs."""
    cfg = {**DEFAULT_CONFIG, **config}
    by_key = taxonomy["_by_key"]
    damage_keys = {k for k, v in by_key.items() if v["kind"] == "damage"}
    crack_keys = set(taxonomy.get("crack_label_keys") or [])
    region_keys = set(taxonomy.get("region_label_keys") or [])
    rejections: Counter = Counter()
    annotation_rejections: Counter = Counter()
    for ann in sample["annotations"]:
        reason = ann.get("rejected_reason") or ann.get("reject_reason")
        if reason:
            annotation_rejections[reason] += 1
    entry: dict[str, Any] = {
        "image_id": sample["image_id"],
        "raw_image_id": sample.get("raw_image_id", sample["image_id"]),
        "dataset": loaded["dataset"],
        "split": sample["split"],
        "source_split": sample.get("source_split"),
        "group": sample["group"],
        "group_source": sample.get("group_source"),
        "image_path": sample["image_path"],
        "source_file_name": sample.get("file_name"),
        "source_metadata": sample.get("metadata", {}),
        "source_mask_path": sample.get("mask_path"),
        "source_annotations": [dict(ann) for ann in sample["annotations"]],
        "image_available": bool(sample.get("image_available", False)),
        "width": int(sample["width"]),
        "height": int(sample["height"]),
        "image_width": int(sample["width"]),
        "image_height": int(sample["height"]),
        "labels_present": sorted({str(a["label_id"]) for a in sample["annotations"]}),
        "raw_label_ids_present": sorted({a["label_id"] for a in sample["annotations"]}, key=str),
        "unknown_label_ids": sorted(
            [entry["id"] for key, entry in by_key.items() if key not in {str(a["label_id"]) for a in sample["annotations"]}],
            key=str,
        ),
        "label_absence_policy": "unknown_not_negative",
        "usable": False,
        "line_supervision": False,
        "region_reference": False,
        "rejection_reason": None,
        "annotation_rejection_counts": dict(annotation_rejections),
        "paths": [],
        "overlap": {},
        "units": "px",
    }
    load_error = sample.get("load_error")
    if load_error:
        entry["rejection_reason"] = load_error
        entry["annotation_rejection_counts"] = dict(annotation_rejections)
        return {"sample": entry, "pairs": [], "rejections": Counter({load_error: 1}), "annotation_rejections": annotation_rejections}

    masks = _build_sample_masks(sample, taxonomy, loaded)
    sample["_masks"] = masks  # used only for optional overlay/mask export in-process
    entry["usable"] = True
    if not masks:
        reason = "no_annotated_masks"
        entry["rejection_reason"] = reason
        entry["annotation_rejection_counts"] = dict(annotation_rejections)
        return {"sample": entry, "pairs": [], "rejections": Counter({reason: 1}), "annotation_rejections": annotation_rejections}

    pixel_counts = {key: int(mask.sum()) for key, mask in masks.items()}
    damage_present = sorted(k for k in masks if k in damage_keys and pixel_counts[k] > 0)
    crack_candidate_keys = crack_keys | region_keys
    crack_present = sorted(k for k in damage_present if k in crack_candidate_keys)
    other_damage_keys = [k for k in damage_present if k not in crack_candidate_keys]
    component_present = sorted(k for k in masks if k not in damage_keys and pixel_counts[k] > 0)

    damage_stack = np.zeros((int(sample["height"]), int(sample["width"])), dtype=np.uint8)
    for key in damage_present:
        damage_stack += masks[key].astype(np.uint8)
    damage_union = damage_stack > 0
    multi_label_pixels = int((damage_stack > 1).sum())
    damage_pixels = int(damage_union.sum())

    crack_mask = np.zeros_like(damage_union, dtype=bool)
    for key in crack_present:
        crack_mask |= masks[key]
    other_mask = np.zeros_like(crack_mask, dtype=bool)
    for key in other_damage_keys:
        other_mask |= masks[key]
    crack_pixels = int(crack_mask.sum())
    crack_overlap_pixels = int((crack_mask & other_mask).sum())
    overlap_ratio = float(crack_overlap_pixels / crack_pixels) if crack_pixels else 0.0
    per_label_overlap: dict[str, dict[str, Any]] = {}
    for key in damage_present:
        mask = masks[key]
        count = int(mask.sum())
        others = np.zeros_like(mask, dtype=bool)
        for other_key in damage_present:
            if other_key != key:
                others |= masks[other_key]
        other_overlap = int((mask & others).sum())
        per_label_overlap[key] = {
            "raw_label_id": by_key[key]["id"],
            "raw_label_name": by_key[key]["name"],
            "pixels": count,
            "overlap_pixels": other_overlap,
            "overlap_ratio": float(other_overlap / count) if count else 0.0,
        }
    entry["overlap"] = {
        "damage_union_pixels": damage_pixels,
        "multi_label_damage_pixels": multi_label_pixels,
        "multi_label_damage_ratio": float(multi_label_pixels / damage_pixels) if damage_pixels else 0.0,
        "crack_pixels": crack_pixels,
        "crack_other_damage_overlap_pixels": crack_overlap_pixels,
        "crack_other_damage_overlap_ratio": overlap_ratio,
        "per_label": per_label_overlap,
        "raw_masks_preserved": True,
    }
    entry["mask_pixel_counts"] = pixel_counts
    entry["labels_present"] = sorted({str(k) for k in masks})
    entry["damage_labels_present"] = damage_present
    entry["component_labels_present"] = component_present

    if not crack_keys:
        reason = "crack_label_mapping_missing"
        entry["rejection_reason"] = reason
        entry["annotation_rejection_counts"] = dict(annotation_rejections)
        return {"sample": entry, "pairs": [], "rejections": Counter({reason: 1}), "annotation_rejections": annotation_rejections}
    if not crack_present:
        reason = "no_crack_label_mask"
        entry["rejection_reason"] = reason
        entry["annotation_rejection_counts"] = dict(annotation_rejections)
        return {"sample": entry, "pairs": [], "rejections": Counter({reason: 1}), "annotation_rejections": annotation_rejections}

    line_mask = crack_mask.copy()
    removed_by_overlap = 0
    if cfg.get("exclude_other_damage_from_line_mask", True) and other_mask.any():
        removed_by_overlap = int((line_mask & other_mask).sum())
        line_mask &= ~other_mask
    entry["line_mask_overlap_removed_pixels"] = removed_by_overlap
    entry["line_mask_overlap_removed_ratio"] = (
        float(removed_by_overlap / crack_pixels) if crack_pixels else 0.0
    )

    sample["_line_mask"] = line_mask
    if int(line_mask.sum()) < int(cfg["min_mask_pixels"]):
        reason = "crack_mask_too_small_or_removed_by_overlap"
        entry["rejection_reason"] = reason
        entry["annotation_rejection_counts"] = dict(annotation_rejections)
        return {"sample": entry, "pairs": [], "rejections": Counter({reason: 1}), "annotation_rejections": annotation_rejections}

    skeleton = thin_mask(line_mask)
    skeleton_pixels = int(skeleton.sum())
    thickness_proxy = float(int(line_mask.sum()) / max(1, skeleton_pixels))
    entry["skeleton_pixels"] = skeleton_pixels
    entry["thickness_proxy_px"] = thickness_proxy
    region_label_present = sorted(set(crack_present) & region_keys)
    width_px, height_px = int(sample["width"]), int(sample["height"])
    absolute_threshold = float(cfg["max_line_thickness_px"])
    relative_threshold = 0.02 * min(width_px, height_px)
    thickness_threshold = max(absolute_threshold, relative_threshold)
    is_region = bool(region_label_present) or thickness_proxy > thickness_threshold
    if is_region:
        reason = "region_or_wide_mask_appearance_reference_only"
        entry["region_reference"] = True
        entry["rejection_reason"] = reason
        entry["region_reasons"] = {
            "explicit_region_labels": region_label_present,
            "max_line_thickness_px": absolute_threshold,
            "relative_threshold_px": relative_threshold,
            "thickness_threshold_px": thickness_threshold,
            "thickness_proxy_px": thickness_proxy,
        }
        entry["annotation_rejection_counts"] = dict(annotation_rejections)
        return {
            "sample": entry,
            "pairs": [],
            "rejections": Counter({reason: 1}),
            "annotation_rejections": annotation_rejections,
        }

    paths = trace_skeleton_paths(skeleton)
    pairs: list[dict[str, Any]] = []
    path_rejections: Counter = Counter()
    raw_paths_kept = 0
    for path_index, path in enumerate(paths):
        pixel_count = len(path["xy"])
        if pixel_count < int(cfg["min_path_pixels"]):
            path_rejections["path_too_short"] += 1
            continue
        try:
            length_px = polyline_arclength(path["xy"], closed=path["closed"])[1]
        except ValueError:
            path_rejections["degenerate_path"] += 1
            continue
        if length_px < float(cfg["min_path_length_px"]):
            path_rejections["path_too_short"] += 1
            continue
        raw_paths_kept += 1
        base_path_id = f"{sample['image_id']}:path:{path_index}"
        built = build_pairs_for_path(path["xy"], path["closed"], cfg)
        for item in built:
            if not item.get("ok"):
                path_rejections[item["reason"]] += 1
                entry["paths"].append(
                    {
                        "parent_path_id": base_path_id,
                        "closed": path["closed"],
                        "length_px": length_px,
                        "accepted": False,
                        "rejection_reason": item["reason"],
                    }
                )
                continue
            pair = {
                "schema": PAIR_SCHEMA,
                "dataset": loaded["dataset"],
                "version": loaded.get("version"),
                "image_id": sample["image_id"],
                "group": sample["group"],
                "split": sample["split"],
                "source_split": sample.get("source_split"),
                "path_id": f"{base_path_id}#{item['variant']}",
                "parent_path_id": base_path_id,
                "path_index": path_index,
                "variant": item["variant"],
                "closed": item["closed"],
                "units": "px",
                "coordinate_system": COORDINATE_SYSTEM,
                "normal_convention": NORMAL_CONVENTION,
                "coarse_xy": item["coarse_xy"],
                "fine_xy": item["fine_xy"],
                "offsets": item["offsets"],
                "fine_arclength_px": item["fine_arclength_px"],
                "scale_px": item["scale_px"],
                "coarse_grid_step_px": item["coarse_grid_step_px"],
                "coarse_vertex_count": item["coarse_vertex_count"],
                "simplify_tolerance_px": item["simplify_tolerance_px"],
                "smoothing_iterations": item["smoothing_iterations"],
                "max_turn_deg": item["max_turn_deg"],
                "anchors": {
                    "start_index": 0,
                    "end_index": len(item["coarse_xy"]) - 1,
                    "start_node_id": path["start_node"],
                    "end_node_id": path["end_node"],
                    "junction_node_ids": path["junction_nodes"],
                    "endpoints_fixed": not bool(item["closed"]),
                    "closed": bool(item["closed"]),
                },
                "raw_label_ids": [by_key[k]["id"] for k in crack_present],
                "raw_label_names": [by_key[k]["name"] for k in crack_present],
                "image_width": int(sample["width"]),
                "image_height": int(sample["height"]),
                "thickness_proxy_px": thickness_proxy,
                "crack_other_damage_overlap_ratio": overlap_ratio,
            }
            pairs.append(pair)
            entry["paths"].append(
                {
                    "parent_path_id": base_path_id,
                    "path_id": pair["path_id"],
                    "variant": item["variant"],
                    "closed": item["closed"],
                    "length_px": length_px,
                    "point_count": len(pair["coarse_xy"]),
                    "accepted": True,
                }
            )
    entry["paths_extracted"] = raw_paths_kept
    entry["pairs_emitted"] = len(pairs)
    entry["annotation_rejection_counts"] = dict(annotation_rejections)
    if not pairs:
        reason = next(iter(path_rejections)) if path_rejections else "no_skeleton_paths"
        entry["rejection_reason"] = reason
        rejections[reason] += 1
    else:
        entry["line_supervision"] = True
    return {
        "sample": entry,
        "pairs": pairs,
        "rejections": rejections + path_rejections,
        "path_rejections": path_rejections,
        "annotation_rejections": annotation_rejections,
    }


# ---------------------------------------------------------------------------
# pair validation
# ---------------------------------------------------------------------------


def validate_pairs(pairs: Iterable[dict[str, Any]], tolerance: float = 1e-6) -> dict[str, Any]:
    """Validate the pair contract consumed by shape.py / train_shape.py."""
    rows = list(pairs)
    groups: dict[tuple[str, str], set[str]] = defaultdict(set)
    official_groups: set[tuple[str, str]] = set()
    images: dict[tuple[str, str], set[str]] = defaultdict(set)
    split_counts: Counter = Counter()
    closed_count = 0
    max_reconstruction_error = 0.0
    for idx, row in enumerate(rows):
        where = f"pair[{idx}]"
        for field in ("dataset", "image_id", "group", "split", "coarse_xy", "offsets", "closed", "units"):
            if field not in row:
                raise ValueError(f"{where}: missing required field {field!r}")
        if row["units"] != "px":
            raise ValueError(f"{where}: units must be 'px'")
        if row["split"] not in VALID_SPLITS:
            raise ValueError(f"{where}: invalid split {row['split']!r}")
        if not isinstance(row["closed"], bool):
            raise ValueError(f"{where}: closed must be boolean")
        coarse = row["coarse_xy"]
        fine = row.get("fine_xy", coarse)
        offsets = row["offsets"]
        if len(coarse) < 2:
            raise ValueError(f"{where}: coarse_xy needs at least 2 points")
        if len(offsets) != len(coarse):
            raise ValueError(f"{where}: offsets length {len(offsets)} != coarse_xy length {len(coarse)}")
        if len(fine) != len(coarse):
            raise ValueError(f"{where}: fine_xy length {len(fine)} != coarse_xy length {len(coarse)}")
        for pt in coarse:
            _as_float_pair(pt, where + ".coarse_xy")
        for pt in fine:
            _as_float_pair(pt, where + ".fine_xy")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in offsets):
            raise ValueError(f"{where}: non-finite offset")
        if not row["closed"]:
            if abs(offsets[0]) > tolerance or abs(offsets[-1]) > tolerance:
                raise ValueError(f"{where}: open path endpoints must have zero offset")
        else:
            closed_count += 1
            if not (abs(coarse[0][0] - coarse[-1][0]) <= tolerance and abs(coarse[0][1] - coarse[-1][1]) <= tolerance):
                raise ValueError(f"{where}: closed path coarse_xy must repeat start at end")
            if not (abs(fine[0][0] - fine[-1][0]) <= tolerance and abs(fine[0][1] - fine[-1][1]) <= tolerance):
                raise ValueError(f"{where}: closed path fine_xy must repeat start at end")
        normals = polyline_vertex_normals(coarse, closed=row["closed"])
        for i, (c, f, off) in enumerate(zip(coarse, fine, offsets)):
            reconstructed = (c[0] + off * normals[i][0], c[1] + off * normals[i][1])
            err = max(abs(reconstructed[0] - f[0]), abs(reconstructed[1] - f[1]))
            max_reconstruction_error = max(max_reconstruction_error, err)
            if err > tolerance:
                raise ValueError(
                    f"{where}: point {i} reconstruction error {err:.6g} exceeds tolerance; "
                    "offset must be along coarse left normal"
                )
        key = (str(row["dataset"]), str(row["group"]))
        groups[key].add(row["split"])
        if row.get("source_split"):
            official_groups.add(key)
        images[(str(row["dataset"]), str(row["image_id"]))].add(row["split"])
        split_counts[row["split"]] += 1
    group_overlaps = []
    for key, splits in groups.items():
        if len(splits) > 1:
            if key in official_groups:
                group_overlaps.append({"group": key, "splits": sorted(splits)})
            else:
                raise ValueError(f"group leakage in pairs: {key} appears in {sorted(splits)}")
    for key, splits in images.items():
        if len(splits) > 1:
            raise ValueError(f"image leakage in pairs: {key} appears in {sorted(splits)}")
    return {
        "pair_count": len(rows),
        "official_group_overlaps": group_overlaps,
        "split_counts": dict(split_counts),
        "closed_pairs": closed_count,
        "max_reconstruction_error": max_reconstruction_error,
        "valid": True,
    }


# ---------------------------------------------------------------------------
# overlays and reports
# ---------------------------------------------------------------------------


def write_overlay(
    sample: dict[str, Any],
    skeleton: np.ndarray | None,
    pairs: list[dict[str, Any]],
    output_path: str | Path,
) -> bool:
    image_path = Path(sample["image_path"])
    if not image_path.is_file():
        return False
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    base = np.asarray(Image.open(image_path).convert("RGB"), dtype=np.float32).copy()
    masks = sample.get("_masks", {})
    if masks:
        crack_union = np.zeros(base.shape[:2], dtype=bool)
        for mask in masks.values():
            crack_union |= mask
        base[crack_union] = base[crack_union] * 0.55 + np.array([255.0, 60.0, 60.0]) * 0.45
    if skeleton is not None:
        base[skeleton] = np.array([30.0, 110.0, 255.0])
    canvas = Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(canvas)
    for pair in pairs:
        if pair.get("closed"):
            color = (0, 200, 120)
            points = [tuple(p) for p in pair["coarse_xy"]]
            draw.line(points, fill=color, width=1)
        else:
            draw.line([tuple(p) for p in pair["coarse_xy"]], fill=(0, 220, 80), width=1)
            if "fine_xy" in pair:
                draw.line([tuple(p) for p in pair["fine_xy"]], fill=(255, 220, 0), width=1)
    canvas.save(output_path)
    return True


def _build_quality_report(
    loaded: dict[str, Any],
    taxonomy: dict[str, Any],
    grouping: dict[str, Any],
    processed: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    config: dict[str, Any],
) -> dict[str, Any]:
    samples = processed
    images_total = len(samples)
    usable = sum(1 for item in samples if item.get("usable"))
    region_ref = sum(1 for item in samples if item.get("region_reference"))
    line_supervision = sum(1 for item in samples if item.get("line_supervision"))
    paths_extracted = sum(int(item.get("paths_extracted", 0)) for item in samples)
    rejection_reasons: Counter = Counter()
    annotation_rejections: Counter = Counter()
    for item in samples:
        reason = item.get("rejection_reason")
        if reason:
            rejection_reasons[reason] += 1
        for key, count in (item.get("annotation_rejection_counts") or {}).items():
            annotation_rejections[key] += count
    # Per-path rejections are aggregated by analyze_sample caller via processed pairing.
    pooled_crack = sum(item["overlap"].get("crack_pixels", 0) for item in samples)
    pooled_overlap = sum(item["overlap"].get("crack_other_damage_overlap_pixels", 0) for item in samples)
    pooled_damage = sum(item["overlap"].get("damage_union_pixels", 0) for item in samples)
    pooled_multi = sum(item["overlap"].get("multi_label_damage_pixels", 0) for item in samples)
    images_with_overlap = sum(
        1 for item in samples if item["overlap"].get("crack_other_damage_overlap_pixels", 0) > 0
    )
    splits_report: dict[str, dict[str, Any]] = {}
    for split in ("train", "val", "test"):
        split_samples = [item for item in samples if item["split"] == split]
        splits_report[split] = {
            "images": len(split_samples),
            "groups": len({item["group"] for item in split_samples}),
            "paths_extracted": sum(int(item.get("paths_extracted", 0)) for item in split_samples),
            "pairs": sum(1 for pair in pairs if pair["split"] == split),
            "source_split_labels": sorted(
                {str(item["source_split"]) for item in split_samples if item.get("source_split") is not None}
            ),
            "line_supervision_images": sum(1 for item in split_samples if item.get("line_supervision")),
        }
    pairs_by_variant = Counter(pair["variant"] for pair in pairs if "variant" in pair)
    label_inventory = [
        {
            "raw_label_id": item["id"],
            "raw_label_name": item["name"],
            "kind": item["kind"],
            "is_crack": str(item["id"]) in set(taxonomy.get("crack_label_keys") or []),
            "is_region": str(item["id"]) in set(taxonomy.get("region_label_keys") or []),
        }
        for item in taxonomy["labels"]
    ]
    report = {
        "schema": QUALITY_SCHEMA,
        "dataset": loaded["dataset"],
        "dataset_version": loaded.get("version"),
        "source_format": loaded["format"],
        "taxonomy": {
            "mapping_verified": bool(taxonomy.get("mapping_verified")),
            "crack_mapping_verified": bool(taxonomy.get("crack_mapping_verified")),
            "raw_label_inventory": label_inventory,
            "label_absence_policy": "absent_annotations_are_unknown_not_negative",
        },
        "split_strategy": {
            "split_source": grouping["split_source"],
            "group_source": grouping["group_source"],
            "group_count": grouping["group_count"],
            "groups_per_split": grouping["groups_per_split"],
            "official_splits_preserved": grouping["split_source"] == "official",
            "official_group_overlap_allowed": grouping.get("official_group_overlap_allowed", False),
            "group_overlap_violations": grouping.get("group_overlap_violations", []),
            "leakage_violations": [],
        },
        "counts": {
            "images_total": images_total,
            "images_usable": usable,
            "images_region_reference": region_ref,
            "images_line_supervision": line_supervision,
            "paths_extracted": paths_extracted,
            "pairs_emitted": len(pairs),
            "pairs_by_variant": dict(pairs_by_variant),
            "annotation_rejections": dict(annotation_rejections),
        },
        "overlap": {
            "damage_union_pixels_pooled": pooled_damage,
            "multi_label_damage_pixels_pooled": pooled_multi,
            "multi_label_damage_ratio_pooled": float(pooled_multi / pooled_damage) if pooled_damage else 0.0,
            "crack_pixels_pooled": pooled_crack,
            "crack_other_damage_overlap_pixels_pooled": pooled_overlap,
            "crack_other_damage_overlap_ratio_pooled": float(pooled_overlap / pooled_crack) if pooled_crack else 0.0,
            "images_with_crack_other_damage_overlap": images_with_overlap,
            "line_mask_policy": "other-damage pixels removed from crack line mask; raw masks preserved",
        },
        "splits": splits_report,
        "rejection_reasons": dict(rejection_reasons),
        "annotation_rejections": dict(annotation_rejections),
        "path_rejections": {},
        "samples": samples,
        "caveats": [
            "Widths and offsets are pixel units only; no physical mm scale or crack opening is inferred from annotation width.",
            "Region-like / alligator masks are kept as appearance references, not per-line supervision.",
            "Absent raw labels are unknown, not confirmed negative.",
            "Official splits and raw labels are preserved; grouped split fallback is reported and never splits a group.",
            "When no official split exists, supply explicit tunnel/section group metadata; filename grouping is only a leakage-safe heuristic.",
            "No model is trained here; this report describes data preparation only and must be checked on official data before claims.",
        ],
        "status": {
            "implemented": "offline data preparation, skeleton paths, pairs, quality report",
            "trained": False,
            "verified_on_official_data": False,
            "synthetic_fixture_tests_label": "tests use clearly named SYNTHETIC_* fixtures, not real dataset statistics",
        },
    }
    return report


def quality_report_markdown(report: dict[str, Any], config: dict[str, Any]) -> str:
    counts = report["counts"]
    overlap = report["overlap"]
    lines = [
        f"# V4.3 Data Quality Report — {report['dataset']}",
        "",
        f"- Source format: `{report['source_format']}`",
        f"- Dataset version: `{report.get('dataset_version')}`",
        f"- Taxonomy mapping verified: {report['taxonomy']['mapping_verified']}",
        f"- Crack mapping verified: {report['taxonomy']['crack_mapping_verified']}",
        f"- Split source: `{report['split_strategy']['split_source']}` "
        f"(official preserved: {report['split_strategy']['official_splits_preserved']}; "
        f"official group overlap allowed: {report['split_strategy'].get('official_group_overlap_allowed', False)}; "
        f"overlapping groups: {len(report['split_strategy'].get('group_overlap_violations', []))})",
        f"- Images total: {counts['images_total']}, usable: {counts['images_usable']}",
        f"- Region appearance-reference images: {counts['images_region_reference']}",
        f"- Line-supervision images: {counts['images_line_supervision']}",
        f"- Skeleton paths extracted: {counts['paths_extracted']}",
        f"- Pairs emitted: {counts['pairs_emitted']} {counts['pairs_by_variant']}",
        "",
        "## Overlap with other annotated damage",
        "",
        f"- Crack pixels (pooled): {overlap['crack_pixels_pooled']}",
        f"- Crack / other-damage overlap pixels: {overlap['crack_other_damage_overlap_pixels_pooled']}",
        f"- Pooled overlap ratio: {overlap['crack_other_damage_overlap_ratio_pooled']:.4f}",
        f"- Multi-label damage pixel ratio: {overlap['multi_label_damage_ratio_pooled']:.4f}",
        f"- Images with overlap: {overlap['images_with_crack_other_damage_overlap']}",
        "",
        "## Splits",
        "",
        "| split | images | groups | paths | pairs |",
        "|---|---|---|---|---|",
    ]
    for split, info in report["splits"].items():
        lines.append(
            f"| {split} | {info['images']} | {info['groups']} | {info['paths_extracted']} | {info['pairs']} |"
        )
    lines.extend(["", "## Rejection reasons", ""])
    lines.append(f"- sample rejections: {counts['annotation_rejections'] or '{}'}")
    lines.append(f"- reasons: {report['rejection_reasons'] or '{}'}")
    lines.extend(["", "## Raw label inventory", "", "| raw id | raw name | kind | crack | region |", "|---|---|---|---|---|"])
    for item in report["taxonomy"]["raw_label_inventory"]:
        lines.append(
            f"| {item['raw_label_id']} | {item['raw_label_name']} | {item['kind']} | "
            f"{item['is_crack']} | {item['is_region']} |"
        )
    lines.extend(["", "## Caveats", ""])
    lines.extend(f"- {caveat}" for caveat in report["caveats"])
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# orchestration
# ---------------------------------------------------------------------------


def _export_masks_and_overlays(
    loaded: dict[str, Any],
    processed: list[dict[str, Any]],
    all_pairs: list[dict[str, Any]],
    output_dir: Path,
    config: dict[str, Any],
) -> dict[str, Any]:
    export_info = {"overlays_written": 0, "overlay_skipped": 0, "masks_written": 0, "mask_export_errors": []}
    sample_by_id = {sample["image_id"]: sample for sample in loaded["samples"]}
    pairs_by_image: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pair in all_pairs:
        pairs_by_image[pair["image_id"]].append(pair)
    overlay_limit = int(config.get("overlay_limit", 20))
    export_masks = bool(config.get("export_masks", False))
    for index, entry in enumerate(processed):
        sample = sample_by_id[entry["image_id"]]
        masks = sample.get("_masks", {})
        if export_masks and masks:
            mask_dir = output_dir / "masks" / entry["image_id"]
            mask_dir.mkdir(parents=True, exist_ok=True)
            for key, mask in masks.items():
                Image.fromarray((mask.astype(np.uint8) * 255), mode="L").save(mask_dir / f"label_{key}.png")
                export_info["masks_written"] += 1
        if index < overlay_limit:
            line_mask = sample.get("_line_mask")
            skeleton = thin_mask(line_mask) if line_mask is not None and entry.get("line_supervision") else None
            overlay_path = output_dir / "overlays" / f"{str(entry['image_id']).replace('/', '_')}.png"
            if write_overlay(sample, skeleton, pairs_by_image.get(entry["image_id"], []), overlay_path):
                export_info["overlays_written"] += 1
            else:
                export_info["overlay_skipped"] += 1
    return export_info


def prepare_dataset(
    dataset: str,
    input_path: str | Path,
    config: dict[str, Any] | None = None,
    output_dir: str | Path | None = None,
    fmt: str = "auto",
    images_root: str | Path | None = None,
    masks_dir: str | Path | None = None,
    label_map_path: str | Path | None = None,
    version: str | None = None,
    split_map: str | Path | dict[str, Any] | None = None,
    group_map: str | Path | dict[str, Any] | None = None,
    taxonomy_path: str | Path | None = None,
    crack_label_ids: Iterable[Any] | None = None,
    crack_label_names: Iterable[str] | None = None,
    region_label_ids: Iterable[Any] | None = None,
    class_names: list[str] | None = None,
    default_split: str | None = None,
) -> dict[str, Any]:
    """End-to-end preparation: verify format/mapping, extract paths, emit pairs/report."""
    cfg = {**DEFAULT_CONFIG, **(config or {})}
    loaded = load_dataset(
        dataset=dataset,
        input_path=input_path,
        fmt=fmt,
        images_root=images_root,
        masks_dir=masks_dir,
        label_map_path=label_map_path,
        version=version,
        split_map=split_map,
        group_map=group_map,
        class_names=class_names,
        default_split=default_split,
    )
    taxonomy = resolve_taxonomy(
        loaded["source_labels"],
        taxonomy_path=taxonomy_path,
        crack_label_ids=crack_label_ids,
        crack_label_names=crack_label_names,
        region_label_ids=region_label_ids,
    )
    grouping = resolve_splits_and_groups(
        loaded,
        split_ratios=cfg["split_ratios"],
        split_seed=int(cfg["split_seed"]),
        allow_official_group_overlap=bool(cfg.get("allow_official_group_overlap", False)),
    )
    processed: list[dict[str, Any]] = []
    pairs: list[dict[str, Any]] = []
    path_rejections: Counter = Counter()
    # Loader-level annotation rejections are canonical (one entry per rejected annotation/line).
    annotation_rejections: Counter = Counter(
        item["reason"] for item in loaded.get("annotation_rejections", [])
    )
    for sample in loaded["samples"]:
        result = analyze_sample(sample, taxonomy, loaded, cfg)
        processed.append(result["sample"])
        pairs.extend(result["pairs"])
        path_rejections.update(result.get("path_rejections", Counter()))

    validation = validate_pairs(pairs) if pairs else {
        "pair_count": 0,
        "split_counts": {},
        "closed_pairs": 0,
        "max_reconstruction_error": 0.0,
        "valid": True,
    }
    quality = _build_quality_report(loaded, taxonomy, grouping, processed, pairs, cfg)
    quality["annotation_rejections"] = dict(annotation_rejections)
    quality["counts"]["annotation_rejections"] = dict(annotation_rejections)
    quality["path_rejections"] = dict(path_rejections)
    quality["pair_validation"] = validation
    quality["config"] = cfg
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "dataset": loaded["dataset"],
        "dataset_version": loaded.get("version"),
        "source_format": loaded["format"],
        "source_input": str(input_path),
        "pair_schema": PAIR_SCHEMA,
        "units": "px",
        "coordinate_system": COORDINATE_SYSTEM,
        "normal_convention": NORMAL_CONVENTION,
        "taxonomy": _public_taxonomy(taxonomy),
        "split_strategy": grouping,
        "quality_report": {
            "schema": quality["schema"],
            "counts": quality["counts"],
            "overlap": quality["overlap"],
            "rejection_reasons": quality["rejection_reasons"],
            "annotation_rejections": quality["annotation_rejections"],
            "path_rejections": quality["path_rejections"],
        },
        "samples": processed,
    }
    result = {
        "manifest": manifest,
        "quality_report": quality,
        "pairs": pairs,
        "pair_validation": validation,
        "config": cfg,
    }
    if output_dir is not None:
        out = Path(output_dir)
        out.mkdir(parents=True, exist_ok=True)
        _write_jsonl(out / "pairs.jsonl", pairs)
        _write_json(
            out / "pairs.json",
            {
                "schema": PAIR_SCHEMA,
                "units": "px",
                "coordinate_system": COORDINATE_SYSTEM,
                "normal_convention": NORMAL_CONVENTION,
                "pairs": pairs,
            },
        )
        _write_json(out / "dataset_manifest.json", manifest)
        _write_json(out / "quality_report.json", quality)
        (out / "quality_report.md").write_text(
            quality_report_markdown(quality, cfg), encoding="utf-8"
        )
        export_info = _export_masks_and_overlays(loaded, processed, pairs, out, cfg)
        result["outputs"] = {"output_dir": str(out), **export_info}
    return result


def read_pairs(path: str | Path) -> list[dict[str, Any]]:
    """Read pairs from JSONL or JSON (list or {"pairs": [...]}) like shape.py."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("pairs")
    if not isinstance(data, list):
        raise ValueError("pairs JSON must be a list or {'pairs': [...]}")
    return data


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_id_list(text: str | None) -> list[str] | None:
    if not text:
        return None
    return [part.strip() for part in text.split(",") if part.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare", help="prepare pairs, manifest and quality report")
    prep.add_argument("--dataset", required=True, help="official dataset name, e.g. dacl10k / tack_tunnel_data")
    prep.add_argument("--input", required=True, help="annotation JSON/dir, YOLO data.yaml, or mask input dir")
    prep.add_argument("--format", default="auto", choices=["auto", "coco", "index_mask", "yolo"])
    prep.add_argument("--images", help="image directory (COCO root or mask-format images)")
    prep.add_argument("--masks", help="mask directory for indexed PNG mask format")
    prep.add_argument("--label-map", help="explicit JSON label-id mapping for indexed PNG mask format")
    prep.add_argument("--taxonomy", help="explicit source taxonomy JSON (raw IDs/names/kinds/crack mapping)")
    prep.add_argument("--version", help="official dataset version string")
    prep.add_argument("--splits", help="JSON image_id -> split map (or index-mask splits)")
    prep.add_argument("--groups", help="JSON image_id -> group map")
    prep.add_argument("--crack-label-ids", help="comma separated explicit raw label IDs for cracks")
    prep.add_argument("--crack-label-names", help="comma separated explicit raw label names for cracks")
    prep.add_argument("--region-label-ids", help="comma separated explicit region/appearance-only raw label IDs")
    prep.add_argument("--class-names", help="comma separated YOLO class names (alternative to data.yaml names)")
    prep.add_argument("--default-split", help="fallback split only when explicitly provided")
    prep.add_argument("--output", required=True, help="output directory")
    prep.add_argument("--overlay-limit", type=int, default=20)
    prep.add_argument("--export-masks", action="store_true")
    prep.add_argument("--variants", default="smooth,grid")
    prep.add_argument("--fine-step-px", type=float, default=DEFAULT_CONFIG["fine_step_px"])
    prep.add_argument("--coarse-step-px", type=float, default=DEFAULT_CONFIG["coarse_step_px"])
    prep.add_argument("--grid-step-px", type=float, default=DEFAULT_CONFIG["grid_step_px"])
    prep.add_argument("--sample-step-px", type=float, default=DEFAULT_CONFIG["sample_step_px"])
    args = parser.parse_args(argv)
    if args.command == "prepare":
        config = {
            "fine_step_px": args.fine_step_px,
            "coarse_step_px": args.coarse_step_px,
            "grid_step_px": args.grid_step_px,
            "sample_step_px": args.sample_step_px,
            "overlay_limit": args.overlay_limit,
            "export_masks": args.export_masks,
            "variants": [v.strip() for v in args.variants.split(",") if v.strip()],
        }
        result = prepare_dataset(
            dataset=args.dataset,
            input_path=args.input,
            config=config,
            output_dir=args.output,
            fmt=args.format,
            images_root=args.images,
            masks_dir=args.masks,
            label_map_path=args.label_map,
            version=args.version,
            split_map=args.splits,
            group_map=args.groups,
            taxonomy_path=args.taxonomy,
            crack_label_ids=_parse_id_list(args.crack_label_ids),
            crack_label_names=_parse_id_list(args.crack_label_names),
            region_label_ids=_parse_id_list(args.region_label_ids),
            class_names=_parse_id_list(args.class_names),
            default_split=args.default_split,
        )
        summary = {
            "pairs": len(result["pairs"]),
            "images": result["quality_report"]["counts"]["images_total"],
            "line_supervision_images": result["quality_report"]["counts"]["images_line_supervision"],
            "region_reference_images": result["quality_report"]["counts"]["images_region_reference"],
            "output": result.get("outputs", {}).get("output_dir"),
            "pair_validation": result["pair_validation"],
        }
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
