@echo off
cd /d "%~dp0.."
where pythonw >nul 2>nul || goto :nopython
start "" pythonw -m tools.gh_watch
goto :eof
:nopython
where python >nul 2>nul && python -m tools.gh_watch
