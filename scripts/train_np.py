"""Train the stage 2 real/fake model on a set made by build_np_dataset.py.

    python scripts/train_np.py DATASET [--folds 5] [--epochs 6]

The app's own trainer splits images at random, which would put copies of one
document on both sides and report a false accuracy. Here folds are split by
person. The last model is trained on everything except the hand-collected fakes,
and is saved in the app's checkpoint format. It is not registered or activated.
"""

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.engines.docuguard.model_loader import (  # noqa: E402
    BINARY_LABELS, ViTBinaryClassifier, get_transforms, load_binary_model,
)

BUILTIN = ROOT / "models" / "vit_id_card_binary_20k.pth"
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"


class Images(torch.utils.data.Dataset):
    def __init__(self, root: Path, rows):
        tf = get_transforms()
        # small set: decode once, keep in memory
        self.x = [tf(image=np.array(Image.open(root / r["path"]).convert("RGB")))["image"] for r in rows]
        self.y = [int(r["label"] == "fake") for r in rows]

    def __len__(self):
        return len(self.y)

    def __getitem__(self, i):
        return self.x[i], self.y[i]


def train(root, rows, epochs):
    torch.manual_seed(42)
    model = load_binary_model(str(BUILTIN), DEVICE)  # warm start
    model.train()
    dl = torch.utils.data.DataLoader(Images(root, rows), batch_size=32, shuffle=True)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-5, weight_decay=0.05)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 3e-5, total_steps=epochs * len(dl))
    loss_fn = nn.CrossEntropyLoss()
    for _ in range(epochs):
        for x, y in dl:
            opt.zero_grad()
            loss_fn(model(x.to(DEVICE)), y.to(DEVICE)).backward()
            opt.step()
            sched.step()
    return model.eval()


@torch.no_grad()
def p_fake(model, root, rows):
    dl = torch.utils.data.DataLoader(Images(root, rows), batch_size=64)
    return np.concatenate([model(x.to(DEVICE)).softmax(1)[:, 1].cpu().numpy() for x, _ in dl])


def report(rows, p) -> dict:
    y = np.array([r["label"] == "fake" for r in rows])
    out = {
        "images": len(rows),
        "real_passed": round(float((p[~y] < 0.5).mean()), 3),
        "fake_caught": round(float((p[y] >= 0.5).mean()), 3),
        "auc": round(float(roc_auc_score(y, p)), 3),
    }
    for key, values in (("fraud_type", sorted({r["fraud_type"] for r in rows if r["fraud_type"]})),
                        ("doc", sorted({r["doc"] for r in rows}))):
        for v in values:
            idx = np.array([r[key] == v for r in rows])
            if key == "fraud_type":
                out[f"caught_{v}"] = round(float((p[idx] >= 0.5).mean()), 3)
            else:
                out[f"accuracy_{v}"] = round(float(((p[idx] >= 0.5) == y[idx]).mean()), 3)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("data", type=Path)
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--epochs", type=int, default=6)
    args = ap.parse_args()
    with open(args.data / "manifest.csv", encoding="utf-8") as f:
        everything = list(csv.DictReader(f))
    rows = [r for r in everything if r["group"] != "given"]
    given = [r for r in everything if r["group"] == "given"]

    strata = [f"{r['doc']}_{r['label']}" for r in rows]
    folds = StratifiedGroupKFold(args.folds, shuffle=True, random_state=42)
    scores, base_scores = np.zeros(len(rows)), np.zeros(len(rows))
    base = load_binary_model(str(BUILTIN), DEVICE)
    for k, (tr, te) in enumerate(folds.split(rows, strata, [r["group"] for r in rows]), 1):
        test = [rows[i] for i in te]
        model = train(args.data, [rows[i] for i in tr], args.epochs)
        scores[te], base_scores[te] = p_fake(model, args.data, test), p_fake(base, args.data, test)
        print(f"fold {k}/{args.folds}: {report(test, scores[te])}", flush=True)

    final = train(args.data, rows, args.epochs)
    result = {
        "unseen_people_trained": report(rows, scores),
        "unseen_people_builtin": report(rows, base_scores),
        "given_fakes_p_fake": {
            "trained": {r["doc"] + "/" + Path(r["path"]).name: round(float(v), 3)
                        for r, v in zip(given, p_fake(final, args.data, given))},
            "builtin": {r["doc"] + "/" + Path(r["path"]).name: round(float(v), 3)
                        for r, v in zip(given, p_fake(base, args.data, given))},
        },
    }
    out = ROOT / "storage" / "models" / f"binary_nepali_{datetime.now():%Y%m%d_%H%M}.pth"
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.save({
        "model_state_dict": final.state_dict(), "label_map": dict(BINARY_LABELS), "arch": "vit", "stage": "binary",
        "val_acc": round(float(((scores >= 0.5) == [r["label"] == "fake" for r in rows]).mean()), 4),
        "num_samples": len(rows), "trained_at": datetime.now(timezone.utc).isoformat(),
    }, out)
    out.with_suffix(".json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    print(out)


if __name__ == "__main__":
    main()
