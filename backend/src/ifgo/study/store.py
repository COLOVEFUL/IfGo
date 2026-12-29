"""一个应用仅有一份学习库。串行执行短事务，事务内不等待引擎。"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import sqlite3
import stat
import threading
import time
from contextlib import closing
from functools import cache
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ifgo.errors import OperationError
from ifgo.rules import IllegalMove
from ifgo.study.models import (
    DAY,
    Attempt,
    Card,
    Comparison,
    DueSummary,
    Question,
    Snapshot,
    StudyCatalog,
    StudyExport,
    WeekEntry,
    WeeklyLog,
    grade,
    require,
    verify_move,
)

SCHEMA = """
CREATE TABLE exercises (
  id TEXT PRIMARY KEY, source TEXT NOT NULL UNIQUE, active TEXT NOT NULL,
  archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1))
);
CREATE TABLE editions (
  id TEXT PRIMARY KEY, parent TEXT NOT NULL REFERENCES exercises ON DELETE CASCADE,
  number INTEGER NOT NULL, created INTEGER NOT NULL, snapshot TEXT NOT NULL,
  due INTEGER NOT NULL, stage INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0,
  UNIQUE(parent,number)
);
CREATE INDEX upcoming ON editions(due);
CREATE TABLE attempts (
  id TEXT PRIMARY KEY, edition TEXT NOT NULL REFERENCES editions ON DELETE CASCADE,
  body TEXT NOT NULL
);
CREATE INDEX history ON attempts(edition);
PRAGMA user_version=1;
"""


def schema_identity(db):
    # 比较 v1 的完整建表声明。单独执行 foreign_key_check 无法发现被删除的约束。
    query = """SELECT type,name,tbl_name,sql FROM sqlite_master
        WHERE name NOT LIKE 'sqlite_stat%' ORDER BY type,name"""
    return tuple(tuple(row) for row in db.execute(query))


@cache
def expected_schema():
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(SCHEMA)
        return schema_identity(db)


def check_structure(db):
    if (
        db.execute("PRAGMA user_version").fetchone()[0] != 1
        or schema_identity(db) != expected_schema()
    ):
        raise ValueError


def create_empty(path: Path):
    # 新库在同卷独立目录完成初始化，业务写入失败时正式位置仍有可备份的空库。
    with TemporaryDirectory(dir=path.parent, prefix=".new-study-") as tmp:
        staged = Path(tmp) / "study.db"
        with closing(sqlite3.connect(staged)) as db:
            db.executescript(SCHEMA)
            check_structure(db)
        staged.rename(path)


def checked_path(path: Path):
    for suffix in ("", "-journal", "-wal", "-shm"):
        candidate = path.with_name(path.name + suffix)
        if candidate.is_symlink() or (
            candidate.exists()
            and (
                not candidate.is_file()
                or candidate.lstat().st_nlink != 1
                or getattr(candidate.lstat(), "st_file_attributes", 0)
                & stat.FILE_ATTRIBUTE_REPARSE_POINT
            )
        ):
            raise OperationError(reason="storage", code="study.storage")


def row_for(db, key):
    row = db.execute(
        """SELECT e.*,x.archived,x.active,
    (SELECT count(*) FROM attempts WHERE edition=e.id) AS attempts
    FROM editions e JOIN exercises x ON x.id=e.parent WHERE e.id=?""",
        (key,),
    ).fetchone()
    require(row is not None)
    return row


def card(row, snap):
    d = snap.diagram
    return Card(
        exercise=row["parent"],
        edition=row["id"],
        number=row["number"],
        active=row["active"] == row["id"],
        archived=bool(row["archived"]),
        due=row["due"],
        stage=row["stage"],
        revision=row["revision"],
        n=len(d.moves) + 1,
        color=d.color,
        size=d.size,
        attempts=row["attempts"],
        created=row["created"],
    )


def history(db, key):
    return [
        Attempt.model_validate_json(r[0])
        for r in db.execute("SELECT body FROM attempts WHERE edition=? ORDER BY rowid DESC", (key,))
    ]


def answer(db, key):
    row = row_for(db, key)
    snap = Snapshot.model_validate_json(row["snapshot"])
    return Comparison(card=card(row, snap), answer=snap, history=history(db, key))


def view(db, key):
    row = row_for(db, key)
    snap = Snapshot.model_validate_json(row["snapshot"])
    return Question(
        card=card(row, snap), diagram=snap.diagram, grid=list(snap.diagram.board().grid)
    )


def due_summary(db, now):
    # 首页无需读取每道题目的局面和历史。
    count, upcoming = db.execute(
        """SELECT count(CASE WHEN e.due<=? THEN 1 END),
        min(CASE WHEN e.due>? THEN e.due END)
        FROM editions e JOIN exercises x ON x.active=e.id WHERE x.archived=0""",
        (now, now),
    ).fetchone()
    return DueSummary(count=count, now=now, upcoming=upcoming)


def catalog(db, now):
    rows = db.execute("""SELECT e.*,x.archived,x.active,
        (SELECT count(*) FROM attempts WHERE edition=e.id) AS attempts
        FROM editions e JOIN exercises x ON x.id=e.parent
        ORDER BY x.archived,e.due,e.created,e.number""")
    return StudyCatalog(
        now=now, cards=[card(r, Snapshot.model_validate_json(r["snapshot"])) for r in rows]
    )


def create(db, snap, now, base=None):
    snap.validate_board()
    identity = snap.identity()
    existing = db.execute("SELECT * FROM exercises WHERE source=?", (identity,)).fetchone()
    key = uuid4().hex
    if base:
        require(existing and row_for(db, base)["parent"] == existing["id"])
        parent = existing["id"]
        number = (
            db.execute("SELECT MAX(number) FROM editions WHERE parent=?", (parent,)).fetchone()[0]
            + 1
        )
    elif existing:
        return view(db, existing["active"]).card
    else:
        parent = uuid4().hex
        number = 1
        db.execute("INSERT INTO exercises(id,source,active) VALUES(?,?,?)", (parent, identity, key))
    db.execute(
        """INSERT INTO editions(id,parent,number,created,snapshot,due)
        VALUES(?,?,?,?,?,?)""",
        (key, parent, number, now, snap.model_dump_json(), now + DAY),
    )
    return view(db, key).card


def manage(db, req):
    row = row_for(db, req.edition)
    parent = row["parent"]
    if req.action == "delete":
        require(req.confirm)
        db.execute("DELETE FROM exercises WHERE id=?", (parent,))
        return
    if req.action == "activate":
        db.execute("UPDATE exercises SET active=? WHERE id=?", (req.edition, parent))
    else:
        require(req.action in {"archive", "restore"})
        db.execute("UPDATE exercises SET archived=? WHERE id=?", (req.action == "archive", parent))
    db.execute("UPDATE editions SET revision=revision+1 WHERE parent=?", (parent,))


def find(db, request_id):
    r = db.execute("SELECT body FROM attempts WHERE id=?", (request_id,)).fetchone()
    return Attempt.model_validate_json(r[0]) if r else None


def begin_attempt(db, req, now):
    row = row_for(db, req.edition)
    prior = find(db, req.request_id)
    if prior:
        require(all(getattr(prior, k) == v for k, v in req.model_dump().items()))
        return None
    require(
        row["active"] == req.edition and not row["archived"] and req.revision == row["revision"]
    )
    snap = Snapshot.model_validate_json(row["snapshot"])
    verify_move(snap.diagram, req)
    item = Attempt(**req.model_dump(), at=now, status="pending")
    db.execute(
        "INSERT INTO attempts VALUES(?,?,?)", (req.request_id, req.edition, item.model_dump_json())
    )
    return item, snap


def retry(db, key):
    item = find(db, key)
    require(item and item.status in {"interrupted", "unscored"})
    item.status = "pending"
    db.execute("UPDATE attempts SET body=? WHERE id=?", (item.model_dump_json(), key))
    return item, Snapshot.model_validate_json(row_for(db, item.edition)["snapshot"])


def finish(db, item, snap, estimate, now):
    current = find(db, item.request_id)
    require(current and current == item and current.status == "pending")
    row = row_for(db, item.edition)
    grade(snap, current, estimate)
    if (
        current.status == "scored"
        and row["revision"] == item.revision
        and row["active"] == item.edition
        and not row["archived"]
    ):
        passed = current.grade in {"preferred", "good"}
        stage = min(3, row["stage"] + 1) if passed else 0
        due = max(now, item.at) + DAY * (1, 3, 7, 14)[stage]
        result = db.execute(
            """UPDATE editions SET stage=?,due=?,revision=revision+1
                        WHERE id=? AND revision=?""",
            (stage, due, item.edition, item.revision),
        )
        current.advanced = result.rowcount == 1
        current.advanced_at = max(now, item.at) if current.advanced else None
    db.execute(
        "UPDATE attempts SET body=? WHERE id=?", (current.model_dump_json(), current.request_id)
    )
    return answer(db, item.edition)


def _contents(db):
    payload = [
        answer(db, x[0]).model_dump() for x in db.execute("SELECT id FROM editions ORDER BY rowid")
    ]
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return StudyExport(format=1, body=body, checksum=hashlib.sha256(body.encode()).hexdigest())


def decode_export(archive):
    rows = json.loads(archive.body)
    if not isinstance(rows, list):
        raise TypeError
    return [Comparison.model_validate(x) for x in rows]


def restore_export(db, archive):
    require(not db.execute("SELECT 1 FROM exercises LIMIT 1").fetchone())
    require(
        hashlib.sha256(archive.body.encode()).hexdigest() == archive.checksum,
        "study.invalid",
        reason="invalid",
    )
    decoded = decode_export(archive)
    for entry in decoded:
        c = entry.card
        if c.active:
            db.execute(
                "INSERT INTO exercises VALUES(?,?,?,?)",
                (c.exercise, entry.answer.identity(), c.edition, c.archived),
            )
    for entry in decoded:
        validate_schedule(entry)
        c, snap = entry.card, entry.answer
        snap.validate_board()
        source = db.execute("SELECT source FROM exercises WHERE id=?", (c.exercise,)).fetchone()
        if (
            not source
            or source[0] != snap.identity()
            or c.number < 1
            or c.revision < 0
            or not 0 <= c.stage <= 3
            or c.attempts != len(entry.history)
        ):
            raise ValueError
        db.execute(
            "INSERT INTO editions VALUES(?,?,?,?,?,?,?,?)",
            (
                c.edition,
                c.exercise,
                c.number,
                c.created,
                snap.model_dump_json(),
                c.due,
                c.stage,
                c.revision,
            ),
        )
        for a in reversed(entry.history):
            validate_history(a, c, snap)
            if a.status == "pending":
                a.status = "interrupted"
            db.execute(
                "INSERT INTO attempts VALUES(?,?,?)", (a.request_id, c.edition, a.model_dump_json())
            )
        if view(db, c.edition).card != c:
            raise ValueError
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError
    query = "SELECT parent FROM editions GROUP BY parent HAVING count(*)<>max(number)"
    if db.execute(query).fetchone():
        raise ValueError


def validate_schedule(entry):
    """由每个修订号唯一的生效作答重放间隔。版本切换也可使修订号前进。"""
    c = entry.card
    due, stage = c.created + DAY, 0
    previous = -1
    for item in reversed(entry.history):
        if item.status == "scored" and item.revision >= c.revision:
            raise ValueError
        if not item.advanced:
            if item.advanced_at is not None:
                raise ValueError
            continue
        if (
            not previous < item.revision < c.revision
            or item.status != "scored"
            or item.advanced_at is None
            or item.advanced_at < item.at
        ):
            raise ValueError
        previous = item.revision
        stage = min(3, stage + 1) if item.grade in {"preferred", "good"} else 0
        due = item.advanced_at + DAY * (1, 3, 7, 14)[stage]
    if (stage, due) != (c.stage, c.due) or c.revision >= 2147483647:
        raise ValueError


def validate_database(db):
    """只读检查真实表键与内容，再在独立内存库执行和文件导入相同的关系与重放检查。"""
    check_structure(db)
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise ValueError
    db.row_factory = sqlite3.Row
    for item in db.execute("SELECT * FROM exercises"):
        row = row_for(db, item["active"])
        snap = Snapshot.model_validate_json(row["snapshot"])
        if row["parent"] != item["id"] or snap.identity() != item["source"]:
            raise ValueError
    for row in db.execute("SELECT * FROM attempts"):
        attempt = Attempt.model_validate_json(row["body"])
        if (attempt.request_id, attempt.edition) != (row["id"], row["edition"]):
            raise ValueError
    with closing(sqlite3.connect(":memory:")) as probe:
        probe.row_factory = sqlite3.Row
        probe.execute("PRAGMA foreign_keys=ON")
        probe.executescript(SCHEMA)
        snapshot = _contents(db)
        restore_export(probe, snapshot)
    return snapshot


def dump(db):
    # 逐版查询前核对源库外键，孤立作答不能在导出时静默消失。
    return validate_database(db)


def validate_history(item, c, snap):
    if item.edition != c.edition or item.revision > c.revision:
        raise ValueError
    verify_move(snap.diagram, item)
    expected = item.model_copy(update={"grade": None, "loss": None, "estimate": None})
    if item.status in {"pending", "interrupted"}:
        if item.advanced or expected != item:
            raise ValueError
        return
    if (
        item.action != "reveal"
        and item.point in {snap.best, snap.played}
        and item.estimate != (snap.top if item.point == snap.best else snap.after)
    ):
        raise ValueError
    grade(snap, expected, item.estimate)
    if item != expected or (item.advanced and item.status != "scored"):
        raise ValueError


class StudyStore:
    def __init__(self, records: Path):
        self.path = records / "study.sqlite3"
        self.lock = threading.Lock()
        self.recover = True

    def _transaction(self, fn, args):
        with self.lock:
            checked_path(self.path)
            if not self.path.exists():
                if fn is due_summary:
                    return DueSummary(count=0, now=args[0], upcoming=None)
                create_empty(self.path)
            with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("BEGIN IMMEDIATE")
                check_structure(db)
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError
                if self.recover:
                    validate_database(db)
                    for row in db.execute("SELECT id,body FROM attempts").fetchall():
                        item = Attempt.model_validate_json(row["body"])
                        if item.status == "pending":
                            item.status = "interrupted"
                            db.execute(
                                "UPDATE attempts SET body=? WHERE id=?",
                                (item.model_dump_json(), row["id"]),
                            )
                result = fn(db, *args)
            self.recover = False
            return result

    async def run(self, fn, *args):
        try:
            task = asyncio.create_task(asyncio.to_thread(self._transaction, fn, args))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                # 工作线程无法被协程取消，释放数据根之前先等事务结束。
                with contextlib.suppress(Exception):
                    await task
                raise
        except sqlite3.IntegrityError as exc:
            raise OperationError(reason="invalid", code="study.invalid") from exc
        except (sqlite3.Error, OSError) as exc:
            raise OperationError(reason="storage", code="study.storage") from exc
        except (ValueError, IllegalMove, RecursionError, OverflowError, TypeError) as exc:
            raise OperationError(reason="invalid", code="study.invalid") from exc


def now():
    return int(time.time())


def week(db, current):
    # 多取一天，以便浏览器按当地午夜和夏令时划分日期。保留作答顺序及未评分占位。
    recent = db.execute(
        """SELECT a.body FROM attempts a JOIN exercises x ON x.active=a.edition
        WHERE x.archived=0 AND json_extract(a.body,'$.at') BETWEEN ? AND ?
        ORDER BY a.rowid""",
        (current - DAY * 8, current),
    )
    entries = []
    for row in recent:
        item = Attempt.model_validate_json(row["body"])
        scored = item.action != "reveal" and item.status == "scored"
        entries.append(
            WeekEntry(
                edition=item.edition,
                at=item.at,
                grade=item.grade if scored else None,
                loss=item.loss if scored else None,
            )
        )
    return WeeklyLog(entries=entries, now=current)
