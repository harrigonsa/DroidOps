<#
.SYNOPSIS
    DroidOps - metodo rapido: descarga la ultima version, la abre y, al cerrarla, borra todo de este PC.

.DESCRIPTION
    1. Crea una carpeta temporal propia (en %TEMP%).
    2. Descarga DroidOps.exe de la ultima version publicada en GitHub y verifica su SHA-256.
    3. Lo abre en modo portatil: datos, historial, copia de adb y temporales quedan en esa carpeta.
    4. Al cerrar DroidOps apaga el adb que arranco, borra la carpeta y las llaves de adb que se hayan
       creado durante el uso. No toca nada que ya existiera en el equipo.

.PARAMETER ConservarDatos
    Guarda la base de datos y el historial en %LOCALAPPDATA%\DroidOps (como la version normal), para
    poder deshacer cambios otro dia. El programa y los temporales se borran igual.

.PARAMETER Version
    Version a usar (por ejemplo v0.3.0). Por defecto, la ultima.

.PARAMETER Desde
    Carpeta (por ejemplo una memoria USB) o URL con DroidOps.exe y DroidOps.exe.sha256, en lugar de
    GitHub. Sirve para equipos sin internet.

.EXAMPLE
    irm https://raw.githubusercontent.com/harrigonsa/DroidOps/main/run.ps1 | iex

.EXAMPLE
    & ([scriptblock]::Create((irm https://raw.githubusercontent.com/harrigonsa/DroidOps/main/run.ps1))) -ConservarDatos

.NOTES
    DroidOps - creado por Harrison Gonzalez Santa, Ingeniero de Sistemas, especialista en sistemas de
    informacion gerencial. Hecho en Colombia. Licencia Apache-2.0. https://github.com/harrigonsa/DroidOps
#>
param(
    [switch]$ConservarDatos,
    [string]$Version = "latest",
    [string]$Desde = ""
)

# Todo va dentro de "& { }": con "irm | iex" el script corre en la consola del usuario, y asi sus
# variables, funciones y preferencias no se quedan alli al terminar.
& {
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"      # sin barra de progreso: Invoke-WebRequest va mucho mas rapido
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$Repo = "harrigonsa/DroidOps"
$Prefix = "DroidOps-portatil-"

function Write-Step([string]$Text) { Write-Host "  > $Text" -ForegroundColor Cyan }
function Write-Ok([string]$Text) { Write-Host "  OK $Text" -ForegroundColor Green }
function Write-Warn([string]$Text) { Write-Host "  !  $Text" -ForegroundColor Yellow }

function Stop-ProcessesIn([string]$Folder) {
    # Solo procesos cuyo ejecutable esta dentro de nuestra carpeta (DroidOps y su adb). Nada mas.
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Folder, [StringComparison]::OrdinalIgnoreCase) } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function Remove-FolderSafely([string]$Folder) {
    for ($i = 0; $i -lt 20 -and (Test-Path -LiteralPath $Folder); $i++) {
        Stop-ProcessesIn $Folder
        Remove-Item -LiteralPath $Folder -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path -LiteralPath $Folder) { Start-Sleep -Milliseconds 500 }
    }
    return -not (Test-Path -LiteralPath $Folder)
}

Write-Host ""
Write-Host "  DroidOps - metodo rapido (sin instalar, sin dejar rastro)" -ForegroundColor White
Write-Host "  Creado por Harrison Gonzalez Santa - Hecho en Colombia" -ForegroundColor DarkGray
Write-Host ""

if ($env:OS -ne "Windows_NT" -or -not [Environment]::Is64BitOperatingSystem) {
    throw "DroidOps necesita Windows 10 u 11 de 64 bits."
}

# Restos de una ejecucion anterior que se corto (por ejemplo, si se cerro esta ventana a la fuerza).
Get-ChildItem -LiteralPath $env:TEMP -Directory -Filter "$Prefix*" -ErrorAction SilentlyContinue | ForEach-Object {
    $lock = Join-Path $_.FullName "en-uso.lock"
    $free = $true
    if (Test-Path -LiteralPath $lock) {
        try { [IO.File]::Open($lock, "Open", "ReadWrite", "None").Dispose() } catch { $free = $false }
    }
    if ($free) { [void](Remove-FolderSafely $_.FullName) }
}

$Root = Join-Path $env:TEMP ($Prefix + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Path $Root | Out-Null
# Mientras este archivo este abierto, otra ejecucion sabe que esta carpeta esta en uso.
$LockStream = [IO.File]::Open((Join-Path $Root "en-uso.lock"), "Create", "ReadWrite", "None")

# adb guarda su llave en %USERPROFILE%\.android: se anota lo que habia para borrar solo lo nuevo.
$AndroidDir = Join-Path $env:USERPROFILE ".android"
$AndroidDirExisted = Test-Path -LiteralPath $AndroidDir
$AndroidBefore = @()
if ($AndroidDirExisted) { $AndroidBefore = @(Get-ChildItem -LiteralPath $AndroidDir -Force | ForEach-Object { $_.Name }) }

$Saved = @{}
$Exe = Join-Path $Root "DroidOps.exe"
$ExitCode = 0
try {
    if ($Desde -and (Test-Path -LiteralPath $Desde -PathType Container)) {
        Write-Step "Copiando DroidOps desde $Desde ..."
        Copy-Item -LiteralPath (Join-Path $Desde "DroidOps.exe") -Destination $Exe
        $Content = Get-Content -LiteralPath (Join-Path $Desde "DroidOps.exe.sha256") -Raw
    }
    else {
        if ($Desde) { $Base = $Desde.TrimEnd("/") }
        elseif ($Version -eq "latest") { $Base = "https://github.com/$Repo/releases/latest/download" }
        else { $Base = "https://github.com/$Repo/releases/download/$Version" }
        Write-Step "Descargando DroidOps ($Version) desde $Base ..."
        Invoke-WebRequest -UseBasicParsing -Uri "$Base/DroidOps.exe" -OutFile $Exe
        $Content = (Invoke-WebRequest -UseBasicParsing -Uri "$Base/DroidOps.exe.sha256").Content
        if ($Content -is [byte[]]) { $Content = [Text.Encoding]::ASCII.GetString($Content) }
    }
    $Expected = ($Content.Trim() -split "\s+")[0]
    $Actual = (Get-FileHash -LiteralPath $Exe -Algorithm SHA256).Hash
    if (-not $Expected -or $Actual -ne $Expected.Trim().ToUpperInvariant()) {
        throw "La huella SHA-256 de la descarga no coincide con la publicada. No se ejecuta nada."
    }
    Write-Ok ("Descarga verificada ({0:N1} MB, SHA-256 correcto)." -f ((Get-Item -LiteralPath $Exe).Length / 1MB))

    # Entorno solo para DroidOps: todo lo que cree queda dentro de $Root.
    $Vars = @{
        DROIDOPS_PORTABLE    = if ($ConservarDatos) { "0" } else { "1" }
        DROIDOPS_HOME        = if ($ConservarDatos) { $null } else { Join-Path $Root "datos" }
        DROIDOPS_REPORTS_DIR = [Environment]::GetFolderPath("Desktop")
        TEMP                 = Join-Path $Root "tmp"     # PyInstaller descomprime aqui (_MEI...) y adb deja su log
        TMP                  = Join-Path $Root "tmp"
    }
    New-Item -ItemType Directory -Path $Vars.TEMP -Force | Out-Null
    foreach ($Name in $Vars.Keys) {
        $Saved[$Name] = [Environment]::GetEnvironmentVariable($Name, "Process")
        [Environment]::SetEnvironmentVariable($Name, $Vars[$Name], "Process")
    }

    Write-Step "Abriendo DroidOps. Cuando termine, cierrelo: esta ventana borrara todo."
    if (-not $ConservarDatos) {
        Write-Warn "Modo portatil: al cerrar se borra tambien el historial (no podra deshacer despues)."
    }
    $Process = Start-Process -FilePath $Exe -PassThru
    $Process.WaitForExit()          # solo DroidOps, no el servidor de adb que haya arrancado
    $ExitCode = $Process.ExitCode
}
catch {
    Write-Host ""
    Write-Host "  ERROR: $($_.Exception.Message)" -ForegroundColor Red
    $ExitCode = 1
}
finally {
    foreach ($Name in $Saved.Keys) { [Environment]::SetEnvironmentVariable($Name, $Saved[$Name], "Process") }
    Write-Step "Limpiando ..."
    $LockStream.Dispose()
    $Clean = Remove-FolderSafely $Root

    # Llaves de adb creadas durante el uso (si el equipo no tenia ya las suyas).
    if (Test-Path -LiteralPath $AndroidDir) {
        Get-ChildItem -LiteralPath $AndroidDir -Force | Where-Object { $AndroidBefore -notcontains $_.Name } |
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        if (-not $AndroidDirExisted -and -not (Get-ChildItem -LiteralPath $AndroidDir -Force)) {
            Remove-Item -LiteralPath $AndroidDir -Force -ErrorAction SilentlyContinue
        }
    }

    if ($Clean) {
        if ($ConservarDatos) { Write-Ok "Listo. Se borro el programa; sus datos siguen en %LOCALAPPDATA%\DroidOps." }
        else { Write-Ok "Listo: DroidOps no dejo nada en este equipo." }
    }
    else {
        Write-Warn "No se pudo borrar del todo $Root (algo lo tiene abierto). Se borrara la proxima vez que use este metodo."
    }
    Write-Host ""
}
if ($ExitCode -ne 0) { $global:LASTEXITCODE = $ExitCode }
}
