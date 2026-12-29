"""基于落点历史的局部形状和距离统计。局面与其旋转、镜像得到相同特征。"""

from functools import cache

from ifgo.review.fox_pattern import WINDOW, distances, features


@cache
def _neighborhood():
    table = []
    for p in range(361):
        x, y = p % 19, p // 19
        cells = [
            (
                p + dx + 19 * dy,
                tuple(
                    2 * ((i + 2) * 5 + j + 2)
                    for a, b in ((dx, dy), (dy, dx))
                    for i in (-a, a)
                    for j in (-b, b)
                ),
            )
            for dx in range(-2, 3)
            for dy in range(-2, 3)
            if (dx or dy) and 0 <= x + dx < 19 and 0 <= y + dy < 19
        ]
        table.append(cells)
    return table


def _shape(cells, grid, color):
    # 两位表示己方或对方历史落点，取八个对称方向的最小编码。
    codes = [0] * 8
    for q, shifts in cells:
        stone = grid[q]
        if stone:
            kind = 1 if stone == color else 2
            for j, shift in enumerate(shifts):
                codes[j] |= kind << shift
    return min(codes)


def design(points, color):
    out = {i: x for i, x in enumerate(features(points, color)) if x}
    grid = [0] * 361
    distance = distances()
    neighborhood = _neighborhood()
    for i, p in enumerate(points[:WINDOW]):
        if i % 2 + 1 == color:
            ds = distance[p]
            a, b = sorted((min(p % 19, 18 - p % 19), min(p // 19, 18 - p // 19)))
            last = min(ds[points[i - 1]], 36) if i else 36
            own = min([36, *(ds[q] for q in points[color - 1 : i : 2])])
            other = min([36, *(ds[q] for q in points[2 - color : i : 2])])
            frame = min(i // 12, 4)
            # 落子次序、距边、上手、己方和对方最近落点的联合计数。
            shape = _shape(neighborhood[p], grid, color)
            for key in (
                100 + frame * 100 + a * 10 + b,
                1000 + frame * 40 + last,
                2000 + a * 1600 + 40 * own + other,
                20000 + frame * 1600 + 40 * own + other,
                30000 + frame * 1600 + 40 * last + own,
                40000 + frame * 1600 + 40 * last + other,
                50000 + last * 100 + 10 * a + b,
                60000 + own * 100 + 10 * a + b,
                70000 + other * 100 + 10 * a + b,
                80000 + int(i < 12) * 1600 + own * 40 + other,
                (1 << 50) + shape,
                ((2 + min(a, 4)) << 50) + shape,
                ((7 + min(i // 30, 3)) << 50) + shape,
                ((11 + min(last, 10)) << 50) + shape,
            ):
                out[key] = out.get(key, 0) + 1
        grid[p] = i % 2 + 1
    return out


def score(row, weights, offset):
    return offset + sum(weights.get(k, 0.0) * n for k, n in row.items())


def interval(center, table):
    for edge, low, high in table:
        if center <= edge:
            return low, high
    return table[-1][1], table[-1][2]
