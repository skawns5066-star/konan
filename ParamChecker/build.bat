@echo off
rem ===== ParamChecker build: ParamChecker.exe + Updater.exe + version.txt + update-folder package =====
rem First time only:  py -3 -m pip install -r requirements.txt
rem The version number lives only in paramchecker\version.py. Describe changes in CHANGELOG.md.
cd /d "%~dp0"
set PY=py -3
where py >nul 2>nul || set PY=python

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
