@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem Windows launcher: double-click to open the graphical interface.
rem It also accepts arguments, for example:
rem   flash.bat firmware.bin
rem   flash.bat --check firmware.bin

if exist ".venv\Scripts\python.exe" goto :run

set "PYTHON="
where py >nul 2>nul
if not errorlevel 1 set "PYTHON=py -3"
if not defined PYTHON (
    where python >nul 2>nul
    if not errorlevel 1 set "PYTHON=python"
)
if not defined PYTHON (
    echo.
    echo [ERROR] Python 3 was not found.
    echo Install Python from https://www.python.org/downloads/
    echo and tick the "Add Python to PATH" option.
    echo.
    pause
    exit /b 1
)

echo Creating the Python environment in .venv ...
%PYTHON% -m venv .venv
if errorlevel 1 goto :fail

:run
".venv\Scripts\python.exe" -c "import hid" >nul 2>nul
if not errorlevel 1 goto :launch

echo Installing the hidapi dependency ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :fail

:launch
".venv\Scripts\python.exe" flash_ms2107.py %*
if errorlevel 1 goto :fail
exit /b 0

:fail
echo.
echo [ERROR] Something went wrong. Read the message above.
echo.
pause
exit /b 1
