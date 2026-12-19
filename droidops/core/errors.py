"""Jerarquía de errores de DroidOps. Los mensajes van en español: llegan a la interfaz."""


class DroidOpsError(Exception):
    """Error base de la aplicación."""


# --- Base de datos ---------------------------------------------------------

class DatabaseError(DroidOpsError):
    """Problema con la base de datos local."""


class MigrationError(DatabaseError):
    """Una migración no se pudo aplicar o el conjunto de migraciones es inválido."""


class SchemaTooNewError(MigrationError):
    """La BD fue creada por una versión más nueva de DroidOps."""


# --- ADB -------------------------------------------------------------------

class AdbError(DroidOpsError):
    """Fallo al ejecutar adb."""


class AdbNotFoundError(AdbError):
    """No hay adb.exe disponible."""


class AdbTimeoutError(AdbError):
    """Un comando de adb tardó más de lo permitido."""


class AdbDisconnectedError(AdbError):
    """El celular se desconectó o dejó de responder."""


class NoDeviceError(AdbError):
    """No hay un celular listo (o hay varios y no se eligió uno)."""


class UnsafeCommandError(AdbError):
    """Se intentó ejecutar un comando prohibido o con argumentos no validados."""


class InvalidPackageNameError(UnsafeCommandError):
    """Nombre de paquete o componente con formato inválido."""


# --- Catálogo, acciones, perfiles ------------------------------------------

class CatalogError(DroidOpsError):
    """No se pudo descargar o interpretar el catálogo."""


class GuardrailError(DroidOpsError):
    """Un guardarraíl bloqueó la acción."""


class ActionError(DroidOpsError):
    """Una acción sobre el celular falló."""


class ProfileError(DroidOpsError):
    """Perfil inexistente o con formato inválido."""
