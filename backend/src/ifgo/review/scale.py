"""人类选点参考的标尺。计算与传输使用同一档序。"""

from typing import Literal, get_args

StrengthScale = Literal["human-profile-v4"]
Rank = Literal[
    "20k", "15k", "10k", "5k", "1k", "1d", "2d", "3d", "4d", "5d", "6d", "7d", "8d", "9d"
]
(SCALE,) = get_args(StrengthScale)
RANKS = get_args(Rank)
MINIMUM = 16
SAMPLES = 32
QUERIES = SAMPLES * len(RANKS)
Scope = Literal["both", "black", "white"]
COLORS: dict[Scope, tuple[int, ...]] = {"both": (1, 2), "black": (1,), "white": (2,)}


def scope_for(colors: tuple[int, ...]) -> Scope | None:
    return next((scope for scope, sides in COLORS.items() if sides == colors), None)


STANDARD_GROUPS = 4
SMALL_GROUPS = 3
SYMMETRIES = 8
TIE = 0.02
TAIL_PERCENT = 15
