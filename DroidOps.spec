# -*- mode: python ; coding: utf-8 -*-
# PyInstaller: un solo DroidOps.exe sin consola, con icono, metadatos de versión y adb incluido.
# Compilar con tools\build.ps1 (descarga platform-tools si falta y corre las pruebas antes).
import os
import sys
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ROOT = Path(SPECPATH).resolve()
sys.path.insert(0, str(ROOT))
from droidops import (  # noqa: E402
    APP_NAME,
    AUTHOR,
    AUTHOR_SPECIALTY,
    AUTHOR_TITLE,
    COPYRIGHT,
    COUNTRY,
    __version__,
)

PKG = ROOT / "droidops"
PLATFORM_TOOLS = ROOT / "vendor" / "platform-tools"
REQUIRED_ADB = ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll")
missing = [name for name in REQUIRED_ADB if not (PLATFORM_TOOLS / name).is_file()]
if missing:
    raise SystemExit(f"Faltan {', '.join(missing)} en {PLATFORM_TOOLS}. "
                     "Ejecute tools\\build.ps1 (lo descarga) o: python -m droidops adb empaquetar")

# Datos: recursos, esquema y migraciones de la BD, plantillas de reportes y adb.
# Las listas de UAD-ng NO se incluyen (GPL-3.0): se descargan al usar la app.
datas = [
    (str(PKG / "resources"), "droidops/resources"),
    (str(PKG / "db" / "schema.sql"), "droidops/db"),
    (str(PKG / "reports" / "templates"), "droidops/reports/templates"),
]
datas += [(str(path), "droidops/db/migrations") for path in sorted((PKG / "db" / "migrations").glob("*.sql"))]
datas += [(str(PLATFORM_TOOLS / name), "platform-tools")
          for name in (*REQUIRED_ADB, "NOTICE.txt", "source.properties") if (PLATFORM_TOOLS / name).is_file()]

# Versión de Windows: "0.1.0" -> (0, 1, 0, 0)
numbers = tuple(int(part) for part in (__version__.split(".") + ["0", "0", "0"])[:4])
company = os.environ.get("DROIDOPS_COMPANY") or AUTHOR
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers, mask=0x3F, flags=0x0, OS=0x40004, fileType=0x1,
                      subtype=0x0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable("0C0A04B0", [   # español (alfabetización internacional), Unicode
            StringStruct("CompanyName", company),
            StringStruct("FileDescription", "DroidOps: optimización de celulares Android por ADB"),
            StringStruct("FileVersion", __version__),
            StringStruct("InternalName", APP_NAME),
            StringStruct("OriginalFilename", f"{APP_NAME}.exe"),
            StringStruct("ProductName", APP_NAME),
            StringStruct("ProductVersion", __version__),
            StringStruct("LegalCopyright", COPYRIGHT),
            StringStruct("Comments", f"Creado por {AUTHOR}, {AUTHOR_TITLE}, {AUTHOR_SPECIALTY}. "
                                     f"Hecho en {COUNTRY}. Incluye adb (Android SDK Platform-Tools, Google)."),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0C0A, 1200])]),
    ],
)
build_dir = ROOT / "build"
build_dir.mkdir(exist_ok=True)
version_file = build_dir / "version_info.txt"
version_file.write_text(str(version_info), encoding="utf-8")

a = Analysis(
    [str(PKG / "__main__.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "_pytest", "PyInstaller", "setuptools", "pip", "IPython"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=str(PKG / "resources" / "icons" / "droidops.ico"),
    version=str(version_file),
)
