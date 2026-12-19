# DroidOps

Aplicación de escritorio para Windows que optimiza los celulares Android de la oficina por ADB, sin root:
quita bloatware, congela apps que gastan batería, audita la seguridad y lleva el inventario de los equipos
con historial reversible.

> Estado: **Fase 5 — versión 0.2.0.** Notas de desarrollo. El manual de usuario está en [MANUAL_DE_USUARIO.md](MANUAL_DE_USUARIO.md) y la portada del repositorio en el [README](../README.md).

## Interfaz (fase 3)

```powershell
.\droidops.bat          # sin argumentos abre la ventana
```

Ocho vistas en la barra lateral: Dispositivo, Paquetes, Batería, Seguridad, Flota y perfiles, Historial,
Reportes y Ajustes. El celular se detecta solo (sondeo de adb cada 3 s). Todo lo que toca el celular corre en
segundo plano con su propia conexión a la BD; lo largo muestra progreso y se puede cancelar. Toda acción pasa
por la vista previa. Tema oscuro y claro en Ajustes. Las pruebas de la interfaz (`tests/test_ui.py`) corren
sin pantalla (`QT_QPA_PLATFORM=offscreen`) con `FakeAdb`.

## adb incluido

El `.exe` trae `adb.exe` + `AdbWinApi.dll` + `AdbWinUsbApi.dll`: en cualquier Windows basta conectar un
celular con Depuración USB activa. Al arrancar se copian a `%LOCALAPPDATA%\DroidOps\platform-tools\` y se
ejecutan desde ahí. En desarrollo se descargan a `vendor\platform-tools\` (fuera del repositorio):

```powershell
python -m droidops adb empaquetar   # descarga platform-tools de Google a vendor\ (para compilar)
python -m droidops adb instalar     # deja adb listo en %LOCALAPPDATA%\DroidOps\platform-tools
```

Si Windows ve el celular pero adb no, `status` explica la causa: falta el driver USB (típico en Samsung:
<https://developer.samsung.com/android-usb-driver>), Depuración USB apagada o cable solo de carga.

## CLI (fase 2)

```powershell
python -m droidops status                              # adb, celulares, catálogo, sesiones incompletas
python -m droidops info                                # ficha del equipo
python -m droidops catalog update                      # catálogo UAD-ng (se descarga, no se empaqueta)
python -m droidops scan                                # instantánea; avisa si volvieron apps quitadas
python -m droidops list --risk Recomendado             # filtros: --list --state --search --sistema/--usuario
python -m droidops apply --profile "Samsung - Oficina" --dry-run
python -m droidops apply --uninstall PAQ1 PAQ2 --disable PAQ3 --restrict-bg PAQ4
python -m droidops apply ... --experto                 # pide escribir EXPERTO dos veces
python -m droidops history [--session N] [--csv archivo.csv]
python -m droidops undo --action N | --session N | --baseline
python -m droidops resume --session N                  # lote cortado por desconexión
python -m droidops audit                               # auditoría de seguridad
python -m droidops battery top | unused --dias 30 | frozen | restricted
python -m droidops profile list | show | export | import | from-session N NOMBRE | delete
python -m droidops inventory list | set --responsable --area --activo --notas
python -m droidops report [--formato txt|html|pdf] [--salida archivo]
python -m droidops report --flota [--salida flota.xlsx]   # un renglón por equipo + hoja de hallazgos
```

Guardarraíles: la lista general `resources/never_remove/general.json` y las protecciones vivas del equipo
(teclado, launcher, SMS, teléfono) no se pueden tocar nunca, ni en modo experto; se bloquean en el motor y
también en el cliente ADB. Las listas por marca, "conservar siempre" y el riesgo Inseguro solo se tocan en modo experto.

## Reportes (fase 4)

- **Por equipo** (vista Reportes o `report --formato pdf|html`): ficha, antes y después (paquetes y espacio
  libre, primer escaneo contra el último), apps que cambiaron, acciones por sesión, hallazgos de seguridad y
  lista de pruebas. El HTML sale de una plantilla Jinja2 (`droidops/reports/templates/`); el PDF es la misma
  plantilla impresa con Qt (`QTextDocument` + `QPdfWriter`, A4).
- **Flota** (`report --flota`): XLSX con un renglón por equipo (estado, parche y su antigüedad, hallazgos altos,
  última optimización, responsable...) y una hoja con los hallazgos no informativos.

## Compilar el ejecutable

Doble clic en `tools\build.bat` (se eleva a administrador), o desde PowerShell:

```powershell
.\tools\build.ps1                          # pruebas + PyInstaller -> dist\DroidOps.exe
.\tools\build.ps1 -Compania "Mi Empresa"   # nombre de compañía en Propiedades > Detalles
.\tools\build.ps1 -SinPruebas
```

`build.ps1` prepara `.venv`, descarga platform-tools a `vendor\` si falta, genera el icono si falta
(`tools\make_icon.py`), corre `pytest`, compila con `DroidOps.spec` (un solo archivo, sin consola) y prueba
`DroidOps.exe --version`. El `.exe` incluye `resources/`, el esquema de la BD, las plantillas y adb; **no**
incluye las listas de UAD-ng (se descargan al usarse). Todo lo variable queda en `%LOCALAPPDATA%\DroidOps\`.

El `.exe` también acepta los comandos de la CLI. Como no tiene consola propia, desde PowerShell conviene
redirigir la salida para que espere a que termine:

```powershell
.\DroidOps.exe status | Out-Host
```
## Requisitos

- Windows 10/11 x64
- Python 3.11 (solo para desarrollar; el `.exe` final no lo necesita). Si falta: `winget install Python.Python.3.11`

## Preparar el entorno

Doble clic en `tools\instalar_dependencias.bat` (se eleva a administrador), o desde PowerShell:

```powershell
.\tools\instalar_dependencias.ps1            # crea .venv, instala requirements-dev.txt y corre pytest
.\tools\instalar_dependencias.ps1 -Recrear   # borra .venv y empieza de cero
```

## Probar

No hace falta activar el entorno (en muchos equipos `Activate.ps1` está bloqueado por la política de
ejecución de PowerShell). Use el lanzador `droidops.bat`, que siempre corre con el Python de `.venv`:

```powershell
.\droidops.bat status
.\droidops.bat db info
.\.venv\Scripts\python.exe -m pytest -q
```

En los ejemplos de abajo, `python -m droidops` equivale a `.\droidops.bat`.

## Dónde guarda los datos

Todo lo variable vive en `%LOCALAPPDATA%\DroidOps\` (nunca junto al `.exe`):

| Carpeta / archivo | Contenido |
|---|---|
| `droidops.db` | Base de datos SQLite (WAL) |
| `logs\droidops.log` | Log rotativo (2 MB × 5) |
| `platform-tools\` | `adb.exe` + DLL (copiados del `.exe` o descargados de Google) |
| `cache\` | Copia del catálogo descargado (fase 2) |
| `reportes\` | Reportes generados (fase 4) |
| `respaldos\` | Copia de la BD antes de cada migración |

La variable de entorno `DROIDOPS_HOME` cambia esa carpeta (las pruebas la usan para no tocar tus datos).

## Base de datos y migraciones

- `droidops/db/schema.sql` es la versión 1 del esquema (sección 7 de la especificación).
- Los cambios posteriores van en `droidops/db/migrations/00N_descripcion.sql`; reglas en
  [droidops/db/migrations/README.md](droidops/db/migrations/README.md).
- Cada migración es atómica, se respalda la BD antes de migrar y una BD más nueva que la app se rechaza.

## Estructura

```
droidops/
├── droidops/
│   ├── __main__.py        CLI (python -m droidops)
│   ├── config.py          rutas %LOCALAPPDATA%, ajustes por defecto, recursos
│   ├── core/              enums de la BD, errores, logging, utilidades
│   ├── db/                conexión, migraciones, ajustes
│   ├── adb/ catalog/ actions/ battery/ audit/ fleet/   fase 2
│   ├── reports/           fase 4
│   ├── ui/                fase 3
│   └── resources/         never_remove/, connect_guides/, suspicious.json, icons/
├── tests/                 pytest (+ fixtures/adb con salidas grabadas, fase 2)
└── tools/                 instalar_dependencias.ps1/.bat (build.ps1/.bat en la fase 4)
```

## Créditos

El catálogo de paquetes se descarga en tiempo de ejecución desde
[UAD-ng](https://github.com/Universal-Debloater-Alliance/universal-android-debloater-next-generation)
(GPL-3.0); no se incluye en este repositorio ni en el ejecutable.
