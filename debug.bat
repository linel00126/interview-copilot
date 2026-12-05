@echo off
rem 调试启动：保留黑窗口，日志实时滚动（排查问题时用）
chcp 936 >nul
cd /d "%~dp0"
rem 控制台缓冲区默认 300 行，往上翻几屏就没了；这里拉到 5000 行
mode con: cols=130 lines=5000 >nul 2>nul
title interview-copilot - 调试控制台

set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set PY="%~dp0.venv\Scripts\python.exe"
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

if "%HF_ENDPOINT%"=="" set "HF_ENDPOINT=https://hf-mirror.com"
set "PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple"
set "PIP_TRUSTED_HOST=mirrors.aliyun.com"
set "HF_HUB_DISABLE_XET=1"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"

echo [debug] 控制台模式，日志同时写 logs\app.log
%PY% -m src.app %*
set "RC=%ERRORLEVEL%"
echo.
echo [debug] 退出码 %RC%
pause