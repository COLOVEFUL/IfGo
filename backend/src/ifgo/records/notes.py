"""本机书签与试下分支。单服务持有目录锁，同步比较版本并原子替换。"""

import hashlib
import json
import os
import stat
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from uuid import uuid4

from pydantic import Field

from ifgo import runtime
from ifgo.errors import OperationError
from ifgo.game import GameSession
from ifgo.records.source import _load_record, _record_key
from ifgo.rules import Board, IllegalMove, opponent
from ifgo.sgf import RecordFile
from ifgo.wire.common import Wire
from ifgo.wire.notes import Branch, BranchRequest, EditNote, MarkRequest, Notebook
from ifgo.wire.review import RecordMove


class Page(Wire):
    format: Literal[1] = 1
    version: str = ""
    marks: dict[int, str] = Field(default_factory=dict)
    branches: list[Branch] = Field(default_factory=list)

    def view(self, marks: list[int] | None = None) -> Notebook:
        return Notebook(
            version=self.version,
            marks=sorted(self.marks if marks is None else marks),
            branches=self.branches,
        )


def _key(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _path(root: Path, key: str) -> Path:
    # 键仅由服务端生成。拒绝链接，破损数据不回落为空本。
    path = root / f".notes-{key}.json"
    if path.is_symlink() or (
        path.exists()
        and (
            not path.is_file()
            or path.lstat().st_nlink != 1
            or getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        )
    ):
        raise ValueError
    return path


def _read(path: Path) -> Page:
    if not path.exists():
        return Page()
    return Page.model_validate_json(path.read_bytes())


def _write(path: Path, page: Page) -> Notebook:
    page.version = uuid4().hex
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(page.model_dump_json().encode())
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            temp.replace(path)
        finally:
            handle.close()
            temp.unlink(missing_ok=True)
    return page.view()


def protect(fn: Callable, *args) -> Notebook:
    try:
        return fn(*args)
    except (ValueError, OSError, OverflowError) as exc:
        raise OperationError(reason="storage", code="notes.storage") from exc


def _require(valid: object):
    if not valid:
        raise OperationError(reason="conflict", code="notes.stale")


def _marks(page: Page, moves: list[tuple[int, int | None]]) -> dict[int, str]:
    return {
        n: stamp
        for n, stamp in page.marks.items()
        if 0 < n <= len(moves) and stamp == _key(moves[:n])
    }


def _game(position: str, revision: str | None = None) -> GameSession:
    state = runtime.current_state()
    game = state.game
    if (
        not game
        or game.position_id() != position
        or (revision is not None and state.revision != revision)
    ):
        raise OperationError(reason="conflict", code="game.stale")
    return game


def bookmarks(position: str, req: MarkRequest | None = None) -> Notebook:
    game = _game(position, req.revision if req else None)
    _require(not game.cfg.takeover and game.status != "ended")
    path = _path(runtime.records_dir(), _key("live", game.id))
    page = _read(path)
    moves = [(m.color, m.point) for m in game.moves]
    page.marks = _marks(page, moves)
    if not req:
        return page.view()
    _require(page.version == req.version and req.n <= len(moves))
    _require(game.cfg.ai_color() != moves[req.n - 1][0])
    if req.enabled:
        page.marks[req.n] = _key(moves[: req.n])
    else:
        page.marks.pop(req.n, None)
    return _write(path, page)


def bind_marks(root: Path, game_id: str, record: RecordFile):
    # 使用已固定的待存字节和目标路径。重启重试不复制另一个版本，也不修改 SGF。
    live = _path(root, _key("live", game_id))
    if not live.exists():
        return
    version = hashlib.sha256(record.content.encode()).hexdigest()
    path = _path(root, _key(f"{record.day}/{record.filename}", version))
    page = _read(path)
    live_page = _read(live)
    if page.marks != live_page.marks:
        page.marks = live_page.marks
        _write(path, page)


def _source(file: str, version: str):
    sgf, origin, digest = _load_record(file)
    _require(version == digest)
    path = _path(runtime.records_dir(), _key(_record_key(origin), digest))
    page = _read(path)
    page.marks = _marks(page, sgf.moves)
    for branch in page.branches:
        if branch.n > len(sgf.moves):
            raise ValueError
        board = Board(
            sgf.size, sgf.komi, initial_stones=sgf.initial_stones, initial_player=sgf.initial_player
        )
        turn = sgf.initial_player
        try:
            for c, p in sgf.moves[: branch.n]:
                board.play(c, p)
                turn = opponent(c)
            for m in branch.moves:
                if m.color != turn:
                    raise ValueError
                board.play(m.color, m.point)
                turn = opponent(m.color)
        except IllegalMove as exc:
            raise ValueError from exc
    return sgf, path, page


def notebook(file: str, version: str) -> Notebook:
    return _source(file, version)[2].view()


def save_line(req: BranchRequest) -> Notebook:
    game = _game(req.position_id, req.revision)
    source = game.cfg.review_source
    if not game.cfg.takeover or not source or not game.review_version:
        raise OperationError(reason="conflict", code="notes.stale")
    sgf, path, page = _source(source[0], game.review_version)
    moves = [(m.color, m.point) for m in game.moves]
    n = 0
    while n < min(len(moves), len(sgf.moves)) and moves[n] == sgf.moves[n]:
        n += 1
    if n == len(moves) or not req.text.strip():
        raise OperationError(reason="invalid", code="notes.empty")
    line = [RecordMove.model_validate({"color": c, "point": p}) for c, p in moves[n:]]
    if any(x.n == n and x.moves == line and x.text == req.text.strip() for x in page.branches):
        return page.view()
    page.branches.append(Branch(id=uuid4().hex, n=n, text=req.text.strip(), moves=line))
    return _write(path, page)


def edit_line(req: EditNote) -> Notebook:
    _, path, page = _source(req.file, req.record_version)
    _require(page.version == req.version)
    target = next((b for b in page.branches if b.id == req.id), None)
    if target is None:
        raise OperationError(reason="conflict", code="notes.stale")
    if req.action == "delete":
        _require(req.confirm)
        page.branches.remove(target)
    else:
        if not req.text.strip():
            raise OperationError(reason="invalid", code="notes.empty")
        target.text = req.text.strip()
    return _write(path, page)
