"""Measure how often a second face is noticed, and how often one is reported that is not there.

    python scripts/evaluate_faces.py     (needs the agent installed)

Uses Open Images photos whose faces were all boxed by hand, reduced to webcam size. See docs/TESTING.md.
"""
import collections, concurrent.futures as cf, csv, io, random

import cv2, numpy as np

from evaluate_phone import fetch
from visionguard_agent.vision.landmarks import FACE_BOX_PATH, FaceLandmarkDetector

FACE = "/m/0dzct"


def photos():
    rows, two, one = collections.defaultdict(list), [], []
    for part in ("validation", "test"):
        for r in csv.DictReader(io.StringIO(fetch(f"https://storage.googleapis.com/openimages/v5/{part}-annotations-bbox.csv", f"data/{part}-box.csv").read_text())):
            if r["LabelName"] == FACE: rows[part, r["ImageID"]].append(r)
    for (part, i), rs in rows.items():
        if any(r["IsGroupOf"] == "1" or r["IsDepiction"] == "1" for r in rs): continue
        size = sorted((float(r["YMax"]) - float(r["YMin"]) for r in rs), reverse=True)
        if not .25 < size[0] < .7: continue  # one person at desk distance
        r = dict(url=f"https://s3.amazonaws.com/open-images-dataset/{part}/{i}.jpg", file=f"data/img/{i}.jpg", second=size[1] if len(size) > 1 else 0)
        if len(size) == 1: one.append(r)
        elif size[1] >= .05: two.append(r)
    rnd = random.Random(7); rnd.shuffle(one); rnd.shuffle(two)
    out = one[:300] + two[:300]
    with cf.ThreadPoolExecutor(24) as ex: list(ex.map(lambda r: fetch(r["url"], r["file"]), out))
    return out


def main():
    d = FaceLandmarkDetector(); yunet = cv2.FaceDetectorYN.create(str(FACE_BOX_PATH), "", (320, 320), .3)
    import mediapipe as mp
    data = photos()
    for r in data:
        f = cv2.imread(r["file"]); s = 640 / max(f.shape[:2]); f = cv2.resize(f, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else f
        h, w = f.shape[:2]
        r["mesh"] = len(d._to_faces(d._scanner.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(f, cv2.COLOR_BGR2RGB))), w, h))
        d._last_ms, d._next_scan = d._last_ms + 1000, 0
        r["agent"] = len(d.detect(f, 0))
        yunet.setInputSize((w, h)); found = yunet.detect(f)[1]
        r["yunet"] = sorted([float(q[14]) for q in ([] if found is None else found) if q[3] >= .05 * h], reverse=True)
    one = [r for r in data if not r["second"]]
    print(len(one), "photos with one face,", len(data) - len(one), "with more")
    rules = {"agent": lambda r: r["agent"] >= 2, "landmarker": lambda r: r["mesh"] >= 2} | {f"yunet {t}": lambda r, t=t: len([s for s in r["yunet"] if s >= t]) >= 2 for t in (.6, .7, .8, .85, .9)}
    for name, rule in rules.items():
        cells = [f"{lo:.0%}-{hi:.0%}: {np.mean([rule(r) for r in data if lo <= r['second'] < hi]):.0%} of {sum(lo <= r['second'] < hi for r in data)}" for lo, hi in ((.05, .1), (.1, .2), (.2, .7))]
        print(name.ljust(12), "second face noticed, by its height:", ", ".join(cells), "| false:", f"{np.mean([rule(r) for r in one]):.1%}")


if __name__ == "__main__":
    main()
