"""Check actual validation examples on both sides of ONNX export using separate environments."""
from pathlib import Path
import sys
import json
import numpy as np

root=Path(__file__).resolve().parents[1]/"LocalData"/"TTD"
report={}
residual="--residual" in sys.argv
for name in (("residual",) if residual else ("best","sim")):
    data=np.load(root/("sim.npz" if name=="sim" else "data.npz"))
    index=np.flatnonzero(data["split"]=="val")
    y=data["y"][index]
    chosen=[]
    for k in (1,2):
        chosen.extend(index[np.flatnonzero(((y&k)>0).any((1,2)))[:8]])
    x=data["x"][chosen].astype(np.float32)[:,None]/64-2
    cache=root/(name+"_validation_reference.npz")
    if "--reference" in sys.argv:
        import torch
        from ttd_train import Segmenter
        torch.set_num_threads(3)
        ckpt=json.loads((root/"selection.json").read_text())["selected"] if name=="best" else name
        if residual:
            from ttd_residual import ResidualUNet
            model=ResidualUNet()
        else:
            model=Segmenter()
        model.load_state_dict(torch.load(root/(ckpt+".pt"),map_location="cpu",weights_only=True)["weights"])
        model.eval()
        with torch.no_grad():
            a,b=model(torch.from_numpy(x))
            np.savez(cache,seg=a.sigmoid().numpy(),tags=b.sigmoid().numpy())
    else:
        from ttd_model import session
        model=session(name)
        ref=np.load(cache)
        outputs=model.run(None,{"gray":x})
        deltas=[abs(1/(1+np.exp(-np.clip(value,-40,40)))-ref[k]) for k,value in zip(("seg","tags"),outputs)]
        report[name]=dict(tiles=len(chosen),max_error=[float(d.max()) for d in deltas],mean_error=[float(d.mean()) for d in deltas])
        print(name,report[name])
        assert max(report[name]["max_error"])<.001
if report:
    (root/("residual_parity.json" if residual else "parity.json")).write_text(json.dumps(report,indent=2))
