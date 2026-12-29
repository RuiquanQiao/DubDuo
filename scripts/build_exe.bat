@echo off
rem Build dist\DubDuo\DubDuo.exe from the current source. Called by the post-commit hook.
setlocal
cd /d "%~dp0.."
if "%~1"=="" (".venv\Scripts\python.exe" scripts\sync_exe.py --full & exit /b)
set "PYTHONIOENCODING=utf-8"
".venv\Scripts\python.exe" -m PyInstaller DubDuo.spec --noconfirm --log-level WARN --workpath .cache\pyi-build --distpath "%~1"
