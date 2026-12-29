"""Windows 启动器。随包仅需标准库，准备完成后可直接使用本包的解释器。"""

import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = {"app": "IfGo", "protocol": 4, "build": "source"}
APP_META = '<meta name="application-name" content="IfGo"'


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inventory(root):
    files = {}
    for folder, dirs, names in os.walk(root):
        base = Path(folder)
        if base == root / "backend" and ".venv" in dirs:
            dirs.remove(".venv")
        for name in names:
            path = base / name
            key = path.relative_to(root).as_posix()
            if key != "manifest.json":
                files[key] = sha(path)
    return dict(sorted(files.items()))


def build_digest(metadata):
    # 元数据与发行文件分开核对，避免把清单自身纳入循环摘要。
    fields = {k:v for k,v in metadata.items() if k != "files"}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def verify(root):
    expected = json.loads((root / "manifest.json").read_text("utf-8"))
    if not isinstance(expected,dict) or type(expected.get("format")) is not int or expected["format"] != 1:
        raise ValueError("发行清单格式无效")
    actual = inventory(root)
    if "runtime" in expected or (root / "runtime").exists():
        required = ("runtime/python.exe", "runtime/python312.dll", "runtime/python312._pth",
                    "runtime/LICENSE.txt", "runtime/packages/uvicorn/__init__.py")
        if (not isinstance(expected.get("runtime"),dict) or not expected["runtime"].get("dependencies")
            or any(f not in actual for f in required)
            or (root/"runtime/build.sha256").read_text("ascii").strip() != build_digest(expected)):
            raise ValueError("自包含运行时或清单不完整")
    for path in sorted(set(actual) | set(expected["files"])):
        if actual.get(path) != expected["files"].get(path):
            raise ValueError(f"文件缺失、多余或已改变 {path}")
    identity = json.loads((root / "release.json").read_text("utf-8"))
    if identity != expected["identity"] or any(
        identity[k] != SOURCE[k] for k in ("app", "protocol")
    ):
        raise ValueError("构建清单与服务标识不符")
    dist = root / "frontend/dist"
    html = (dist / "index.html").read_text("utf-8")
    if APP_META not in html:
        raise ValueError("静态入口与应用名称不符")
    assets = re.findall(r'(?:src|href)="/(assets/[^"]+)"', html)
    if not assets or not all((dist / path).is_file() for path in assets):
        raise ValueError("静态入口引用缺失")
    if not any(identity["build"] in f.read_text("utf-8") for f in dist.rglob("*.js")):
        raise ValueError("静态页面构建版本不符")
    return identity


def probe(port):
    # Windows 上 connect 到空端口也可能在拒绝前超时，先以排他绑定确认空闲。
    with socket.socket() as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            pass
        else:
            return None
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        client.connect()
    except ConnectionRefusedError:
        return None
    except OSError:
        return {}
    try:
        client.request("GET", "/api/build")
        reply = client.getresponse()
        if reply.status != 200:
            return {}
        body = json.loads(reply.read(4096))
        return body if isinstance(body, dict) else {}
    except (http.client.HTTPException, OSError, ValueError):
        return {}
    finally:
        client.close()


@contextmanager
def launch_lock(home):
    # 仅覆盖准备、探测和启动期，第二次双击等待第一次握手。
    import msvcrt

    home.mkdir(parents=True, exist_ok=True)
    with (home / ".launch.lock").open("a+b") as f:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def verify_data_root(port,identity,home):
    # 构建相同也可能来自另一个数据根，不能把两个独立窗口接到同一盘。
    client=http.client.HTTPConnection("127.0.0.1",port,timeout=5)
    try:
        client.request("POST","/api/storage/location",b"",{
            "Origin":f"http://127.0.0.1:{port}",
            "X-IfGo-Build":f"{identity['build']}/{identity['protocol']}",
        })
        response=client.getresponse()
        body=json.loads(response.read(65536)) if response.status==200 else None
        location=body.get("records_dir") if isinstance(body,dict) else None
        if not isinstance(location,str) or Path(location).resolve()!=(home/"records").resolve():
            raise ValueError("端口已被其他数据目录占用，请选择空闲端口")
    finally:
        client.close()


class StaleSession(ValueError):
    """用户确认期间会话已变化。"""


def local_command(port,identity,path,data=None):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    try:
        headers = {
            "Origin": f"http://127.0.0.1:{port}",
            "Content-Type": "application/json",
            "X-IfGo-Build": f"{identity['build']}/{identity['protocol']}",
        }
        client.request(
            "POST" if data else "GET",
            "/api/" + path,
            json.dumps(data).encode() if data else None,
            headers,
        )
        response = client.getresponse()
        if response.status == 409:
            detail = json.load(response).get("detail", {})
            if isinstance(detail,dict) and detail.get("code")=="game.stale":
                raise StaleSession
        if response.status != 200:
            raise ValueError(f"旧服务拒绝退出，原进程保持运行。HTTP {response.status}")
        return json.load(response)
    finally:
        client.close()


def stop_source(port, identity=SOURCE, *, revision=None):
    """桌面窗口必须沿用用户确认前的会话版本。"""
    if identity == SOURCE and revision is None:
        revision=local_command(port,identity,"state")["session"]["revision"]
    if not revision or not local_command(port,identity,"app/exit",{"revision":revision}).get("exiting"):
        raise ValueError("旧服务未确认保存退出")
    for _ in range(100):
        if probe(port) is None:
            return
        time.sleep(0.1)
    raise ValueError("旧服务尚未退出")


def source_page_ready():
    # 原地升级时可能还留着旧品牌的构建，不能只看页面文件是否存在。
    index = ROOT / "frontend/dist/index.html"
    return index.is_file() and APP_META in index.read_text("utf-8", errors="replace")


def prepare(identity, offline, force, rebuild=False):
    back = ROOT / "backend"
    env = back / ".venv"
    exe = env / "Scripts/python.exe"
    marker = env / ".ifgo-build"
    source = identity == SOURCE
    if not source and (ROOT / "runtime").is_dir():
        bundled = ROOT / "runtime/python.exe"
        if not bundled.is_file() or not (ROOT / "runtime/python312._pth").is_file():
            raise ValueError("请重新解压自包含版到新目录")
        return bundled
    if env.is_symlink() or env.resolve() != env.absolute():
        raise ValueError("运行环境须位于安装目录内")
    if source and (rebuild or not source_page_ready()):
        if offline:
            raise ValueError("请联网构建前端")
        from build_info import command, select_node

        select_node()
        for args in (["ci", "--no-audit", "--no-fund"], ["run", "build"]):
            subprocess.run([*command("npm"), *args], cwd=ROOT / "frontend", check=True)
    try:
        ready = exe.is_file() and marker.read_text("utf-8") == identity["build"]
    except (OSError, UnicodeError):
        ready = False
    if not ready or force:
        if offline:
            raise ValueError("请先联网执行 start.bat --prepare")
        marker.unlink(missing_ok=True)
        # 给安装和临时文件留出空间。真实写入仍可能失败，最后才允许离线启动。
        if shutil.disk_usage(back).free < 128 * 1024 * 1024:
            raise ValueError("安装目录剩余空间不足 128 MiB，请释放空间后重新准备")
        # uv sync 会拒绝不完整的环境目录。保留原文件，修补中断的解释器与元数据。
        repair = not source and env.exists()
        if repair:
            subprocess.run(
                ["uv", "venv", "--allow-existing", "--python", "3.12", str(env)],
                check=True, cwd=back,
            )
        subprocess.run(
            [
                "uv",
                "sync",
                *(["--reinstall"] if repair else []),
                "--locked",
                "--python",
                "3.12",
                *(["--group", "dev"] if source else ["--no-dev"]),
            ],
            check=True,
            cwd=back,
        )
        subprocess.run([exe, "-B", "-I", "-m", "ifgo", "--help"], check=True, cwd=back)
        pending = marker.with_name(".ifgo-build.tmp")
        with pending.open("w", encoding="utf-8") as stream:
            stream.write(identity["build"])
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(marker)
    return exe


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8920)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("--desktop", action="store_true")
    parser.add_argument("--update",action="store_true",help="检查并并排安装新版")
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--backup", action="store_true")
    operation.add_argument("--check-backup", type=Path)
    operation.add_argument("--restore", type=Path)
    parser.add_argument("--target", type=Path)
    parser.add_argument("--only", nargs="+", choices=["records", "saves", "settings", "study"])
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        raise ValueError("无效端口")
    for name in ("UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV", "PYTHONPATH"):
        os.environ.pop(name, None)
    packaged = (ROOT / "manifest.json").exists() or (ROOT / "release.json").exists()
    if not packaged and not (ROOT / "frontend/src/main.ts").is_file():
        raise ValueError("缺少发行清单")
    identity = verify(ROOT) if packaged else SOURCE
    print("IfGo", identity["build"], "协议", identity["protocol"], flush=True)
    if args.verify:
        return 0
    if args.update or args.desktop:
        if not packaged or not (ROOT/"IfGo.exe").is_file() or args.dev:
            raise ValueError("请使用完整 Windows 自包含版")
    if args.update:
        import runpy
        update = runpy.run_path(str(ROOT/"tools/updater.py"))["update"]
        installed = update(ROOT, verify)
        print("IFGO-INSTALLED=" + (str(installed) if installed else ""),flush=True)
        return 0
    if args.dev:
        if packaged or args.offline or args.prepare:
            raise ValueError("调试重建仅供源码目录在线使用")
        from build_info import select_node

        select_node()
        os.environ.pop("VITE_IFGO_BUILD", None)
    if args.offline:
        os.environ["UV_OFFLINE"] = "1"
    url = f"http://127.0.0.1:{args.port}/"
    # 不同子进程的工作目录不同，统一在启动入口解析一次。
    sys.path.insert(0, str(ROOT / "backend/src"))
    from ifgo.data_home import data_home

    home = data_home()
    if packaged and home.is_relative_to(ROOT):
        raise ValueError("IFGO_HOME 应放在版本目录外，例如 ../IfGoData")
    if packaged and args.restore and args.target and args.target.resolve().is_relative_to(ROOT):
        raise ValueError("请选择程序目录以外的新数据目录进行恢复")
    os.environ["IFGO_HOME"] = str(home)
    process = None
    if args.backup or args.restore or args.check_backup:
        if args.dev or args.prepare or args.verify:
            parser.error("备份操作应单独执行")
        exe = prepare(identity, args.offline, False)
        action = ["--backup"]
        if args.check_backup:
            action = ["--check-backup", str(args.check_backup.absolute())]
        if args.restore:
            if not args.target:
                parser.error("请指定 --target 新数据目录")
            action = [
                "--restore",
                str(args.restore.absolute()),
                "--target",
                str(args.target.absolute()),
            ]
            if args.only:
                action += ["--only", *args.only]
        return subprocess.run(
            [exe, "-B", "-I", "-X", "utf8", "-m", "ifgo.backup", *action], cwd=ROOT / "backend"
        ).returncode
    with launch_lock(home):
        other = probe(args.port)
        if args.dev and other == SOURCE:
            stop_source(args.port)
            other = probe(args.port)
            if other is not None:
                raise ValueError("端口已被其他实例占用")
        if other is not None:
            if other != identity or args.prepare:
                raise ValueError(f"端口 {args.port} 已占用，请从原窗口保存并退出")
            if packaged:
                verify_data_root(args.port,identity,home)
            print("复用", url)
        else:
            exe = prepare(identity, args.offline, args.prepare or args.dev, args.dev)
            if packaged:
                subprocess.run(
                    [exe, "-B", "-I", "-X", "utf8", "-m", "ifgo.backup", "--upgrade"], cwd=home, check=True
                )
            if args.prepare:
                print("准备完成")
                return 0
            process = subprocess.Popen(
                [exe, "-B", "-I", "-X", "utf8", "-m", "ifgo", "--port", str(args.port)],
                cwd=home if packaged else ROOT / "backend",
            )
            for _ in range(120):
                if process.poll() is not None:
                    raise ValueError("本地服务未启动，请查看上方日志")
                if probe(args.port) == identity:
                    break
                time.sleep(0.25)
            else:
                # 不终止任何可能已持有棋局的服务。
                raise ValueError("服务握手超时，未打开页面。请检查本机服务日志")
        print(url, flush=True)
        if args.desktop:
            print("IFGO-HOME="+str(home),flush=True)
            print("IFGO-READY="+("owned" if process else "reused"),flush=True)
        elif not args.no_browser:
            webbrowser.open(url)
    if process and args.desktop:
        import threading

        def close_owned():
            # 只接受私有父进程管道中的退出操作。复用实例绝不会进入该分支。
            revision = None
            with os.fdopen(os.dup(sys.stdin.fileno()), "rb", buffering=0) as channel:
                while raw := channel.readline(256):
                    line=raw.strip().decode("ascii",errors="replace")
                    try:
                        if process.poll() is not None or probe(args.port)!=identity:
                            raise ValueError("服务已更换")
                        if line=="PREPARE":
                            revision=local_command(args.port,identity,"state")["session"]["revision"]
                            if not revision:
                                raise StaleSession
                            print("IFGO-CONFIRM="+revision,flush=True)
                            continue
                        if not revision or line!="EXIT "+revision:
                            raise StaleSession
                        stop_source(args.port,identity,revision=revision)
                        return
                    except StaleSession:
                        print("IFGO-CLOSE-STALE",flush=True)
                    except Exception:
                        print("IFGO-CLOSE-FAILED",flush=True)
                    revision=None
        threading.Thread(target=close_owned,daemon=True).start()
    if process:
        try:
            return process.wait()
        except KeyboardInterrupt:
            return process.wait()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        sys.exit(f"[IfGo] {exc}")
