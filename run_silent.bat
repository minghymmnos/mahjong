@echo off
cd /d "%~dp0"
if not exist "logs" mkdir "logs"
if not exist ".venv\Scripts\pythonw.exe" goto :missing
start "" ".venv\Scripts\pythonw.exe" main.py
exit /b 0

:missing
echo [ERROR] Missing .venv\Scripts\pythonw.exe
echo Use run.bat instead, or recreate the environment.
echo.
pause
exit /b 1
