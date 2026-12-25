# V4.3 Data Quality Report — tack_tunnel_data

- Source format: `indexed_png_mask`
- Dataset version: `official-hf-main`
- Taxonomy mapping verified: True
- Crack mapping verified: True
- Split source: `official` (official preserved: True; official group overlap allowed: True; overlapping groups: 133)
- Images total: 758, usable: 758
- Region appearance-reference images: 70
- Line-supervision images: 677
- Skeleton paths extracted: 3582
- Pairs emitted: 6906 {'smooth': 3452, 'grid': 3454}

## Overlap with other annotated damage

- Crack pixels (pooled): 1481020
- Crack / other-damage overlap pixels: 0
- Pooled overlap ratio: 0.0000
- Multi-label damage pixel ratio: 0.0000
- Images with overlap: 0

## Splits

| split | images | groups | paths | pairs |
|---|---|---|---|---|
| train | 529 | 268 | 2518 | 4866 |
| val | 151 | 121 | 658 | 1266 |
| test | 78 | 71 | 406 | 774 |

## Rejection reasons

- sample rejections: {}
- reasons: {'crack_mask_too_small_or_removed_by_overlap': 5, 'region_or_wide_mask_appearance_reference_only': 70, 'path_too_short': 5, 'coarse_path_too_short': 1}

## Raw label inventory

| raw id | raw name | kind | crack | region |
|---|---|---|---|---|
| 40 | Crack | damage | True | False |
| 160 | Water | damage | False | False |
| 200 | Leaching | damage | False | False |

## Caveats

- Widths and offsets are pixel units only; no physical mm scale or crack opening is inferred from annotation width.
- Region-like / alligator masks are kept as appearance references, not per-line supervision.
- Absent raw labels are unknown, not confirmed negative.
- Official splits and raw labels are preserved; grouped split fallback is reported and never splits a group.
- When no official split exists, supply explicit tunnel/section group metadata; filename grouping is only a leakage-safe heuristic.
- No model is trained here; this report describes data preparation only and must be checked on official data before claims.
