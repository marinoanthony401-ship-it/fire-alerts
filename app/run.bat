@echo off
cd /d "%~dp0"
title HFD Fire Dispatch Listener
.venv\Scripts\python listener.py %*
pause
