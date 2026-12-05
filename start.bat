@echo off
rem 静默启动：不弹黑窗口，日志进 logs/app.log 和主界面「运行日志」页
cd /d "%~dp0"
rem ---- 模型/依赖下载走国内镜像（首次下 464MB 权重时差别是 20 倍）----
if "%HF_ENDPOINT%"=="" set "HF_ENDPOINT=https://hf-mirror.com"
set "HF_HUB_DISABLE_XET=1"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "HF_HUB_ETAG_TIMEOUT=30"
set "HF_HUB_DOWNLOAD_TIMEOUT=60"
set "PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple"
set "PIP_TRUSTED_HOST=mirrors.aliyun.com"
set "PYW="
if exist "%~dp0.venv\Scripts\pythonw.exe" set "PYW=%~dp0.venv\Scripts\pythonw.exe"
if not defined PYW for /f "delims=" %%i in ('where pythonw 2^>nul') do if not defined PYW set "PYW=%%i"
if not defined PYW set "PYW=pythonw"
start "" "%PYW%" -m src.app %*
exit /b 0