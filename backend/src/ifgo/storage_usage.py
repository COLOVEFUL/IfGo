"""用户确认清理前后的逐项清单。只清理可识别的分析派生物。"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import re
import stat
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Iterator

from pydantic import BaseModel, ConfigDict, Field

from ifgo import settings
from ifgo.errors import OperationError
from ifgo.review.strength_cache import read_snapshot
from ifgo.review_cache import _parse

SUFFIXES = {
    "strength": ".strength.json",
    "analysis": ".analysis.json",
    "partial": ".analysis.partial.ndjson",
}


class Measure(BaseModel):
    count: int = 0
    size: int = 0
    removable: int = 0
    stamp: str = ""


class Usage(BaseModel):
    records_dir: str
    models_dir: str
    records: Measure
    analysis: Measure
    strength: Measure
    partial: Measure
    study: Measure
    models: Measure


class CleanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    category: Literal["analysis", "partial", "strength"]
    stamp: str = Field(min_length=64, max_length=64)
    confirm: bool


def link(stat_result):
    return (
        stat.S_ISLNK(stat_result.st_mode)
        or getattr(stat_result, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def files(root: Path) -> Iterator[tuple]:
    if not root.exists() or link(root.lstat()):
        return
    for p in root.iterdir():
        try:
            info = p.lstat()
        except FileNotFoundError:
            continue
        if link(info):
            continue
        if stat.S_ISREG(info.st_mode):
            yield p, info
        elif stat.S_ISDIR(info.st_mode):
            yield from files(p)


def recognized(root, path, category):
    try:
        if category == "strength":
            snap = read_snapshot(path)
            return bool(
                snap
                and path.relative_to(root).as_posix().casefold()
                == Path(snap["file"]).with_suffix(".strength.json").as_posix().casefold()
            )
        if category == "partial":
            with path.open("rb") as stream:
                header = _parse(stream.readline(1024 * 1024))
        else:
            header = json.loads(path.read_bytes())
            if not isinstance(header, dict) or not isinstance(header.get("positions"), list):
                return False
        file = header.get("file") if isinstance(header, dict) else None
        version = header.get("record_version") if isinstance(header, dict) else None
        stem = path.relative_to(root).as_posix()[: -len(SUFFIXES[category])]
        return (
            isinstance(file, str)
            and file.replace("\\", "/").casefold() == (stem + ".sgf").casefold()
            and header.get("perspective") == "black"
            and isinstance(version, str)
            and bool(re.fullmatch("[0-9a-f]{64}", version))
        )
    except (ValueError, TypeError, RecursionError, FileNotFoundError):
        return False


def identity(info):
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size, info.st_ctime_ns


def measure_models(usage: Usage):
    names = {
        settings.LITE_MODEL_NAME,
        settings.LEGACY_LITE_MODEL_NAME,
        settings.STRONG_MODEL_NAME,
        settings.TRANSFORMER_MODEL_NAME,
        settings.HUMAN_MODEL_NAME,
    }
    folders = {settings.DOWNLOADED_DIR, settings.lite_model().parent}
    for folder in folders:
        if not folder.exists() or link(folder.lstat()):
            continue
        for name in names:
            path = folder / name
            if path.is_file():
                info = path.lstat()
                if not link(info):
                    usage.models.size += info.st_size
                    usage.models.count += 1


def inventory(root: Path):
    usage = Usage(
        records_dir=str(root.absolute()),
        models_dir=str(settings.DOWNLOADED_DIR),
        records=Measure(),
        analysis=Measure(),
        strength=Measure(),
        partial=Measure(),
        study=Measure(),
        models=Measure(),
    )
    candidates = {k: [] for k in SUFFIXES}
    for path, info in files(root):
        name = path.name.lower()
        if name.endswith(".sgf"):
            group = usage.records
        elif path.parent == root and name == "study.sqlite3":
            group = usage.study
        else:
            category = next((k for k, s in SUFFIXES.items() if name.endswith(s)), None)
            if not category:
                continue
            group = getattr(usage, category)
            if info.st_nlink == 1 and recognized(root, path, category):
                candidates[category].append((path, identity(info)))
        group.count += 1
        group.size += info.st_size
    for category, items in candidates.items():
        group = getattr(usage, category)
        group.removable = len(items)
        data = [(p.relative_to(root).as_posix(), key) for p, key in sorted(items)]
        group.stamp = hashlib.sha256(json.dumps(data).encode()).hexdigest()
    measure_models(usage)
    return usage, candidates


def inspect_space(root, req=None):
    try:
        usage, candidates = inventory(root)
        if req is None:
            return usage
        if not req.confirm or getattr(usage, req.category).stamp != req.stamp:
            raise OperationError(reason="conflict", code="space.changed")
        for path, key in candidates[req.category]:
            if any(
                link((root / part).lstat()) for part in path.relative_to(root).parents
            ) or not path.resolve().is_relative_to(root.resolve()):
                raise OperationError(reason="conflict", code="space.changed")
            info = path.lstat()
            if (
                link(info)
                or info.st_nlink != 1
                or identity(info) != key
                or not recognized(root, path, req.category)
            ):
                raise OperationError(reason="conflict", code="space.changed")
            path.unlink()
        return inventory(root)[0]
    except (OSError, RuntimeError) as exc:
        raise OperationError(reason="storage", code="space.failed") from exc


async def clear_analysis(app, root, req):
    jobs = app.reviews
    if not req.confirm:
        raise OperationError(reason="conflict", code="space.changed")
    if jobs.cleaning or jobs.active or jobs.controls or app.strength.active:
        raise OperationError(reason="conflict", code="space.busy")
    jobs.cleaning = True
    task = asyncio.create_task(asyncio.to_thread(inspect_space, root, req))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        with contextlib.suppress(OperationError):
            await task
        raise
    finally:
        if req.category == "strength":
            await app.strength.invalidate()
        if req.category == "analysis":
            jobs.recent.clear()
            await app.strength.invalidate()
            app.refresh_records()
        jobs.cleaning = False
