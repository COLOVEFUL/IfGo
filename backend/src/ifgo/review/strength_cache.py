"""每份棋谱缓存最近一次有效的终态。拒绝不完整、损坏或失配的数据。"""

import hashlib
import json
import os
import stat
import tempfile
from contextlib import suppress
from pathlib import Path

from ifgo.wire.review import StrengthSnapshot

SUFFIX = ".strength.json"


def _digest(payload):
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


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
        snap[k] != base[k]
        for k in ("file", "record_version", "analysis_revision", "basis", "scale")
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
        if os.path.lexists(path) and read_snapshot(path) is None:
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
