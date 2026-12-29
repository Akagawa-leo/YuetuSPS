"""Group neighboring predicted segments, in native side-camera pixels only."""
from ttd_model import load_profile, predict
import cv2
import numpy as np


class SideModel:
    def __init__(self):
        self.model, self.rules, self.profile = load_profile("sim")
        self.is_rgb = self.model.get_inputs()[0].name == "rgb"
        self.roi_size = int(self.profile.get("roi_size", 256))
        self.use_mirror = bool(self.profile.get("mirrored", True))

    def detect(self, rgb):
        # Keep native resolution across the central side-wall ROI (384x384 for RGB A04 model);
        # no frame number, mileage, or scene label goes to the model.
        h, w = rgb.shape[:2]
        sz = min(self.roi_size, h, w)
        top, left = (h - sz) // 2, (w - sz) // 2
        crop = rgb[top : top + sz, left : left + sz]
        tile = crop if self.is_rgb else cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        items = list(predict(self.model, self.rules, tile, use_mirror=self.use_mirror))
        for label in ("crack", "seepage"):
            remaining = [b for b in items if b["label"] == label]
            while remaining:
                group = [remaining.pop()]
                for a in group:
                    for b in remaining.copy():
                        gap_x = max(0, a["x"] - b["x"] - b["w"], b["x"] - a["x"] - a["w"])
                        gap_y = max(0, a["y"] - b["y"] - b["h"], b["y"] - a["y"] - a["h"])
                        # Rasterization or horizontal cable pipes can interrupt a defect.
                        aligned = (
                            max(a["w"], b["w"]) <= 6
                            and abs(a["x"] + a["w"] / 2 - b["x"] - b["w"] / 2) <= 3
                        )
                        if (label == "crack" and gap_x <= 14 and gap_y <= (54 if aligned else 46)) or (
                            label == "seepage" and np.hypot(gap_x, gap_y) <= 58
                        ):
                            group.append(b)
                            remaining.remove(b)
                x = min(b["x"] for b in group)
                y = min(b["y"] for b in group)
                end = max(b["x"] + b["w"] for b in group)
                bottom = max(b["y"] + b["h"] for b in group)
                score = sum(b["score"] * b["area"] for b in group) / sum(b["area"] for b in group)
                # Narrow fissures or tiny early seepage still need a support window for wall raycasts.
                min_w = 9 if label == "crack" else 6
                pad = max(0, (min_w - end + x) // 2)
                yield dict(
                    label=label,
                    method="ttd-sim",
                    score=round(score, 5),
                    x=left + x - pad,
                    y=top + y,
                    w=end - x + 2 * pad,
                    h=bottom - y,
                )
