"""Export one or more chronological V4.0 snapshots to a V4.3 wall cache."""
import argparse
import json
from pathlib import Path

try:
    from .display import export_display, restore_display
except ImportError:
    from display import export_display, restore_display


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('output', type=Path)
    p.add_argument('snapshots', type=Path, nargs='+')
    p.add_argument('--wall-id', required=True)
    p.add_argument('--texel-mm', type=float, default=.5)
    p.add_argument('--tile-mm', type=float, default=64)
    p.add_argument('--overlap-mm', type=float, default=8)
    p.add_argument('--origin-mm', type=float, nargs=2, default=(0,0))
    p.add_argument('--verify-last', action='store_true')
    a = p.parse_args()
    previous = None
    for path in a.snapshots:
        data = json.loads(path.read_text(encoding='utf-8'))
        now = data.get('time') if isinstance(data, dict) else None
        if previous is not None and (now is None or now < previous):
            p.error('snapshots must be chronological')
        report = export_display(data, a.output, wall_id=a.wall_id, texel_mm=a.texel_mm,
                                tile_mm=a.tile_mm, overlap_mm=a.overlap_mm, wall_origin_mm=a.origin_mm)
        print(json.dumps({'input': str(path), 'report': report}, ensure_ascii=False, allow_nan=False))
        previous = now
    if a.verify_last:
        restore_display(a.output, data)


if __name__ == '__main__':
    main()
