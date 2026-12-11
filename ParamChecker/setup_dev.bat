@echo off
rem ===== Offline install of build tools (PySide6, PyInstaller, pytest) from offline_packages\ =====
rem Needs: 64-bit Python 3.10 or newer (Python 3.14 OK). No internet needed.
cd /d "%~dp0"
set PY=py -3
where py >nul 2>nul || set PY=python
%PY% -c "import sys; assert sys.maxsize > 2**32, '64-bit Python required'" || (echo 64-bit Python is required. & pause & exit /b 1)
echo Installing from offline_packages\ ...
%PY% -m pip install --no-index --find-links offline_packages -r requirements.txt
if errorlevel 1 (
  echo.
  echo Install failed. Check the message above.
  pause
  exit /b 1
)
echo.
echo Done. Now run build.bat
pause
