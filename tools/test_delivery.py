"""发行演练的进程生命周期测试，不实际联网或占用服务端口。"""

import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import launch
from rehearse import execute


class PrepareTests(unittest.TestCase):
    def test_runtime_metadata_integrity(self):
        items = {"format":1, "runtime":{"python":"3.12.14","dependencies":[["example","1"]]}}
        stamp = launch.build_digest(items)
        self.assertEqual(stamp,launch.build_digest(items|{"files":{"a":"b"}}))
        for patch_data in ({"format":0},{"runtime":None},{"runtime":{"dependencies":[]}}):
            self.assertNotEqual(stamp,launch.build_digest(items|patch_data))

    def test_standalone_does_not_install_packages(self):
        with TemporaryDirectory() as tmp, patch.object(launch, "ROOT", Path(tmp).resolve()):
            exe = launch.ROOT / "runtime/python.exe"
            exe.parent.mkdir()
            exe.touch()
            with patch.object(launch.subprocess, "run") as runner:
                with self.assertRaises(ValueError):
                    launch.prepare({"build":"offline"}, True, False)
                (exe.parent / "python312._pth").touch()
                for offline in (True, False):
                    self.assertEqual(launch.prepare({"build":"offline"}, offline, True), exe)
                runner.assert_not_called()

    def test_interrupted_install_never_claims_ready(self):
        with TemporaryDirectory() as tmp, patch.object(launch, "ROOT", Path(tmp).resolve()):
            env = launch.ROOT / "backend/.venv"
            exe = env/"Scripts/python.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            (env/"pyvenv.cfg").touch()
            stamp = env/".ifgo-build"
            ident = {"build":"candidate"}
            for failure in (OSError("已满"), KeyboardInterrupt(), subprocess.CalledProcessError(1, "uv")):
                stamp.write_text("candidate")
                with patch.object(launch.subprocess, "run", side_effect=failure):
                    with self.assertRaises(type(failure)):
                        launch.prepare(ident, False, True)
                self.assertFalse(stamp.exists())
                with self.assertRaises(ValueError):
                    launch.prepare(ident, True, False)
            with patch.object(launch.shutil, "disk_usage") as disk:
                disk.return_value.free = 4096
                with self.assertRaisesRegex(ValueError, "剩余空间"):
                    launch.prepare(ident, False, False)
                self.assertFalse(stamp.exists())
            with patch.object(launch.subprocess,"run"), patch.object(launch.os,"fsync",side_effect=OSError):
                with self.assertRaises(OSError):
                    launch.prepare(ident,False,False)
                self.assertFalse(stamp.exists())
            with patch.object(launch.subprocess,"run") as run:
                self.assertEqual(launch.prepare(ident,False,False),exe)
                self.assertEqual(launch.prepare(ident,True,False),exe)
                self.assertEqual(run.call_count,3)
            self.assertEqual(stamp.read_text(),ident["build"])

    def test_residual_environment_repairs_before_sync(self):
        with TemporaryDirectory() as tmp, patch.object(launch, "ROOT", Path(tmp).resolve()):
            env = launch.ROOT / "backend/.venv"
            env.mkdir(parents=True)
            (env/"CACHEDIR.TAG").touch()
            with patch.object(launch.subprocess,"run") as run:
                launch.prepare({"build":"test"},False,True)
                calls=[r.args[0] for r in run.call_args_list]
                self.assertEqual(calls[0][:3],["uv","venv","--allow-existing"])
                self.assertIn("--reinstall",calls[1])
                self.assertEqual(calls[2][-3:],["-m","ifgo","--help"])

    def test_source_upgrade_detects_stale_page(self):
        with TemporaryDirectory() as tmp, patch.object(launch, "ROOT", Path(tmp).resolve()):
            index = launch.ROOT / "frontend/dist/index.html"
            index.parent.mkdir(parents=True)
            self.assertFalse(launch.source_page_ready())
            index.write_text("<title>PlayGo</title>", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "构建前端"):
                launch.prepare(launch.SOURCE, offline=True, force=False)
            index.write_text('<meta name="application-name" content="IfGo" />', encoding="utf-8")
            self.assertTrue(launch.source_page_ready())

    def test_preparation_waits_for_the_installer(self):
        # 用受控调用表示下载耗时，防止测试本身也要依赖慢网。
        def slow_installer(args, *, timeout, **_):
            if timeout is not None and timeout < 240:
                raise subprocess.TimeoutExpired(args, timeout)
            return subprocess.CompletedProcess(args, 0, "准备完成".encode())

        with patch("rehearse.subprocess.run", side_effect=slow_installer):
            result = execute(Path("独立目录"), 1234, {}, "--prepare")
            self.assertEqual(result, "准备完成")

    def test_installation_failure_is_visible(self):
        with patch(
            "rehearse.subprocess.run", return_value=subprocess.CompletedProcess([], 1, b"uv failed")
        ):
            with self.assertRaisesRegex(RuntimeError, "uv failed"):
                execute(Path("独立目录"), 1234, {}, "--prepare")


if __name__ == "__main__":
    unittest.main()
