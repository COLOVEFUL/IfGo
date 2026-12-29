"""从指定野狐历史数据生成小型统计表和独立检验汇总。仅使用 Python 标准库。"""

import hashlib
import json
import math
import re
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))
from ifgo.review.fox_pattern import WINDOW, bounds, features, predict

NAMES = ["3-5k", "1-2k", *[str(n) + "d" for n in range(1, 10)]]
RANKS = [f"{n}k".encode() for n in range(5, 0, -1)] + [f"{n}d".encode() for n in range(1, 10)]


def bucket(name):
    value = int.from_bytes(hashlib.sha256(name.strip().lower()).digest()[:4], "big") % 100
    return 0 if value < 60 else 1 if value < 80 else 2


def examples(root):
    seen = set()
    for part in ("training", "testing"):
        for name in NAMES:
            raw = (root / part / (name + ".sgf")).read_bytes()
            for line in raw.splitlines():
                head, moves = line[2:].split(b";", 1)
                fields = dict(re.findall(rb"([A-Z]+)\[([^\]]*)\]", head))
                b, w = fields.get(b"PB"), fields.get(b"PW")
                if (
                    not b
                    or not w
                    or b == w
                    or bucket(b) != bucket(w)
                    or fields.get(b"SZ") != b"19"
                    or fields.get(b"HA", b"0") != b"0"
                    or fields.get(b"BR") not in RANKS
                    or fields.get(b"WR") not in RANKS
                    or b"AB[" in head
                    or b"AW[" in head
                ):
                    continue
                selected = re.findall(rb"(?:^|;)([BW])\[([^\]]*)\]", moves)[:WINDOW]
                if (
                    len(selected) < WINDOW
                    or b"".join(x[0] for x in selected) != b"BW" * (WINDOW // 2)
                    or any(len(p) != 2 or min(p) < 97 or max(p) > 115 for _, p in selected)
                ):
                    continue
                points = tuple((p[1] - 97) * 19 + p[0] - 97 for _, p in selected)
                if points in seen:
                    continue
                seen.add(points)
                yield (
                    bucket(b),
                    fields.get(b"DT", b"")[:10].decode("ascii"),
                    points,
                    [RANKS.index(fields[key]) for key in (b"BR", b"WR")],
                )


def fit(data):
    # 带常数项的岭回归。只在拟合组构造正规方程，固定正则强度。
    size = len(data[0][0]) + 1
    matrix = [[0.0] * (size + 1) for _ in range(size)]
    for row, y in data:
        values = row + [1, y]
        for i, x in enumerate(values[:-1]):
            if x:
                current = matrix[i]
                for j, v in enumerate(values):
                    current[j] += v * x
    for i in range(size - 1):
        matrix[i][i] += 100
    for i in range(size):
        pivot = matrix[i][i]
        matrix[i] = [x / pivot for x in matrix[i]]
        for j, r in enumerate(matrix):
            if j != i:
                matrix[j] = [x - r[i] * z for x, z in zip(r, matrix[i])]
    return [round(r[-1], 9) for r in matrix]


def evaluate(data, weights, radius):
    errors = []
    widths = []
    hits = []
    for x, y in data:
        score = predict(x, weights)
        lo, hi = bounds(score, radius)
        hits.append(lo <= y <= hi)
        errors.append(abs(round(score) - y))
        widths.append(hi - lo)
    return {
        "sides": len(data),
        "mae": round(statistics.mean(errors), 3),
        "coverage": round(statistics.mean(hits) * 100, 2),
        "median_span": statistics.median(widths),
    }


def calibrate(root):
    groups = [[], [], []]
    dates = []
    for split, date, points, ranks in examples(root):
        dates.append(date)
        for color, y in enumerate(ranks, 1):
            groups[split].append((features(points, color), y))
    train, calibration, test = groups
    weights = fit(train)
    errors = sorted(abs(round(predict(x, weights)) - y) for x, y in calibration)
    radius = errors[math.ceil((len(errors) + 1) * 0.8) - 1]
    stats = {
        "games": [len(g) // 2 for g in groups],
        "from": min(dates),
        "to": max(dates),
        "test": evaluate(test, weights, radius),
        "labels": dict(sorted(Counter(RANKS[y].decode() for x, y in test).items())),
    }
    for name, lo, hi in [("5k-1k", 0, 4), ("1d-4d", 5, 8), ("5d-9d", 9, 13)]:
        stats[name] = evaluate([(x, y) for x, y in test if lo <= y <= hi], weights, radius)
    return {"weights": weights, "radius": radius, "stats": stats}


if __name__ == "__main__":
    data = calibrate(Path(sys.argv[1]))
    print(json.dumps(data["stats"]), data["radius"])
    Path(sys.argv[2]).write_text(
        '"""tools/fox_fit.py 生成的野狐历史落点回归系数和留出统计。"""\n\nCALIBRATION = '
        + json.dumps(data, indent=4, sort_keys=True)+"\n",encoding="utf8",newline="\n")
