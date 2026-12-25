"""Check the bundled two-day C07 regression run, including independent reprojection."""
import csv
import json
import math
from html.parser import HTMLParser
from pathlib import Path

from archive_report import render

root = Path(__file__).resolve().parents[1] / "LocalData" / "验证记录" / "C07"


class Links(HTMLParser):
    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in ("src", "href"):
                assert (root / value).is_file(), value


def project(point, frame, channel):
    pose = frame["poses"][channel]
    q = pose["rotation"]
    x, y, z, w = (q[k] for k in "xyzw")
    # Inverse rotation from Unity world to positive-forward camera coordinates.
    dx, dy, dz = (point[k] - pose["position"][k] for k in "xyz")
    u = (1-2*(y*y+z*z))*dx + 2*(x*y+z*w)*dy + 2*(x*z-y*w)*dz
    v = 2*(x*y-z*w)*dx + (1-2*(x*x+z*z))*dy + 2*(y*z+x*w)*dz
    depth = 2*(x*z+y*w)*dx + 2*(y*z-x*w)*dy + (1-2*(x*x+y*y))*dz
    assert depth > 0
    m = pose["projection"]
    return ((1+m["e00"]*u/depth-m["e02"])*frame["width"]/2,
            (1-m["e11"]*v/depth+m["e12"])*frame["height"]/2)


def check():
    html = render(root).read_text(encoding="utf-8")
    Links().feed(html)
    assert html.count("<path ") == 2
    with (root / "裂缝可见长度.csv").open(encoding="utf-8-sig") as source:
        table = list(csv.DictReader(source))
    assert len(table) == 2 and len({r["archive"] for r in table}) == 1
    for r in table:
        folder = (root / r["photo"]).parent
        row = json.loads((folder / "archive.json").read_text(encoding="utf-8-sig"))["rows"][0]
        frame = json.loads((folder / (row["photo"].split("-")[0]+".json")).read_text(encoding="utf-8-sig"))
        assert row["observation"] == r["observation"] and row["frame"] == frame["frame"]
        segments = row["length"]["segments"]
        edges = set()
        total = worst = 0
        for s in segments:
            edge = []
            for key, world in (("a", "from"), ("b", "to")):
                uv = s[key]["x"], s[key]["y"]
                edge.append(uv)
                worst = max(worst, math.dist(uv, project(s[world], frame, row["channel"])))
                # Known panel joint in the day 2 right camera fixture.
                if r["day"] == "2":
                    assert not (uv[0] > 70 and uv[1] > 385)
            edges.add(tuple(sorted(edge)))
            total += 1000 * math.sqrt(sum((s["from"][k]-s["to"][k])**2 for k in "xyz"))
        assert len(edges) == len(segments) and worst < 0.01
        assert abs(total - float(r["visible_length_mm"])) < 0.1
        print(f'Day {r["day"]}: {len(edges)} segments, {total:.2f} mm, max reprojection error {worst:.6f} px')


if __name__ == "__main__":
    check()
