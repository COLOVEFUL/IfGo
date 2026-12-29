"""统一库内路径、SGF 原始版本和分析读取边界。"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from ifgo import runtime
from ifgo.errors import OperationError, RecordError
from ifgo.review_cache import parse_analysis, read_analysis, review_opening
from ifgo.sgf import SgfGame, parse_sgf
from ifgo.wire.review import cached_analysis

if TYPE_CHECKING:
    from pathlib import Path


def _record_path(file_path: str) -> Path:
    """校验真实文件，并合并相对路径里的分隔符和点目录。"""
    folder = runtime.records_dir().resolve()
    f = (folder / file_path.replace("\\", "/")).resolve()
    if not f.is_relative_to(folder) or not f.is_file() or f.suffix.lower() != ".sgf":
        raise OperationError(reason="missing", code="record.not_found")
    return f


def _record_key(path: Path) -> str:
    return path.relative_to(runtime.records_dir().resolve()).as_posix()


def _read_record(file_path: str) -> tuple[bytes, Path, str]:
    f = _record_path(file_path)
    try:
        raw = f.read_bytes()
    except OSError as exc:
        raise OperationError(reason="missing", code="record.not_found") from exc
    return raw, f, hashlib.sha256(raw).hexdigest()


def _parse_record(raw: bytes) -> SgfGame:
    try:
        return parse_sgf(raw)
    except RecordError as exc:
        raise OperationError(reason="invalid", code=exc.code, params=exc.params) from exc
    except (ValueError, LookupError) as exc:
        raise OperationError(reason="invalid", code="record.invalid_sgf") from exc


def _load_record(file_path: str) -> tuple[SgfGame, Path, str]:
    raw, path, version = _read_record(file_path)
    return _parse_record(raw), path, version


def _read_review_analysis(f: Path, game: SgfGame) -> dict | None:
    return read_analysis(
        f, review_opening(game), game.size, len(game.moves) + 1, key=_record_key(f)
    )


def published_analysis(path: Path, game: SgfGame, version: str) -> tuple[dict | None, str | None]:
    """摘要与可见估值必须来自同一份已发布文件，旧曲线仍可只读展示。"""
    try:
        raw = path.with_suffix(".analysis.json").read_bytes()
    except OSError:
        return None, None
    key = _record_key(path)
    data = parse_analysis(raw, review_opening(game), game.size, len(game.moves) + 1, key=key)
    if not data or data.get("record_version", version) != version:
        return None, None
    result = cached_analysis(data)
    if (
        not result
        or result.get("file") != key
        or result.get("record_version") != version
        or result.get("pick_version") != 2
        or not result.get("visits")
        or not all((result.get(k) or "").strip() for k in ("fingerprint", "backend", "model"))
    ):
        return result, None
    return result, hashlib.sha256(raw).hexdigest()


def human_side(game: SgfGame, file: str) -> int | None:
    return None if file.replace("\\", "/").casefold().startswith("imported/") else game.player_color
