@echo off
cd /d "%~dp0"
where py >nul 2>nul || (echo Python is not installed. Get it from https://www.python.org/downloads/ and tick "Add python.exe to PATH". & pause & exit /b 1)
if not exist .venv py -3 -m venv .venv || (pause & exit /b 1)
.venv\Scripts\python -m pip install --upgrade pip
if /i "%1"=="radio" (
  .venv\Scripts\python -m pip install -r requirements-radio.txt || (pause & exit /b 1)
) else (
  .venv\Scripts\python -m pip install -r requirements.txt || (pause & exit /b 1)
)
if not exist config.json copy config.example.json config.json
echo.
echo Setup done. Edit config.json, then double-click run.bat.
pause
