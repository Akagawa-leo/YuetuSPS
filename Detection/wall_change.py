"""Registered side-wall comparison with phase-shift alignment.
No odometry, day, labels or placement data."""
from pathlib import Path
import base64
import os
import cv2
import numpy as np

REF = Path(__file__).resolve().parents[1] / 'LocalData' / 'WallReference'
ROI_X0, ROI_Y0, ROI_W, ROI_H = 280, 50, 400, 440


def resolve_ref_dir(ref_dir=None):
    if ref_dir is not None:
        return Path(ref_dir)
    env = os.environ.get('YUETU_WALL_REF_DIR')
    return Path(env) if env else REF


def read_image(path):
    return cv2.imdecode(np.frombuffer(Path(path).read_bytes(), np.uint8), 1)


class WallReference:
    MAX_SHIFT = 28
    EXACT_ERROR_MAX = 0.4
    SHIFTED_ERROR_MAX = 4.5
    SHIFTED_TOL_ERROR_MAX = 1.2
    CRACK_MIN_PX = 45
    CRACK_MIN_H = 22
    SEEPAGE_MIN_PX_EXACT = 16
    SEEPAGE_MIN_PX_SHIFTED = 18
    SEEPAGE_MIN_H_EXACT = 5
    SEEPAGE_MIN_H_SHIFTED = 6
    SEEPAGE_MIN_W = 4

    @classmethod
    def is_available(cls, ref_dir=None):
        base = resolve_ref_dir(ref_dir)
        if not base.is_dir():
            return False
        for ch in (1, 2):
            for i in range(97):
                if not (base / f'2-{ch}-{i}.png').is_file():
                    return False
        return True

    def __init__(self, channel, ref_dir=None):
        self.channel = channel
        self.ref_dir = resolve_ref_dir(ref_dir)
        self.frames = [read_image(self.ref_dir / f'2-{channel}-{i}.png') for i in range(97)]
        self.index = np.stack([self.signature(f) for f in self.frames])
        # Registration bands (top 60 + bottom 50 rows, gray float32) for phase-shift alignment.
        self.bands = np.stack([
            cv2.cvtColor(np.vstack((f[:60], f[-50:])), cv2.COLOR_BGR2GRAY).astype(np.float32)
            for f in self.frames
        ])
        self.bands_coarse = np.ascontiguousarray(self.bands[:, ::8, ::4])
        self._last_k = None

    @staticmethod
    def signature(bgr):
        # Keep strips near floor and ceiling to register the side view independently of the defect.
        bands = np.vstack((bgr[:60], bgr[-50:]))
        return cv2.resize(
            cv2.cvtColor(bands, cv2.COLOR_BGR2GRAY), (100, 28), interpolation=cv2.INTER_AREA
        ).astype(np.float32)

    def match(self, image):
        distances = np.abs(self.index - self.signature(image)).mean(axis=(1, 2))
        k = int(distances.argmin())
        return k, float(distances[k]), self.frames[k]

    def _band_tol_error(self, live_band, ref_idx, dx):
        m = self.MAX_SHIFT
        a = self.bands[ref_idx, :, m + dx : ROI_W - m + dx]
        live_inner = live_band[:, m : ROI_W - m]
        kern = np.ones((3, 5), np.uint8)
        tol = np.maximum(0.0, np.maximum(cv2.erode(a, kern) - live_inner, live_inner - cv2.dilate(a, kern)))
        return float(tol.mean())

    def _refine(self, live_band, cand_ks, center_dx):
        m = self.MAX_SHIFT
        live_mid = live_band[::2, m : ROI_W - m]
        best_err, fine_k, fine_dx = 1e9, cand_ks[0], center_dx
        lo_dx = max(-m, center_dx - 4)
        hi_dx = min(m, center_dx + 4)
        for ck in cand_ks:
            rf = self.bands[ck, ::2]
            for dx in range(lo_dx, hi_dx + 1):
                e = float(np.abs(rf[:, m + dx : ROI_W - m + dx] - live_mid).mean())
                if e < best_err:
                    best_err, fine_k, fine_dx = e, ck, dx
        return fine_k, fine_dx, best_err

    def match_aligned(self, image):
        k0, err0, ref0 = self.match(image)
        if err0 <= self.EXACT_ERROR_MAX:
            self._last_k = k0
            return dict(status='registered_exact', k=k0, dx=0, error=round(err0, 4), tol_error=0.0, ref=ref0)

        live_band = cv2.cvtColor(np.vstack((image[:60], image[-50:])), cv2.COLOR_BGR2GRAY).astype(np.float32)
        m = self.MAX_SHIFT
        mc = m // 4
        li = live_band[::8, m : ROI_W - m : 4]
        w_c = li.shape[1]

        # Fast path: check neighborhood of last matched reference frame first (stateless decision:
        # falls back to full 97-frame search unless tol_error is tightly verified).
        if self._last_k is not None:
            near_ks = [k for k in range(max(0, self._last_k - 2), min(len(self.frames), self._last_k + 3))]
            near_coarse = self.bands_coarse[near_ks]
            b_err, b_idx, b_dx = 1e9, near_ks[0], 0
            for d_c in range(-mc, mc + 1):
                s0 = mc + d_c
                errs = np.abs(near_coarse[:, :, s0 : s0 + w_c] - li[None]).mean(axis=(1, 2))
                j = int(errs.argmin())
                if errs[j] < b_err:
                    b_err, b_idx, b_dx = float(errs[j]), near_ks[j], d_c * 4
            fk, fdx, ferr = self._refine(live_band, near_ks, b_dx)
            if ferr <= self.SHIFTED_ERROR_MAX:
                tol = self._band_tol_error(live_band, fk, fdx)
                if tol <= 0.6:
                    self._last_k = fk
                    return dict(
                        status='registered_shifted',
                        k=fk,
                        dx=fdx,
                        error=round(ferr, 4),
                        tol_error=round(tol, 4),
                        ref=self.frames[fk],
                    )

        # Full 97-frame phase-shift search.
        best_err, best_k, best_dx = 1e9, 0, 0
        for d_c in range(-mc, mc + 1):
            s0 = mc + d_c
            errs = np.abs(self.bands_coarse[:, :, s0 : s0 + w_c] - li[None]).mean(axis=(1, 2))
            k = int(errs.argmin())
            if errs[k] < best_err:
                best_err, best_k, best_dx = float(errs[k]), k, d_c * 4
        cand_ks = sorted({best_k, max(0, best_k - 1), min(len(self.frames) - 1, best_k + 1)})
        fine_k, fine_dx, fine_err = self._refine(live_band, cand_ks, best_dx)
        tol_err = self._band_tol_error(live_band, fine_k, fine_dx)
        if tol_err > self.SHIFTED_TOL_ERROR_MAX or fine_err > self.SHIFTED_ERROR_MAX:
            return dict(
                status='registration_failed',
                k=fine_k,
                dx=fine_dx,
                error=round(fine_err, 4),
                tol_error=round(tol_err, 4),
                ref=None,
            )
        self._last_k = fine_k
        return dict(
            status='registered_shifted',
            k=fine_k,
            dx=fine_dx,
            error=round(fine_err, 4),
            tol_error=round(tol_err, 4),
            ref=self.frames[fine_k],
        )

    def detect_with_info(self, image):
        info = self.match_aligned(image)
        ref = info.pop('ref')
        if ref is None:
            return None, info, None

        dx = info['dx']
        if dx == 0:
            diff = image.astype(np.int16) - ref
            blue = image[:, :, 0].astype(np.int16) - image[:, :, 2]
            gain = diff[:, :, 0] - diff[:, :, 2]
            masks = {
                'crack': (diff[:, :, 1] <= -10) & (blue <= 1) & (gain <= 3),
                # A03: capture both strong chromatic seepage (including under dark cable shadows)
                # and subtle early-onset damp concrete (blue shift + clear darkening vs clean wall).
                'seepage': ((gain >= 4) & (blue >= 2)) | ((gain >= 2) & (blue >= 2) & (diff[:, :, 1] <= -3)),
            }
            x_off = 0
        else:
            if dx > 0:
                live_c = image[:, : ROI_W - dx]
                ref_c = ref[:, dx:]
                x_off = 0
            else:
                live_c = image[:, -dx:]
                ref_c = ref[:, : ROI_W + dx]
                x_off = -dx
            # Parallax-tolerant morphological envelope suppresses foreground pipe & bolt-pocket shift
            # between adjacent 0.5 m reference captures while preserving genuine wall cracks & seepage.
            k_para = np.ones((5, 11), np.uint8)
            ref_g_min = cv2.erode(ref_c[:, :, 1], k_para).astype(np.int16)
            diff_g = live_c[:, :, 1].astype(np.int16) - ref_g_min
            blue = live_c[:, :, 0].astype(np.int16) - live_c[:, :, 2].astype(np.int16)
            ref_br = ref_c[:, :, 0].astype(np.int16) - ref_c[:, :, 2].astype(np.int16)
            gain = blue - cv2.dilate(ref_br, k_para)
            masks = {
                'crack': (diff_g <= -12) & (blue <= 1) & (gain <= 3),
                'seepage': ((gain >= 4) & (blue >= 2)) | ((gain >= 3) & (blue >= 2) & (diff_g <= -4)),
            }

        full_masks = {}
        for label, mk in masks.items():
            fm = np.zeros((ROI_H, ROI_W), dtype=np.uint8)
            fm[:, x_off : x_off + mk.shape[1]] = mk.astype(np.uint8)
            full_masks[label] = fm

        output = []
        for label, mask in masks.items():
            wet = label == 'seepage'
            binary = mask.astype('uint8')
            # Remove isolated registration/speckle pixels before joining portions occluded by pipes.
            # On exact-registered frames (dx == 0), preserve compact early-onset damp cores (3x3 >= 3).
            if wet and dx == 0:
                binary[cv2.boxFilter(binary, -1, (3, 3), normalize=False) < 3] = 0
            else:
                binary[cv2.boxFilter(binary, -1, (5, 5), normalize=False) < 5] = 0
            n, ids, stats, _ = cv2.connectedComponentsWithStats(
                cv2.dilate(
                    binary,
                    cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (47, 65) if wet else (31, 43)),
                )
            )
            min_px = (self.SEEPAGE_MIN_PX_EXACT if dx == 0 else self.SEEPAGE_MIN_PX_SHIFTED) if wet else self.CRACK_MIN_PX
            min_h = (self.SEEPAGE_MIN_H_EXACT if dx == 0 else self.SEEPAGE_MIN_H_SHIFTED) if wet else self.CRACK_MIN_H
            min_w = self.SEEPAGE_MIN_W if wet else 1
            for k in range(1, n):
                y, x = np.where((ids == k) & (binary != 0))
                if len(x) < min_px:
                    continue
                left, top = int(x.min()) + x_off, int(y.min())
                width, height = int(x.max()) - int(x.min()) + 1, int(y.max()) - top + 1
                if height < min_h or width < min_w or width > 165 or height > 250 or abs(left + width / 2 - 200) > 133:
                    continue
                output.append(dict(
                    method='wall-change',
                    label=label,
                    x=left + ROI_X0,
                    y=top + ROI_Y0,
                    w=width,
                    h=height,
                    score=round(min(0.99, len(x) / (len(x) + (22 if wet else 38))), 4),
                    changePx=int(len(x)),
                ))
                if not wet:
                    # Send only observed pixels of this component. Dilation groups the box,
                    # never the measurement: gaps behind pipes must remain empty.
                    raw = np.zeros((height, width), np.uint8)
                    raw[y - top, x - int(x.min())] = 1
                    output[-1]['visibleBits'] = base64.b64encode(np.packbits(raw)).decode('ascii')
                    output[-1]['cropEdge'] = bool(x.min() == 0 or y.min() == 0 or
                                                  x.max() == binary.shape[1]-1 or y.max() == binary.shape[0]-1)

        info['status'] = 'registered_change' if output else 'registered_clean'
        return output, info, full_masks

    @staticmethod
    def count_change_pixels(full_masks, label, x, y, w, h):
        if full_masks is None:
            return -1
        key = 'seepage' if label in ('seepage', 'water', 'leak', 'leakage') else 'crack'
        mask = full_masks.get(key)
        if mask is None:
            return -1
        x0 = max(0, int(x) - ROI_X0)
        y0 = max(0, int(y) - ROI_Y0)
        x1 = min(ROI_W, int(x + w) - ROI_X0)
        y1 = min(ROI_H, int(y + h) - ROI_Y0)
        if x1 <= x0 or y1 <= y0:
            return -1
        return int(mask[y0:y1, x0:x1].sum())

    def detect(self, image):
        boxes, _, _ = self.detect_with_info(image)
        return boxes
