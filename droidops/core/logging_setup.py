"""Logging rotativo en %LOCALAPPDATA%\\DroidOps\\logs\\droidops.log."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

FILE_FORMAT = "%(asctime)s %(levelname)-8s [%(threadName)s] %(name)s: %(message)s"
CONSOLE_FORMAT = "%(levelname)s: %(message)s"
MAX_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 5

# Marca para reconocer los manejadores que instaló DroidOps y no tocar los ajenos.
_TAG = "_droidops_handler"
_LEVELS_ES = {"DEBUG": "Depuración", "INFO": "Info", "WARNING": "Aviso", "ERROR": "Error",
              "CRITICAL": "Error grave"}


class _SpanishConsoleFormatter(logging.Formatter):
    """En consola el nivel va en español (el archivo de log conserva los nombres estándar)."""

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        level = _LEVELS_ES.get(record.levelname, record.levelname)
        text = f"{level}: {message}"
        if record.exc_info:
            text += "\n" + self.formatException(record.exc_info)
        return text


def setup_logging(
    log_file: Path,
    *,
    level: int = logging.INFO,
    console_level: int | None = None,
    max_bytes: int = MAX_BYTES,
    backup_count: int = BACKUP_COUNT,
) -> logging.Logger:
    """Configura el log rotativo (y opcionalmente la consola). Se puede llamar varias veces."""
    log_file = Path(log_file)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    shutdown_logging()

    root = logging.getLogger()

    file_handler = RotatingFileHandler(
        log_file, maxBytes=max_bytes, backupCount=backup_count, encoding="utf-8"
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(logging.Formatter(FILE_FORMAT))
    setattr(file_handler, _TAG, True)
    root.addHandler(file_handler)

    # En el .exe con --windowed no hay consola: sys.stderr es None.
    if console_level is not None and sys.stderr is not None:
        console = logging.StreamHandler(sys.stderr)
        console.setLevel(console_level)
        console.setFormatter(_SpanishConsoleFormatter(CONSOLE_FORMAT))
        setattr(console, _TAG, True)
        root.addHandler(console)

    root.setLevel(min(level, console_level if console_level is not None else level))
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    return logging.getLogger("droidops")


def shutdown_logging() -> None:
    """Quita y cierra los manejadores de DroidOps (libera el archivo de log)."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _TAG, False):
            root.removeHandler(handler)
            handler.close()
