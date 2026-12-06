@echo off
setlocal
cd /d "%~dp0"
if not exist "logs" mkdir "logs"
if not exist ".venv\Scripts\python.exe" goto :nopython
echo Starting paipu converter... (keep this window open while the app runs)
".venv\Scripts\python.exe" main.py > "logs\startup.log" 2>&1
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" goto :failed
exit /b 0

:nopython
echo [ERROR] Missing .venv\Scripts\python.exe
echo Recreate the environment, or run:  python -m venv .venv
echo.
pause
exit /b 1

:failed
echo [ERROR] Python exited with code %RC%. Details from logs\startup.log :
echo ------------------------------------------------------------
type "logs\startup.log"
echo ------------------------------------------------------------
echo.
pause
exit /b %RC%
