"""只用程序、权重和有效配置标识分析来源，忽略本机位置。"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

RULES = "chinese"


def engine_files(exe: Path, model: Path, config: Path) -> tuple[str, ...] | None:
    try:
        parts = []
        for path in (exe, model, config):
            with path.open("rb") as stream:
                parts.append(hashlib.file_digest(stream, "sha256").hexdigest())
    except OSError:
        return None
    return tuple(parts)


def analysis_id(
    files: tuple[str, ...], backend: str, version: str | None, options: list[str]
) -> str:
    payload = [1, files, backend, version, options, RULES, "ownership"]
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def human_id(path: Path | None) -> str | None:
    """可选人类模型独立核实，不改变主网整谱的复用条件。"""
    if path is None:
        return None
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError:
        return None
