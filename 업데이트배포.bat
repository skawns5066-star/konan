@echo off
rem (Admin) Publish this folder's version to the release share (site.json release_dir).
cd /d "%~dp0"
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY (
  echo Python is not installed.
  pause
  exit /b 1
)
%PY% publish_update.py %*
pause
