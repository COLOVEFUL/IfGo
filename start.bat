@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0" || exit /b 1
set PYTHONUTF8=1
set "IFGO_BOOTSTRAP="
set "IFGO_INTERACTIVE="
if "%~1"=="" set "IFGO_INTERACTIVE=1"
:options
if "%~1"=="" goto ready
if /i "%~1"=="--offline" set UV_OFFLINE=1
if /i "%~1"=="--prepare" set "IFGO_BOOTSTRAP=1"
shift
goto options
:ready
if defined IFGO_BOOTSTRAP goto bootstrap
if not exist "backend\.venv\.ifgo-build" goto bootstrap
if not exist "backend\.venv\Scripts\python.exe" goto bootstrap
"backend\.venv\Scripts\python.exe" -B tools\launch.py %*
goto result
:bootstrap
uv run --no-project --python 3.12 python -B tools\launch.py %*
:result
if errorlevel 1 (
  echo [IfGo] 启动失败。请查看上方错误，首次准备需要 uv 及网络。
  if defined IFGO_INTERACTIVE pause
  exit /b 1
)
exit /b 0
