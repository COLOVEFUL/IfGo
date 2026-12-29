"""真实服务命令和独立目录验证个人记录不跨局，不占试下位。"""

import asyncio
import hashlib

from ifgo import main
from ifgo.backup import backup, restore
from ifgo.records import notes
from test_factory import call, engine, running


async def action(app, route, **params):
    state = await call(app)
    return await call(app, route, {"revision": state["session"]["revision"], **params})


async def mark(app, version="", n=1):
    before = await call(app)
    pos = before["game"]["position_id"]
    book = await action(app, "notebook/marks", position_id=pos, version=version, n=n, enabled=True)
    assert (await call(app))["session"]["revision"] == before["session"]["revision"]
    return book


def test_live_bookmarks_and_branch(tmp_path):
    root = tmp_path / "records"

    async def run():
        app = main.create_app(records=root, engine=engine())
        async with running(app):
            await call(app, "game/new", {"size": 9, "time_preset": "free"})
            await action(app, "game/move", point=0)
            page = await mark(app)
            assert page["marks"] == [1]
            await action(app, "game/undo")
            await action(app, "game/move", point=1)
            await action(app, "game/pass")
            page = await mark(app, page["version"], 2)
            assert page["marks"] == [2]
            await action(app, "game/suspend")
            await action(app, "game/restore")
            await action(app, "game/resign", color=1)
            saved = (await call(app))["game"]["saved_file"]
            version = hashlib.sha256((root / saved).read_bytes()).hexdigest()
            sgf = {"file": saved, "record_version": version}
            await action(app, "session/takeover", **sgf, moves=1, point=10)
            pos = (await call(app))["game"]["position_id"]
            book = await action(app, "notebook/branch", position_id=pos, text="试应一手")
            assert book["marks"] == [2]
            assert book["branches"][0]["moves"] == [{"color": 2, "point": 10}]
            edit = sgf | {"id": book["branches"][0]["id"], "version": book["version"]}
            changed = await call(app, "notebook/edit", edit | {"action": "edit", "text": "改一下"})
            await call(app, "notebook/edit", edit | {"action": "delete", "confirm": True}, 409)
            return sgf, changed

    sgf, changed = asyncio.run(run())
    folder = backup(root, tmp_path / "choice.json", tmp_path / "copy")
    target = restore(folder, tmp_path / "new", ("records",)) / "records"
    path = notes._path(target, notes._key(sgf["file"], sgf["record_version"]))
    assert notes._read(path).view().model_dump() == changed


def test_identical_fresh_game_cannot_inherit_marks(tmp_path):
    async def run():
        app = main.create_app(records=tmp_path, engine=engine())
        async with running(app):
            prior = None
            for i in range(2):
                await call(app, "game/new", {"size": 9, "time_preset": "free"})
                await action(app, "game/move", point=0)
                if not i:
                    await mark(app)
                await action(app, "game/resign", color=2)
                path = tmp_path / (await call(app))["game"]["saved_file"]
                raw = path.read_bytes()
                if prior is not None:
                    assert raw != prior
                prior = raw
                path.rename(tmp_path / f"moved-{i}.sgf")

    asyncio.run(run())


def test_branch_begins_at_first_different_move(tmp_path):
    record = tmp_path / "a.sgf"
    record.write_text("(;SZ[9];B[aa];W[bb];B[cc])")

    async def run():
        app = main.create_app(records=tmp_path, engine=engine())
        async with running(app):
            await action(
                app,
                "session/takeover",
                file=record.name,
                moves=1,
                point=10,
                record_version=hashlib.sha256(record.read_bytes()).hexdigest(),
            )
            await action(app, "game/move", point=21)
            pos = (await call(app))["game"]["position_id"]
            book = await action(app, "notebook/branch", position_id=pos, text="变化")
            assert book["branches"][0]["n"] == 2

    asyncio.run(run())
