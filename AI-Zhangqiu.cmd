@echo off
setlocal
cd /d "%~dp0" || exit /b 1
python -B scripts\serve_local_rag.py --open --quiet
if errorlevel 1 pause
