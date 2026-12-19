@echo off
rem Lanzador de DroidOps en desarrollo: usa siempre el Python de .venv
rem (no hace falta activar el entorno ni cambiar la politica de ejecucion de PowerShell).
rem Uso:  droidops.bat status   |   droidops.bat scan   |   droidops.bat --help
setlocal
set "RAIZ=%~dp0"
set "PY=%RAIZ%.venv\Scripts\python.exe"
if not exist "%PY%" (
    echo No existe el entorno .venv. Ejecute primero tools\instalar_dependencias.bat
    exit /b 1
)
set "PYTHONPATH=%RAIZ%;%PYTHONPATH%"
"%PY%" -m droidops %*
exit /b %ERRORLEVEL%
