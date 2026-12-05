@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if not errorlevel 1 (
  py -3.12 -c "import sys;assert sys.version_info >= (3,10)" >nul 2>&1
  if not errorlevel 1 (
    start "" pyw -3.12 "%~dp0launch.py"
    exit /b
  )
  py -3 -c "import sys;assert sys.version_info >= (3,10)" >nul 2>&1
  if not errorlevel 1 (
    start "" pyw -3 "%~dp0launch.py"
    exit /b
  )
)
where python >nul 2>&1
if not errorlevel 1 (
  python -c "import sys;assert sys.version_info >= (3,10)" >nul 2>&1
  if not errorlevel 1 (
    start "" pythonw "%~dp0launch.py"
    exit /b
  )
)
echo Python 3.10 or newer was not detected. Run Install_Audiosan.cmd first.
pause
