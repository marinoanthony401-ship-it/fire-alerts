@echo off
cd /d "%~dp0"
.venv\Scripts\python push.py test
pause
