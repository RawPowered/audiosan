@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if not errorlevel 1 (
  py -3.12 -c "import tkinter" >nul 2>&1
  if not errorlevel 1 (
    start "" pyw -3.12 "%~dp0installer.py"
    exit /b
  )
  py -3 -c "import tkinter,sys;assert sys.version_info >= (3,10)" >nul 2>&1
  if not errorlevel 1 (
    start "" pyw -3 "%~dp0installer.py"
    exit /b
  )
)
where python >nul 2>&1
if not errorlevel 1 (
  python -c "import tkinter,sys;assert sys.version_info >= (3,10)" >nul 2>&1
  if not errorlevel 1 (
    start "" pythonw "%~dp0installer.py"
    exit /b
  )
)
echo Audiosan needs Python 3.10 or newer with Tk installed. Python 3.12 is recommended.
echo Install Python from https://www.python.org/downloads/windows/ and run this setup again.
pause
