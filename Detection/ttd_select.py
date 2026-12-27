"""Choose unmodified or training-only BN adjustment by validation scores before testing."""
from ttd_calibrate import root, HERE, calibrate
import json
import shutil


def compare():
    scores={}
    for name in ("best","bn"):
        calibrate(name,True)
        report=json.loads((root/f"{name}_val.json").read_text())
        scores[name]=sum(v[k] for v in report["val"].values() for k in ("F1","dice"))/4
    selected=max(scores,key=scores.get)
    print("validation scores",scores,"selected",selected,flush=True)
    (root/"selection.json").write_text(json.dumps(dict(scores=scores,selected=selected),indent=2))
    if selected=="bn":
        shutil.copyfile(HERE/"ttd_bn.onnx",HERE/"ttd_best.onnx")
        shutil.copyfile(root/"bn_parity.npz",root/"best_parity.npz")
    calibrate("best")


if __name__=="__main__":
    compare()
