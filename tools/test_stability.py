"""使用替身验证报告口径，不启动真实服务或枚举用户的引擎。"""

import asyncio
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import stability


class StabilityTests(unittest.TestCase):
    def test_percentile_and_fallback(self):
        self.assertEqual(stability.percentile(list(range(30, 0, -1))), 29)
        package = SimpleNamespace(runtime_model="model", backend="opencl")
        for backend, model in (("eigen", "model"), ("opencl", "other")):
            engine = SimpleNamespace(ready=True, backend=backend, model=model, fingerprint="valid")
            with self.assertRaises(RuntimeError):
                stability.check_identity(engine, package)

    def test_binary_and_model_evidence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            model = root / "model.bin.gz"
            model.write_bytes(b"main")
            exe = root / "katago.exe"
            exe.write_bytes(b"application")
            (root / "analysis_example.cfg").write_bytes(b"config")
            human = root / "human.bin.gz"
            human.write_bytes(b"human")
            item = SimpleNamespace(
                backend="opencl",
                runtime_exe=exe,
                runtime_model=model,
                items=["opencl-exe", "strong-model"],
            )
            settings = SimpleNamespace(
                KATAGO_VERSION="v1.19.0", DOWNLOADED_DIR=root, HUMAN_MODEL_NAME=human.name
            )
            catalog = {
                "strong-model": {"sha256": stability.file_digest(model)},
                "human-model": {"sha256": stability.file_digest(human)},
            }
            modules = {
                "ifgo": SimpleNamespace(settings=settings),
                "ifgo.downloader": SimpleNamespace(_items=lambda: catalog),
            }
            with (
                patch.dict(sys.modules, modules),
                patch("stability.subprocess.check_output") as probe,
            ):
                for wrong in [b"Using Eigen(CPU) backend", b"unknown"]:
                    probe.return_value = b"KataGo v1.19.0\n" + wrong
                    with self.assertRaisesRegex(ValueError, "后端"):
                        stability.identities(item)
                probe.return_value = b"KataGo v1.19.0\nUsing OpenCL backend\n"
                self.assertEqual(
                    stability.identities(item)["human_sha256"], stability.file_digest(human)
                )
                human.write_bytes(b"other")
                with self.assertRaisesRegex(ValueError, "附加"):
                    stability.identities(item)
                human.unlink()
                self.assertIsNone(stability.identities(item)["human_sha256"])
                model.write_bytes(b"other")
                with self.assertRaisesRegex(ValueError, "主模型"):
                    stability.identities(item)

    def test_warmup_and_every_activated_process_required(self):
        pkg = SimpleNamespace(runtime_model="lite", backend="eigen")
        proc = SimpleNamespace(returncode=None)
        engine = SimpleNamespace(
            ready=True,
            model="lite",
            backend="eigen",
            fingerprint="x",
            proc=proc,
            human_model=None,
            version="v1.19.0",
        )
        proof = {"verified_backend": "eigen", "human_sha256": None, "binary_version": "v1.19.0"}
        evidence = stability.CycleEvidence(pkg, proof)
        evidence.observe(engine)
        with self.assertRaisesRegex(RuntimeError, "预热"):
            evidence.verify(engine)
        evidence.warmed = True
        evidence.verify(engine)
        proc.returncode = 7
        other = SimpleNamespace(proc=SimpleNamespace(returncode=None), fingerprint="y")
        evidence.observe(other)
        with self.assertRaisesRegex(RuntimeError, "替换"):
            evidence.verify(other)
        report = {}
        evidence.record_exit(report)
        self.assertFalse(report["reaped"])
        self.assertEqual(report["instances"], 2)
        other.proc.returncode = 0
        evidence.record_exit(report)
        self.assertTrue(report["reaped"])

    def test_incomplete_group_retains_samples(self):
        async def fail(_opts, _key, row, persist):
            row["samples"] = [{"ms": 13}]
            persist()
            raise TimeoutError("private-path")

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = SimpleNamespace(
                PROJECT_DIR=root,
                HOME=root,
                RECORDS_DIR=root / "records",
                prepare_engine_dirs=lambda: None,
            )
            opts = SimpleNamespace(
                visits=80, packages=["cpu"], rounds=1, cycles=0, output=root / "out.json"
            )
            with (
                patch.dict(sys.modules, {"ifgo": SimpleNamespace(settings=settings)}),
                patch.object(stability, "measure_package", fail),
                self.assertRaises(SystemExit),
            ):
                asyncio.run(stability.run(root, opts))
            text = opts.output.read_text("utf-8")
            self.assertNotIn("private-path", text)
            self.assertNotIn(str(root), text)
            data = json.loads(text)
            self.assertFalse(data["complete"])
            self.assertEqual(data["failures"][0]["error"], "TimeoutError")
            self.assertEqual(data["packages"][0]["samples"], [{"ms": 13}])


if __name__ == "__main__":
    unittest.main()
