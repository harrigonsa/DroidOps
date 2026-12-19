@echo off
rem Ejecuta build.ps1 como administrador (se autoeleva si hace falta) y deja dist\DroidOps.exe.
rem Uso: build.bat [-SinPruebas] [-Compania "Mi Empresa"]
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

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1" %*
set "CODIGO=%ERRORLEVEL%"
echo.
if "%CODIGO%"=="0" (
    echo Listo: dist\DroidOps.exe
) else (
    echo Termino con errores, codigo %CODIGO%.
)
pause
exit /b %CODIGO%
