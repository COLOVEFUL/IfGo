"""从公开对照的匿名特征复算三档标尺。只在离线拟合时需要 NumPy。"""

import argparse
import json
import math
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "docs/product/strength-precision/reassessment-evidence.json"
OUTPUT = ROOT / "backend/src/ifgo/review/profile_fit.py"


def fit(x, y, penalty):
    # 训练子集独立标准化，随后还原为直接作用在对数均值上的系数。
    mean = x.mean(axis=0)
    scale = x.std(axis=0)
    z = (x - mean) / scale
    weights = np.linalg.solve(z.T @ z + penalty * np.eye(3), z.T @ (y - y.mean())) / scale
    return y.mean() - mean @ weights, weights


def predict(model, x):
    intercept, weights = model
    return np.clip(intercept + x @ weights, 0, 13)


def tune(x, y, fold):
    def loss(penalty):
        errors = []
        for part in np.unique(fold):
            train = fold != part
            model = fit(x[train], y[train], penalty)
            errors.extend(abs(predict(model, x[~train]) - y[~train]))
        return sum(errors)

    return min((0.01, 0.1, 1.0, 10.0, 100.0), key=loss)


def build():
    data = json.loads(INPUT.read_text(encoding="utf-8"))["B"]
    cols = [data["columns"].index("log32" + rank) for rank in ("5k", "3d", "9d")]
    rows = data["data"]
    assert len(rows) == 224
    assert len({(r["i"], r["fold"]) for r in rows}) == len({r["i"] for r in rows}) == 112
    x = np.array([[r["x"][i] for i in cols] for r in rows])
    y = np.array([r["k"] for r in rows])
    fold = np.array([r["fold"] for r in rows])
    assert all(np.all(np.bincount(y[fold == j], minlength=14) == 2) for j in range(8))
    estimates = np.empty(len(y))
    for j in range(8):
        tr = fold != j
        model = fit(x[tr], y[tr], tune(x[tr], y[tr], fold[tr]))
        estimates[~tr] = predict(model, x[~tr])
    errors = np.abs(estimates - y)
    radius = np.sort(errors)[math.ceil(0.8 * len(y)) - 1]
    penalty = tune(x, y, fold)
    intercept, weights = fit(x, y, penalty)
    print(f"λ={penalty} MAE={errors.mean():.4f} P80={radius:.4f} ±1={np.mean(errors<=1):.2%}")
    for name, mask in (("5K-1K", y < 5), ("1D-4D", (y >= 5) & (y <= 8)), ("5D-9D", y >= 9)):
        print(name, mask.sum(), round(float(errors[mask].mean()), 4))
    return (
        '"""由 tools/calibrate_review.py 从 112 盘历史野狐同档棋谱生成。"""\n\n'
        f"INTERCEPT = {intercept:.10f}\n"
        f"WEIGHTS = ({', '.join(f'{w:.10f}' for w in weights)})\n"
        f"RADIUS = {radius:.10f}\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    values = build()
    if parser.parse_args().check:
        if OUTPUT.read_text(encoding="utf-8") != values:
            raise SystemExit("校准系数与复算结果不同")
    else:
        OUTPUT.write_text(values, encoding="utf-8", newline="\n")
