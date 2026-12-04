@echo off
REM Double-click once: Windows runs run_update.bat automatically on the 15th of every month at 9:00.
REM To remove it later: schtasks /Delete /TN "Dream Homes NYC monthly update" /F
cd /d "%~dp0"
schtasks /Create /F /SC MONTHLY /D 15 /ST 09:00 /TN "Dream Homes NYC monthly update" /TR "\"%~dp0run_update.bat\" auto"
echo.
echo Scheduled. You can see it in Task Scheduler under "Dream Homes NYC monthly update".
pause
