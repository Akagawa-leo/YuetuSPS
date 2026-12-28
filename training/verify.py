"""Check the packaged artifacts without training or modifying the Unity project."""
import hashlib
import sys
from pathlib import Path

import torch

here = Path(__file__).resolve().parent
root = here.parent
sys.path.insert(0, str(root / "tools/cracklab-v4/v43/algorithm"))
from renderer_model import load_checkpoint

for line in (here / "SHA256SUMS").read_text().splitlines():
    expected, name = line.split("  ", 1)
    if hashlib.sha256((root / name).read_bytes()).hexdigest() != expected:
        raise ValueError(name)

renderers = sorted((root / "runs/dacl10k-ninja-baselines").glob("*/renderer.npz"))
checkpoints = sorted((here / "TTD").glob("*.pt"))
if len(renderers) != 19 or len(checkpoints) != 5:
    raise ValueError("Unexpected number of checkpoints")
for index, path in enumerate(renderers):
    model, config = load_checkpoint(path.with_suffix(""), "cpu")
    if model.class_key != f"dacl10k:{index}" or model.approved:
        raise ValueError(path)
for path in checkpoints:
    state = torch.load(path, map_location="cpu", weights_only=True)
    if not state["weights"] or state["epoch"] < 1:
        raise ValueError(path)
print("OK: SHA256SUMS, 19 renderers, 5 PyTorch checkpoints")
