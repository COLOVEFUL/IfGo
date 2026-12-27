"""在临时服务中使用合成谱，记录扫描分段和真实 HTTP 响应时间。"""

import argparse
import asyncio
import hashlib
import json
import math
import os
import shutil
import socket
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]


def sample_200():
    moves = []
    for n in range(200):
        x, y = (n // 2) % 19, n // 38
        color = "BW"[n % 2]
        moves.append(f";{color}[{chr(97 + x)}{chr(97 + (18 - y if n % 2 else y))}]")
    return ("(;SZ[19]KM[7.5]" + "".join(moves) + ")").encode()


async def measure(root, count):
    from ifgo import library, main, settings
    from ifgo.__main__ import create_server

    assert settings.PROJECT_DIR == settings.HOME == root
    assert settings.RECORDS_DIR == root / "records"
    timings = {}
    stages = {"inventory": "_inventory", "read_parse": "_read_batch", "persist": "_write_index"}

    def instrument(owner, attr, label):
        fn = getattr(owner, attr)

        def timed(*args, **kwargs):
            start = perf_counter()
            try:
                return fn(*args, **kwargs)
            finally:
                timings[label] = timings.get(label, 0) + (perf_counter() - start) * 1000

        setattr(owner, attr, timed)

    for key, attr in stages.items():
        instrument(library, attr, key)
    for method in ("_publish", "_update_rows"):
        if hasattr(library.RecordIndex, method):
            instrument(library.RecordIndex, method, "rank")
    folder = root / "records"
    folder.mkdir()
    data = sample_200()
    for n in range(count):
        (folder / f"{n:06}.sgf").write_bytes(data)

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = create_server(port, log_level="error")
        client = build_opener(ProxyHandler({}))

        def get(path):
            with client.open(f"http://127.0.0.1:{port}/api/{path}", timeout=20) as r:
                return json.load(r)

        now = perf_counter()
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("启动失败")
                await asyncio.sleep(0.005)
            idx = main.app.state.ifgo.library
            assert idx.root == folder
            results = []
            for phase in ("cold", "verify"):
                if phase == "verify":
                    timings.clear()
                    now = perf_counter()
                    await asyncio.to_thread(get, "records?meta=true&refresh=true")
                first = None
                times = []
                while True:
                    then = perf_counter()
                    await asyncio.to_thread(get, "state")
                    times.append(round((perf_counter() - then) * 1000, 3))
                    if first is None and len(idx.rows) >= min(count, 30):
                        first = round((perf_counter() - now) * 1000, 2)
                    if idx.task.done():
                        break
                    await asyncio.sleep(0.03)
                await idx.close()
                elapsed = round((perf_counter() - now) * 1000, 2)
                assert len(idx.rows) == count and idx.invalid == 0 and not idx.failed
                rows = [r["file"] for r in idx.rows]
                expected = [
                    x[0]
                    for x in sorted(
                        idx.entries.items(),
                        key=lambda pair: (pair[1]["sig"][0], pair[0]),
                        reverse=True,
                    )
                ]
                assert rows == expected
                results.append(
                    dict(
                        phase=phase,
                        first_ms=first,
                        total_ms=elapsed,
                        stages_ms={k: round(v, 2) for k, v in timings.items()},
                        status_samples=len(times),
                        status_p95_ms=sorted(times)[math.ceil(0.95 * len(times)) - 1],
                        status_max_ms=max(times),
                    )
                )
            timings.clear()
            changes = []
            for i in range(60):
                file = rows[(i * 31) % len(rows)]
                then = perf_counter()
                assert idx.remember(file, idx.entries[file]["version"], i)
                mark = (perf_counter() - then) * 1000
                await idx.flush()
                changes.append([round(mark, 4), round((perf_counter() - then) * 1000, 4)])
                assert idx.rows[0]["file"] == file and idx.rows[0]["cursor"] == i
            return dict(
                count=count,
                moves=200,
                cursor_ms=changes,
                sgf_sha256=hashlib.sha256(data).hexdigest(),
                code_sha256=hashlib.sha256(Path(library.__file__).read_bytes()).hexdigest(),
                results=results,
            )
        finally:
            server.should_exit = True
            await task


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=10000)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--library", type=Path, help="仅限本人信任的历史 library.py")
    args = parser.parse_args()
    if args.count < 1 or args.output.exists():
        parser.error("谱数须为正且输出文件须为新文件")
    with TemporaryDirectory(prefix="ifgo-index-") as tmp:
        root = Path(tmp).resolve()
        src = root / "backend/src/ifgo"
        shutil.copytree(
            ROOT / "backend/src/ifgo", src, ignore=shutil.ignore_patterns("__pycache__")
        )
        if args.library:
            shutil.copyfile(args.library, src / "library.py")
        os.environ["IFGO_HOME"] = str(root)
        sys.path.insert(0, str(src.parent))
        result = asyncio.run(measure(root, args.count))
        text = json.dumps(result, indent=2)
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(text + "\n")
        print(text, flush=True)


if __name__ == "__main__":
    run()
