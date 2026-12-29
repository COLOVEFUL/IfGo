"""在本机按本人确认的分组归档。替换版本需要重选，读取不自动扩充。"""

import os
import stat
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ifgo import runtime
from ifgo.errors import OperationError
from ifgo.records.source import human_side
from ifgo.review.strength import source_for
from ifgo.wire.growth import GrowthBook


def check(ok, reason="conflict"):
    if not ok:
        raise OperationError(reason=reason, code="growth.stale")


def path_for_book():
    root = runtime.records_dir().resolve()
    path = root / ".growth-v1.json"
    if os.path.lexists(path):
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise OperationError(reason="storage", code="growth.storage")
    return path


def save(path: Path, book: GrowthBook):
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(book.model_dump_json().encode())
            f.flush()
            os.fsync(f.fileno())
            f.close()
            temp.replace(path)
        finally:
            f.close()
            temp.unlink(missing_ok=True)


def revise(book, req):
    rows = {e.file: e for e in book.entries}
    if req.action == "add":
        check(req.entries, "invalid")
        for entry in req.entries:
            src = source_for(entry.file, entry.version, entry.analysis)
            human = human_side(src.game, src.file)
            check(
                src.file == entry.file
                and (not human or (entry.opponent == "ai" and entry.side == human))
            )
            check(entry.opponent != "ai" or entry.rank.strip(), "invalid")
            rows[entry.file] = entry
    elif req.action == "remove":
        check(req.entries, "invalid")
        for entry in req.entries:
            check(rows.get(entry.file) == entry)
            rows.pop(entry.file)
    else:
        check(not req.entries, "invalid")
        rows.clear()
    return GrowthBook(format=1, revision=uuid4().hex, entries=list(rows.values()))


def transact(lock, req=None):
    # 工作线程持锁至写完，HTTP 中途取消也不会与下一次写入交错。
    with lock:
        try:
            path = path_for_book()
            book = (
                GrowthBook.model_validate_json(path.read_bytes(), strict=True)
                if path.exists()
                else GrowthBook(format=1, revision="", entries=[])
            )
            if req is None:
                return book
            check(req.revision == book.revision)
            updated = revise(book, req)
            save(path_for_book(), updated)
            return updated
        except (OSError, ValueError, RecursionError, RuntimeError) as exc:
            raise OperationError(reason="storage", code="growth.storage") from exc
