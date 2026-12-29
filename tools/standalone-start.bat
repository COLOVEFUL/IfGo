@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0" || exit /b 1
for %%F in ("runtime\python.exe" "runtime\python312._pth" "runtime\python312.dll" "manifest.json" "release.json" "tools\launch.py") do (
  if not exist "%%~F" goto broken
  if "%%~zF"=="0" goto broken
)
set "ERRORLEVEL="
"runtime\python.exe" -I -B -X utf8 -c "import hashlib,json,pathlib,runpy,sys; p=pathlib.Path('tools/launch.py'); m=json.loads(pathlib.Path('manifest.json').read_bytes()); hashlib.sha256(p.read_bytes()).hexdigest()==m['files'][p.as_posix()] or sys.exit('Invalid launcher'); runpy.run_path(str(p),run_name='__main__')" %*
if not "%ERRORLEVEL%"=="0" goto failed
exit /b 0
:broken
echo [IfGo] 自包含版文件不完整。请解压完整程序到新目录。
:failed
echo [IfGo] 启动失败。请检查上方提示。无需安装 Python 或 uv。
if "%~1"=="" pause
exit /b 1
