"""Punto de entrada (también del .exe).

- ``python -m droidops`` / ``DroidOps.exe``                    → abre la ventana.
- ``python -m droidops <comando>`` / ``DroidOps.exe <comando>``  → CLI (``--help`` los lista).
"""

import sys

_DEPENDENCIES = ("httpx", "jinja2", "openpyxl", "PySide6")


def _missing_dependencies() -> list[str]:
    import importlib.util

    return [name for name in _DEPENDENCIES if importlib.util.find_spec(name) is None]


def _attach_console() -> None:
    """El .exe no tiene consola propia: para la CLI escribe en la consola desde la que se lanzó.

    Si la salida está redirigida (``DroidOps.exe status | Out-Host``) ya hay dónde escribir, pero se usa la
    codificación de la consola del padre para que las tildes no salgan como '?'.
    """
    import ctypes

    kernel32 = ctypes.windll.kernel32
    attached = bool(kernel32.AttachConsole(-1))   # -1 = consola del proceso padre
    code_page = kernel32.GetConsoleOutputCP() if attached else 0
    encoding = f"cp{code_page}" if code_page else "utf-8"
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding=encoding, errors="replace")
    if not attached:
        return
    if sys.stdout is None:
        sys.stdout = open("CONOUT$", "w", encoding=encoding, errors="replace", buffering=1)  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open("CONOUT$", "w", encoding=encoding, errors="replace", buffering=1)  # noqa: SIM115
    if sys.stdin is None:
        sys.stdin = open("CONIN$", encoding=encoding, errors="replace")  # noqa: SIM115


if __name__ == "__main__":
    frozen = bool(getattr(sys, "frozen", False))
    if not frozen:
        missing = _missing_dependencies()
        if missing:
            print(
                "Faltan librerías de DroidOps en este Python "
                f"({sys.executable}): {', '.join(missing)}.\n"
                "Use el lanzador del proyecto, que trae su propio entorno:\n"
                "    .\\droidops.bat            (ventana)\n"
                "    .\\droidops.bat status     (línea de comandos)\n"
                "Si no existe .venv, ejecute primero:  tools\\instalar_dependencias.bat",
                file=sys.stderr,
            )
            sys.exit(1)

    if len(sys.argv) == 1:
        from droidops.app import run

        sys.exit(run())

    if frozen:
        _attach_console()
    from droidops.cli import main

    sys.exit(main())
