#!/usr/bin/env bash
# Run from a CUDA/PyTorch environment; checkpoints stay unapproved.
set -euo pipefail
if (( $# < 2 || $# > 3 )); then
    echo "Usage: bash $0 PACK_DIR OUTPUT_DIR [EPOCHS]" >&2
    exit 2
fi
script_dir=$(cd -- "$(dirname -- "$0")" && pwd)
pack_dir=$1
out=$2
epochs=${3:-10}
python -c 'import torch; torch.empty(1, device="cuda")'
mkdir -p -- "$out"
for id in {00..18}; do
    shopt -s nullglob
    packs=("$pack_dir"/dacl10k_"$id"_*.npz)
    if (( ${#packs[@]} != 1 )); then
        echo "Expected one pack for dacl10k class $id in $pack_dir" >&2
        exit 1
    fi
    name=$(basename -- "${packs[0]}" .npz)
    python "$script_dir/train_renderer.py" --pack "${packs[0]}" \
        --device cuda --batch-size 16 --workers 0 --epochs "$epochs" \
        --output "$out/$name" 2>&1 | tee "$out/$name.log"
done
