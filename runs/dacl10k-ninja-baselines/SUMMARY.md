# dacl10k (DatasetNinja) 19-Class Local Pattern Renderer Baselines

- **GPU**: NVIDIA GeForce RTX 4060 Laptop GPU (8 GB), PyTorch 2.6.0+cu124
- **Settings**: 10 epochs, `batch_size=16`, `workers=0`, `seed=43`, 128×128 crops (6,080 train / 2,766 val patches across 19 classes)
- **Portability**: all 19 `renderer.json` normalized to relative `"weights": "renderer.npz"` and verified via `load_checkpoint` + `render`
- **Approval status**: all 19 stay `approved: false` (DatasetNinja test splits have empty annotations; validation selects checkpoints, not an independent realism benchmark)

| ID | Class | Train / Val | Best Epoch | Val Mask IoU | Val Accept | Val RGB L1 | Best Score | Time (s) |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 00 | Crack | 320 / 160 | 10 | 0.9839 | 1.0000 | 0.1666 | 0.8869 | 11.0 |
| 01 | ACrack | 320 / 84 | 10 | 0.9965 | 1.0000 | 0.1315 | 0.7243 | 9.6 |
| 02 | Wetspot | 320 / 160 | 10 | 0.9922 | 1.0000 | 0.1422 | 0.7822 | 10.8 |
| 03 | Efflorescence | 320 / 160 | 10 | 0.9958 | 1.0000 | 0.1722 | 0.8997 | 10.9 |
| 04 | Rust | 320 / 160 | 10 | 0.9889 | 1.0000 | 0.1595 | 0.8758 | 11.0 |
| 05 | Rockpocket | 320 / 104 | 10 | 0.9937 | 1.0000 | 0.1527 | 0.8238 | 10.1 |
| 06 | Hollowareas | 320 / 160 | 10 | 0.9983 | 1.0000 | 0.1342 | 0.7299 | 10.8 |
| 07 | Cavity | 320 / 160 | 10 | 0.9532 | 0.9563 | 0.1251 | 0.7378 | 10.9 |
| 08 | Spalling | 320 / 160 | 10 | 0.9921 | 1.0000 | 0.1553 | 0.8400 | 11.0 |
| 09 | Graffiti | 320 / 160 | 10 | 0.9960 | 1.0000 | 0.1812 | 0.9254 | 10.9 |
| 10 | Weathering | 320 / 160 | 10 | 0.9966 | 1.0000 | 0.1424 | 0.7660 | 10.7 |
| 11 | Restformwork | 320 / 160 | 10 | 0.9925 | 1.0000 | 0.1681 | 0.8912 | 10.9 |
| 12 | ExposedRebars | 320 / 160 | 10 | 0.9727 | 1.0000 | 0.1312 | 0.7695 | 10.8 |
| 13 | Bearing | 320 / 160 | 10 | 0.9855 | 1.0000 | 0.1704 | 0.9232 | 10.8 |
| 14 | EJoint | 320 / 102 | 10 | 0.9979 | 1.0000 | 0.2068 | 1.0226 | 10.0 |
| 15 | Drainage | 320 / 160 | 10 | 0.9872 | 0.9938 | 0.1853 | 0.9759 | 10.8 |
| 16 | PEquipment | 320 / 160 | 10 | 0.9978 | 1.0000 | 0.2157 | 1.0502 | 10.7 |
| 17 | JTape | 320 / 160 | 10 | 0.9955 | 1.0000 | 0.1779 | 0.9236 | 10.9 |
| 18 | WConccor | 320 / 76 | 10 | 0.9962 | 1.0000 | 0.1560 | 0.8236 | 9.6 |
