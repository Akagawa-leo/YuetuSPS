# Model A experiment: TTD official-positive subset

Holds one actually trained experimental shape-refinement checkpoint, its evaluation and data quality report. It is **not** enabled in `display.py` or Unity by default and receives no production approval.

## Provenance and limits

- Official dataset: <https://huggingface.co/datasets/TACK-project/TACK_Tunnel_Data>, CC BY-NC 4.0. No account/token used. Official mask values 40=Crack, 160=Water, 200=Leaching were preserved.
- We trained only on 758 **positive crack** tiles selected by the official per-tunnel CSVs, staged read-only with official train/val/test labels and camera-tile groups. That is a subset, not the full TTD (3,774 image/mask pairs). Remaining negatives, water/leaching-only appearance samples were not trained in this experiment.
- 133 camera-tile groups cross official train/val/test splits. The run preserves the official split and reports this overlap, rather than pretending it is group-disjoint. Per-tunnel test numbers are not a leave-one-tunnel-out experiment.
- The model predicts pixel offsets exposed by `shape.py`; it is not a generator of wall texture. Unit conversion to physical wall mm and forbidden-zone checks remain unresolved, so the checkpoint is not wired into export.

## Results (seed 43, 30 epochs)

| Measure | Coarse baseline | Model prediction | True fine skeleton |
|---|---:|---:|---:|
| Official validation offset MAE (px) | 0.39765 | 0.36892 | — |
| Official test offset MAE (px) | 0.41521 | 0.38445 | — |
| Held-out test mean turning magnitude (deg) | 2.584 | 3.792 | 11.697 |
| Held-out test tortuosity mean | 1.0277 | 1.0331 | 1.0632 |

The pixel residual improves ~7.2% on validation and ~7.4% on test relative to coarse. However, turning magnitude and tortuosity capture very little of the true fine-skeleton wiggle; it remains much closer to the coarse baseline. **Outcome: not approved; keep physical skeleton for default export/render.** This is not a B/C/D appearance comparison, not a real-tunnel accuracy metric, and not a YOLO augmentation result.

## Files

- `model.json` — self-contained JSON feature version `relative-turn-arclength-v1`, integer/live float weights, seed 43. Trained from scratch, no external model downloads.
- `report.json` — per-epoch validation metrics, test metrics from `shape.py`.
- `eval_shape_report.json` — per-tunnel test error, turn/tortuosity distributions and caveats from `eval_shape.py`.
- `ttd-quality_report.md` — real staged data quality report (line-supervision vs region-reference, overlap, official split).
- `run_config.json` — exact subset, environment and reproductions commands.

Model weights are experimental derivative artifacts of CC BY-NC 4.0 data; keep attribution/non-commercial terms. TTD citation: see official dataset card/paper <https://arxiv.org/abs/2512.14477>.
