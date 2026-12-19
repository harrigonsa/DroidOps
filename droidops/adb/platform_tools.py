"""Obtención de adb.exe.

Orden (especificación 4.1):
0. El .exe trae adb.exe + DLL; se copian a %LOCALAPPDATA%\\DroidOps\\platform-tools
   (el servidor de adb sobrevive al cierre de la app y no puede correr desde la carpeta
   temporal de PyInstaller, que se borra al salir).
1. Ruta configurada → la copia gestionada en %LOCALAPPDATA% → PATH.
2. Si no hay ninguno: descargar de Google (con confirmación y tamaño).
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import sys
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from droidops.config import PACKAGE_DIR, AppPaths, get_paths, is_frozen
from droidops.core.errors import AdbError

log = logging.getLogger(__name__)

PLATFORM_TOOLS_URL = (
    "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
)
REQUIRED_FILES = ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll")
OPTIONAL_FILES = ("NOTICE.txt", "source.properties")


@dataclass(frozen=True)
class AdbLocation:
    path: Path
    source: str          # configurado, incluido, PATH


def bundled_dir() -> Path:
    """platform-tools empaquetado: dentro del .exe, o vendor/ del proyecto en desarrollo."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS")) / "platform-tools"
    return PACKAGE_DIR.parent / "vendor" / "platform-tools"


def has_platform_tools(folder: Path) -> bool:
    return all((folder / name).is_file() for name in REQUIRED_FILES)


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            sha.update(chunk)
    return sha.hexdigest()


def sync_bundled(paths: AppPaths | None = None, bundle: Path | None = None) -> bool:
    """Copia el adb incluido a la carpeta gestionada si falta o cambió. True si hay copia lista."""
    paths = paths or get_paths()
    bundle = bundle or bundled_dir()
    target = paths.platform_tools_dir
    if not has_platform_tools(bundle):
        return has_platform_tools(target)
    target.mkdir(parents=True, exist_ok=True)
    for name in REQUIRED_FILES + OPTIONAL_FILES:
        src, dst = bundle / name, target / name
        if not src.is_file():
            continue
        if dst.is_file() and dst.stat().st_size == src.stat().st_size and _digest(dst) == _digest(src):
            continue
        tmp = dst.with_suffix(dst.suffix + ".nuevo")
        try:
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            log.info("Copiado %s a %s", name, target)
        except PermissionError:
            # adb.exe en uso (servidor corriendo): se queda la versión anterior.
            tmp.unlink(missing_ok=True)
            log.warning("No se pudo actualizar %s (en uso); se usa la copia existente.", dst)
    return has_platform_tools(target)


def find_adb(
    configured: str | None = None, paths: AppPaths | None = None, *, sync: bool = True
) -> AdbLocation | None:
    paths = paths or get_paths()
    if configured:
        candidate = Path(configured)
        if candidate.is_file():
            return AdbLocation(candidate, "configurado")
        log.warning("La ruta de adb configurada no existe: %s", configured)
    if sync:
        sync_bundled(paths)
    if paths.managed_adb.is_file():
        return AdbLocation(paths.managed_adb, "incluido")
    found = shutil.which("adb")
    if found:
        return AdbLocation(Path(found), "PATH")
    return None


def remote_size(client: httpx.Client | None = None, url: str = PLATFORM_TOOLS_URL) -> int | None:
    """Tamaño de la descarga en bytes (para mostrarlo antes de confirmar)."""
    own = client is None
    client = client or httpx.Client(timeout=20, follow_redirects=True)
    try:
        response = client.head(url)
        response.raise_for_status()
        length = response.headers.get("content-length")
        return int(length) if length and length.isdigit() else None
    except httpx.HTTPError as exc:
        log.warning("No se pudo consultar el tamaño de platform-tools: %s", exc)
        return None
    finally:
        if own:
            client.close()


def download_platform_tools(
    dest_dir: Path,
    *,
    client: httpx.Client | None = None,
    url: str = PLATFORM_TOOLS_URL,
    progress: Callable[[int, int | None], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> Path:
    """Descarga el zip oficial y extrae solo adb.exe, sus DLL y la nota de licencia."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    own = client is None
    client = client or httpx.Client(timeout=60, follow_redirects=True)
    fd, tmp_name = tempfile.mkstemp(suffix=".zip", dir=dest_dir.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh, client.stream("GET", url) as response:
            response.raise_for_status()
            total = response.headers.get("content-length")
            total_bytes = int(total) if total and total.isdigit() else None
            done = 0
            for chunk in response.iter_bytes(1 << 16):
                if cancel and cancel():
                    raise AdbError("Descarga cancelada.")
                fh.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total_bytes)
        _extract(tmp, dest_dir)
    except httpx.HTTPError as exc:
        raise AdbError(f"No se pudo descargar platform-tools: {exc}") from exc
    finally:
        tmp.unlink(missing_ok=True)
        if own:
            client.close()
    log.info("platform-tools descargado en %s", dest_dir)
    return dest_dir / "adb.exe"


def _extract(zip_path: Path, dest_dir: Path) -> None:
    wanted = set(REQUIRED_FILES + OPTIONAL_FILES)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for member in archive.infolist():
                # Solo archivos de primer nivel de platform-tools/, escritos por nombre:
                # nada del zip decide la ruta de destino.
                parts = member.filename.replace("\\", "/").split("/")
                if len(parts) != 2 or parts[0] != "platform-tools" or parts[1] not in wanted:
                    continue
                with archive.open(member) as src, (dest_dir / parts[1]).open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    except zipfile.BadZipFile as exc:
        raise AdbError("El archivo descargado no es un zip válido.") from exc
    missing = [name for name in REQUIRED_FILES if not (dest_dir / name).is_file()]
    if missing:
        raise AdbError(f"El zip de platform-tools no trae: {', '.join(missing)}")
