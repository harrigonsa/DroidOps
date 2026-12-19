"""Diagnóstico USB en Windows: ¿el celular está enchufado aunque adb no lo vea?

Se consulta el Administrador de dispositivos (Get-PnpDevice) para distinguir:
cable solo de carga / celular no conectado, falta el driver, o Depuración USB apagada.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

from droidops.adb.protocol import NO_WINDOW
from droidops.core.models import AdbDevice

log = logging.getLogger(__name__)

# Fabricantes por USB Vendor ID.
ANDROID_VENDORS = {
    "04E8": "Samsung", "2717": "Xiaomi", "22B8": "Motorola", "18D1": "Google",
    "22D9": "Oppo/Realme", "2A70": "OnePlus", "12D1": "Huawei", "339B": "Honor",
    "2D95": "Vivo", "0BB4": "HTC", "1004": "LG", "0FCE": "Sony", "19D2": "ZTE",
    "1BBB": "TCL/Alcatel", "29A9": "Nokia (HMD)", "2A45": "Meizu", "0E8D": "MediaTek",
    "05C6": "Qualcomm", "1EBF": "Tecno/Infinix",
}
DRIVER_LINKS = {
    "Samsung": "https://developer.samsung.com/android-usb-driver",
    "otros": "https://developer.android.com/studio/run/win-usb",
}
_PS_QUERY = (
    "Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'USB\\VID_*' } | "
    "Select-Object FriendlyName, Status, InstanceId | ConvertTo-Json -Compress"
)


@dataclass(frozen=True)
class UsbDevice:
    name: str
    status: str          # OK, Error, Degraded, Unknown
    instance_id: str
    vendor: str

    @property
    def driver_problem(self) -> bool:
        return self.status.upper() not in ("OK", "")

    @property
    def is_adb_interface(self) -> bool:
        return "adb" in self.name.lower()


def _run_powershell() -> str:
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _PS_QUERY],
        capture_output=True, timeout=25, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
    )
    return proc.stdout.decode("utf-8", errors="replace")


def parse_pnp_json(text: str) -> list[UsbDevice]:
    text = text.strip()
    if not text:
        return []
    data = json.loads(text)
    if isinstance(data, dict):
        data = [data]
    devices = []
    for item in data:
        instance = str(item.get("InstanceId") or "")
        match = re.match(r"USB\\VID_([0-9A-F]{4})", instance, re.IGNORECASE)
        if not match or match.group(1).upper() not in ANDROID_VENDORS:
            continue
        devices.append(
            UsbDevice(
                name=str(item.get("FriendlyName") or "Dispositivo USB"),
                status=str(item.get("Status") or "Unknown"),
                instance_id=instance,
                vendor=ANDROID_VENDORS[match.group(1).upper()],
            )
        )
    return devices


def list_android_usb(runner: Callable[[], str] | None = None) -> list[UsbDevice]:
    if runner is None and os.name != "nt":
        return []
    try:
        return parse_pnp_json((runner or _run_powershell)())
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        log.warning("No se pudo consultar los dispositivos USB: %s", exc)
        return []


def diagnose(adb_devices: list[AdbDevice], usb_devices: list[UsbDevice]) -> list[str]:
    """Consejos en español según lo que ven adb y Windows."""
    hints: list[str] = []
    for dev in adb_devices:
        if dev.state == "unauthorized":
            hints.append(
                f"{dev.serial}: desbloquee el celular y acepte '¿Permitir depuración USB?' "
                "(marque 'Permitir siempre desde esta computadora')."
            )
        elif dev.state == "offline":
            hints.append(
                f"{dev.serial}: aparece desconectado. Desenchufe y vuelva a enchufar el cable; "
                "si sigue igual, en Opciones de desarrollador use 'Revocar autorizaciones de "
                "depuración USB' y vuelva a conectar."
            )
        elif dev.state not in ("device",):
            hints.append(f"{dev.serial}: estado '{dev.state}'. Reinicie el celular en modo normal.")
    if any(d.ready for d in adb_devices):
        return hints

    broken = [u for u in usb_devices if u.driver_problem]
    for usb in broken:
        link = DRIVER_LINKS.get(usb.vendor, DRIVER_LINKS["otros"])
        hints.append(
            f"Windows ve '{usb.name}' ({usb.vendor}) pero sin el controlador correcto. "
            f"Instale el driver USB del fabricante: {link}"
        )
    if usb_devices and not broken:
        if any(u.is_adb_interface for u in usb_devices):
            hints.append(
                "Windows ve la interfaz ADB del celular pero adb no: reinicie adb "
                "(droidops adb reiniciar) y revise que no haya otro programa usando adb."
            )
        else:
            vendor = usb_devices[0].vendor
            hints.append(
                f"Hay un celular {vendor} conectado, pero sin Depuración USB. Active Opciones de "
                "desarrollador (tocar 7 veces 'Número de compilación') y luego 'Depuración USB'. "
                "Si ya está activa, cambie el modo USB a 'Transferencia de archivos'."
            )
    if not usb_devices and not adb_devices:
        hints.append(
            "No se detecta ningún celular por USB. Pruebe otro cable (algunos solo cargan) "
            "u otro puerto, y desbloquee la pantalla del celular."
        )
    return hints
