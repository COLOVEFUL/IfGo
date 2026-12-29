"""离线拟合历史快估。只导出汇总系数和分组误差，不保存账号、题面或原谱。"""

import json
from array import array
import sys
from pathlib import Path
import statistics

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.linalg import lsqr

from fox_fit import examples
from ifgo.review.fox_coefficients import CALIBRATION
from ifgo.review.fox_pattern import bounds, predict
from ifgo.review.fox_shapes import design, interval


def sparse_input(dataset):
    ids = {}
    labels = []
    legacy = []
    splits = []
    dates = []
    pointer = array("i", [0])
    columns = array("i")
    values = array("d")
    for group, date, points, ranks in examples(dataset):
        dates.append(date)
        for side, rank in enumerate(ranks, 1):
            row = design(points, side)
            labels.append(rank)
            splits.append(group)
            legacy.append(predict([row.get(k, 0) for k in range(62)], CALIBRATION["weights"]))
            for key, value in row.items():
                columns.append(ids.setdefault(key, len(ids)))
                values.append(value)
            pointer.append(len(columns))
    mat = csr_matrix((values, columns, pointer), shape=(len(labels), len(ids)))
    print("特征提取完成", mat.shape, mat.nnz, flush=True)
    return (
        mat,
        np.asarray(labels),
        np.asarray(splits),
        np.asarray(legacy),
        list(ids),
        [min(dates), max(dates)],
    )


def fit(matrix, y, keys):
    # 只在训练组选择出现于至少 120 个单方样本的特征。常数项单独拟合。
    keep = np.flatnonzero(np.asarray(matrix.getnnz(axis=0)) >= 120)
    x = matrix[:, keep]
    # 去均值后带截距拟合，线性算子避免稠密化。
    from scipy.sparse.linalg import LinearOperator

    xt = x.T.tocsr()

    def forward(v):
        z = x @ v
        return z - z.mean()

    def backward(v):
        return xt @ (v - v.mean())

    op = LinearOperator(x.shape, matvec=forward, rmatvec=backward, dtype=np.float64)
    beta = lsqr(op, y - y.mean(), damp=10.0, atol=1e-9, btol=1e-9, iter_lim=900)[0]
    offset = round(float(np.mean(y - x @ beta)), 9)
    weights = {keys[k]: round(float(b), 9) for k, b in zip(keep, beta, strict=True)}
    return offset, weights


def calibrate(center, labels):
    # 按预测分的校准组十分位划段。保留更多弱端样本，避免总体覆盖掩盖级位不足。
    edges = np.quantile(center, np.arange(1, 10) / 10)
    bins = np.searchsorted(edges, center)
    table = []
    for i in range(10):
        group = labels[bins == i]
        low, high = np.quantile(group, [0.05, 0.89], method="nearest")
        table.append([round(float(edges[i]), 9) if i < 9 else 1000, int(low), int(high)])
    return table


def report(labels, scores, ranges):
    errors = []
    hits = []
    widths = []
    for y, x, (a, b) in zip(labels, scores, ranges, strict=True):
        errors.append(abs(int(y) - max(0, min(13, round(float(x))))))
        hits.append(int(a <= y <= b))
        widths.append(int(b - a))
    return [
        len(hits),
        round(statistics.mean(errors), 3),
        round(100 * statistics.mean(hits), 2),
        statistics.median(widths),
        round(statistics.mean(widths), 3),
    ]


def run(root, target):
    matrix, labels, splits, legacy, keys, dates = sparse_input(root)
    train = splits == 0
    cal = splits == 1
    test = splits == 2
    bias, weights = fit(matrix[train], labels[train], keys)
    coefficients = np.array([weights.get(k, 0.0) for k in keys])
    centers = matrix @ coefficients + bias
    table = calibrate(centers[cal], labels[cal])
    stats = {"dates": dates, "games": [int((splits == i).sum()) // 2 for i in range(3)]}
    for name, lo, hi in [("all", 0, 13), ("5k-1k", 0, 4), ("1d-4d", 5, 8), ("5d-9d", 9, 13)]:
        at = test & (labels >= lo) & (labels <= hi)
        original = report(
            labels[at], legacy[at], [bounds(float(x), CALIBRATION["radius"]) for x in legacy[at]]
        )
        refined = report(labels[at], centers[at], [interval(x, table) for x in centers[at]])
        stats[name] = {"v2": original, "v3": refined}
    print(json.dumps(stats), len(weights), table, flush=True)
    export(target, bias, weights, table)


def export(target, bias, weights, table):
    lines = [
        '"""tools/fox_refine.py 生成的匿名历史统计表。"""',
        "",
        f"OFFSET = {bias}",
        "INTERVALS = [",
        *(f"    {line!r}," for line in table),
        "]",
        "WEIGHTS = {",
    ]
    lines.extend(f"    {k}: {v}," for k, v in sorted(weights.items()))
    target.write_text("\n".join(lines + ["}", ""]), encoding="utf8", newline="\n")


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
