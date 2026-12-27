"""Export inference-only weights; check numerics against ONNX Runtime separately."""
import sys
from pathlib import Path
from ttd_train import Segmenter, root
import torch
import numpy as np

sys.path.insert(0, str(root/"export_deps"))
import onnx


def export(name="best"):
    state=torch.load(root/(name+".pt"),map_location="cpu",weights_only=True)
    if name=="residual":
        from ttd_residual import ResidualUNet
        model=ResidualUNet()
    else:
        model=Segmenter()
    model.load_state_dict(state["weights"])
    model.eval()
    torch.set_num_threads(2)
    file=Path(__file__).with_name("ttd_"+name+".onnx")
    a=torch.linspace(-2,2,256**2).reshape(1,1,256,256)
    with torch.no_grad():
        torch.onnx.export(model,a,str(file),opset_version=17,input_names=["gray"],
                          output_names=["seg","tags"],dynamic_axes={k:{0:"batch"} for k in ("gray","seg","tags")})
        onnx.checker.check_model(onnx.load(str(file)))
        seg,tags=model(a)
        np.savez(root/(name+"_parity.npz"),gray=a.numpy(),seg=seg.numpy(),tags=tags.numpy())
    print("export",name,state["epoch"],file.stat().st_size)


if __name__=="__main__":
    export(*sys.argv[1:])
