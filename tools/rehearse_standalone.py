"""自包含包首次解压、移机、回退和损坏检查。只在独立临时目录操作。"""

import argparse
import json
import os
import shutil
import socket
import tempfile
from pathlib import Path
from urllib.parse import quote
from zipfile import ZipFile

from launch import verify
from rehearse import execute, service, wait


def exercise(package: Path, root: Path):
    unpack = root / "第一次 解压"
    with ZipFile(package) as archive:
        if archive.testzip() is not None:
            raise ValueError("压缩包完整性检查失败")
        archive.extractall(unpack)
    (folder,) = unpack.iterdir()
    manifest = json.loads((folder / "manifest.json").read_bytes())
    assert manifest["runtime"]["dependencies"]
    assert verify(folder)["build"] == manifest["identity"]["build"]
    assert not (folder / "backend/.venv").exists()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    home = root / "𠮷 中文 数据"
    env = {
        **os.environ,
        "IFGO_HOME": str(home),
        "PATH": str(Path(os.environ["SystemRoot"]) / "System32"),
        "UV_OFFLINE": "1",
        "PIP_NO_INDEX": "1",
        "UV_PYTHON_DOWNLOADS": "never",
        "HTTP_PROXY": "http://127.0.0.1:1",
        "HTTPS_PROXY": "http://127.0.0.1:1",
    }
    for tool in ("python.exe", "uv.exe", "node.exe"):
        assert not shutil.which(tool, path=env["PATH"])
    execute(folder, port, env, "--verify")
    with service(folder, port, env) as call:
        assert call()["game"] is None
        assert "复用" in execute(folder, port, env)
        execute(folder, port, env, "--backup", success=False)
        call(
            "game/new",
            {"size": 9, "mode": "ai", "ai_style": "rank", "difficulty": "10k"},
        )
        call("game/move", {"point": 40, "revision": call()["session"]["revision"]})
        wait(lambda: len(call()["game"]["moves"]) == 2)
        s = call()
        call(
            "notebook/marks",
            {
                "n": 1,
                "enabled": True,
                "position_id": s["game"]["position_id"],
                "revision": s["session"]["revision"],
                "version": "",
            },
        )
        call("game/resign", {"color": 1, "revision": call()["session"]["revision"]})
        name = call()["game"]["saved_file"]
        detail = call("records/" + quote(name))
        version = detail["record_version"]
        query = {"file": name, "record_version": version}
        suffix = "?file=" + quote(name) + "&record_version=" + version
        assert call("notebook/record" + suffix)["marks"] == [1]
        call("review/analyze", query)
        wait(lambda: call("review/snapshot" + suffix)["job"]["status"] == "done", 90)
        analysis = call("records/" + quote(name))["analysis"]
        assert len(analysis["positions"]) == 3
        before, after = analysis["positions"][:2]
        best = before["best"]

        def pair(entry):
            return [entry["winrate_black"], entry["score_lead_black"]]

        exercise = {
            **query,
            **{k: analysis[k] for k in ("model", "visits", "backend", "fingerprint")},
            "n": 1,
            "point": 40,
            "basis": {
                "point": best["point"],
                "before": pair(before),
                "best": pair(best),
                "after": pair(after),
            },
        }
        reply = call("review/spar", exercise | {"sequence": [40]})
        assert len(reply["moves"]) == 2 and reply["moves"][1]["color"] == 2
        assert call()["game"]["saved_file"] == name
        print("真实 AI 短局应手", analysis["model"], reply["visits"], flush=True)
        call("game/new", {"size": 13})
        call("game/move", {"point": 0, "revision": call()["session"]["revision"]})
        saved = call()["game"]["id"]
        call(
            "session/takeover",
            {
                **query,
                "moves": 1,
                "decision": "suspend",
                "revision": call()["session"]["revision"],
            },
        )
        trial = call()["game"]["id"]
    moved = root / "𠮷 移机 版本"
    shutil.copytree(folder, moved)
    execute(moved, port, env, "--offline", "--backup")
    archive = next((home / "backups").glob("*/manifest.json")).parent
    execute(moved, port, env, "--check-backup", str(archive))
    forbidden = moved / "程序内 不可恢复"
    execute(
        moved,
        port,
        env,
        "--restore",
        str(archive),
        "--target",
        str(forbidden),
        success=False,
    )
    assert not forbidden.exists()
    target = root / "独立 恢复"
    execute(moved, port, env, "--restore", str(archive), "--target", str(target))
    execute(
        moved,
        port,
        env,
        "--restore",
        str(archive),
        "--target",
        str(target),
        success=False,
    )
    with service(moved, port, {**env, "IFGO_HOME": str(target)}) as call:
        info = call()["session"]
        assert info["paused"]["id"] == saved and info["trials"][0]["id"] == trial
        assert call("notebook/record" + suffix)["marks"] == [1]
        assert call("records/" + quote(name))["record_version"] == version
    for boot in ("runtime/python312.dll", "tools/launch.py"):
        path = moved / boot
        original = path.read_bytes()
        try:
            path.write_bytes(b"")
            execute(moved,port,env,"--verify",success=False)
        finally:
            path.write_bytes(original)
    receipt = moved / "manifest.json"
    original = receipt.read_bytes()
    try:
        for update in (
            {"format": 0},
            {"runtime": None},
            {"runtime": manifest["runtime"] | {"dependencies": []}},
            {"runtime": manifest["runtime"] | {"python": "3.12.04"}},
        ):
            receipt.write_text(json.dumps(manifest | update), encoding="utf-8")
            execute(moved, port, env, "--verify", success=False)
    finally:
        receipt.write_bytes(original)
    for relative in (
        "runtime/packages/uvicorn/__init__.py",
        "frontend/dist/index.html",
        "runtime/python.exe",
        "runtime/python312._pth",
        "manifest.json",
    ):
        member = moved / relative
        hold = member.with_suffix(".broken")
        member.rename(hold)
        try:
            execute(moved, port, env, "--verify", success=False)
        finally:
            hold.rename(member)
        verify(moved)
    print(
        "验证通过：离线首次解压、CPU 落子、书签、终局、整谱、移机、备份与恢复、损坏拒绝。"
    )
    print("未断开物理网络，使用本机系统运行库和隔离 PATH。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("package", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ifgo-offline-") as tmp:
        exercise(args.package.resolve(), Path(tmp).resolve())
