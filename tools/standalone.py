"""仅构建时使用。独立取得解释器，按运行清单组装可移动的 Windows 目录。"""

import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from launch import inventory, sha

VERSION = "3.12.14"
DISTRIBUTION = f"cpython-{VERSION}-windows-x86_64-none"
PYTHON_ROOT = (
    "python.exe",
    "python3.dll",
    "python312.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "LICENSE.txt",
    "BUILD",
)
PATHS = ".\nLib\nDLLs\npackages\n..\\backend\\src\n"


def add_runtime(work: Path, stage: Path) -> dict:
    if os.name != "nt":
        raise ValueError("自包含包需在 Windows x64 构建")
    cached = os.environ.get("IFGO_BUILD_PYTHON")
    if cached:
        source = Path(cached).absolute()
    else:
        base = work / "python-source"
        # uv 的目录含次版本别名，只使用指定补丁版本的真实目录。
        subprocess.run(
            [
                "uv",
                "python",
                "install",
                "--no-bin",
                "--no-registry",
                "--install-dir",
                base,
                "--no-config",
                VERSION,
            ],
            check=True,
        )
        source = base / DISTRIBUTION
    if source.resolve() != source.absolute():
        raise ValueError("解释器来源路径异常")
    runtime = stage / "runtime"
    runtime.mkdir()
    for name in PYTHON_ROOT:
        shutil.copyfile(source / name, runtime / name)
    shutil.copytree(
        source / "DLLs",
        runtime / "DLLs",
        ignore=shutil.ignore_patterns(
            "_test*", "_ctypes_test*", "*tkinter*", "tk86*", "tcl86*"
        ),
    )
    shutil.copytree(
        source / "Lib",
        runtime / "Lib",
        ignore=shutil.ignore_patterns(
            "site-packages",
            "__pycache__",
            "test",
            "tests",
            "*.pyc",
            "ensurepip",
            "idlelib",
            "tkinter",
            "turtledemo",
            "venv",
            "lib2to3",
        ),
    )
    # 仅复用与隔离构建相同的解释器文件。校验发生在调用解释器前，不加载来源目录的第三方包。
    baseline = hashlib.sha256(
        json.dumps(inventory(runtime), sort_keys=True).encode()
    ).hexdigest()
    if baseline != "403fdca23bf59e629e7b5fb922d675839eb9e84f861a15b4e05a3d93b836d2ad":
        raise ValueError("Windows 运行时与已核验的 CPython 3.12.14（20260901）不一致")
    lock = work / "runtime-requirements.txt"
    subprocess.run(
        [
            "uv",
            "export",
            "--locked",
            "--no-dev",
            "--no-emit-project",
            "--no-header",
            "--no-annotate",
            "--python",
            runtime / "python.exe",
            "-o",
            lock,
        ],
        cwd=stage / "backend",
        check=True,
        stdout=subprocess.DEVNULL,
    )
    deps = work / "dependencies"
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--no-deps",
            "--python",
            runtime / "python.exe",
            "--only-binary",
            ":all:",
            "--require-hashes",
            "--link-mode",
            "copy",
            "--target",
            deps,
            "-r",
            lock,
        ],
        check=True,
    )
    # 排除带构建机解释器路径的命令行工具，保留 wheel 的原始许可和元数据。
    shutil.copytree(
        deps,
        runtime / "packages",
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            "*.exe",
            "Scripts",
            "bin",
            ".lock",
            ".gitignore",
            "CACHEDIR.TAG",
        ),
    )
    # 逐一核对实际保留的发行包元数据与许可，缺失即中止本次构建。
    for info in (runtime / "packages").glob("*.dist-info"):
        if not any(
            p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING", "NOTICE"))
            for p in info.rglob("*")
        ):
            raise ValueError(f"依赖许可文件缺失 {info.name}")
    (runtime / "python312._pth").write_text(PATHS, encoding="ascii")
    exe = runtime / "python.exe"
    version, packages = json.loads(
        subprocess.check_output(
            [
                exe,
                "-I",
                "-B",
                "-c",
                "import sys,json,importlib.metadata,ifgo.main,sqlite3,ssl,uvicorn;"
                "print(json.dumps([sys.version.split()[0],sorted([d.name,d.version] for d in "
                "importlib.metadata.distributions())]))",
            ],
            cwd=work,
            text=True,
        )
    )
    if (
        version != VERSION
        or not packages
        or any(p[0] in {"pip", "pytest", "ruff", "ty"} for p in packages)
    ):
        raise ValueError("自包含运行时校验失败")
    subprocess.run(
        [exe, "-I", "-B", "-X", "utf8", "-m", "ifgo", "--help"], cwd=work, check=True
    )
    return {
        "distribution": DISTRIBUTION,
        "python_files_sha256": baseline,
        "python": version,
        "requirements_sha256": sha(lock),
        "build": (runtime / "BUILD").read_text().strip(),
        "dependencies": packages,
    }
