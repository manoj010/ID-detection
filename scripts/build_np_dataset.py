"""Build a real/fake training set from a few real Nepali ID images.

    python scripts/build_np_dataset.py SRC OUT [--per-source 24]

SRC holds real/<type>/*, fake/<type>/*. OUT gets real/, fake/ and manifest.csv.
Reals and fakes go through the same random camera effects, so the model cannot
tell them apart by compression or sharpness, only by the edit.
Images of one person share a `group`: never split a group between train and test.
"""

import argparse
import csv
import random
from pathlib import Path

import cv2
import numpy as np
from insightface.app import FaceAnalysis

ROOT = Path(__file__).resolve().parents[1]

# Files of the same person or the same photo (name stems under real/). Everything else is its own group.
GROUPS = [
    ["1", "eqw12"], ["13231241", "images (12)"], ["images (10)", "images (9)"],
    ["nepali-citizenship-card", "nepali-citizenship-card.png"], ["images (7)", "images"], ["back", "front"],
]
# Not real documents: drawn mock-ups (NIN 1234567890123; red annotation box).
EXCLUDE = {("real_nid", "images"), ("real_nid", "images (4)")}


def read(path: Path):
    img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"cannot read {path}")
    scale = 1000 / max(img.shape[:2])
    return cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else img


def photo_box(faces, img):
    """The holder's photo: the largest face, widened to take in hair and shoulders."""
    if not faces:
        return None
    x1, y1, x2, y2 = max((f.bbox for f in faces), key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
    w, h = x2 - x1, y2 - y1
    H, W = img.shape[:2]
    return (int(max(0, x1 - 0.3 * w)), int(max(0, y1 - 0.35 * h)),
            int(min(W, x2 + 0.3 * w)), int(min(H, y2 + 0.35 * h)))


def blend(img, patch, box, mask_shape, feather, rng):
    x1, y1, x2, y2 = box
    h, w = y2 - y1, x2 - x1
    mask = np.zeros((h, w), np.float32)
    if mask_shape == "ellipse":
        cv2.ellipse(mask, (w // 2, h // 2), (int(w * 0.4), int(h * 0.43)), 0, 0, 360, 1.0, -1)
    else:
        m = max(1, int(min(w, h) * 0.03))
        mask[m:-m, m:-m] = 1.0
    k = max(3, int(min(w, h) * feather) | 1)
    mask = cv2.GaussianBlur(mask, (k, k), 0)[..., None]
    out = img.copy()
    out[y1:y2, x1:x2] = (patch * mask + img[y1:y2, x1:x2] * (1 - mask)).astype(np.uint8)
    return out


def replace_face(img, box, donor, rng):
    patch = cv2.resize(donor, (box[2] - box[0], box[3] - box[1])).astype(np.float32)
    patch *= rng.uniform(0.85, 1.15)
    return blend(img, patch.clip(0, 255), box, "rect", rng.uniform(0.01, 0.12), rng)


def morph_face(img, box, donor, rng):
    x1, y1, x2, y2 = box
    patch = cv2.resize(donor, (x2 - x1, y2 - y1)).astype(np.float32)
    a = rng.uniform(0.4, 0.75)
    return blend(img, a * patch + (1 - a) * img[y1:y2, x1:x2], box, "ellipse", 0.2, rng)


def edit_text(img, box, rng):
    """Retype a few fields: copy small strips over other places, or print new digits over a patch."""
    H, W = img.shape[:2]
    out = img.copy()
    for _ in range(rng.randint(2, 5)):
        w, h = int(W * rng.uniform(0.1, 0.25)), int(H * rng.uniform(0.045, 0.085))
        for _try in range(20):
            x, y = rng.randint(int(W * 0.05), W - w - 1), rng.randint(int(H * 0.25), H - h - 1)
            if not box or x + w < box[0] or x > box[2] or y + h < box[1] or y > box[3]:
                break
        if rng.random() < 0.5:
            sx, sy = rng.randint(0, W - w - 1), rng.randint(int(H * 0.2), H - h - 1)
            patch = out[sy:sy + h, sx:sx + w].astype(np.float32)
        else:
            paper = np.percentile(out[y:y + h, x:x + w].reshape(-1, 3), 80, axis=0)
            patch = np.full((h, w, 3), paper, np.uint8)
            text = "-".join(str(rng.randint(1, 99999)) for _ in range(rng.randint(1, 3)))
            cv2.putText(patch, text, (2, int(h * 0.8)), rng.choice([0, 2, 3]), h / 32,
                        (rng.randint(10, 70),) * 3, max(1, h // 18), cv2.LINE_AA)
            patch = patch.astype(np.float32)
        out = blend(out, patch, (x, y, x + w, y + h), "rect", 0.08, rng)
    return out


def camera(img, rng):
    """Random angle, light, blur, noise, size and JPEG quality, as a phone upload would add."""
    H, W = img.shape[:2]
    src = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    jitter = np.float32([[rng.uniform(-0.04, 0.04) * W, rng.uniform(-0.04, 0.04) * H] for _ in range(4)])
    img = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, src + jitter), (W, H),
                              borderMode=cv2.BORDER_REPLICATE)
    img = cv2.convertScaleAbs(img, alpha=rng.uniform(0.75, 1.2), beta=rng.uniform(-20, 20))
    if rng.random() < 0.3:
        img = cv2.GaussianBlur(img, (3, 3), rng.uniform(0.3, 1.2))
    if rng.random() < 0.4:
        noise = np.random.default_rng(rng.randrange(1 << 30)).normal(0, rng.uniform(2, 7), img.shape)
        img = (img + noise).clip(0, 255).astype(np.uint8)
    s = rng.uniform(0.5, 1.0)
    img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, rng.randint(45, 95)])
    return buf


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--per-source", type=int, default=24)
    args = ap.parse_args()
    rng = random.Random(42)
    detector = FaceAnalysis(name="buffalo_l", root=str(ROOT / "storage" / "insightface"),
                            allowed_modules=["detection"], providers=["CPUExecutionProvider"])
    detector.prepare(ctx_id=-1, det_size=(640, 640))

    group_of = {stem: g[0] for g in GROUPS for stem in g}
    sources = []
    for path in sorted((args.src / "real").rglob("*")):
        if not path.is_file() or (path.parent.name, path.stem) in EXCLUDE:
            continue
        img = read(path)
        box = photo_box(detector.get(img), img)
        doc = path.parent.name.removeprefix("real_")
        sources.append({"doc": doc, "group": f"{group_of.get(path.stem, path.stem)}", "img": img, "box": box})

    rows = []
    for sub in ("real", "fake"):
        (args.out / sub).mkdir(parents=True, exist_ok=True)

    def save(img, label, kind, doc, group, origin):
        name = f"{label}/{len(rows):05d}.jpg"
        camera(img, rng).tofile(args.out / name)
        rows.append({"path": name, "label": label, "fraud_type": kind, "doc": doc, "group": group,
                     "origin": origin})

    donors = [s for s in sources if s["box"]]
    for i, s in enumerate(sources):
        kinds = ["face_replacement", "face_morphing", "text_edit"] if s["box"] else ["text_edit"]
        for n in range(args.per_source):
            save(s["img"], "real", "", s["doc"], s["group"], i)
            kind = kinds[n % len(kinds)]
            if kind == "text_edit":
                fake = edit_text(s["img"], s["box"], rng)
            else:
                d = rng.choice([d for d in donors if d["group"] != s["group"]])
                crop = d["img"][d["box"][1]:d["box"][3], d["box"][0]:d["box"][2]]
                fake = (replace_face if kind == "face_replacement" else morph_face)(s["img"], s["box"], crop, rng)
            save(fake, "fake", kind, s["doc"], s["group"], i)

    # The hand-collected fakes are an independent test set: never trained on.
    for path in sorted((args.src / "fake").rglob("*")):
        if path.is_file():
            name = f"fake/given_{len(rows):05d}{path.suffix.lower()}"
            (args.out / name).write_bytes(path.read_bytes())
            rows.append({"path": name, "label": "fake", "fraud_type": "given",
                         "doc": path.parent.name.removeprefix("fake_"), "group": "given", "origin": -1})

    with open(args.out / "manifest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    print(f"{len(sources)} real sources ({len(donors)} with a face), "
          f"{len({s['group'] for s in sources})} groups, {len(rows)} images -> {args.out}")


if __name__ == "__main__":
    main()
