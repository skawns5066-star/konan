@echo off
rem ===== LightGV setup: double-click this file from the release share on each PC (once) =====
setlocal
set SRC=%~dp0
set DST=D:\LightGV
echo [1/3] Checking Python...
set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY (
  if exist "%SRC%python-installer.exe" (
    echo Installing Python silently. Please wait 1-3 minutes...
    "%SRC%python-installer.exe" /quiet InstallAllUsers=1 PrependPath=1 Include_tcltk=1 Include_launcher=1
    if errorlevel 1 (
      echo Python install failed. Run python-installer.exe manually and check "Add python.exe to PATH".
      pause
      exit /b 1
    )
  ) else (
    echo Python is not installed and python-installer.exe is not in %SRC%
    pause
    exit /b 1
  )
)
echo [2/3] Copying program to %DST% ...
if not exist "%DST%" mkdir "%DST%"
robocopy "%SRC%." "%DST%" *.py *.json *.md *.bat /NFL /NDL /NJH /NJS /NP /XF version.json >nul
if errorlevel 8 (
  echo Copy failed. Check that %SRC% is readable and %DST% is writable.
  pause
  exit /b 1
)
echo [3/3] Creating desktop shortcut "LightGV"...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\LightGV.lnk');$s.TargetPath='%DST%\LightGV.bat';$s.WorkingDirectory='%DST%';$s.Save()"
echo.
echo Done. Start the program with the "LightGV" icon on the desktop.
pause
