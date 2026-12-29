"""Prepare an equivalent model for ORT 1.22 without changing the original weights."""
import hashlib
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
folder = root / "LocalData/Perf"
sys.path.insert(0,str(folder/"convert"))
sys.path.append(str(root.parents[1]/"cracklab-v43-venv/Lib/site-packages"))
import onnx

def prepare():
    source = root / "Detection/best.onnx"
    target = folder / "yolo21.onnx"
    model = onnx.load(source)
    if model.opset_import[0].version != 22:
        raise ValueError("Unexpected model opset")
    converted = onnx.version_converter.convert_version(model,21)
    onnx.checker.check_model(converted,full_check=True)
    if converted.graph.node != model.graph.node or converted.graph.initializer != model.graph.initializer:
        raise ValueError("Conversion changed nodes or weights")
    folder.mkdir(parents=True,exist_ok=True)
    onnx.save(converted,target)
    target.with_suffix(".sha256").write_text(" ".join(hashlib.sha256(p.read_bytes()).hexdigest()
                                                      for p in (source,target)))
    print("Verified unchanged nodes and weights:",len(model.graph.node))


def verify():
    import json
    import numpy as np
    import patrol_runtime
    if not patrol_runtime.configure():
        raise RuntimeError("CUDA provider unavailable")
    import os
    import onnxruntime as ort
    os.environ["YUETU_PATROL_CUDA"]="1"
    for name,path in (("YOLO",folder/"yolo21.onnx"),("V2",root/"Detection/ttd_residual.onnx"),
                      ("TTD",root/"Detection/ttd_sim.onnx")):
        options=ort.SessionOptions()
        options.enable_profiling=True
        options.profile_file_prefix=str(folder/name)
        sess=ort.InferenceSession(str(path),options,providers=patrol_runtime.providers())
        image=sess.get_inputs()[0]
        shape=[x if isinstance(x,int) else 1 for x in image.shape]
        sess.run(None,{image.name:np.zeros(shape,np.float32)})
        data=json.loads(Path(sess.end_profiling()).read_text(encoding="utf-8"))
        conv=[e["args"]["provider"] for e in data
              if e["args"].get("op_name")=="Conv" and "provider" in e["args"]]
        if not conv or set(conv)!={"CUDAExecutionProvider"}:
            raise RuntimeError(f"{name} not fully accelerated")
        print(name,len(conv),"CUDA convolutions")

if __name__=="__main__":
    if "--verify-only" not in sys.argv:
        prepare()
    verify()
