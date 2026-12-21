@echo off
rem Run Trace Machine for development. See scripts\dev.py.
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set ENV=.venv-dev

rem Install on the first run, and again whenever requirements.txt changes.
fc /b requirements.txt %ENV%\requirements.txt >nul 2>nul && goto run
where uv >nul 2>nul || (echo This needs uv. Install it with: scoop install uv & exit /b 1)
echo Setting up Python and packages...
if not exist %ENV%\Scripts\python.exe uv venv --quiet --python 3.13 --python-preference only-managed %ENV% || exit /b 1
uv pip install --quiet --python %ENV%\Scripts\python.exe -r requirements.txt || exit /b 1
copy /y requirements.txt %ENV%\requirements.txt >nul

:run
%ENV%\Scripts\python.exe scripts\dev.py %*
