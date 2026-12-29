"""更新器端到端使用临时目录与固定响应，不接触发布网络。"""

import hashlib
import io
import json
import tempfile
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

import updater
from launch import APP_META, SOURCE, build_digest, inventory, verify


def make_package(folder, *, dirty=False, version="0.2.1", omit=None):
    folder.mkdir()
    identity = {**SOURCE, "build": "abc123"}
    files = [
        "runtime/python.exe",
        "runtime/python312.dll",
        "runtime/python312._pth",
        "runtime/LICENSE.txt",
        "runtime/packages/uvicorn/__init__.py",
        "tools/updater.py",
        "IfGo.exe",
        "start.bat",
        "tools/launch.py",
        "Microsoft.Web.WebView2.Core.dll",
        "Microsoft.Web.WebView2.WinForms.dll",
        "WebView2Loader.dll",
        "backend/src/ifgo/__main__.py",
        "backend/src/ifgo/main.py",
        "docs/licenses/WebView2-LICENSE.txt",
        "docs/licenses/WebView2-NOTICE.txt",
        "backend/engines/bundled/eigen-v1.19.0/katago.exe",
        "backend/engines/bundled/eigen-v1.19.0/analysis_example.cfg",
        "backend/engines/downloaded/sample.bin.gz",
    ]
    for key in files:
        if key == omit:
            continue
        p = folder / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"fixture")
    (folder / "frontend/dist/assets").mkdir(parents=True)
    (folder / "frontend/dist/index.html").write_text(
        APP_META + '<script src="/assets/a.js"></script>', encoding="utf8"
    )
    (folder / "frontend/dist/assets/a.js").write_text("abc123", encoding="utf8")
    (folder / "release.json").write_text(json.dumps(identity))
    m = {
        "format": 1,
        "identity": identity,
        "version": version,
        "dirty": dirty,
        "desktop": {"sdk": "test"},
        "runtime": {"dependencies": ["local"]},
    }
    (folder / "runtime/build.sha256").write_text(build_digest(m))
    m["files"] = inventory(folder)
    (folder / "manifest.json").write_text(json.dumps(m))
    verify(folder)
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        for f in folder.rglob("*"):
            if f.is_file():
                z.write(f, "build/" + f.relative_to(folder).as_posix())
    return out.getvalue()


def release(body):
    name = "IfGo-v0.2.1-windows-x64-offline.zip"
    return {
        "tag_name": "v0.2.1",
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": name,
                "size": len(body),
                "digest": "sha256:" + hashlib.sha256(body).hexdigest(),
                "state": "uploaded",
                "browser_download_url": updater.DOWNLOAD + "v0.2.1/" + name,
            }
        ],
    }


class UpgradeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.app = self.root / "current"
        self.app.mkdir()
        (self.app / "manifest.json").write_text('{"version":"0.2.0"}')
        self.payload = make_package(self.root / "fixture")
        self.release = release(self.payload)
        self.save = self.root / "data" / "game.sgf"
        self.save.parent.mkdir()
        self.save.write_bytes(b"(;SZ[9])")
        self.target = self.root / "IfGo-v0.2.1"

    def tearDown(self):
        self.assertEqual(self.save.read_bytes(), b"(;SZ[9])")
        self.assertEqual((self.app / "manifest.json").read_text(), '{"version":"0.2.0"}')
        self.assertFalse(list(self.root.glob(".ifgo-update-*")))

    def install(self):
        with patch.object(
            updater,
            "get",
            side_effect=[io.BytesIO(json.dumps(self.release).encode()), io.BytesIO(self.payload)],
        ) as fetch:
            self.assertEqual(
                updater.ENDPOINT, "https://api.github.com/repos/COLOVEFUL/IfGo/releases/latest"
            )
            # 夹具为路径与摘要测试生成的最小文件。实际解释器由 Windows 压缩包演练覆盖。
            with patch.object(updater, "probe_runtime", side_effect=getattr(self, "failure", None)):
                result = updater.update(self.app, verify)
            self.assertEqual(fetch.call_args_list[0].args, (updater.ENDPOINT,))
            return result

    def test_install_side_by_side_and_recheck(self):
        self.assertEqual(self.install(), self.target)
        self.assertEqual(self.install(), self.target)
        (self.target / "IfGo.exe").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.install()

    def test_bad_release(self):
        for changes in [
            {"draft": True},
            {"prerelease": True},
            {"tag_name": "v2.1-rc"},
            {"assets": []},
        ]:
            self.release = release(self.payload) | changes
            with self.assertRaises(ValueError):
                self.install()
        for changes in [
            {"digest": None},
            {"size": 1},
            {"size": len(self.payload) + 1},
            {"browser_download_url": "http://example.org/wrong.zip"},
            {"digest": "sha256:" + "0" * 64},
        ]:
            self.release = release(self.payload)
            self.release["assets"][0].update(changes)
            with self.assertRaises(ValueError):
                self.install()
        self.assertFalse(self.target.exists())

    def test_old_release_and_offline(self):
        for tag in ("v0.1.0", "v0.2.0"):
            self.release["tag_name"] = tag
            self.assertIsNone(self.install())
        with (
            patch.object(updater, "get", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            updater.update(self.app, verify)
        self.assertFalse(self.target.exists())

    def test_reject_wrong_build(self):
        for key, settings in (("dirty", {"dirty": True}), ("wrong", {"version": "1.0.0"})):
            self.payload = make_package(self.root / key, **settings)
            self.release = release(self.payload)
            with self.assertRaises(ValueError):
                self.install()
        self.assertFalse(self.target.exists())

    def test_wrong_model_name_not_a_cpu_package(self):
        root = self.root / "fixture"
        exe = root / "backend/engines/bundled/eigen-v1.19.0/katago.exe"
        model = root / "backend/engines/downloaded/sample.bin.gz"
        pkg = SimpleNamespace(
            backend="eigen", exe=exe, runtime_exe=exe, model=model, runtime_model=model
        )
        self.assertEqual(updater.cpu_files(root, pkg), (exe, model))
        model.rename(model.with_name("variant.bin.gz"))
        with self.assertRaises(ValueError):
            updater.cpu_files(root, pkg)
        pkg.runtime_model = pkg.model = self.save
        with self.assertRaises(ValueError):
            updater.cpu_files(root, pkg)

    def test_unusable_desktop_is_rejected(self):
        root = self.root / "fixture"
        (root / "IfGo.exe").write_bytes(b"Bad EXE")
        with self.assertRaises(ValueError):
            updater.probe_window(root, self.root, {})
        header = bytearray(128)
        header[:2] = b"MZ"
        header[60:64] = (72).to_bytes(4, "little")
        header[72:78] = b"PE\0\0\x64\x86"
        (root / "IfGo.exe").write_bytes(header)
        with (
            patch.object(subprocess, "run", return_value=SimpleNamespace(stdout=b"")),
            self.assertRaises(ValueError),
        ):
            updater.probe_window(root, self.root, {})

    def test_failed_runtime_never_installs(self):
        self.failure = subprocess.CalledProcessError(1, "python")
        with self.assertRaises(subprocess.CalledProcessError):
            self.install()
        self.assertFalse(self.target.exists())

    def test_manifest_that_omits_entry(self):
        for i, missing in enumerate(
            [
                "start.bat",
                "WebView2Loader.dll",
                "tools/launch.py",
                "backend/src/ifgo/__main__.py",
                "backend/engines/downloaded/sample.bin.gz",
            ]
        ):
            self.payload = make_package(self.root / f"omitted-{i}", omit=missing)
            self.release = release(self.payload)
            with self.assertRaises(ValueError):
                self.install()
        self.assertFalse(self.target.exists())

    def test_zip_paths_and_manifest(self):
        for name in [
            "../bad",
            "build/C:bad",
            "build/../escape",
            "build/NUL.txt",
            "build/link",
            "build/device. ",
            "build/IFGO.EXE",
            "build/spare",
            "other/branch",
        ]:
            raw = io.BytesIO(self.payload)
            with ZipFile(raw, "a") as z:
                spec = ZipInfo(name)
                if name.endswith("/link"):
                    spec.external_attr = 0o120777 << 16
                z.writestr(spec, b"abc")
            self.payload, self.original = raw.getvalue(), self.payload
            self.release = release(self.payload)
            with self.assertRaises(ValueError):
                self.install()
            self.payload = self.original
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
