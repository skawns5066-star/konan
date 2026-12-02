@echo off
rem LightGV launcher. Restarts the program after a self-update (exit code 3).
rem This file is never replaced by the self-update.
cd /d "%~dp0"
set LIGHTGV_LAUNCHER=1
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY (
  echo Python is not installed. Run the setup .bat in the LightGV_release share again.
  pause
  exit /b 1
)
:run
%PY% light_gv_tool.py
if %errorlevel%==3 goto run
if errorlevel 1 pause
