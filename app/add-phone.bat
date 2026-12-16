@echo off
cd /d "%~dp0"
set /p CODE=Paste the code from the Fire Alerts app and press Enter: 
.venv\Scripts\python push.py add %CODE%
.venv\Scripts\python push.py test
pause
