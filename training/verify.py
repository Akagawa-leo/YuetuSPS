"""Check the packaged artifacts without training or modifying the Unity project."""
import hashlib
import json
import sys
from pathlib import Path

import torch
import numpy as np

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
sys.path.insert(0, str(root / "Detection"))
from ttd_a04_train import SegmenterRGB

state = torch.load(here / "A04/sim_rgb_best.pt", map_location="cpu", weights_only=True)
net = SegmenterRGB().eval()
net.load_state_dict(state["weights"], strict=True)
with np.load(here / "A04/sim_parity.npz") as probe, torch.no_grad():
    seg, tags = net(torch.from_numpy(probe["rgb"]))
    for name, value in (("seg", seg), ("tags", tags)):
        np.testing.assert_allclose(value.numpy(), probe[name], atol=5e-4, rtol=1e-4)
config = json.loads((root / "Detection/ttd_sim.json").read_text(encoding="utf-8"))
if config["sha256"] != hashlib.sha256((root / "Detection/ttd_sim.onnx").read_bytes()).hexdigest():
    raise ValueError("A04 ONNX mismatch")
print(f"OK: SHA256SUMS, 19 renderers, 5 TTD checkpoints, A04 RGB epoch {state['epoch']} and parity")
