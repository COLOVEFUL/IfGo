"""基于公开历史样本的轻量参考。与 Human SL 及整谱分析无依赖。"""

from ifgo.errors import OperationError
from ifgo.records.source import _load_record, _read_record, _record_key, human_side
from ifgo.review.fox_coefficients import CALIBRATION
from ifgo.review.fox_pattern import WINDOW, bounds, features, predict
from ifgo.rules import BLACK, WHITE
from ifgo.wire.review import FoxReference, FoxSide

LABELS = ("5K", "4K", "3K", "2K", "1K", *(f"{n}D" for n in range(1, 10)))


def evaluate(game, key):
    human = human_side(game, key)
    opening = game.moves[:WINDOW]
    special = (
        game.size != 19
        or game.initial_player != BLACK
        or game.initial_stones
        or game.handicap
        or any(p is None or side != 1 + i % 2 for i, (side, p) in enumerate(opening))
    )
    results = []
    for side in (BLACK, WHITE):
        if human and human != side:
            results.append(FoxSide(color=side, status="ai", moves=0))
        elif special or len(opening) < WINDOW:
            results.append(
                FoxSide(color=side, status="unsupported" if special else "short", moves=0)
            )
        else:
            row = features([p for _, p in opening], side)
            score = predict(row, CALIBRATION["weights"])
            lower, upper = bounds(score, CALIBRATION["radius"])
            results.append(
                FoxSide(
                    color=side,
                    status="ok",
                    low=LABELS[lower],
                    high=LABELS[upper],
                    moves=WINDOW // 2,
                )
            )
    return results


def reference(file, version):
    game, path, current = _load_record(file)
    if version != current:
        raise OperationError(reason="conflict", code="record.stale")
    sides = evaluate(game, _record_key(path))
    if _read_record(file)[1:] != (path, version):
        raise OperationError(reason="conflict", code="record.stale")
    return FoxReference(record_version=version, sides=sides)
