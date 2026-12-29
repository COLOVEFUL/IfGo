"""Windows 自包含更新器。仅在用户启用后接收官方稳定版，跨目录保留回退版本。"""

import asyncio
import sys
import hashlib
import json
import re
import os
import subprocess
import shutil
import stat
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

PROJECT = "COLOVEFUL/IfGo"
ENDPOINT = "https://api.github.com/repos/" + PROJECT + "/releases/latest"
DOWNLOAD = "https://github.com/" + PROJECT + "/releases/download/"
MAX_ZIP = 600 * 1024**2
MAX_FILES = 30000
MAX_EXPANDED = 2 * 1024**3


def require(valid, message):
    if not valid:
        raise ValueError(message)


def version(value):
    require(
        isinstance(value, str)
        and re.fullmatch(r"(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}", value),
        "版本号无效",
    )
    return tuple(map(int, value.split(".")))


class ReleasesOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urllib.parse.urlsplit(newurl)
        require(
            req.full_url != ENDPOINT
            and dest.scheme == "https"
            and dest.netloc
            in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"},
            "发布地址不受信任",
        )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def get(url):
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "IfGo-Windows",
            "Accept": "application/vnd.github+json"
            if url == ENDPOINT
            else "application/octet-stream",
        },
    )
    return urllib.request.build_opener(ReleasesOnly()).open(request, timeout=45)


def artifact(release, current):
    require(release.get("draft") is False and release.get("prerelease") is False, "需要正式版")
    tag = release["tag_name"]
    require(tag.startswith("v"), "缺少版本标签")
    if version(tag[1:]) <= version(current):
        return None
    name = f"IfGo-{tag}-windows-x64-offline.zip"
    matches = [x for x in release["assets"] if x.get("name") == name]
    require(len(matches) == 1, "没有唯一的 Windows 离线包")
    asset = matches[0]
    url = DOWNLOAD + tag + "/" + name
    require(
        asset["browser_download_url"] == url and asset.get("state") == "uploaded", "资产地址无效"
    )
    size = asset["size"]
    require(type(size) is int and 0 < size <= MAX_ZIP, "压缩包大小异常")
    digest = asset.get("digest")
    require(
        isinstance(digest, str) and re.fullmatch(r"sha256:[a-f0-9]{64}", digest), "未提供有效摘要"
    )
    return tag[1:], url, size, digest[7:]


def extract(archive, dest):
    prefix = None
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        require(
            1 <= len(entries) <= MAX_FILES and sum(x.file_size for x in entries) <= MAX_EXPANDED,
            "解压规模超限",
        )
        occupied = set()
        for item in entries:
            name = item.orig_filename
            require(
                name == item.filename and "\\" not in name and not name.startswith("/"),
                "不安全的路径",
            )
            parts = name.removesuffix("/").split("/")
            for part in parts:
                require(safe_component(part), "不安全的文件名")
            if prefix is None:
                prefix = parts[0]
            require(parts[0] == prefix and (len(parts) > 1 or item.is_dir()), "压缩包应为单一目录")
            key = "/".join(parts).casefold()
            require(
                key not in occupied
                and not (item.flag_bits & 1)
                and stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG, stat.S_IFDIR)
                and not (item.external_attr & 0x400),
                "重复或不安全的文件",
            )
            occupied.add(key)
            path = dest.joinpath(*parts[1:])
            require(path.resolve().is_relative_to(dest.resolve()), "路径越界")
            if item.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as source, path.open("xb") as target:
                    shutil.copyfileobj(source, target)


def safe_component(part):
    return (
        part
        and part not in (".", "..")
        and not part.endswith((" ", "."))
        and not re.search(r'[\x00-\x1f:*?"<>|]', part)
        and not re.fullmatch(
            r"(?:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]|CONIN\$|CONOUT\$)",
            part.split(".")[0].rstrip(),
            re.IGNORECASE,
        )
    )


def complete_desktop(stage):
    # 不能只核对清单中已有的项，须拒绝清单与文件同时漏掉关键入口。
    required = [
        "start.bat",
        "IfGo.exe",
        "tools/launch.py",
        "tools/updater.py",
        "Microsoft.Web.WebView2.Core.dll",
        "Microsoft.Web.WebView2.WinForms.dll",
        "WebView2Loader.dll",
        "backend/src/ifgo/__main__.py",
        "backend/src/ifgo/main.py",
        "docs/licenses/WebView2-LICENSE.txt",
        "docs/licenses/WebView2-NOTICE.txt",
    ]

    def present(p):
        return p.is_file() and p.stat().st_size > 0

    return (
        all(present(stage / name) for name in required)
        and any(
            present(p) and present(p.with_name("analysis_example.cfg"))
            for p in stage.glob("backend/engines/bundled/eigen-*/katago.exe")
        )
        and any(present(p) for p in stage.glob("backend/engines/downloaded/*.bin.gz"))
        and not (stage / "backend/.venv").exists()
    )


def cpu_files(root, pkg):
    """使用目标程序自己选择的路径，不能由碰巧同扩展名的其他文件代替。"""
    exe = pkg.runtime_exe.resolve()
    model = pkg.runtime_model.resolve()
    require(
        pkg.backend == "eigen" and exe == pkg.exe.resolve() and model == pkg.model.resolve(),
        "需要内置 CPU 引擎及配套模型",
    )
    for candidate in (exe, exe.with_name("analysis_example.cfg"), model):
        require(
            candidate.is_relative_to(root) and candidate.is_file() and candidate.stat().st_size > 0,
            "CPU 配置引用的文件不在包内或不可用",
        )
    return exe, model


async def check_cpu(root):
    # 运行在已校验的新版解释器内。只启用 Eigen，不访问用户的偏好、GPU 或棋谱。
    from ifgo import settings
    from ifgo.katago import KataGoEngine

    require(
        settings.PROJECT_DIR.resolve() == root and settings.HOME.resolve() == Path.cwd(),
        "运行时目录和测试目录不匹配",
    )
    settings.prepare_engine_dirs()
    pkg = settings.PACKAGES["cpu"]
    exe, model = cpu_files(root, pkg)
    engine = KataGoEngine(exe, model, pkg.backend)
    engine.num_threads = 1
    try:
        await engine.start()
        result = await engine.analyze([], to_move=1, size=9, komi=7.5, max_visits=3)
        require(result.to_move == 1 and result.best_moves, "CPU 验证未得到合法推荐")
    finally:
        await engine.stop()


def probe_window(stage, sandbox, env):
    exe = stage / "IfGo.exe"
    with exe.open("rb") as stream:
        require(stream.read(2) == b"MZ", "缺少 Windows 程序入口")
        stream.seek(60)
        stream.seek(int.from_bytes(stream.read(4), "little"))
        require(stream.read(6) == b"PE\x00\x00\x64\x86", "桌面程序架构无效")
    result = subprocess.run(
        [exe, "--verify-install"],
        cwd=sandbox,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    require(result.stdout == b"IFGO-CHECKED", "桌面自检失败")


def probe_runtime(stage, sandbox):
    """仅在发布源、下载摘要及清单全部通过后，用临时数据根离线验证入口依赖。"""
    sandbox.mkdir()
    env = dict(
        os.environ,
        IFGO_HOME=str(sandbox),
        UV_OFFLINE="1",
        PIP_NO_INDEX="1",
        HTTP_PROXY="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
    )
    if os.name == "nt":
        env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    probe_window(stage, sandbox, env)
    for command in (
        ["-m", "ifgo", "--help"],
        ["-m", "ifgo.backup", "--help"],
        [str(Path(__file__).resolve()), "--probe-cpu", str(stage.resolve())],
    ):
        subprocess.run(
            [stage / "runtime/python.exe", "-B", "-I", "-X", "utf8", *command],
            cwd=sandbox,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=True,
            timeout=90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


def update(root, verify):
    local = json.loads((root / "manifest.json").read_bytes())
    with get(ENDPOINT) as r:
        raw = r.read(1024**2 + 1)
        require(len(raw) <= 1024**2, "发布信息过大")
        asset = artifact(json.loads(raw), local["version"])
    if asset is None:
        return None
    target, url, expected, digest = asset
    dest = root.parent / ("IfGo-v" + target)
    # 原目录不替换。重复安装须与官方文件清单相同，不能仅信任磁盘上同名目录。
    with tempfile.TemporaryDirectory(prefix=".ifgo-update-", dir=root.parent) as tmp:
        work = Path(tmp)
        package = work / "package.zip"
        actual = hashlib.sha256()
        size = 0
        with get(url) as response, package.open("xb") as f:
            while block := response.read(256 * 1024):
                size += len(block)
                require(size <= expected, "下载超过发布大小")
                actual.update(block)
                f.write(block)
        require(size == expected and actual.hexdigest() == digest, "Windows 离线包校验失败")
        stage = work / "release"
        extract(package, stage)
        identity = verify(stage)
        metadata = (stage / "manifest.json").read_bytes()
        bundle = json.loads(metadata)
        require(
            bundle["version"] == target
            and bundle.get("dirty") is False
            and identity.get("build") != "source"
            and bundle.get("runtime")
            and bundle.get("desktop")
            and complete_desktop(stage),
            "包内版本或桌面入口异常",
        )
        probe_runtime(stage, work / "isolated")
        require(
            verify(stage) == identity and (stage / "manifest.json").read_bytes() == metadata,
            "检查期间程序文件发生变化",
        )
        if dest.exists():
            require(
                dest.resolve() == dest.absolute()
                and (dest / "manifest.json").read_bytes() == metadata,
                "目标已存在且内容不同",
            )
            verify(dest)
        else:
            stage.rename(dest)
    return dest


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--probe-cpu":
    asyncio.run(check_cpu(Path(sys.argv[2]).resolve()))
