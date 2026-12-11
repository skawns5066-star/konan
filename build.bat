@echo off
rem ===== ParamChecker build: ParamChecker.exe + Updater.exe + version.txt + update-folder package =====
rem Build tools are installed automatically (offline) from offline_packages\ when missing.
rem The version number lives only in paramchecker\version.py. Describe changes in CHANGELOG.md.
cd /d "%~dp0"
set PY=py -3
where py >nul 2>nul || set PY=python

%PY% -c "import PySide6, PyInstaller, pytest" >nul 2>nul
if errorlevel 1 (
  echo [0/4] Installing build tools offline from offline_packages\
  %PY% -m pip install --no-index --find-links offline_packages -r requirements.txt || (echo Offline install failed & pause & exit /b 1)
)

echo [1/4] Unit tests
%PY% -m pytest -q tests || (echo Tests failed - build stopped & pause & exit /b 1)

echo [2/4] version.txt
%PY% tools\make_package.py --version-only || (pause & exit /b 1)

echo [3/4] PyInstaller
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name ParamChecker ^
  --add-data "resources;resources" ^
  --exclude-module tkinter ^
  main.py || (pause & exit /b 1)
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name Updater updater.py || (pause & exit /b 1)

echo [4/4] Package
%PY% tools\make_package.py || (pause & exit /b 1)
echo.
echo Done.
echo   dist\ParamChecker\                  : first install on a PC (copy the folder, run ParamChecker.exe)
echo   dist\update_package\ParamChecker\   : copy this folder into \\192.168.0.5\Pixel\konan\
pause
