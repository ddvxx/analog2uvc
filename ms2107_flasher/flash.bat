@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem Lanzador para Windows: doble clic para abrir la interfaz grafica.
rem Tambien acepta argumentos, por ejemplo:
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
    echo [ERROR] No se ha encontrado Python 3.
    echo Instala Python desde https://www.python.org/downloads/
    echo y marca la opcion "Add Python to PATH".
    echo.
    pause
    exit /b 1
)

echo Creando entorno de Python en .venv ...
%PYTHON% -m venv .venv
if errorlevel 1 goto :fail

:run
".venv\Scripts\python.exe" -c "import hid" >nul 2>nul
if not errorlevel 1 goto :launch

echo Instalando la dependencia hidapi ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :fail

:launch
".venv\Scripts\python.exe" flash_ms2107.py %*
if errorlevel 1 goto :fail
exit /b 0

:fail
echo.
echo [ERROR] Algo ha fallado. Lee el mensaje de arriba.
echo.
pause
exit /b 1
