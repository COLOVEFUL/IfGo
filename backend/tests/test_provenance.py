import asyncio
from types import SimpleNamespace

import pytest

from ifgo import katago, provenance, settings
from ifgo.provenance import analysis_id, engine_files


def test_stable_source(tmp_path):
    paths = [tmp_path / name for name in ("app", "model", "analysis.cfg")]
    for p in paths:
        p.write_bytes(b"v1")

    def source(version="1", backend="eigen", threads="2"):
        return analysis_id(engine_files(*paths), backend, version, [threads])

    baseline = source()
    for path in paths:
        path.write_bytes(b"v2")
        assert source() != baseline
        path.write_bytes(b"v1")
    assert baseline == source()
    assert baseline not in {source("2"), source(backend="opencl"), source(threads="4")}
    paths[1].unlink()
    assert engine_files(*paths) is None


@pytest.mark.parametrize("fallback", [False, True])
def test_exit_during_fingerprint_recheck(monkeypatch, fallback):
    async def run():
        manager = katago.EngineManager()
        choices = [settings.PACKAGES["gpu"], settings.PACKAGES["cpu"]][: 1 + fallback]
        monkeypatch.setattr(manager, "_ordered_packages", lambda: choices)
        monkeypatch.setattr(katago, "package_installed", lambda _: True)
        processes = []

        async def spawn(*args, **kwargs):
            async def wait():
                return 7

            proc = SimpleNamespace(
                returncode=None,
                stdout=asyncio.StreamReader(),
                stderr=asyncio.StreamReader(),
                wait=wait,
            )
            proc.kill = lambda: setattr(proc, "returncode", -1)
            proc.stderr.feed_data(b"Started, ready to begin handling requests\n")
            processes.append(proc)
            return proc

        def digest(*args):
            if len(processes) == 1:
                processes[0].returncode = 7
            return ("binary", "weights", "config")

        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        monkeypatch.setattr(provenance, "engine_files", digest)
        if fallback:
            current = await manager.ensure_started()
            assert current.backend == "eigen"
            assert current.ready
            await current.stop()
        else:
            with pytest.raises(katago.EngineError) as err:
                await manager.ensure_started()
            assert err.value.code == "engine.all_failed"
            assert not manager.status()["available"]
        assert processes[0].returncode == 7

    asyncio.run(run())
