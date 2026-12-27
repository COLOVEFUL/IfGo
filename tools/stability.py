"""真实硬件分组与生命周期验收。仅启动临时副本自己的子进程。"""

import hashlib
import argparse
import re
import asyncio
import gc
import json
import math
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from build_info import command, select_node

ROOT = Path(__file__).resolve().parents[1]


def elapsed(start):
    return round((time.perf_counter() - start) * 1000, 2)


def percentile(values):
    return sorted(values)[math.ceil(0.95 * len(values)) - 1]


def resources(pid=None):
    import psutil

    p = psutil.Process(pid)
    m = p.memory_info()
    return {
        "rss_mib": round(m.rss / 2**20, 1),
        "peak_mib": round(m.peak_wset / 2**20, 1),
        "handles": p.num_handles(),
        "threads": p.num_threads(),
    }


def device():
    try:
        # WDDM 下单进程显存可能为 N/A。保留全卡读数并同时输出加载前的值。
        text = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,driver_version,memory.used",
                "--format=csv,noheader,nounits",
                "-i",
                "0",
            ],
            text=True,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        name, driver, used = text.strip().split(", ")
        return {"gpu": name, "driver": driver, "device0_mib": int(used)}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identities(pkg):
    from ifgo import settings
    from ifgo.downloader import _items

    # 检查程序自报的编译后端及完整模型字节，不能依赖安装目录名。
    env = os.environ.copy()
    if pkg.backend == "tensorrt":
        env["PATH"] = os.pathsep.join(
            [*(str(p) for p in settings.nvidia_dirs()), env.get("PATH", "")]
        )
    report = subprocess.check_output(
        [pkg.runtime_exe, "version"],
        cwd=pkg.runtime_exe.parent,
        env=env,
        timeout=20,
        stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    report = report.decode("utf-8", errors="replace")
    versions = re.findall(r"(?m)^KataGo (v[0-9.]+)\s*$", report)
    matches = re.findall(r"(?m)^Using (Eigen\(CPU\)|OpenCL|TensorRT) backend\s*$", report)
    names = {"Eigen(CPU)": "eigen", "TensorRT": "tensorrt", "OpenCL": "opencl"}
    if (
        versions != [settings.KATAGO_VERSION]
        or len(matches) != 1
        or names[matches[0]] != pkg.backend
    ):
        raise ValueError("引擎版本或实际编译后端不符")
    primary = next(item for item in pkg.items if item.endswith("-model"))
    weights = file_digest(pkg.runtime_model)
    catalog = _items()
    if weights != catalog[primary]["sha256"]:
        raise ValueError("主模型与组件清单不符")
    human = settings.DOWNLOADED_DIR / settings.HUMAN_MODEL_NAME
    extra = file_digest(human) if human.is_file() else None
    if extra and extra != catalog["human-model"]["sha256"]:
        raise ValueError("附加模型与组件清单不符")
    return {
        "verified_backend": names[matches[0]],
        "binary_version": versions[0],
        "exe_sha256": file_digest(pkg.runtime_exe),
        "model_sha256": weights,
        "config_sha256": file_digest(pkg.runtime_exe.parent / "analysis_example.cfg"),
        "human_sha256": extra,
    }


def check_identity(engine, pkg, proof=None):
    if (
        engine is None
        or not engine.ready
        or engine.model != pkg.runtime_model
        or engine.backend != pkg.backend
    ):
        raise RuntimeError("实际配置不同")
    if proof and (
        engine.version != proof["binary_version"]
        or engine.backend != proof["verified_backend"]
        or bool(engine.human_model) != bool(proof["human_sha256"])
    ):
        raise ValueError("运行时与预检不一致")
    if not engine.fingerprint:
        raise ValueError("无法确认文件来源")


async def measure_package(opts, key, result, persist):
    from ifgo import settings
    from ifgo.engine_process import KataGoEngine

    pkg = settings.PACKAGES[key]
    engine = KataGoEngine(pkg.runtime_exe, pkg.runtime_model, pkg.backend)
    result.update(
        backend=pkg.backend,
        model=pkg.runtime_model.name,
        device_before=await asyncio.to_thread(device),
        samples=[],
    )
    if not pkg.runtime_exe.is_file() or not pkg.runtime_model.is_file():
        raise FileNotFoundError("未安装")
    proof = await asyncio.to_thread(identities, pkg)
    result["proof"] = proof
    start = time.perf_counter()
    child = None
    try:
        await engine.start()
        child = engine.proc
        check_identity(engine, pkg, proof)
        result.update(start_ms=elapsed(start), version=engine.version, source=engine.fingerprint)
        warmup = await engine.analyze([], to_move=1, max_visits=5, size=19, komi=7.5)
        if warmup.visits < 1 or len(warmup.ownership) != 361:
            raise RuntimeError("预热未得到有效报告")
        result["device_ready"] = await asyncio.to_thread(device)
        for n in range(1, opts.samples + 1):
            moves = [
                (i % 2 + 1, (i // 2) % 19 + 19 * (18 - i // 38 if i % 2 else i // 38))
                for i in range(n)
            ]
            start = time.perf_counter()
            ana = await engine.analyze(
                moves, to_move=n % 2 + 1, max_visits=opts.visits, size=19, komi=7.5
            )
            measure = elapsed(start)
            if ana.visits < 1 or len(ana.ownership) != 361:
                raise ValueError("无有效报告")
            row = dict(ms=measure, actual=ana.visits, **resources(child.pid))
            if n in {1, opts.samples} or n % 5 == 0:
                row["device"] = await asyncio.to_thread(device)
            result["samples"].append(row)
            persist()
        if opts.samples >= 30:
            result["p95_ms"] = percentile([x["ms"] for x in result["samples"]])
    finally:
        child = child or engine.proc
        then = time.perf_counter()
        await engine.stop()
        result.update(exit_ms=elapsed(then), reaped=bool(child and child.returncode is not None))
        if child and child.returncode is None:
            raise RuntimeError("进程未回收")


def idle(local):
    return {
        **resources(),
        "tasks": len(asyncio.all_tasks()),
        "jobs": len(local.reviews.active),
        "queries": len(local.queries.active),
        "hint_keys": len(local.hints.cache),
        "quick_keys": len(local.quick_cache._entries),
    }


async def browser_worker(url, count):
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1366, "height": 768})
            errors = []
            page.on("pageerror", lambda e: errors.append(type(e).__name__))
            page.on("response", lambda r: errors.append(r.status) if r.status >= 500 else None)
            page.set_default_timeout(12000)
            await page.goto(url)
            for i in range(count):
                await page.click("#nav-home")
                await page.click("#card-records")
                async with page.expect_response("**/api/records/*.sgf") as pending:
                    await page.click(f'[data-f="case{i % 2}.sgf"]')
                response = await pending.value
                assert response.ok and response.url.endswith(f"/case{i % 2}.sgf")
                await page.click("#rv-home")
                await page.click("#rv-hint")
                await page.locator("#rv-hint-sec .hint-row:visible").first.wait_for()
                await page.click("#rv-hint")
                await page.click("#rv-back")
                if errors:
                    raise RuntimeError("页面请求或脚本出错")
                if (i + 1) % 5 == 0 or i in (0, count - 1):
                    await asyncio.sleep(0.25)
                    print(i + 1, flush=True)
        finally:
            await browser.close()


async def browse(url, local, count, result, persist):
    # 驱动持有的浏览器请求对象不能算作服务常驻资源。单独启动驱动并按轮次采样。
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        "-B",
        "-c",
        "import asyncio,sys;from stability import browser_worker;"
        "asyncio.run(browser_worker(sys.argv[1],int(sys.argv[2])))",
        url,
        str(count),
        cwd=ROOT / "tools",
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        while line := await proc.stdout.readline():
            index = int(line)
            result.append({"round": index, **idle(local)})
            persist()
        if await proc.wait() or not result or result[-1]["round"] != count:
            raise RuntimeError("未完成浏览器切换")
    finally:
        if proc.returncode is None:
            proc.terminate()
            await proc.wait()


class CycleEvidence:
    """记录本轮曾接任的进程。一次重启即使回到同一配置也会打断本轮样本。"""

    def __init__(self, expected, proof):
        self.expected = expected
        self.proof = proof
        self.instances = []
        self.warmed = False

    def observe(self, engine):
        if engine is not None:
            ref = (engine, engine.proc, engine.fingerprint)
            if not self.instances or self.instances[-1] != ref:
                self.instances.append(ref)

    def verify(self, engine):
        if not self.warmed:
            raise RuntimeError("本轮未收到预热结果")
        if len(self.instances) != 1:
            raise RuntimeError("本轮实例发生替换")
        first, process, source = self.instances[0]
        if (
            engine is None
            or engine is not first
            or process is None
            or engine.proc is not process
            or process.returncode is not None
            or engine.fingerprint != source
        ):
            raise RuntimeError("实例、进程或来源与预热时不一致")
        check_identity(engine, self.expected, self.proof)

    def record_exit(self, report):
        children = [p for _, p, _ in self.instances if p is not None]
        report.update(
            warmup=self.warmed,
            instances=len(self.instances),
            reaped=bool(children) and all(p.returncode is not None for p in children),
        )


def tracked_manager(evidence):
    from ifgo.katago import EngineManager

    class Tracked(EngineManager):
        @property
        def engine(self):
            return self._current

        @engine.setter
        def engine(self, value):
            evidence.observe(value)
            self._current = value

        async def analyze(self, moves, **options):
            result = await super().analyze(moves, **options)
            if not moves and options.get("max_visits") == 5:
                evidence.warmed = (
                    result.visits > 0 and len(result.ownership) == options["size"] ** 2
                )
            return result

    return Tracked()


async def lifetime(root, opts, data, persist):
    from ifgo import settings
    from ifgo.__main__ import create_server
    from ifgo.main import create_app

    data["lifetime_proof"] = await asyncio.to_thread(identities, settings.PACKAGES["cpu"])
    records = root / "records"
    records.mkdir(exist_ok=True)
    for i in (0, 1):
        (records / f"case{i}.sgf").write_text(f"(;SZ[9]KM[6.5];B[{'aa' if i else 'cc'}])")
    for turn in range(opts.cycles):
        report = {"cycle": turn + 1}
        data["cycles"].append(report)
        evidence = CycleEvidence(settings.PACKAGES["cpu"], data["lifetime_proof"])
        app = create_app(records=records, engine=tracked_manager(evidence))
        local = app.state.ifgo
        local.engine.selected_id = "cpu"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
            server = create_server(port, application=app, log_level="error")
            started = time.perf_counter()
            task = asyncio.create_task(server.serve(sockets=[sock]))
            try:
                async with asyncio.timeout(120):
                    while not server.started:
                        if task.done():
                            raise RuntimeError("服务启动失败")
                        await asyncio.sleep(0.01)
                    await local.warmup
                engine = local.engine.engine
                evidence.verify(engine)
                child = engine.proc
                report.update(start_ms=elapsed(started), engine=resources(child.pid))
                if turn == 0 and opts.switches:
                    report["before_switch"] = idle(local)

                    def checkpoint(ev=evidence, state=local):
                        persist()
                        ev.verify(state.engine.engine)

                    await browse(
                        f"http://127.0.0.1:{port}",
                        local,
                        opts.switches,
                        data["switches"],
                        checkpoint,
                    )
                    await asyncio.sleep(1)
                    report["after_switch"] = idle(local)
                evidence.verify(local.engine.engine)
            finally:
                then = time.perf_counter()
                server.should_exit = True
                try:
                    await task
                finally:
                    report["exit_ms"] = elapsed(then)
                    evidence.record_exit(report)
        if report["instances"] != 1:
            raise RuntimeError("启停期间实例发生改变")
        with socket.socket() as check:
            check.bind(("127.0.0.1", port))
            report["rebound"] = True
        gc.collect()
        report.update(idle(local))
        if not report["reaped"] or report["jobs"] or report["queries"]:
            raise RuntimeError("退出后存在未收尾工作")
        persist()


async def run(root, opts):
    from ifgo import settings

    if (
        settings.HOME != root
        or settings.PROJECT_DIR != root
        or settings.RECORDS_DIR != root / "records"
    ):
        raise RuntimeError("测试根目录错误")
    import logging

    logging.getLogger("ifgo.katago").setLevel(logging.WARNING)
    settings.prepare_engine_dirs()
    data = {
        "browser_driver": "separate_process",
        "search_position": {"size": 19, "komi": 7.5},
        "switch_position": {"size": 9, "komi": 6.5},
        "system": platform.platform(),
        "visits": opts.visits,
        "requested": vars(opts) | {"output": None},
        "packages": [],
        "cycles": [],
        "switches": [],
        "failures": [],
        "complete": False,
    }

    def persist():
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=opts.output.parent, delete=False
        ) as stream:
            stream.write(json.dumps(data, indent=2) + "\n")
            pending = Path(stream.name)
        pending.replace(opts.output)

    persist()
    for n in range(opts.rounds):
        for key in opts.packages:
            row = {"package": key, "round": n + 1}
            data["packages"].append(row)
            persist()
            try:
                await measure_package(opts, key, row, persist)
            except Exception as exc:
                row["failed"] = type(exc).__name__
                data["failures"].append(
                    {"package": key, "round": n + 1, "error": type(exc).__name__}
                )
                print("失败", key, type(exc).__name__)
            print(key, n + 1, len(row.get("samples", [])), row.get("p95_ms"), flush=True)
            persist()
    if opts.cycles:
        try:
            await lifetime(root, opts, data, persist)
        except Exception as exc:
            data["failures"].append({"phase": "lifetime", "error": type(exc).__name__})
            persist()
            raise
    data["complete"] = not data["failures"]
    persist()
    if data["failures"]:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--packages",
        nargs="*",
        choices=("cpu", "gpu", "transformer", "tensorrt"),
        default=["cpu", "gpu", "transformer", "tensorrt"],
    )
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--samples", type=int, default=30)
    parser.add_argument("--visits", type=int, default=80)
    parser.add_argument("--cycles", type=int, default=20)
    parser.add_argument("--switches", type=int, default=50)
    parser.add_argument(
        "--reuse-tuning", action="store_true", help="复制已安装 GPU 调优缓存到临时目录"
    )
    opts = parser.parse_args()
    opts.output = opts.output.resolve()
    if (
        opts.output.exists()
        or not 0 < opts.samples <= 200
        or not 1 <= opts.visits <= 100000
        or opts.rounds < 1
        or opts.cycles < 0
        or opts.switches < 0
        or (not opts.cycles and not opts.packages)
    ):
        parser.error("输出文件须为新文件，次数和样本范围需有效")
    if not opts.cycles:
        opts.switches = 0
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="ifgo-hardware-") as folder:
        root = Path(folder).resolve()
        target = root / "backend/src"
        shutil.copytree(ROOT / "backend/src", target, ignore=shutil.ignore_patterns("__pycache__"))
        sys.path.insert(0, str(target))
        for group in ("bundled", "downloaded"):
            source = ROOT / "backend/engines" / group
            if source.is_dir():
                shutil.copytree(
                    source,
                    root / "backend/engines" / group,
                    ignore=shutil.ignore_patterns(
                        "*.zip", "*.log", "choice.json", "KataGoData", "*.part"
                    ),
                )
        if opts.reuse_tuning:
            for backend in ("opencl", "tensorrt"):
                part = Path("backend/engines/downloaded") / f"{backend}-v1.19.0" / "KataGoData"
                folder = ROOT / part
                if folder.is_dir():
                    for path in folder.rglob("*"):
                        if (
                            path.is_file()
                            and path.name.startswith(("trt-", "tune"))
                            and path.resolve().is_relative_to(folder.resolve())
                        ):
                            dest = root / part / path.relative_to(folder)
                            dest.parent.mkdir(exist_ok=True, parents=True)
                            shutil.copyfile(path, dest)
        if opts.switches and opts.cycles:
            select_node()
            subprocess.run(
                [*command("npm"), "run", "build", "--", "--outDir", str(root / "frontend/dist")],
                cwd=ROOT / "frontend",
                check=True,
            )
        try:
            os.environ["IFGO_HOME"] = str(root)
            os.chdir(root)
            asyncio.run(run(root, opts))
        finally:
            os.chdir(cwd)


if __name__ == "__main__":
    main()
