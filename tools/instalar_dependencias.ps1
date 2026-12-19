<#
.SYNOPSIS
    Prepara el entorno de desarrollo de DroidOps: crea .venv con Python 3.11,
    instala las dependencias y corre las pruebas.

.PARAMETER Recrear
    Borra .venv y lo vuelve a crear desde cero.

.PARAMETER SinPruebas
    No ejecuta pytest al terminar.

.EXAMPLE
    .\tools\instalar_dependencias.ps1
    .\tools\instalar_dependencias.ps1 -Recrear
#>
[CmdletBinding()]
param(
    [switch]$Recrear,
    [switch]$SinPruebas
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$raiz       = Split-Path -Parent $PSScriptRoot
$venv       = Join-Path $raiz '.venv'
$pythonVenv = Join-Path $venv 'Scripts\python.exe'
$requisitos = Join-Path $raiz 'requirements-dev.txt'

function Write-Paso([string]$Mensaje) {
    Write-Host ''
    Write-Host "==> $Mensaje" -ForegroundColor Cyan
}

function Invoke-Nativo {
    param([string]$Programa, [string[]]$Argumentos)
    & $Programa @Argumentos
    if ($LASTEXITCODE -ne 0) {
        throw "Falló: $Programa $($Argumentos -join ' ') (código de salida $LASTEXITCODE)"
    }
}

function Get-VersionPython([string]$Programa, [string[]]$Prefijo = @()) {
    # En Windows PowerShell 5.1, la salida de error de un programa con 'Stop' se vuelve excepción.
    $ErrorActionPreference = 'Continue'
    $salida = & $Programa @Prefijo -c "import sys; print('%d.%d|%s' % (sys.version_info[0], sys.version_info[1], sys.executable))" 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $salida) { return $null }
    $partes = "$salida".Trim().Split('|', 2)
    return [pscustomobject]@{ Version = $partes[0]; Ruta = $partes[1] }
}

function Find-Python311 {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $info = Get-VersionPython 'py' @('-3.11')
        if ($info -and $info.Version -eq '3.11') { return $info.Ruta }
    }
    foreach ($nombre in 'python', 'python3') {
        $cmd = Get-Command $nombre -ErrorAction SilentlyContinue
        if ($cmd) {
            $info = Get-VersionPython $cmd.Source
            if ($info -and $info.Version -eq '3.11') { return $info.Ruta }
        }
    }
    return $null
}

try {
    Set-Location $raiz
    Write-Host "DroidOps - instalación de dependencias" -ForegroundColor Green
    Write-Host "Proyecto: $raiz"

    Write-Paso 'Buscando Python 3.11'
    $python = Find-Python311
    if (-not $python) {
        throw "No se encontró Python 3.11. Instálelo con:  winget install Python.Python.3.11   y vuelva a ejecutar este script."
    }
    Write-Host "Python 3.11: $python"

    if ($Recrear -and (Test-Path $venv)) {
        Write-Paso 'Borrando el entorno virtual anterior'
        Remove-Item -Recurse -Force $venv
    }

    if (Test-Path $pythonVenv) {
        $infoVenv = Get-VersionPython $pythonVenv
        if (-not $infoVenv -or $infoVenv.Version -ne '3.11') {
            throw "El entorno .venv existente no es de Python 3.11. Ejecute de nuevo con -Recrear."
        }
        Write-Paso 'Usando el entorno virtual existente (.venv)'
    }
    else {
        Write-Paso 'Creando el entorno virtual (.venv)'
        Invoke-Nativo $python @('-m', 'venv', $venv)
    }

    Write-Paso 'Actualizando pip'
    Invoke-Nativo $pythonVenv @('-m', 'pip', 'install', '--upgrade', 'pip', '--disable-pip-version-check')

    Write-Paso 'Instalando dependencias (requirements-dev.txt)'
    Invoke-Nativo $pythonVenv @('-m', 'pip', 'install', '-r', $requisitos, '--disable-pip-version-check')

    Write-Paso 'Verificando las librerías'
    Invoke-Nativo $pythonVenv @('-c', "import PySide6, PySide6.QtWidgets, httpx, jinja2, openpyxl, pytest; print('PySide6', PySide6.__version__, '| httpx', httpx.__version__, '| Jinja2', jinja2.__version__, '| openpyxl', openpyxl.__version__)")

    if (-not $SinPruebas) {
        Write-Paso 'Ejecutando las pruebas (pytest)'
        Invoke-Nativo $pythonVenv @('-m', 'pytest', '-q')
    }

    Write-Host ''
    Write-Host 'Entorno listo.' -ForegroundColor Green
    Write-Host "Usar (sin activar nada):  $raiz\droidops.bat status"
    exit 0
}
catch {
    Write-Host ''
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
