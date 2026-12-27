"""Check whether correcting the oversampled class prior improves held-out validation."""
import torch
import numpy as np
from ttd_train import root,Segmenter
from ttd_export import export


def run():
    torch.manual_seed(2601)
    state=torch.load(root/"best.pt",map_location="cpu",weights_only=True)
    model=Segmenter()
    model.load_state_dict(state["weights"])
    model=model.to("cuda",memory_format=torch.channels_last).train()
    data=np.load(root/"data.npz")
    x=torch.from_numpy(data["x"][data["split"]=="train"]).cuda()[:,None]
    for layer in model.modules():
        if isinstance(layer,torch.nn.BatchNorm2d):
            layer.reset_running_stats()
            layer.momentum=None
    with torch.no_grad(),torch.autocast("cuda"):
        for ids in torch.randperm(len(x)).split(32):
            model(x[ids].float()/64-2)
    torch.save(dict(weights=model.state_dict(),epoch=state["epoch"]),root/"bn.pt")
    export("bn")


if __name__=="__main__":
    run()
