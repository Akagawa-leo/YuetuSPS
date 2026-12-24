"""Synthetic-fixture tests for tools/cracklab-v4/v43/dataset.py.

Every fixture here is clearly SYNTHETIC_* test data created in tmp_path. None
of these numbers are real dacl10k / TACK Tunnel Data statistics, and nothing
is downloaded. The tests verify format verification, explicit label mapping,
preservation of raw taxonomy/split/group/overlap, skeleton extraction and the
pair interface consumed by shape.py / train_shape.py.
"""

from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

import sys

MODULE_DIR = Path(__file__).resolve().parent.parent
if str(MODULE_DIR) not in sys.path:
    sys.path.insert(0, str(MODULE_DIR))

import dataset as D  # noqa: E402


# ---------------------------------------------------------------------------
# synthetic fixtures
# ---------------------------------------------------------------------------


def _save_synthetic_image(path: Path, size=(96, 96), line=None, width=2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", size, (190, 190, 190))
    draw = ImageDraw.Draw(image)
    if line is not None:
        draw.line(line, fill=(25, 25, 25), width=width)
    image.save(path)


def _synthetic_taxonomy(tmp_path: Path) -> Path:
    taxonomy = {
        "dataset": "SYNTHETIC_dacl10k_like",
        "version": "SYNTHETIC_v0",
        "source": "clearly labeled synthetic fixture for unit tests",
        "expected_counts": {"damage": 3, "component": 1},
        "crack_label_ids": [101],
        "region_label_ids": [102],
        "labels": [
            {"id": 101, "name": "SYNTHETIC_RAW_CRACK", "kind": "damage", "supercategory": "damage"},
            {"id": 102, "name": "SYNTHETIC_RAW_REGION_CRACK", "kind": "damage", "supercategory": "damage"},
            {"id": 205, "name": "SYNTHETIC_RAW_SPALLING", "kind": "damage", "supercategory": "damage"},
            {"id": 301, "name": "SYNTHETIC_RAW_COMPONENT_CONCRETE", "kind": "component", "supercategory": "component"},
        ],
    }
    path = tmp_path / "SYNTHETIC_taxonomy.json"
    path.write_text(json.dumps(taxonomy), encoding="utf-8")
    return path


def _poly_rect(x0, y0, x1, y1):
    return [x0, y0, x1, y0, x1, y1, x0, y1]


def _thin_polyline_polygons(points, half_width=1.0):
    """Thin polygon ribbons around synthetic centerline segments (pixel units)."""
    polygons = []
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        if length <= 1e-9:
            continue
        nx, ny = -dy / length * half_width, dx / length * half_width
        polygons.append(
            [
                x0 + nx,
                y0 + ny,
                x1 + nx,
                y1 + ny,
                x1 - nx,
                y1 - ny,
                x0 - nx,
                y0 - ny,
            ]
        )
    return polygons


def _synthetic_coco_fixture(tmp_path: Path):
    """Create a small synthetic COCO-style polygon dataset (not real data)."""
    root = tmp_path / "SYNTHETIC_coco"
    images_dir = root / "images"
    image_specs = [
        # image_id, file, split, group metadata, crack line, region blob, spall rect
        (1001, "SYNTHETIC_T01_frame001.png", "train", "SYNTHETIC_T01", [(12, 40), (80, 40)], None, (55, 33, 72, 47)),
        (1002, "SYNTHETIC_T01_frame002.png", "train", "SYNTHETIC_T01", [(10, 52), (20, 52), (30, 60), (50, 60)], None, None),
        (1003, "SYNTHETIC_T02_frame001.png", "validation", "SYNTHETIC_T02", [(15, 25), (70, 42)], None, None),
        (1004, "SYNTHETIC_T03_frame001.png", "test", "SYNTHETIC_T03", None, (20, 20, 70, 70), None),
        (1005, "SYNTHETIC_T04_frame001.png", "train", "SYNTHETIC_T04", None, None, (10, 10, 40, 30)),
    ]
    coco_images, coco_annotations = [], []
    ann_id = 1
    for image_id, file_name, split, group, crack_line, region_blob, spall_rect in image_specs:
        image_path = images_dir / file_name
        _save_synthetic_image(image_path, line=crack_line, width=2 if crack_line else 1)
        coco_images.append(
            {
                "id": image_id,
                "file_name": file_name,
                "width": 96,
                "height": 96,
                "split": split,
                "tunnel_id": group,
                "synthetic_fixture": True,
            }
        )
        if crack_line:
            # Thin polygon ribbons around the synthetic crack polyline (pixel-width, not mm).
            segs = _thin_polyline_polygons(crack_line, half_width=1.0)
            coco_annotations.append(
                {
                    "id": ann_id,
                    "image_id": image_id,
                    "category_id": 101,
                    "segmentation": segs,
                    "iscrowd": 0,
                }
            )
            ann_id += 1
        if region_blob:
            coco_annotations.append(
                {
                    "id": ann_id,
                    "image_id": image_id,
                    "category_id": 102,
                    "segmentation": [_poly_rect(*region_blob)],
                    "iscrowd": 0,
                }
            )
            ann_id += 1
        if spall_rect:
            coco_annotations.append(
                {
                    "id": ann_id,
                    "image_id": image_id,
                    "category_id": 205,
                    "segmentation": [_poly_rect(*spall_rect)],
                    "iscrowd": 0,
                }
            )
            ann_id += 1
    coco = {
        "info": {"description": "SYNTHETIC fixture — not dacl10k or TTD"},
        "images": coco_images,
        "annotations": coco_annotations,
        "categories": [
            {"id": 101, "name": "SYNTHETIC_RAW_CRACK", "supercategory": "damage"},
            {"id": 102, "name": "SYNTHETIC_RAW_REGION_CRACK", "supercategory": "damage"},
            {"id": 205, "name": "SYNTHETIC_RAW_SPALLING", "supercategory": "damage"},
            {"id": 301, "name": "SYNTHETIC_RAW_COMPONENT_CONCRETE", "supercategory": "component"},
        ],
    }
    ann_path = root / "SYNTHETIC_train_val_test.json"
    ann_path.write_text(json.dumps(coco), encoding="utf-8")
    return root, ann_path, coco


# ---------------------------------------------------------------------------
# taxonomy / format verification
# ---------------------------------------------------------------------------


def test_taxonomy_verification_and_raw_preservation(tmp_path):
    taxonomy_path = _synthetic_taxonomy(tmp_path)
    tax = D.load_taxonomy(taxonomy_path)
    assert [entry["id"] for entry in tax["labels"]] == [101, 102, 205, 301]
    assert tax["labels"][0]["name"] == "SYNTHETIC_RAW_CRACK"

    bad_counts = json.loads(taxonomy_path.read_text())
    bad_counts["expected_counts"] = {"damage": 13, "component": 6}
    bad_path = tmp_path / "bad_counts.json"
    bad_path.write_text(json.dumps(bad_counts))
    with pytest.raises(D.DatasetFormatError):
        D.load_taxonomy(bad_path)

    bad_kind = json.loads(taxonomy_path.read_text())
    bad_kind["labels"][0]["kind"] = "texture_class"
    bad_kind_path = tmp_path / "bad_kind.json"
    bad_kind_path.write_text(json.dumps(bad_kind))
    with pytest.raises(D.DatasetFormatError):
        D.load_taxonomy(bad_kind_path)


def test_source_taxonomy_mismatch_rejected(tmp_path):
    source = [
        {"id": 101, "name": "SYNTHETIC_RAW_CRACK", "supercategory": "damage"},
        {"id": 205, "name": "SYNTHETIC_RENAMED_SPALL", "supercategory": "damage"},
        {"id": 301, "name": "SYNTHETIC_RAW_COMPONENT_CONCRETE", "supercategory": "component"},
    ]
    taxonomy_path = _synthetic_taxonomy(tmp_path)
    with pytest.raises(D.DatasetFormatError, match="name"):
        D.resolve_taxonomy(source, taxonomy_path=taxonomy_path)


def test_malformed_coco_and_bbox_only_and_rle_rejections(tmp_path):
    bad_json = tmp_path / "bad.json"
    bad_json.write_text(json.dumps({"images": [], "annotations": []}))
    with pytest.raises(D.DatasetFormatError):
        D.load_coco(bad_json, "SYNTHETIC")

    image_path = tmp_path / "images" / "SYNTHETIC_T01_0001.png"
    _save_synthetic_image(image_path)
    coco = {
        "images": [{"id": 1, "file_name": image_path.name, "width": 96, "height": 96}],
        "annotations": [
            {"id": 1, "image_id": 1, "category_id": 101, "segmentation": [_poly_rect(10, 10, 20, 12)]},
            {"id": 2, "image_id": 1, "category_id": 101, "segmentation": {"counts": [1, 2], "size": [96, 96]}},
            {"id": 3, "image_id": 1, "category_id": 205, "bbox": [5, 5, 2, 2]},
        ],
        "categories": [
            {"id": 101, "name": "SYNTHETIC_RAW_CRACK", "supercategory": "damage"},
            {"id": 205, "name": "SYNTHETIC_RAW_SPALLING", "supercategory": "damage"},
        ],
    }
    ann_path = tmp_path / "coco.json"
    ann_path.write_text(json.dumps(coco))
    loaded = D.load_coco(ann_path, "SYNTHETIC", images_root=tmp_path)
    reasons = [item["reason"] for item in loaded["annotation_rejections"]]
    assert "rle_segmentation_unsupported" in reasons
    assert "bbox_only_no_mask" in reasons
    sample = loaded["samples"][0]
    assert sample["annotations"][1]["rejected_reason"] == "rle_segmentation_unsupported"


# ---------------------------------------------------------------------------
# skeletonization and path tracing
# ---------------------------------------------------------------------------


def test_thin_mask_horizontal_line_and_endpoints():
    mask = np.zeros((40, 60), dtype=bool)
    mask[20, 5:55] = True
    skeleton = D.thin_mask(mask)
    assert int(skeleton.sum()) == 50
    paths = D.trace_skeleton_paths(skeleton)
    assert len(paths) == 1
    path = paths[0]
    assert path["closed"] is False
    assert path["xy"][0] == [5.0, 20.0]
    assert path["xy"][-1] == [54.0, 20.0]
    assert len(path["xy"]) == 50


def test_skeleton_t_junction_keeps_shared_junction_anchor():
    mask = np.zeros((50, 50), dtype=bool)
    mask[10:40, 25] = True
    mask[25, 25:45] = True
    paths = D.trace_skeleton_paths(D.thin_mask(mask))
    assert len(paths) == 3
    junctions = [p["junction_nodes"] for p in paths]
    shared = set(junctions[0]).intersection(*junctions[1:])
    assert shared == {"px:25:25"}
    # Paths are split at the junction, not merged into a single connected line.
    # Skeleton has 30 + 20 - 1 = 49 pixels; shared junction counted once per branch.
    total_pixels = sum(len(p["xy"]) for p in paths)
    assert total_pixels == 49 + 2


def test_skeleton_closed_loop_flagged_closed():
    yy, xx = np.ogrid[:60, :60]
    ring = ((yy - 30) ** 2 + (xx - 30) ** 2 <= 16**2) & ((yy - 30) ** 2 + (xx - 30) ** 2 >= 10**2)
    paths = D.trace_skeleton_paths(D.thin_mask(ring))
    assert len(paths) == 1
    assert paths[0]["closed"] is True
    assert paths[0]["start_node"] == paths[0]["end_node"]


# ---------------------------------------------------------------------------
# pairs / coarse-fine alignment
# ---------------------------------------------------------------------------


def _wiggly_path():
    xs = np.arange(5, 95)
    ys = 40 + 6 * np.sin((xs - 5) / 8.0)
    return [[float(x), float(round(y))] for x, y in zip(xs, ys)]


def test_pairs_smooth_and_grid_reconstruction_and_purity():
    path_xy = _wiggly_path()
    pairs = D.build_pairs_for_path(path_xy, closed=False, config={"variants": ["smooth", "grid"]})
    accepted = [p for p in pairs if p["ok"]]
    assert {p["variant"] for p in accepted} == {"smooth", "grid"}
    rows = []
    for item in accepted:
        assert item["closed"] is False
        assert item["offsets"][0] == 0.0 and item["offsets"][-1] == 0.0
        assert abs(item["offsets"][0]) < 1e-9 and abs(item["offsets"][-1]) < 1e-9
        # True wiggle must produce non-zero signed offsets for both variants.
        assert max(abs(v) for v in item["offsets"]) > 0.2
        assert item["fine_arclength_px"][0] == 0.0
        assert all(b >= a - 1e-6 for a, b in zip(item["fine_arclength_px"], item["fine_arclength_px"][1:]))
        rows.append(
            {
                "schema": D.PAIR_SCHEMA,
                "dataset": "SYNTHETIC_dacl10k_like",
                "image_id": "SYNTHETIC_img",
                "group": "SYNTHETIC_group",
                "split": "train",
                "closed": item["closed"],
                "units": "px",
                "coarse_xy": item["coarse_xy"],
                "fine_xy": item["fine_xy"],
                "offsets": item["offsets"],
                "scale_px": item["scale_px"],
                "fine_arclength_px": item["fine_arclength_px"],
            }
        )
    summary = D.validate_pairs(rows)
    assert summary["valid"] and summary["pair_count"] == 2
    assert summary["max_reconstruction_error"] < 1e-9
    # coarse sampling scale is near pair sample step (pixel units)
    for row in rows:
        assert 1.0 <= row["scale_px"] <= 3.0


def test_offset_sign_is_left_normal_and_exact():
    coarse = [[float(x), 10.0] for x in range(0, 41, 2)]
    # Fine line shifted downward (+y) by 3 px; left normal of +x tangent is (0, 1).
    fine_curve = [[float(x), 13.0] for x in range(0, 41, 1)]
    result = D.align_coarse_to_fine(coarse, fine_curve, closed=False, max_offset_px=10.0, ambiguity_px=0.5)
    assert result["ok"]
    assert result["offsets"][0] == 0.0 and result["offsets"][-1] == 0.0
    assert all(abs(offset - 3.0) < 1e-9 for offset in result["offsets"][1:-1])


def test_pair_validation_rejects_wrong_sign_and_split_leakage():
    coarse = [[0.0, 0.0], [2.0, 0.0], [4.0, 0.0]]
    fine = [[0.0, 0.0], [2.0, 2.0], [4.0, 0.0]]
    offsets = [0.0, -2.0, 0.0]  # wrong sign: left normal is +y
    row = {
        "dataset": "SYNTHETIC",
        "image_id": "SYNTHETIC_1",
        "group": "SYNTHETIC_G",
        "split": "train",
        "closed": False,
        "units": "px",
        "coarse_xy": coarse,
        "fine_xy": fine,
        "offsets": offsets,
    }
    with pytest.raises(ValueError, match="reconstruction"):
        D.validate_pairs([row])
    good = {**row, "offsets": [0.0, 2.0, 0.0]}
    assert D.validate_pairs([good])["valid"]
    leak = {**good, "split": "val"}
    with pytest.raises(ValueError, match="leakage"):
        D.validate_pairs([good, leak])


def test_sharp_bend_rejected_and_closed_pair_valid():
    hairpin = [[5.0, 5.0], [45.0, 5.0], [45.0, 7.0], [5.0, 7.0]]
    results = D.build_pairs_for_path(hairpin, closed=False, config={"variants": ["grid"], "max_turn_deg": 60})
    assert all(not item["ok"] for item in results)
    assert any(item["reason"] == "sharp_bend_rejected" for item in results)

    yy, xx = np.ogrid[:60, :60]
    ring = ((yy - 30) ** 2 + (xx - 30) ** 2 <= 16**2) & ((yy - 30) ** 2 + (xx - 30) ** 2 >= 10**2)
    path = D.trace_skeleton_paths(D.thin_mask(ring))[0]
    pairs = D.build_pairs_for_path(path["xy"], closed=True, config={"variants": ["smooth"]})
    accepted = [p for p in pairs if p["ok"]]
    assert len(accepted) == 1
    item = accepted[0]
    assert item["coarse_xy"][0] == item["coarse_xy"][-1]
    assert item["fine_xy"][0] == item["fine_xy"][-1]
    row = {
        "dataset": "SYNTHETIC",
        "image_id": "SYNTHETIC_ring",
        "group": "SYNTHETIC_G",
        "split": "test",
        "closed": True,
        "units": "px",
        "coarse_xy": item["coarse_xy"],
        "fine_xy": item["fine_xy"],
        "offsets": item["offsets"],
    }
    assert D.validate_pairs([row])["closed_pairs"] == 1


# ---------------------------------------------------------------------------
# end-to-end COCO preparation
# ---------------------------------------------------------------------------


def test_prepare_coco_end_to_end_and_outputs(tmp_path):
    root, ann_path, coco = _synthetic_coco_fixture(tmp_path)
    taxonomy_path = _synthetic_taxonomy(tmp_path)
    out = tmp_path / "out_coco"
    result = D.prepare_dataset(
        dataset="SYNTHETIC_dacl10k_like",
        input_path=ann_path,
        images_root=root / "images",
        taxonomy_path=taxonomy_path,
        output_dir=out,
        config={"variants": ["smooth", "grid"], "export_masks": True, "overlay_limit": 10},
    )
    # Raw taxonomy / labels / IDs preserved verbatim.
    manifest = json.loads((out / "dataset_manifest.json").read_text())
    raw_names = {item["id"]: item["name"] for item in manifest["taxonomy"]["labels"]}
    assert raw_names == {
        101: "SYNTHETIC_RAW_CRACK",
        102: "SYNTHETIC_RAW_REGION_CRACK",
        205: "SYNTHETIC_RAW_SPALLING",
        301: "SYNTHETIC_RAW_COMPONENT_CONCRETE",
    }
    raw_ids = {sample["raw_image_id"] for sample in manifest["samples"]}
    assert raw_ids == {1001, 1002, 1003, 1004, 1005}

    quality = json.loads((out / "quality_report.json").read_text())
    assert quality["split_strategy"]["official_splits_preserved"] is True
    # Official split values kept (validation normalized to val, raw source kept).
    samples_by_raw = {sample["raw_image_id"]: sample for sample in quality["samples"]}
    assert samples_by_raw[1003]["split"] == "val"
    assert samples_by_raw[1003]["source_split"] == "validation"
    assert samples_by_raw[1001]["group"] == "SYNTHETIC_T01"
    # Multi-label overlap preserved for image 1001 (crack + spalling).
    overlap_1001 = samples_by_raw[1001]["overlap"]
    assert overlap_1001["crack_other_damage_overlap_pixels"] > 0
    assert overlap_1001["crack_other_damage_overlap_ratio"] > 0
    assert samples_by_raw[1001]["line_mask_overlap_removed_pixels"] > 0
    assert samples_by_raw[1001]["labels_present"] == ["101", "205"]
    # Unannotated labels are unknown, not negative.
    assert samples_by_raw[1001]["label_absence_policy"] == "unknown_not_negative"
    assert 102 in samples_by_raw[1001]["unknown_label_ids"]

    # Region / alligator-like mask kept as appearance reference only.
    assert samples_by_raw[1004]["region_reference"] is True
    assert samples_by_raw[1004]["line_supervision"] is False
    assert samples_by_raw[1004]["rejection_reason"] == "region_or_wide_mask_appearance_reference_only"
    # No-crack image preserved but not used for line supervision.
    assert samples_by_raw[1005]["rejection_reason"] == "no_crack_label_mask"

    # Pairs are valid, open/closed flags and pixel units present.
    rows = D.read_pairs(out / "pairs.jsonl")
    assert rows and len(rows) == quality["counts"]["pairs_emitted"] > 0
    assert all(row["units"] == "px" and row["closed"] is False for row in rows)
    assert all(row["dataset"] == "SYNTHETIC_dacl10k_like" for row in rows)
    assert {row["split"] for row in rows} == {"train", "val"}
    assert D.validate_pairs(rows)["valid"]
    # JSON copy matches JSONL.
    from_json = D.read_pairs(out / "pairs.json")
    assert from_json == rows
    # Overlay + raw mask exports exist for the synthetic fixture.
    assert (out / "quality_report.md").is_file()
    assert any((out / "overlays").glob("*.png"))
    assert any((out / "masks").rglob("label_101.png"))


def test_shape_partition_accepts_exported_pairs(tmp_path):
    root, ann_path, _ = _synthetic_coco_fixture(tmp_path)
    taxonomy_path = _synthetic_taxonomy(tmp_path)
    out = tmp_path / "out_pairs"
    D.prepare_dataset(
        dataset="SYNTHETIC_dacl10k_like",
        input_path=ann_path,
        images_root=root / "images",
        taxonomy_path=taxonomy_path,
        output_dir=out,
    )
    rows = D.read_pairs(out / "pairs.jsonl")
    assert rows
    # Contract check against shape.py's reader (no torch import needed).
    shape_path = MODULE_DIR / "shape.py"
    spec = importlib.util.spec_from_file_location("v43_shape_contract", shape_path)
    shape = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shape)
    splits = shape.partition(shape.read_pairs(out / "pairs.jsonl"))
    assert splits["train"] and splits["val"]
    features, target = splits["train"][0]
    assert len(features) == len(target) == len(rows[0]["coarse_xy"])
    assert all(len(feat) == 5 for feat in features)


def test_missing_crack_mapping_does_not_invent_labels(tmp_path):
    root, ann_path, _ = _synthetic_coco_fixture(tmp_path)
    result = D.prepare_dataset(
        dataset="SYNTHETIC_dacl10k_like",
        input_path=ann_path,
        images_root=root / "images",
        # no taxonomy and no explicit crack ids
    )
    assert result["pairs"] == []
    quality = result["quality_report"]
    assert quality["taxonomy"]["mapping_verified"] is False
    assert quality["taxonomy"]["crack_mapping_verified"] is False
    assert quality["rejection_reasons"].get("crack_label_mapping_missing", 0) == 5
    # Raw labels still preserved from source metadata.
    assert {item["raw_label_id"] for item in quality["taxonomy"]["raw_label_inventory"]} == {101, 102, 205, 301}

    # Explicit CLI mapping works without a taxonomy file.
    result2 = D.prepare_dataset(
        dataset="SYNTHETIC_dacl10k_like",
        input_path=ann_path,
        images_root=root / "images",
        crack_label_ids=[101],
        region_label_ids=[102],
    )
    assert len(result2["pairs"]) > 0
    assert result2["quality_report"]["taxonomy"]["crack_mapping_verified"] is False  # mapping verified flag is taxonomy-level


def test_official_split_leakage_is_rejected(tmp_path):
    root, ann_path, coco = _synthetic_coco_fixture(tmp_path)
    leaky = json.loads(ann_path.read_text())
    # Put frame 2 of the same tunnel group into validation (adjacent frames must not cross splits).
    for image in leaky["images"]:
        if image["id"] == 1002:
            image["split"] = "validation"
    leak_path = root / "leaky.json"
    leak_path.write_text(json.dumps(leaky))
    taxonomy_path = _synthetic_taxonomy(tmp_path)
    with pytest.raises(D.DataLeakageError):
        D.prepare_dataset(
            dataset="SYNTHETIC_dacl10k_like",
            input_path=leak_path,
            images_root=root / "images",
            taxonomy_path=taxonomy_path,
        )


def test_grouped_split_when_no_official_split(tmp_path):
    root, ann_path, coco = _synthetic_coco_fixture(tmp_path)
    grouped = json.loads(ann_path.read_text())
    for image in grouped["images"]:
        image.pop("split", None)
        image["tunnel_id"] = image["file_name"].split("_frame")[0]
    grouped_path = root / "grouped.json"
    grouped_path.write_text(json.dumps(grouped))
    taxonomy_path = _synthetic_taxonomy(tmp_path)
    result = D.prepare_dataset(
        dataset="SYNTHETIC_dacl10k_like",
        input_path=grouped_path,
        images_root=root / "images",
        taxonomy_path=taxonomy_path,
        config={"variants": ["grid"]},
    )
    quality = result["quality_report"]
    assert quality["split_strategy"]["split_source"] == "grouped_group_hash"
    assert quality["split_strategy"]["official_splits_preserved"] is False
    group_splits = {}
    for sample in quality["samples"]:
        group_splits.setdefault(sample["group"], set()).add(sample["split"])
    assert all(len(splits) == 1 for splits in group_splits.values())
    assert group_splits["SYNTHETIC_T01"] == {"train"}
    # Deterministic for same seed.
    result2 = D.prepare_dataset(
        dataset="SYNTHETIC_dacl10k_like",
        input_path=grouped_path,
        images_root=root / "images",
        taxonomy_path=taxonomy_path,
        config={"variants": ["grid"]},
    )
    assert [row["split"] for row in result["pairs"]] == [row["split"] for row in result2["pairs"]]


# ---------------------------------------------------------------------------
# index mask + YOLO official-format loaders
# ---------------------------------------------------------------------------


def test_index_mask_format_with_explicit_mapping(tmp_path):
    images = tmp_path / "images_idx"
    masks = tmp_path / "masks_idx"
    images.mkdir()
    masks.mkdir()
    for i in range(2):
        img = Image.new("RGB", (64, 64), (180, 180, 180))
        img.save(images / f"SYNTHETIC_T0{i+1}_frame001.png")
        mask = np.zeros((64, 64), dtype=np.uint8)
        mask[30, 10:55] = 7
        if i == 0:
            mask[25:35, 45:50] = 9  # overlapping spalling label
        Image.fromarray(mask, mode="L").save(masks / f"SYNTHETIC_T0{i+1}_frame001.png")
    label_map = {
        "labels": [
            {"id": 7, "name": "SYNTHETIC_IDX_CRACK", "kind": "damage"},
            {"id": 9, "name": "SYNTHETIC_IDX_SPALL", "kind": "damage"},
        ]
    }
    label_map_path = tmp_path / "SYNTHETIC_label_map.json"
    label_map_path.write_text(json.dumps(label_map))
    splits_path = tmp_path / "SYNTHETIC_splits.json"
    splits_path.write_text(json.dumps({"SYNTHETIC_T01_frame001": "train", "SYNTHETIC_T02_frame001": "validation"}))
    groups_path = tmp_path / "SYNTHETIC_groups.json"
    groups_path.write_text(json.dumps({"SYNTHETIC_T01_frame001": "SYNTHETIC_G1", "SYNTHETIC_T02_frame001": "SYNTHETIC_G2"}))
    out = tmp_path / "out_idx"
    result = D.prepare_dataset(
        dataset="SYNTHETIC_tack_tunnel_like",
        input_path=str(masks),
        fmt="index_mask",
        images_root=images,
        masks_dir=masks,
        label_map_path=label_map_path,
        split_map=splits_path,
        group_map=groups_path,
        crack_label_ids=[7],
        output_dir=out,
        config={"export_masks": True},
    )
    assert result["pairs"]
    assert result["pair_validation"]["valid"]
    quality = result["quality_report"]
    assert quality["taxonomy"]["raw_label_inventory"][0]["raw_label_id"] == 7
    assert quality["taxonomy"]["raw_label_inventory"][0]["raw_label_name"] == "SYNTHETIC_IDX_CRACK"
    first = next(sample for sample in quality["samples"] if sample["group"] == "SYNTHETIC_G1")
    # Single-channel indexed PNG masks cannot represent pixel overlap; labels and
    # overlap counters are still reported truthfully (overlap support is tested via COCO).
    assert first["overlap"]["crack_other_damage_overlap_pixels"] == 0
    assert first["labels_present"] == ["7", "9"]
    assert first["split"] == "train"
    assert first["source_split"] == "train"
    # Raw mask files can be exported with original raw label id names.
    assert any((out / "masks").rglob("label_7.png"))

    # Unmapped mask value must fail loudly, never be guessed.
    bad_mask = np.zeros((64, 64), dtype=np.uint8)
    bad_mask[10:20, 10:20] = 99
    Image.fromarray(bad_mask, mode="L").save(masks / "SYNTHETIC_T03_frame001.png")
    Image.new("RGB", (64, 64)).save(images / "SYNTHETIC_T03_frame001.png")
    with pytest.raises(D.DatasetFormatError, match="unmapped"):
        D.prepare_dataset(
            dataset="SYNTHETIC_tack_tunnel_like",
            input_path=str(masks),
            fmt="index_mask",
            images_root=images,
            masks_dir=masks,
            label_map_path=label_map_path,
            split_map=splits_path,
            group_map=groups_path,
            crack_label_ids=[7],
        )


def test_yolo_segmentation_format_and_bbox_rejection(tmp_path):
    root = tmp_path / "SYNTHETIC_yolo"
    (root / "images" / "train").mkdir(parents=True)
    (root / "labels" / "train").mkdir(parents=True)
    (root / "images" / "val").mkdir(parents=True)
    (root / "labels" / "val").mkdir(parents=True)
    yaml_path = root / "data.yaml"
    yaml_path.write_text(
        "path: .\n"
        "train: images/train\n"
        "val: images/val\n"
        "names:\n"
        "  0: SYNTHETIC_YOLO_CRACK\n"
        "  1: SYNTHETIC_YOLO_SPALL\n"
    )
    for split, name in [("train", "SYNTHETIC_T01_frame001"), ("val", "SYNTHETIC_T02_frame001")]:
        image = Image.new("RGB", (100, 100), (200, 200, 200))
        draw = ImageDraw.Draw(image)
        draw.line([(10, 50), (90, 50)], fill=(20, 20, 20), width=2)
        image.save(root / "images" / split / f"{name}.png")
    # polygon: normalized coords enclosing the synthetic crack line (pixel coords 10..90, y 49..51)
    poly = "0.1 0.49 0.9 0.49 0.9 0.51 0.1 0.51"
    (root / "labels" / "train" / "SYNTHETIC_T01_frame001.txt").write_text(
        f"0 {poly}\n1 0.2 0.2 0.3 0.3\n", encoding="utf-8"
    )
    (root / "labels" / "val" / "SYNTHETIC_T02_frame001.txt").write_text(f"0 {poly}\n", encoding="utf-8")
    result = D.prepare_dataset(
        dataset="SYNTHETIC_tack_tunnel_like",
        input_path=yaml_path,
        fmt="yolo",
        crack_label_ids=[0],
    )
    assert result["pairs"]
    assert result["pair_validation"]["valid"]
    quality = result["quality_report"]
    assert quality["annotation_rejections"].get("bbox_only_no_mask", 0) >= 1
    assert {item["raw_label_name"] for item in quality["taxonomy"]["raw_label_inventory"]} == {
        "SYNTHETIC_YOLO_CRACK",
        "SYNTHETIC_YOLO_SPALL",
    }
    assert {row["split"] for row in result["pairs"]} == {"train", "val"}

    # Missing official names must fail rather than guess class names.
    missing_yaml = root / "missing_names.yaml"
    missing_yaml.write_text("path: .\ntrain: images/train\n")
    with pytest.raises(D.DatasetFormatError):
        D.prepare_dataset(dataset="SYNTHETIC_tack_tunnel_like", input_path=missing_yaml, fmt="yolo")


def test_wide_blob_region_detected_without_explicit_region_label(tmp_path):
    image_path = tmp_path / "images" / "SYNTHETIC_BLOB_0001.png"
    _save_synthetic_image(image_path)
    coco = {
        "images": [{"id": 1, "file_name": image_path.name, "width": 96, "height": 96, "split": "train"}],
        "annotations": [
            {
                "id": 1,
                "image_id": 1,
                "category_id": 101,
                "segmentation": [_poly_rect(20, 20, 70, 60)],
            }
        ],
        "categories": [{"id": 101, "name": "SYNTHETIC_RAW_CRACK", "supercategory": "damage"}],
    }
    ann_path = tmp_path / "blob.json"
    ann_path.write_text(json.dumps(coco))
    result = D.prepare_dataset(
        dataset="SYNTHETIC",
        input_path=ann_path,
        images_root=tmp_path / "images",
        crack_label_ids=[101],
    )
    sample = result["quality_report"]["samples"][0]
    assert sample["region_reference"] is True
    assert sample["line_supervision"] is False
    assert sample["rejection_reason"] == "region_or_wide_mask_appearance_reference_only"
    assert result["pairs"] == []


def test_quality_counts_each_rejected_annotation_once(tmp_path):
    image_path = tmp_path / "images" / "SYNTHETIC_T01_0001.png"
    _save_synthetic_image(image_path)
    coco = {
        "images": [{"id": 1, "file_name": image_path.name, "width": 96, "height": 96, "split": "train"}],
        "annotations": [
            {"id": 1, "image_id": 1, "category_id": 101, "segmentation": [_poly_rect(10, 39, 80, 41)]},
            {"id": 2, "image_id": 1, "category_id": 101, "segmentation": {"counts": [1, 2], "size": [96, 96]}},
            {"id": 3, "image_id": 1, "category_id": 205, "bbox": [5, 5, 2, 2]},
        ],
        "categories": [
            {"id": 101, "name": "SYNTHETIC_RAW_CRACK", "supercategory": "damage"},
            {"id": 205, "name": "SYNTHETIC_RAW_SPALLING", "supercategory": "damage"},
        ],
    }
    ann_path = tmp_path / "SYNTHETIC_ann.json"
    ann_path.write_text(json.dumps(coco))
    result = D.prepare_dataset(
        dataset="SYNTHETIC",
        input_path=ann_path,
        images_root=tmp_path / "images",
        crack_label_ids=[101],
    )
    assert result["quality_report"]["annotation_rejections"] == {
        "rle_segmentation_unsupported": 1,
        "bbox_only_no_mask": 1,
    }
    assert result["pairs"]


def test_group_heuristic_strips_frame_and_smoothing_suffix():
    assert D._file_stem_for_group("SYNTHETIC_T01_frame001") == "SYNTHETIC_T01"
    assert D._file_stem_for_group("SYNTHETIC_T01_frame001_smooth2") == "SYNTHETIC_T01"
    assert D._file_stem_for_group("T02_slice_014_blur3") == "T02"
    assert D._split_token_from_path(Path("SYNTHETIC_v2_validation.json")) == "validation"
    assert D._split_token_from_path(Path("annotation_blob.json")) is None


def test_nested_index_masks_infer_official_split_directories(tmp_path):
    images = tmp_path / "images_nested"
    masks = tmp_path / "masks_nested"
    for split, name in [("train", "SYNTHETIC_T01_frame001"), ("validation", "SYNTHETIC_T02_frame001")]:
        (images / split).mkdir(parents=True)
        (masks / split).mkdir(parents=True)
        Image.new("RGB", (64, 64), (180, 180, 180)).save(images / split / f"{name}.png")
        mask = np.zeros((64, 64), dtype=np.uint8)
        mask[30, 10:55] = 5
        Image.fromarray(mask, mode="L").save(masks / split / f"{name}.png")
    label_map = tmp_path / "label_map_nested.json"
    label_map.write_text(json.dumps({"labels": [{"id": 5, "name": "SYNTHETIC_INDEX_CRACK", "kind": "damage"}]}))
    result = D.prepare_dataset(
        dataset="SYNTHETIC_tack_tunnel_like",
        input_path=str(masks),
        fmt="index_mask",
        images_root=images,
        masks_dir=masks,
        label_map_path=label_map,
        crack_label_ids=[5],
    )
    assert result["pairs"]
    quality = result["quality_report"]
    assert quality["split_strategy"]["official_splits_preserved"] is True
    assert quality["split_strategy"]["split_source"] == "official"
    by_image = {sample["image_id"]: sample for sample in quality["samples"]}
    assert by_image["train/SYNTHETIC_T01_frame001"]["split"] == "train"
    assert by_image["validation/SYNTHETIC_T02_frame001"]["split"] == "val"
    assert by_image["validation/SYNTHETIC_T02_frame001"]["source_split"] == "validation"
    assert result["pair_validation"]["valid"]


def test_cli_prepare_writes_outputs(tmp_path):
    import subprocess

    root, ann_path, _ = _synthetic_coco_fixture(tmp_path)
    taxonomy_path = _synthetic_taxonomy(tmp_path)
    out = tmp_path / "cli_out"
    proc = subprocess.run(
        [
            sys.executable,
            str(MODULE_DIR / "dataset.py"),
            "prepare",
            "--dataset",
            "SYNTHETIC_dacl10k_like",
            "--input",
            str(ann_path),
            "--images",
            str(root / "images"),
            "--taxonomy",
            str(taxonomy_path),
            "--output",
            str(out),
            "--overlay-limit",
            "2",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    summary = json.loads(proc.stdout.strip().splitlines()[-1])
    assert summary["pairs"] > 0
    assert summary["pair_validation"]["valid"] is True
    assert (out / "pairs.jsonl").is_file()
    assert (out / "pairs.json").is_file()
    assert (out / "dataset_manifest.json").is_file()
    assert (out / "quality_report.md").is_file()
    manifest = json.loads((out / "dataset_manifest.json").read_text())
    sample_1001 = next(s for s in manifest["samples"] if s["raw_image_id"] == 1001)
    assert sample_1001["source_annotations"]  # raw polygon provenance preserved


def test_smoothing_variant_never_creates_cross_group_pairs(tmp_path):
    root, ann_path, _ = _synthetic_coco_fixture(tmp_path)
    grouped = json.loads(ann_path.read_text())
    for image in grouped["images"]:
        image.pop("split", None)
        image.pop("tunnel_id", None)
        image["file_name"] = image["file_name"].replace("_frame001", "_frame001_smooth2")
    # Rename actual images to match the augmented/smoothed filenames.
    for old in sorted((root / "images").glob("*.png")):
        old.rename(old.with_name(old.stem.replace("_frame001", "_frame001_smooth2") + ".png"))
    ann_path2 = root / "grouped_smooth.json"
    ann_path2.write_text(json.dumps(grouped))
    taxonomy_path = _synthetic_taxonomy(tmp_path)
    result = D.prepare_dataset(
        dataset="SYNTHETIC_dacl10k_like",
        input_path=ann_path2,
        images_root=root / "images",
        taxonomy_path=taxonomy_path,
        config={"variants": ["grid"]},
    )
    sample_1001 = next(s for s in result["quality_report"]["samples"] if s["raw_image_id"] == 1001)
    sample_1002 = next(s for s in result["quality_report"]["samples"] if s["raw_image_id"] == 1002)
    assert sample_1001["group"] == "SYNTHETIC_T01"
    assert sample_1002["group"] == "SYNTHETIC_T01"
    assert sample_1001["split"] == sample_1002["split"]
