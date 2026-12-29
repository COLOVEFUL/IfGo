"""十九路快估。只读取前 120 手落点，不取棋谱标签、身份、胜负或 AI 分析。"""

from functools import cache

WINDOW = 120


@cache
def distances():
    return [
        [(i % 19 - j % 19) ** 2 + (i // 19 - j // 19) ** 2 for j in range(361)] for i in range(361)
    ]


def features(points, color):
    """每色分前 10 手、其后 50 手统计落点和与历史落点的空间关系。"""
    distance = distances()
    row = []
    for begin, end in [(0, 20), (20, WINDOW)]:
        scores = [0] * 31
        for i in range(begin + color - 1, end, 2):
            p = points[i]
            x, y = p % 19, p // 19
            a, b = sorted((min(x, 18 - x) + 1, min(y, 18 - y) + 1))
            near = distance[p]
            last = near[points[i - 1]] if i else 1000
            own = [near[q] for q in points[:i][color - 1 :: 2]]
            other = [near[q] for q in points[:i][2 - color :: 2]]
            friends, enemies = min(own, default=1000), min(other, default=1000)
            flags = (
                a <= 2,
                a == 3,
                a == 4,
                a >= 6,
                b <= 4,
                b >= 8,
                (a, b) == (4, 4),
                (a, b) == (3, 4),
                (a, b) == (3, 3),
                last == 1,
                last <= 5,
                last >= 49,
                last >= 121,
                friends == 1,
                friends == 2,
                friends == 4,
                friends == 5,
                friends == 9,
                enemies == 1,
                enemies == 2,
                enemies == 4,
                enemies == 5,
                friends >= 16,
                enemies >= 16,
                min(enemies, friends) >= 9,
                own.count(1) >= 2,
                other.count(1) >= 2,
                friends <= 2 and enemies <= 2,
                friends > 5 and enemies == 1,
                sum(d <= 8 for d in own),
                sum(d <= 8 for d in other),
            )
            for j, value in enumerate(flags):
                scores[j] += value
        row.extend(scores)
    return row


def predict(row, weights):
    return min(
        13.0, max(0.0, weights[-1] + sum(v * w for v, w in zip(row, weights[:-1], strict=True)))
    )


def bounds(prediction, radius):
    return max(0, round(prediction) - radius), min(13, round(prediction) + radius)
