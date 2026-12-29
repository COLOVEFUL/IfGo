"""离线版附原生窗口和经校验的 WebView2 SDK 运行文件。"""

import os
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path

from launch import ROOT, sha

SDK = "1.0.2903.40"
CHECKSUM = "ef128016dd1e51c59178c827ed5b8aa3322c57afa8675d930f8109505542ad74"
ENDPOINT = f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{SDK}/microsoft.web.webview2.{SDK}.nupkg"


def add_window(work, stage):
    package = os.environ.get("IFGO_WEBVIEW_SDK")
    archive = Path(package) if package else work / "webview2.nupkg"
    if not package:
        with urllib.request.urlopen(ENDPOINT, timeout=300) as response, archive.open("xb") as dest:
            shutil.copyfileobj(response, dest)
    if sha(archive) != CHECKSUM:
        raise ValueError("WebView2 SDK 摘要不符")
    libs = ["Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll"]
    with zipfile.ZipFile(archive) as z:
        for lib in libs:
            (stage / lib).write_bytes(z.read("lib/net462/" + lib))
        name = "WebView2Loader.dll"
        (stage / name).write_bytes(z.read("runtimes/win-x64/native/" + name))
        for name in ["LICENSE.txt", "NOTICE.txt"]:
            (stage / "docs/licenses" / ("WebView2-" + name)).write_bytes(z.read(name))
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    src = work / "IfGo.cs"
    code = (ROOT / "tools/IfGo.cs").read_text("utf8")
    boot = [
        "start.bat",
        "tools/updater.py",
        "runtime/python312._pth",
        "runtime/python312.dll",
        "WebView2Loader.dll",
        *libs,
    ]
    checks = "\n".join(
        '        if(!Matches(@"' + name + '","' + sha(stage / name) + '")) return 5;'
        for name in boot
    )
    code = code.replace("// BOOT_FILES", checks)
    src.write_text(
        code.replace("@LAUNCH_HASH@", sha(stage / "tools/launch.py")).replace(
            "@PY_HASH@", sha(stage / "runtime/python.exe")
        ),
        "utf-8-sig",
    )
    subprocess.run(
        [
            compiler,
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            "/optimize+",
            "/out:" + str(stage / "IfGo.exe"),
            "/reference:System.Windows.Forms.dll",
            "/reference:System.Drawing.dll",
            "/reference:System.dll",
            *["/reference:" + str(stage / lib) for lib in libs],
            src,
        ],
        cwd=work,
        check=True,
    )
    return {"webview_sdk": SDK, "sha256": CHECKSUM}
