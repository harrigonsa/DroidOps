"""Valores de texto que se guardan en la BD. Usar siempre estas constantes, nunca literales.

El esquema no lleva CHECK sobre estas columnas a propósito: en SQLite agregar un
valor nuevo a un CHECK obliga a reconstruir la tabla. La validación vive aquí.
"""

from enum import StrEnum


class BrandFamily(StrEnum):
    SAMSUNG = "samsung"
    XIAOMI = "xiaomi"     # incluye Redmi y POCO
    MOTOROLA = "motorola"
    OPPO = "oppo"         # incluye Realme y OnePlus
    HUAWEI = "huawei"     # incluye Honor
    OTHER = "other"


class DeviceStatus(StrEnum):
    NUEVO = "nuevo"
    OPTIMIZADO = "optimizado"
    CON_ALERTAS = "con_alertas"
    PENDIENTE = "pendiente"


class ScanKind(StrEnum):
    INICIAL = "inicial"
    PREVIO = "previo"
    POSTERIOR = "posterior"
    REESCANEO = "reescaneo"


class PackageState(StrEnum):
    ENABLED = "enabled"
    DISABLED = "disabled"
    UNINSTALLED_USER0 = "uninstalled_user0"


class ProfileAction(StrEnum):
    UNINSTALL = "uninstall"
    DISABLE = "disable"
    RESTRICT_BG = "restrict_bg"
    STANDBY_RESTRICTED = "standby_restricted"
    KEEP = "keep"
    SETTING = "setting"


class SessionStatus(StrEnum):
    EN_CURSO = "en_curso"
    COMPLETA = "completa"
    INCOMPLETA = "incompleta"
    REVERTIDA = "revertida"


class Severity(StrEnum):
    ALTA = "alta"
    MEDIA = "media"
    BAJA = "baja"
    INFO = "info"
