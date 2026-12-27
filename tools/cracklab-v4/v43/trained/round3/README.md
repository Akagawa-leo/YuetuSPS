# Round 3: per-class local pattern renderers on TTD (actual training)

Each model is trained independently for one official class key `(dataset, raw class id)` using lightweight conditional U-Net from scratch (no external base weights, no class merging). Training input uses the class width mask as localized control; target is the real photograph restricted to that official class mask. Exact physical current opening alpha is kept authoritative at render time: the learned model only provides RGB/appearance under the physical support and must pass mask/color guards.

| class key | official patches train/val/test (images) | epochs / GPU time | test mask IoU | test local acceptance | test RGB L1 | decision |
|---|---:|---:|---:|---:|---:|---|
| `tack_tunnel_data:40` Crack | 2047/584/307 (515/147/78) | 20 / ~113 s | 0.9997 | 1.000 | 0.100 | approved by technical threshold |
| `tack_tunnel_data:160` Water | 127/64/24 (33/16/6) | 25 / ~25 s | 0.9873 | 1.000 | 0.061 | approved but very small split |
| `tack_tunnel_data:200` Leaching | 91/20/24 (25/5/6) | 25 / ~18 s | 0.9221 | 1.000 | 0.185 | **not approved** (RGB L1 > 0.12) |

All training on NVIDIA GeForce RTX 4080 SUPER 32 GB, torch 2.5.1+cu124, seed 43, output checkpoints `renderer.npz` + `renderer.json` (weights path relative in local copies) + `train_report.json`.

## Important limitations

- **Not a realism benchmark**: mask IoU is high partly because width control comes from the same class mask in training; the loader is a lightweight baseline, color L1 ≈0.10 for Crack still means visible color error. No blind visual realism review has been done. Only approved by technical mask/coverage/color guards; do not claim photo-real output.
- The `alpha` in final output tiles is forced to physical width control; learned renderer cannot thicken or change physical opening. On the real V4 physical manifest preview, all 6 nonzero-crack tiles were accepted by the Crack model with zero fallback; `preview-physical-manifest/` contains the bundle and `physical-wall-preview*.png` visual previews (alpha ×8 version for visibility).
- TTD official split CSV covers only 1,515 of 3,774 images; Water/Leaching official split has only 6 test images, no reliable generalization claim. Remaining 2,259 tiles have no official split and were not added to training.
- dacl10k 19 classes were not trained: official S3 returns `AllAccessDisabled`, GigaMove old links 404, Voxel51 HF mirror carries license mismatch and was not used. `algorithm/renderer_data.py` includes LabelMe per-class polygon conversion and patch discovery for future official download.
- TTD full data (all 3,774 valid images + masks) was downloaded and validated on GPU `/root/data/TTD`; it is not committed into git.
