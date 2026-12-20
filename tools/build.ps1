<#
.SYNOPSIS
    Compila DroidOps en un solo ejecutable: dist\DroidOps.exe (con adb incluido).

.DESCRIPTION
    1. Prepara .venv (usa instalar_dependencias.ps1 si no existe) y actualiza las dependencias.
    2. Descarga platform-tools de Google a vendor\platform-tools si falta (adb.exe + DLL).
    3. Genera el icono si falta.
    4. Corre las pruebas (pytest).
    5. Ejecuta PyInstaller con DroidOps.spec y prueba que el .exe arranque.

.PARAMETER SinPruebas
    No corre pytest antes de compilar.

.PARAMETER Compania
    Nombre de la compañía para los metadatos del .exe (Propiedades > Detalles). Por defecto, el creador.

.EXAMPLE
    .\tools\build.ps1
    .\tools\build.ps1 -Compania "Mi Empresa S.A."
#>
[CmdletBinding()]
param(
    [switch]$SinPruebas,
    [string]$Compania = ''
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$raiz       = Split-Path -Parent $PSScriptRoot
$pythonVenv = Join-Path $raiz '.venv\Scripts\python.exe'
$adbVendor  = Join-Path $raiz 'vendor\platform-tools\adb.exe'
$icono      = Join-Path $raiz 'droidops\resources\icons\droidops.ico'
$exe        = Join-Path $raiz 'dist\DroidOps.exe'

function Write-Paso([string]$Mensaje) {
    Write-Host ''
    Write-Host "==> $Mensaje" -ForegroundColor Cyan
}

function Invoke-Nativo {
    param([string]$Programa, [string[]]$Argumentos)
    # En Windows PowerShell 5.1, lo que un programa escribe en stderr se volvería excepción con 'Stop'.
    $ErrorActionPreference = 'Continue'
    & $Programa @Argumentos
    if ($LASTEXITCODE -ne 0) {
        throw "Falló: $Programa $($Argumentos -join ' ') (código de salida $LASTEXITCODE)"
    }
}

Push-Location $raiz
try {
    Write-Paso 'Entorno de Python (.venv)'
    if (-not (Test-Path $pythonVenv)) {
        & (Join-Path $PSScriptRoot 'instalar_dependencias.ps1') -SinPruebas
    } else {
        Invoke-Nativo $pythonVenv @('-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', 'requirements-dev.txt')
    }

    Write-Paso 'adb incluido (vendor\platform-tools)'
    if (Test-Path $adbVendor) {
        Write-Host "Ya está: $adbVendor"
    } else {
        Invoke-Nativo $pythonVenv @('-m', 'droidops', 'adb', 'empaquetar', '--si')
    }

    Write-Paso 'Icono'
    if (Test-Path $icono) {
        Write-Host "Ya está: $icono"
    } else {
        Invoke-Nativo $pythonVenv @('tools\make_icon.py')
    }

    if ($SinPruebas) {
        Write-Paso 'Pruebas omitidas (-SinPruebas)'
    } else {
        Write-Paso 'Pruebas (pytest)'
        Invoke-Nativo $pythonVenv @('-m', 'pytest', '-q', '-p', 'no:cacheprovider')
    }

    Write-Paso 'PyInstaller (DroidOps.spec)'
    if ($Compania) { $env:DROIDOPS_COMPANY = $Compania }
    if (Test-Path $exe) { Remove-Item $exe -Force }
    Invoke-Nativo $pythonVenv @('-m', 'PyInstaller', 'DroidOps.spec', '--noconfirm', '--clean',
                                '--distpath', 'dist', '--workpath', 'build\pyinstaller', '--log-level', 'WARN')

    Write-Paso 'Prueba rápida del ejecutable'
    $version = (& $exe --version | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $version) { throw 'El ejecutable no respondió a --version.' }
    Write-Host $version

    # Huella para el método rápido (run.ps1 la verifica antes de ejecutar): se publica junto al .exe.
    $huella = (Get-FileHash $exe -Algorithm SHA256).Hash
    [IO.File]::WriteAllText("$exe.sha256", "$huella  DroidOps.exe`n", (New-Object Text.UTF8Encoding $false))
    Write-Host "SHA-256: $huella  (dist\DroidOps.exe.sha256)"

    $tamano = (Get-Item $exe).Length / 1MB
    Write-Host ''
    Write-Host ("Listo: {0}  ({1:N1} MB)" -f $exe, $tamano) -ForegroundColor Green
    Write-Host 'Copie solo ese archivo al otro equipo: no necesita Python ni adb instalados.'
}
finally {
    Remove-Item Env:DROIDOPS_COMPANY -ErrorAction SilentlyContinue
    Pop-Location
}
