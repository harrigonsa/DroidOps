@echo off
rem Ejecuta instalar_dependencias.ps1 como administrador (se autoeleva si hace falta).
rem Uso: instalar_dependencias.bat [-Recrear] [-SinPruebas]
setlocal

net session >nul 2>&1
if errorlevel 1 (
    echo Solicitando permisos de administrador...
    if "%~1"=="" (
        powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    ) else (
        powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
    )
    exit /b
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar_dependencias.ps1" %*
set "CODIGO=%ERRORLEVEL%"
echo.
if "%CODIGO%"=="0" (
    echo Listo.
) else (
    echo Termino con errores, codigo %CODIGO%.
)
pause
exit /b %CODIGO%
