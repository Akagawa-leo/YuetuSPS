"""Private CUDA setup for the patrol worker only. Shared Python environments stay untouched."""
import hashlib
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
_handles = []


def configure():
    if os.environ.get('YUETU_DEVICE', 'auto').lower() == 'cpu':
        return False
    bundle = ROOT / 'LocalData' / 'Perf' / 'ort'
    if (bundle / 'onnxruntime').is_dir():
        sys.path.insert(0, str(bundle))
    if sys.platform == 'win32':
        candidates = [os.getenv('YUETU_CUDA_LIB'),
                      ROOT.parents[1] / 'cracklab-v43-venv/Lib/site-packages/torch/lib',
                      Path(sys.prefix) / 'Lib/site-packages/torch/lib']
        for folder in candidates:
            if folder and (Path(folder) / 'cudnn64_9.dll').exists():
                os.environ['PATH'] = str(folder) + os.pathsep + os.environ['PATH']
                _handles.append(os.add_dll_directory(str(folder)))
                break
    import onnxruntime as ort
    ort.set_default_logger_severity(3)
    return 'CUDAExecutionProvider' in ort.get_available_providers()


def providers():
    if os.environ.get('YUETU_PATROL_CUDA') == '1':
        return [('CUDAExecutionProvider', {'device_id': 0, 'use_tf32': 0,
                'cudnn_conv_algo_search': 'HEURISTIC', 'arena_extend_strategy': 'kSameAsRequested'}),
                'CPUExecutionProvider']
    return ['CPUExecutionProvider']

def patrol_model(path):
    if os.environ.get('YUETU_PATROL_CUDA') != '1' or Path(path).resolve() != ROOT / 'Detection/best.onnx':
        return path
    # ORT 1.22 sends Conv-22 to CPU. Only use the verified equivalent Conv-21 graph.
    target = ROOT / 'LocalData/Perf/yolo21.onnx'
    if target.is_file() and target.with_suffix('.sha256').is_file():
        actual = [hashlib.sha256(p.read_bytes()).hexdigest() for p in (Path(path),target)]
        if actual == target.with_suffix('.sha256').read_text().split():
            return target
    raise RuntimeError('Rebuild the GPU model with Detection/prepare_patrol_gpu.py')
