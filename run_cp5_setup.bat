@echo off
REM Double-click this file to set up the database and the Metabase dashboard.
cd /d "%~dp0"

set PY=
REM 1st choice: the course virtual environment (python.org Python 3.13)
if exist "%USERPROFILE%\APAN5310\APAN5310.venv\Scripts\python.exe" set PY="%USERPROFILE%\APAN5310\APAN5310.venv\Scripts\python.exe"
REM 2nd choice: python.org Python installed for this user
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
REM 3rd choice: the Python launcher
if not defined PY py --version >nul 2>nul && set PY=py
if not defined PY (
    echo Could not find Python. Install it from https://www.python.org and try again.
    pause
    exit /b 1
)

echo Using Python: %PY%
%PY% run_cp5_setup.py
echo.
pause
