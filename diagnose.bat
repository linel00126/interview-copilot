@echo off
setlocal enableextensions
cd /d "%~dp0"
title interview-copilot - 采集排除诊断

set "PY="
if exist ".venv\Scripts\python.exe" set PY="%CD%\.venv\Scripts\python.exe"
if not defined PY (
    where python >nul 2>nul
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    where py >nul 2>nul
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    echo [X] 没找到 Python，先双击 install.bat
    pause
    exit /b 1
)

echo 正在检查采集排除状态，稍等几秒...
echo.
%PY% -m tools.diag_capture
echo.
echo ==========================================================
echo  把上面整段截图发给开发者即可定位
echo  结论是 NONE 时：共享屏幕选「单个窗口」，别选整个桌面
echo ==========================================================
pause