@echo off
setlocal enableextensions
cd /d "%~dp0"
title interview-copilot - 一键安装
set "ROOT=%~dp0"
set "MODE=%~1"
rem ---- 全局镜像：ensurepip / 任何零散 pip 调用也走国内源 ----
set "PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple"
set "PIP_TRUSTED_HOST=mirrors.aliyun.com"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
set "PIP_TIMEOUT=60"
set "PIP_RETRIES=5"
rem ---- 模型权重下载走国内镜像（huggingface 直连在国内几十 KB/s）----
if "%HF_ENDPOINT%"=="" set "HF_ENDPOINT=https://hf-mirror.com"
set "HF_HUB_DISABLE_XET=1"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "HF_HUB_ETAG_TIMEOUT=30"
set "HF_HUB_DOWNLOAD_TIMEOUT=60"

if not exist "%ROOT%build" mkdir "%ROOT%build" 2>nul

rem ---- Anaconda / Miniconda：别默认装进 base 环境 ----
if defined CONDA_PREFIX if /i not "%MODE%"=="venv" (
    echo [i] 检测到 Anaconda 环境: %CONDA_PREFIX%
    echo [i] 建议用独立虚拟环境装，免得把 base 里的 numpy 换掉:
    echo        install.bat venv
    echo [i] 直接回车继续装进当前这个环境，按 Ctrl+C 退出换命令
    pause
)

echo ==========================================================
echo    interview-copilot  一键安装
echo ==========================================================
echo.

rem ===================== [1/7] 找 Python =====================
set "BASE="
where python >nul 2>nul
if not errorlevel 1 set "BASE=python"
if not defined BASE (
    where py >nul 2>nul
    if not errorlevel 1 set "BASE=py -3"
)
if not defined BASE goto :no_python

set "PY="
if /i "%MODE%"=="venv" goto :make_venv
if exist "%ROOT%.venv\Scripts\python.exe" (
    set PY="%ROOT%.venv\Scripts\python.exe"
    echo [1/7] 复用已有虚拟环境 .venv
) else (
    set "PY=%BASE%"
    echo [1/7] 使用系统 Python: %BASE%
)
goto :py_ready

:make_venv
echo [1/7] 创建虚拟环境 .venv ...
%BASE% -m venv .venv
if errorlevel 1 (
    echo [X] 创建虚拟环境失败，去掉 venv 参数重跑即可用系统 Python
    pause
    exit /b 1
)
set PY="%ROOT%.venv\Scripts\python.exe"
goto :py_ready

:no_python
echo [X] 没找到 Python。
echo     装一个 3.10 以上版本: https://www.python.org/downloads/
echo     安装时勾选 "Add python.exe to PATH"，然后重跑本脚本。
pause
exit /b 1

:py_ready
%PY% -c "import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if errorlevel 1 (
    echo [X] Python 版本太低，需要 3.10+，当前:
    %PY% -V
    pause
    exit /b 1
)
%PY% -c "import sys;raise SystemExit(0 if sys.version_info<(3,14) else 1)" >nul 2>nul
if errorlevel 1 (
    echo [!] 你装的是 Python 3.14 或更新的版本。
    echo     faster-whisper 依赖的 ctranslate2、tokenizers 带编译，新版本常常没有现成安装包，
    echo     pip 会转去源码编译；没装 Visual C++ 生成工具就会失败——表现就是卡很久不动。
    echo     建议改装 Python 3.12 或 3.13（都有现成安装包，几分钟装完）: https://www.python.org/downloads/
    echo.
    choice /c YN /n /m "     仍要用当前版本继续试吗？[Y 继续 / N 退出] "
    if errorlevel 2 (
        echo     已退出。装好 3.12 / 3.13 后再重跑本脚本即可。
        pause
        exit /b 1
    )
)
%PY% -V

rem ===================== [2/7] pip =====================
echo.
echo [2/7] 检查 pip
%PY% -m pip --version >nul 2>nul
if errorlevel 1 (
    echo       pip 缺失，尝试 ensurepip ...
    %PY% -m ensurepip --upgrade
)

rem ---- 有离线 wheels 目录就完全不用联网（卖家把 wheels 文件夹放进项目根即可）
set "OFFLINE_WHEELS="
if exist "%ROOT%wheels\*.whl" set "OFFLINE_WHEELS=%ROOT%wheels"

rem ===================== [3/7] 基础依赖 =====================
echo.
echo [3/7] 安装基础依赖（首次约 2-8 分钟；日志 build\pip.log）
if defined OFFLINE_WHEELS (
    echo       发现 wheels 目录，直接用本地安装包，不联网
    set "REQFILE=%ROOT%requirements.txt"
    if not exist "%OFFLINE_WHEELS%\pymupdf-*.whl" (
        set "REQFILE=%ROOT%requirements-nopdf.txt"
        echo       [i] wheels 里没有 pymupdf，简历请用 docx/txt（PDF 解析器这次不装）
    )
    %PY% -m pip install --disable-pip-version-check --no-index --find-links "%OFFLINE_WHEELS%" -r "%REQFILE%" > "%ROOT%build\pip.log" 2>&1
) else (
    %PY% -m pip install --disable-pip-version-check --timeout 60 --retries 5 -i https://mirrors.aliyun.com/pypi/simple -r "%ROOT%requirements.txt" > "%ROOT%build\pip.log" 2>&1
)
if errorlevel 1 (
    echo       [i] 阿里镜像失败，换清华再试一次
    %PY% -m pip install --disable-pip-version-check --timeout 60 --retries 5 -i https://pypi.tuna.tsinghua.edu.cn/simple -r "%ROOT%requirements.txt" >> "%ROOT%build\pip.log" 2>&1
)
if errorlevel 1 (
    echo       [i] 镜像都不行，回退官方源最后试一次
    %PY% -m pip install --disable-pip-version-check --timeout 60 --retries 5 -i https://pypi.org/simple -r "%ROOT%requirements.txt" >> "%ROOT%build\pip.log" 2>&1
)
if errorlevel 1 goto :pip_fail
echo       OK

rem ===================== [4/7] 本地识别引擎 =====================
echo.
echo [4/7] 安装本地识别引擎 faster-whisper
rem 云端识别够用的话（nomodel / nofw）这一步直接跳过，省 60MB 下载
if /i "%MODE%"=="nomodel" goto :skip_fw
if /i "%MODE%"=="nofw" goto :skip_fw
%PY% -m pip install --disable-pip-version-check --timeout 60 --retries 5 -i https://mirrors.aliyun.com/pypi/simple faster-whisper >> "%ROOT%build\pip.log" 2>&1
if errorlevel 1 (
    echo       [i] 阿里镜像失败，换清华再试一次
    %PY% -m pip install --disable-pip-version-check --timeout 60 --retries 5 -i https://pypi.tuna.tsinghua.edu.cn/simple faster-whisper >> "%ROOT%build\pip.log" 2>&1
)
if errorlevel 1 (
    echo       [i] 镜像都不行，回退官方源最后试一次
    %PY% -m pip install --disable-pip-version-check --timeout 60 --retries 5 -i https://pypi.org/simple faster-whisper >> "%ROOT%build\pip.log" 2>&1
)
if errorlevel 1 (
    echo       [W] 装不上，不影响启动；把 config.yaml 的 asr.provider 改成 openai 走云端识别
) else (
    echo       OK
)

goto :after_fw

:skip_fw
echo       [i] 已跳过本地识别引擎（走云端识别，不需要它）

:after_fw
rem ===================== [5/7] 预下载模型 =====================
echo.
echo [5/7] 预下载语音模型
if "%HF_ENDPOINT%"=="" set "HF_ENDPOINT=https://hf-mirror.com"
set "HF_HUB_DISABLE_XET=1"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
if /i "%MODE%"=="nomodel" goto :skip_model
echo       默认 small 约 480MB，走 hf-mirror 镜像，慢的话 10-25 分钟
choice /c YN /n /t 8 /d Y /m "      现在下载？Y=下载 N=跳过（8 秒后自动下载） "
if errorlevel 2 goto :skip_model
%PY% -m tools.warmup_model
if errorlevel 1 echo       [W] 没就绪，首次启动时会再试一次
goto :after_model

:skip_model
echo       [i] 已跳过。首次启动时自动下载，同样走镜像

:after_model
rem ===================== [6/7] 密钥 =====================
echo.
echo [6/7] 配置大模型密钥
if exist "%ROOT%.env" (
    findstr /b /c:"DEEPSEEK_API_KEY=" "%ROOT%.env" >nul 2>nul
    if not errorlevel 1 (
        echo       .env 里已有 DEEPSEEK_API_KEY，跳过
        goto :shortcut_step
    )
)
if "%DEEPSEEK_API_KEY%"=="" (
    for /f "tokens=2,*" %%a in ('reg query HKCU\Environment /v DEEPSEEK_API_KEY 2^>nul ^| findstr /i DEEPSEEK_API_KEY') do set "DEEPSEEK_API_KEY=%%b"
)
if not "%DEEPSEEK_API_KEY%"=="" (
    echo       已从系统环境变量读到 DEEPSEEK_API_KEY，跳过
    goto :shortcut_step
)

set "KEY="
set /p "KEY=      粘贴 DeepSeek API Key 后回车（直接回车跳过）: "
echo.
if defined KEY (
    > "%ROOT%.env" echo # interview-copilot local secrets - DO NOT COMMIT
    >> "%ROOT%.env" echo DEEPSEEK_API_KEY=%KEY%
    echo       [+] 已写入 .env
) else (
    echo       [i] 跳过。之后在本目录建 .env，写一行 DEEPSEEK_API_KEY=sk-xxx 即可
)

:shortcut_step
rem ===================== [7/7] 图标与快捷方式 =====================
echo.
echo [7/7] 生成图标并创建桌面快捷方式
if /i "%MODE%"=="noshortcut" (
    echo       [i] 已跳过，之后可手动跑: python -m tools.make_shortcut
    goto :done
)
%PY% -m tools.make_icon
if errorlevel 1 echo       [W] 图标生成失败，用系统默认图标
%PY% -m tools.make_shortcut
if errorlevel 1 (
    echo       [W] 快捷方式创建失败：可右键以管理员身份重跑，或手动跑 python -m tools.make_shortcut
) else (
    echo       OK · 桌面和开始菜单都有入口了
)

:done
echo.
echo ==========================================================
echo    安装完成
echo ==========================================================
echo   启动:         桌面「interview-copilot」图标，或双击 start.bat
echo   诊断命令行:   python -m src.main --list-devices
echo   验证采集排除: python -m tools.selftest_overlay
echo   重新建快捷方式: python -m tools.make_shortcut
echo.
pause
exit /b 0

:pip_fail
echo.
echo [X] 依赖安装失败，最后 20 行日志:
echo ----------------------------------------------------------
powershell -NoProfile -Command "Get-Content -Tail 20 '%ROOT%build\pip.log'"
echo ----------------------------------------------------------
echo 换国内镜像重试:
echo     %PY% -m pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple
pause
exit /b 1
