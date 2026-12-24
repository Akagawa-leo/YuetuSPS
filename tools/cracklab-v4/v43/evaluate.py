"""Evaluate independently observed visible pixels against a width control.

Not a substitute for held-out realism, skeleton/branch analysis or YOLO validation.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image


def _mask(path, threshold):
    with Image.open(path) as src:
        channel = src.getchannel('A') if 'A' in src.getbands() else src.convert('L')
        return np.asarray(channel) >= threshold


def expand(mask, radius):
    h,w = mask.shape
    out = np.zeros_like(mask)
    for dy in range(-radius,radius+1):
        for dx in range(-radius,radius+1):
            if dx*dx+dy*dy > radius*radius or abs(dx) >= w or abs(dy) >= h:
                continue
            a,b = max(0,dy), min(h,h+dy)
            c,d = max(0,dx), min(w,w+dx)
            out[a:b,c:d] |= mask[a-dy:b-dy,c-dx:d-dx]
    return out


def compare(control, visible, radius, threshold):
    if Path(control).resolve() == Path(visible).resolve():
        raise ValueError('evaluation requires an independently measured visible mask, not the control itself')
    if not 0 <= radius <= 32 or not 1 <= threshold <= 255:
        raise ValueError('radius must be 0–32 px; threshold must be 1–255')
    ref, est = _mask(control, threshold), _mask(visible, threshold)
    if ref.shape != est.shape:
        raise ValueError('use identically aligned pixel grids')
    n, m = int(ref.sum()), int(est.sum())
    missing = int((ref & ~expand(est,radius)).sum())
    extra = int((est & ~expand(ref,radius)).sum())
    common, union = int((ref & est).sum()), int((ref | est).sum())
    return {'radius_px':radius,'coverage_threshold_0_255':threshold,'control_pixels':n,'observed_pixels':m,
            'iou':common/union if union else None,
            'control_pixel_recall_within_radius':1-missing/n if n else None,
            'observed_pixel_precision_within_radius':1-extra/m if m else None,
            'observed_to_control_area_ratio':m/n if n else None,
            'missing_pixels_outside_tolerance':missing,'extra_pixels_outside_tolerance':extra}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('control'); p.add_argument('visible'); p.add_argument('--radius-px',type=int,default=1)
    p.add_argument('--threshold',type=int,default=1)
    a = p.parse_args()
    print(json.dumps(compare(a.control,a.visible,a.radius_px,a.threshold),indent=2))


if __name__ == '__main__':
    main()
