# dacl10k v2 — DatasetNinja conversion baseline

Source: user-provided `dacl10k-DatasetNinja.tar`, a conversion rather than the official LabelMe ZIP. Attribute the original [dacl10k benchmark](https://github.com/phiyodr/dacl10k-toolkit) and the DatasetNinja conversion. Archive license: [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/); these data and resulting experiment artifacts are for noncommercial use. No photos or packed crops should be checked into this repository.

- Verified image/annotation pairing: 6,935 train, 975 validation, 1,012 testdev and 998 testchallenge. Both test sets have empty annotation object lists; they are not input to packing, training, or evaluation.
- Checked exact JPEG SHA-256 matches: no train/validation overlap; two distinct hashes occur in both train and the combined test set. Test is unused. This does not rule out near duplicates or shared bridges.
- Preserve the official toolkit's 19-class ordering, map conversion class names explicitly, and retain overlaps as independent binary masks. Polygon holes apply to their own object. JPEGs whose stored dimensions disagree with annotation dimensions are EXIF-transposed and rechecked.
- Default patch sampling: up to 160 train and 80 validation images per class, two 128×128 crops per image; seed 43. The experimental packs contain 6,080 train and 2,766 validation patches across 19 classes. Validation selects checkpoints; it is not an independent test set. The mask is both conditioning and a supervision target, so high IoU does not establish visual realism or generalization to the physics solver's controls.

From `tools/cracklab-v4`:

```bash
python v43/algorithm/prepare_ninja_packs.py --root /tmp/dacl10k-ninja --output /tmp/dacl-packs-v2
# Transfer only the packs and scripts to the authorized GPU environment.
bash v43/algorithm/run_ninja_baselines.sh /path/to/packs /path/to/runs 10
```

Models are not approved by the batch script; no physics or Unity defaults are changed.
