@echo off
rem Stops the hidden alert service and removes the auto-start. Sleep settings: Settings > System > Power.
schtasks /end /tn "HFD Fire Alerts" >nul 2>nul
schtasks /delete /tn "HFD Fire Alerts" /f
pause
