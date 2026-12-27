"""Native-resolution appearance cues for the virtual tunnel. No pose, day or target IDs."""
import cv2
import numpy as np


def candidates(rgb):
    h, w = rgb.shape[:2]
    # Hairlines disappear when YOLO resizes the source. Require separated, aligned
    # strokes against much lighter concrete; ignore long joints and dark hardware.
    r, g, b = cv2.split(rgb)
    # Warm dark fissures vs the neutral grey panel joints in this renderer.
    dark = cv2.inRange(rgb, (0, 0, 0), (18, 18, 18)) & cv2.inRange(cv2.subtract(r, g), 2, 9)
    stats = cv2.connectedComponentsWithStats(dark)[2][1:]
    strokes = []
    for x, y, dx, dy, area in stats:
        if not (4 <= dy <= 32 and dx <= 3 and dy >= 3*dx and area >= dy):
            continue
        if x < 5 or x+dx+5 >= w:
            continue
        vicinity = rgb[y:y+dy, x-4:x+dx+4]
        if min(vicinity[:, :3].mean(), vicinity[:, -3:].mean()) < 30:
            continue
        strokes.append((x, y, dx, dy))
    used = set()
    for i, (x, y, dx, dy) in enumerate(strokes):
        if i in used:
            continue
        group = [j for j, (u, v, _, _) in enumerate(strokes)
                 if j not in used and abs(u-x) <= 3 and abs(v-y) <= 85]
        if len(group) < 2 or sum(strokes[j][3] for j in group) < 11:
            continue
        top = min(strokes[j][1] for j in group)
        end = max(strokes[j][1]+strokes[j][3] for j in group)
        if end-top < 18:
            continue
        used.update(group)
        yield dict(label="crack", method="fine-line", score=min(.9, .49+.1*len(group)),
                   x=int(x-4), y=int(top), w=int(dx+8), h=int(end-top))

    # Broad blue-grey stains with a diffuse boundary, unlike saturated metal fittings.
    wet = (cv2.inRange(cv2.subtract(b, r), 4, 11) &
           cv2.inRange(cv2.subtract(g, r), 3, 9) & cv2.inRange(r, 32, 66))
    wet = cv2.morphologyEx(wet, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    for x, y, dx, dy, area in cv2.connectedComponentsWithStats(wet)[2][1:]:
        if min(dx, dy) < 21 or not .55 < dx/dy < 1.85 or area < 320:
            continue
        fill = area/(dx*dy)
        if not .38 < fill < .94 or x < 5 or y < 5 or x+dx+5 >= w or y+dy+5 >= h:
            continue
        patch = r[y-5:y+dy+5, x-5:x+dx+5]
        rim = np.concatenate((patch[:4].ravel(), patch[-4:].ravel(),
                              patch[:, :4].ravel(), patch[:, -4:].ravel()))
        contrast = float(np.median(rim) - np.median(patch[5:-5, 5:-5]))
        if contrast >= 8:
            yield dict(label="seepage", method="stain", score=min(.9, .5+contrast/100),
                       x=int(x), y=int(y), w=int(dx), h=int(dy))
