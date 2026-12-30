"""每份棋谱缓存最近一次有效的终态。拒绝不完整、损坏或失配的数据。"""

import hashlib
import json
import os
import stat
import tempfile
from contextlib import suppress
from pathlib import Path

from ifgo.review.scale import COLORS, RANKS
from ifgo.wire.review import StrengthSnapshot

SUFFIX = ".strength.json"


def _digest(payload):
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def _legacy_side(side, color):
    if not isinstance(side, dict) or side.get("color") != color:
        return False
    if set(side).difference({"color", "eligible", "extra", "sampled", "status", "reason", "ranks"}):
        return False
    if side.get("status") not in {
        "estimated",
        "indistinct",
        "ready",
        "unsupported",
        "ai",
        "too_short",
        "unavailable",
    }:
        return False
    ranks = side.get("ranks")
    estimated = side.get("status") == "estimated"
    finished = estimated or side.get("status") == "indistinct"
    if (
        not isinstance(ranks, list)
        or bool(ranks) != estimated
        or len(ranks) > 2
        or ranks == [RANKS[0], RANKS[-1]]
        or (not finished and side.get("sampled") != 0)
        or any(r not in RANKS for r in ranks)
        or (len(ranks) == 2 and RANKS.index(ranks[0]) >= RANKS.index(ranks[1]))
    ):
        return False
    return not finished or (
        type(side.get("sampled")) is int
        and 16 <= side["sampled"] <= 32
        and type(side.get("eligible")) is int
        and side["sampled"] == min(32, side["eligible"])
    )


def _legacy(snap):
    # V4 只用来识别可清理、可原位更新的旧派生文件，从不当成新版估算。
    if not isinstance(snap, dict) or snap.get("scale") != "human-profile-v4":
        return False
    if (
        snap.get("state") != "done"
        or snap.get("error") is not None
        or snap.get("scope") not in COLORS
        or type(snap.get("seq")) is not int
        or snap["seq"] < 1
        or set(snap).difference(StrengthSnapshot.model_fields.keys() - {"model_key"})
        or not all(
            isinstance(snap.get(k), str) and snap[k]
            for k in ("file", "record_version", "analysis_revision", "basis", "job_id")
        )
        or not isinstance(snap.get("sides"), list)
        or len(snap["sides"]) != 2
    ):
        return False
    total = 0
    for color, side in enumerate(snap["sides"], 1):
        if not _legacy_side(side, color):
            return False
        if color in COLORS[snap["scope"]]:
            if side["status"] not in {"estimated", "indistinct"}:
                return False
            total += side["sampled"] * len(RANKS)
    return total == snap.get("completed") == snap.get("total")


def read_snapshot(path: Path):
    try:
        info = path.lstat()
        if (
            info.st_size > 16384
            or info.st_nlink != 1
            or not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            return None
        data = json.loads(path.read_bytes())
        if not isinstance(data, dict) or data.get("format") != "ifgo-strength-1":
            return None
        snap = data["result"]
        if data["checksum"] != _digest(snap):
            return None
        if _legacy(snap):
            return snap
        model = StrengthSnapshot.model_validate(snap, strict=True)
        if model.state == "done" and model.error is None:
            return snap
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return None
    return None


def restore(record, base):
    if not base["basis"]:
        return None
    snap = read_snapshot(record.with_suffix(SUFFIX))
    if not snap or any(
        snap.get(k) != base[k]
        for k in ("file", "record_version", "analysis_revision", "basis", "scale", "model_key")
    ):
        return None
    for old, new in zip(snap["sides"], base["sides"], strict=True):
        if any(old.get(k) != new.get(k) for k in ("color", "eligible", "extra")):
            return None
        if old["status"] != new["status"] and (
            new["status"] != "ready" or old["status"] not in ("estimated", "indistinct")
        ):
            return None
    return {**snap, "from_disk": True}


def discard(record):
    path = record.with_suffix(SUFFIX)
    snap = read_snapshot(path)
    if snap and Path(snap["file"]).name == record.name:
        with suppress(OSError):
            path.unlink()


def publish(record, snap):
    # 与完成状态在同一轮发布，仅一个小型终态。写失败仍可使用内存结果。
    path = record.with_suffix(SUFFIX)
    temp = None
    try:
        if os.path.lexists(path):
            existing = read_snapshot(path)
            if not existing or existing["file"] != snap["file"]:
                return False
        content = {"format": "ifgo-strength-1", "result": snap, "checksum": _digest(snap)}
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temp = Path(out.name)
            out.write(json.dumps(content, separators=(",", ":")).encode())
        temp.replace(path)
    except OSError:
        if temp:
            with suppress(OSError):
                temp.unlink()
        return False
    return True
