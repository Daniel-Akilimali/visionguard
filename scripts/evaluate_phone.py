"""Measure how often a detector finds a phone, and how often it reports one that is not there.

    python scripts/evaluate_phone.py dfine_s_obj2coco [--views] [--out scores.json]

Add @512 to a name for a smaller input, or +int8 for the compressed weights.

Photos (downloaded, never stored in this repository) show a person close to the camera:
  coco: COCO val2017, half of the photos without a phone contain a look-alike (remote, book, laptop, mouse, cup, keyboard)
  open: Open Images validation and test; people checked every photo "without phone" by hand
Each photo is reduced to webcam size first. A find counts only if its box overlaps the real phone.
"""
import argparse, collections, concurrent.futures as cf, csv, io, json, pathlib, random, sys, time, zipfile

import cv2, httpx, numpy as np, onnxruntime as ort

HF = "https://huggingface.co/onnx-community/{}-ONNX/resolve/main/onnx/model.onnx"
YX = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/{}.onnx"
PEOPLE = {"/m/01g317", "/m/04yx4", "/m/03bt1vf", "/m/05r655", "/m/01bl7v"}  # person, man, woman, girl, boy
PHONE = "/m/050k8"
web = httpx.Client(timeout=60, follow_redirects=True)


def fetch(url, path):
    path = pathlib.Path(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        for i in range(4):
            try:
                path.write_bytes(web.get(url).raise_for_status().content); break
            except httpx.HTTPError:
                if i == 3: raise
                time.sleep(2)
    return path


def near(box):  # x0, y0, x1, y1 as shares of the picture
    return box[3] - box[1] > .5 and box[2] - box[0] > .25


def coco():
    d = json.load(zipfile.ZipFile(fetch("http://images.cocodataset.org/annotations/annotations_trainval2017.zip", "data/ann.zip")).open("annotations/instances_val2017.json"))
    names, by = {c["id"]: c["name"] for c in d["categories"]}, collections.defaultdict(list)
    for a in d["annotations"]: by[a["image_id"]].append(a)
    for im in d["images"]:
        w, h = im["width"], im["height"]
        an = [(names[a["category_id"]], [a["bbox"][0] / w, a["bbox"][1] / h, (a["bbox"][0] + a["bbox"][2]) / w, (a["bbox"][1] + a["bbox"][3]) / h]) for a in by[im["id"]] if not a["iscrowd"]]
        people = [b for n, b in an if n == "person" and near(b)]
        if people:
            yield dict(set="coco", url="http://images.cocodataset.org/val2017/" + im["file_name"], people=people, phones=[b for n, b in an if n == "cell phone"],
                       hard=bool({"remote", "book", "laptop", "mouse", "cup", "keyboard"} & {n for n, _ in an}))


def openimages():
    for part in ("validation", "test"):
        root = "https://storage.googleapis.com/openimages/v5/" + part
        boxes, absent = collections.defaultdict(list), set()
        for r in csv.DictReader(io.StringIO(fetch(root + "-annotations-bbox.csv", f"data/{part}-box.csv").read_text())):
            boxes[r["ImageID"]].append(r)
        for r in csv.DictReader(io.StringIO(fetch(root + "-annotations-human-imagelabels-boxable.csv", f"data/{part}-lab.csv").read_text())):
            if r["LabelName"] == PHONE and float(r["Confidence"]) == 0: absent.add(r["ImageID"])
        for i, rows in boxes.items():
            box = lambda r: [float(r[k]) for k in ("XMin", "YMin", "XMax", "YMax")]
            people = [box(r) for r in rows if r["LabelName"] in PEOPLE and r["IsGroupOf"] != "1" and near(box(r))]
            phones = [box(r) for r in rows if r["LabelName"] == PHONE and r["IsDepiction"] != "1"]
            if people and (phones or i in absent):
                yield dict(set="open", url=f"https://s3.amazonaws.com/open-images-dataset/{part}/{i}.jpg", people=people, phones=phones, hard=True)


def photos():
    rnd, out = random.Random(7), []
    for rows in (list(coco()), list(openimages())):
        neg = [r for r in rows if not r["phones"]]; rnd.shuffle(neg)
        hard, easy = [r for r in neg if r["hard"]], [r for r in neg if not r["hard"]]
        n = 300 if not easy else 150
        out += [r for r in rows if r["phones"]] + hard[:n] + easy[:n]
    for r in out: r["file"] = "data/img/" + r["url"].rsplit("/", 1)[1]
    with cf.ThreadPoolExecutor(24) as ex: list(ex.map(lambda r: fetch(r["url"], r["file"]), out))
    return out


class Model:
    def __init__(self, name):
        name, _, size = name.partition("@")
        self.yolox, self.size = name.startswith("yolox"), int(size or (416 if name in ("yolox_nano", "yolox_tiny") else 640))
        base, _, small = name.partition("+")
        url = YX.format(base) if self.yolox else HF.format(base).replace("model.onnx", f"model_{small}.onnx" if small else "model.onnx")
        self.s = ort.InferenceSession(str(fetch(url, f"data/{name}.onnx")), providers=["CPUExecutionProvider"])
        self.input = self.s.get_inputs()[0].name

    def __call__(self, bgr):
        """[(score, x0, y0, x1, y1)] as shares of the picture given."""
        n, (h, w) = self.size, bgr.shape[:2]
        if not self.yolox:
            x = cv2.resize(bgr, (n, n))[..., ::-1].astype(np.float32).transpose(2, 0, 1)[None] / 255
            logits, b = self.s.run(["logits", "pred_boxes"], {self.input: x})
            p, b = 1 / (1 + np.exp(-logits[0, :, 67])), b[0]
            return [(float(p[i]), *map(float, (b[i, 0] - b[i, 2] / 2, b[i, 1] - b[i, 3] / 2, b[i, 0] + b[i, 2] / 2, b[i, 1] + b[i, 3] / 2))) for i in np.flatnonzero(p > .05)]
        r = min(n / h, n / w); im = np.full((n, n, 3), 114, np.uint8); q = cv2.resize(bgr, (round(w * r), round(h * r))); im[:q.shape[0], :q.shape[1]] = q
        o = self.s.run(None, {self.input: im.astype(np.float32).transpose(2, 0, 1)[None]})[0][0]
        g = np.concatenate([np.concatenate((np.stack(np.meshgrid(range(n // k), range(n // k)), -1).reshape(-1, 2), np.full(((n // k) ** 2, 1), k)), 1) for k in (8, 16, 32)])
        p = o[:, 4] * o[:, 5 + 67]; k = np.flatnonzero(p > .05)
        c, z = (o[k, :2] + g[k, :2]) * g[k, 2:] / r, np.exp(o[k, 2:4]) * g[k, 2:] / r
        return [(float(p[j]), *map(float, ((a[0] - s[0] / 2) / w, (a[1] - s[1] / 2) / h, (a[0] + s[0] / 2) / w, (a[1] + s[1] / 2) / h))) for j, a, s in zip(k, c, z)]


def iou(a, b):
    i = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i + 1e-9)


def main():
    a = argparse.ArgumentParser(); a.add_argument("model"); a.add_argument("--views", action="store_true"); a.add_argument("--out"); a = a.parse_args()
    data, model, took = photos(), Model(a.model), []
    for r in data:
        f = cv2.imread(r["file"]); s = 640 / max(f.shape[:2]); f = cv2.resize(f, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else f
        h, w = f.shape[:2]; t = time.perf_counter(); r["full"] = model(f); took.append(time.perf_counter() - t)
        if a.views:  # closer look at the area around the hands of the nearest person
            p = max(r["people"], key=lambda b: (b[2] - b[0]) * (b[3] - b[1])); n = min(h, w, 384)
            x = int(min(max((p[0] + p[2]) / 2 * w - n / 2, 0), w - n)); y = h - n
            r["crop"] = [(q[0], (q[1] * n + x) / w, (q[2] * n + y) / h, (q[3] * n + x) / w, (q[4] * n + y) / h) for q in model(f[y:y + n, x:x + n])]
    took.sort(); print(f"{a.model}: median {took[len(took) // 2] * 1000:.0f} ms on this machine")
    for name in ("coco", "open"):
        pos = [r for r in data if r["set"] == name and any(max(b[2] - b[0], b[3] - b[1]) >= .08 for b in r["phones"])]; neg = [r for r in data if r["set"] == name and not r["phones"]]
        print(f"\n{name}: {len(pos)} photos with a phone (at least 8% of the picture), {len(neg)} without")
        for view in (("full",), ("full", "crop")) if a.views else (("full",),):
            big = lambda q: max(q[3] - q[1], q[4] - q[2]) >= .06  # MIN_SIZE in the agent
            hit = lambda r: max([q[0] for v in view for q in r[v] if big(q) and any(iou(q[1:], g) > .3 for g in r["phones"])], default=0)
            top = lambda r: max([q[0] for v in view for q in r[v] if big(q)], default=0)
            print("+".join(view).ljust(10), "  ".join(f"{t:.2f}: {sum(hit(r) >= t for r in pos) / len(pos):.0%}/{sum(top(r) >= t for r in neg) / len(neg):.1%}" for t in (.2, .3, .4, .5, .6, .7, .8)))
    if a.out: json.dump(data, open(a.out, "w"))


if __name__ == "__main__":
    main()
