@echo off
setlocal
cd /d "%~dp0"
set "UNI_HOME=%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
if exist ".venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" -B "%~dp0app\bootstrap.py"
    exit /b 0
)
if exist "runtime\pythonw.exe" (
    start "" "%~dp0runtime\pythonw.exe" -B "%~dp0app\bootstrap.py"
    exit /b 0
)
echo Execute Preparar-Uni.cmd primeiro.
pause
exit /b 1
