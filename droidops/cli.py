"""CLI de DroidOps: ``python -m droidops <comando>`` (fase 2: backend sin interfaz)."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx

from droidops import APP_NAME, AUTHOR, AUTHOR_SPECIALTY, AUTHOR_TITLE, COPYRIGHT, COUNTRY, __version__
from droidops.config import get_paths
from droidops.core.errors import AdbNotFoundError, DroidOpsError, NoDeviceError
from droidops.core.logging_setup import setup_logging

log = logging.getLogger("droidops")

# argparse no trae traducción al español: se reemplazan sus textos fijos.
_ARGPARSE_ES = {
    "usage: ": "uso: ",
    "positional arguments": "argumentos",
    "options": "opciones",
    "show this help message and exit": "mostrar esta ayuda y salir",
    "show program's version number and exit": "mostrar la versión y salir",
    "%(prog)s: error: %(message)s\n": "%(prog)s: error: %(message)s\n",
    "the following arguments are required: %s": "faltan estos argumentos: %s",
    "invalid choice: %(value)r (choose from %(choices)s)": "opción inválida: %(value)r (opciones: %(choices)s)",
    "unrecognized arguments: %s": "argumentos no reconocidos: %s",
    "expected one argument": "se esperaba un argumento",
    "expected at least one argument": "se esperaba al menos un argumento",
    "argument %(argument_name)s: %(message)s": "argumento %(argument_name)s: %(message)s",
    "not allowed with argument %s": "no se puede usar junto con %s",
    "one of the arguments %s is required": "falta uno de estos argumentos: %s",
}
argparse._ = lambda text: _ARGPARSE_ES.get(text, text)  # type: ignore[attr-defined]


# --- utilidades de salida --------------------------------------------------------


def table(rows: Sequence[Sequence[object]], headers: Sequence[str], max_width: int = 60) -> str:
    cells = [[("" if v is None else str(v)) for v in row] for row in rows]
    cells = [[c if len(c) <= max_width else c[: max_width - 1] + "…" for c in row] for row in cells]
    widths = [len(h) for h in headers]
    for row in cells:
        widths = [max(w, len(c)) for w, c in zip(widths, row)]
    line = "  ".join(h.ljust(w) for h, w in zip(headers, widths))
    out = [line, "  ".join("-" * w for w in widths)]
    out += ["  ".join(c.ljust(w) for c, w in zip(row, widths)) for row in cells]
    return "\n".join(out)


def _progress(done: int, total: int, text: str) -> None:
    print(f"  [{done}/{total}] {text}", flush=True)


# --- contexto de ejecución ----------------------------------------------------------


class Cli:
    def __init__(
        self,
        args: argparse.Namespace,
        *,
        transport=None,
        http_client: httpx.Client | None = None,
        ask: Callable[[str], str] = input,
    ):
        from droidops.db import open_database
        from droidops.db.settings_store import SettingsStore

        self.args = args
        self.paths = get_paths().ensure()
        self.conn = open_database()
        self.settings = SettingsStore(self.conn)
        self._transport = transport
        self.http_client = http_client
        self._ask = ask

    def close(self) -> None:
        self.conn.close()

    # interacción
    def confirm(self, question: str) -> bool:
        if getattr(self.args, "si", False):
            return True
        answer = self._ask(f"{question} (s/N): ").strip().lower()
        return answer in ("s", "si", "sí", "y", "yes")

    def expert_mode(self):
        from droidops.actions.guardrails import ExpertMode

        if not getattr(self.args, "experto", False):
            return ExpertMode()
        print("MODO EXPERTO: permite tocar paquetes críticos de la marca, 'conservar siempre' y riesgo Inseguro.")
        print("La lista general 'nunca tocar' sigue bloqueada. Puede dejar el equipo inutilizable.")
        first = self._ask(f"Escriba {ExpertMode.PHRASE} para confirmar: ")
        second = self._ask(f"Escriba {ExpertMode.PHRASE} otra vez: ")
        return ExpertMode.activate(first, second)

    # adb
    def root_client(self):
        from droidops.adb.client import AdbClient
        from droidops.adb.platform_tools import find_adb
        from droidops.adb.protocol import SubprocessAdb

        if self._transport is not None:
            return AdbClient(self._transport)
        location = find_adb(self.settings.get("adb_path"), self.paths)
        if location is None:
            raise AdbNotFoundError("No hay adb disponible. Ejecute:  python -m droidops adb instalar")
        log.debug("adb: %s (%s)", location.path, location.source)
        return AdbClient(SubprocessAdb(location.path))

    def device_client(self):
        from droidops.adb.windows_usb import diagnose, list_android_usb

        root = self.root_client()
        devices = root.devices()
        wanted = getattr(self.args, "serial", None)
        ready = [d for d in devices if d.ready]
        if wanted:
            match = [d for d in devices if d.serial == wanted]
            if not match or not match[0].ready:
                state = match[0].state if match else "no conectado"
                raise NoDeviceError(f"El celular {wanted} no está listo ({state}).")
            return root.for_device(wanted)
        if len(ready) == 1:
            return root.for_device(ready[0].serial)
        if len(ready) > 1:
            serials = ", ".join(d.serial for d in ready)
            raise NoDeviceError(f"Hay varios celulares ({serials}). Elija uno con -s SERIAL.")
        usb = list_android_usb() if self._transport is None else []
        hints = diagnose(devices, usb)
        raise NoDeviceError("No hay un celular listo.\n  - " + "\n  - ".join(hints))

    def connected_device(self):
        from droidops.adb.device import read_device_info
        from droidops.fleet.inventory import upsert_device

        client = self.device_client()
        info = read_device_info(client)
        device_id = upsert_device(self.conn, info)
        return client, device_id, info

    def known_device_id(self) -> int:
        """Equipo indicado con -s (aunque no esté conectado) o el conectado."""
        from droidops.fleet.inventory import get_device

        serial = getattr(self.args, "serial", None)
        if serial:
            row = get_device(self.conn, serial)
            if row is not None:
                return row["id"]
        return self.connected_device()[1]

    def refresh_catalog_if_needed(self) -> None:
        from droidops.catalog.uad import fetch_catalog, needs_refresh

        if not needs_refresh(self.conn, int(self.settings.get("catalog_max_age_days") or 7)):
            return
        print("Actualizando el catálogo de paquetes (UAD-ng)...")
        try:
            result = fetch_catalog(self.conn, self.paths, client=self.http_client)
            print(f"  {result.message}")
        except DroidOpsError as exc:
            print(f"  Aviso: {exc}")


# --- comandos ------------------------------------------------------------------------


def cmd_protect(cli: Cli) -> int:
    """Apps de la empresa: 'conservar siempre' (nada las desinstala, desactiva ni restringe)."""
    from droidops.catalog.resolver import protect_app, protected_packages, unprotect_app
    from droidops.core.validation import validate_package

    if not cli.args.paquetes:
        rows = protected_packages(cli.conn)
        if not rows:
            print("No hay apps protegidas. Use: droidops proteger PAQUETE [--nota TEXTO]")
            return 0
        print("Apps protegidas (conservar siempre):")
        for row in rows:
            print(f"  {row['package']:<45} {row['notes'] or ''}")
        return 0
    for pkg in cli.args.paquetes:
        pkg = validate_package(pkg)
        if cli.args.quitar:
            unprotect_app(cli.conn, pkg)
            print(f"{pkg}: ya no está protegida.")
        else:
            protect_app(cli.conn, pkg, cli.args.nota)
            print(f"{pkg}: protegida. Para darle prioridad: droidops apply --prioritize {pkg}")
    return 0


def cmd_guide(cli: Cli) -> int:
    from droidops.core.guides import guide_text, load_guides

    guides = load_guides()
    if not cli.args.marca:
        print("Guías disponibles (droidops guia MARCA):")
        for g in guides.guides:
            print(f"  {g.brand:<10} {g.title}")
        return 0
    guide = guides.for_brand(cli.args.marca)
    if guide is None:
        print("No hay guías de conexión.", file=sys.stderr)
        return 1
    print(guide_text(guide, guides))
    return 0


def cmd_paths(cli: Cli) -> int:
    paths = cli.paths
    rows = [
        ("Datos", paths.home), ("Base de datos", paths.db_file), ("Logs", paths.log_file),
        ("platform-tools", paths.platform_tools_dir), ("Caché", paths.cache_dir),
        ("Reportes", paths.reports_dir), ("Respaldos", paths.backups_dir),
    ]
    width = max(len(label) for label, _ in rows)
    for label, value in rows:
        print(f"{label:<{width}}  {value}")
    return 0


def cmd_db(cli: Cli) -> int:
    from droidops.db import current_version, latest_version

    version = current_version(cli.conn)
    if cli.args.db_command == "init":
        print(f"Base de datos lista: {cli.paths.db_file}")
        print(f"Versión del esquema: {version}")
        return 0
    print(f"Archivo:  {cli.paths.db_file}")
    print(f"Tamaño:   {cli.paths.db_file.stat().st_size / 1024:.1f} KB")
    print(f"Esquema:  versión {version} (la app conoce hasta la {latest_version()})")
    print("Registros por tabla:")
    tables = [r[0] for r in cli.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    width = max(len(t) for t in tables)
    for name in tables:
        count = cli.conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
        print(f"  {name:<{width}}  {count}")
    return 0


def cmd_status(cli: Cli) -> int:
    from droidops.actions.engine import incomplete_sessions
    from droidops.adb.windows_usb import diagnose, list_android_usb
    from droidops.catalog.uad import catalog_status
    from droidops.fleet.inventory import get_device

    root = cli.root_client()
    print(f"adb:       {root.version()}")
    devices = root.devices()
    if devices:
        print(table([(d.serial, d.state, d.model or "") for d in devices], ["Serie", "Estado", "Modelo"]))
    else:
        print("Celulares: ninguno")
    if not any(d.ready for d in devices):
        usb = list_android_usb() if cli._transport is None else []
        for hint in diagnose(devices, usb):
            print(f"  -> {hint}")
    status = catalog_status(cli.conn)
    print(f"Catálogo:  {status['entradas']} paquetes, descargado {status['descargado'] or 'nunca'}")
    print("Modo:      normal")
    for dev in devices:
        row = get_device(cli.conn, dev.serial)
        if row:
            for s in incomplete_sessions(cli.conn, row["id"]):
                print(f"  ! {dev.serial}: la sesión {s['id']} quedó incompleta ({s['pending']} pendientes). "
                      f"Use 'resume --session {s['id']}' o 'undo --session {s['id']}'.")
    return 0


def cmd_adb(cli: Cli) -> int:
    from droidops.adb.platform_tools import (
        bundled_dir, download_platform_tools, find_adb, remote_size, sync_bundled,
    )

    action = cli.args.adb_command
    if action == "reiniciar":
        root = cli.root_client()
        if not cli.confirm("Esto cierra el servidor de adb (también el de otros programas). ¿Continuar?"):
            return 1
        root.kill_server()
        print(f"{len(root.devices())} celular(es) tras reiniciar adb.")
        return 0

    dest = bundled_dir() if action == "empaquetar" else cli.paths.platform_tools_dir
    if action == "instalar":
        if sync_bundled(cli.paths):
            location = find_adb(None, cli.paths, sync=False)
            print(f"adb listo: {location.path} ({location.source})")
            return 0
        found = find_adb(cli.settings.get("adb_path"), cli.paths, sync=False)
        if found is not None and found.source != "incluido":
            print(f"Ya hay adb disponible: {found.path} ({found.source})")
            return 0
    size = remote_size(cli.http_client)
    size_text = f"{size / 1024 / 1024:.1f} MB" if size else "tamaño desconocido"
    print(f"Se descargará platform-tools de Google ({size_text}) en {dest}.")
    if not cli.confirm("¿Descargar ahora?"):
        return 1
    adb = download_platform_tools(dest, client=cli.http_client)
    print(f"Listo: {adb}")
    return 0


def _print_device(info, device_row=None) -> None:
    rows = [
        ("Marca / modelo", f"{info.manufacturer or ''} {info.model or ''}".strip()),
        ("Serie", info.serial),
        ("Android", f"{info.android_release} (SDK {info.sdk})"),
        ("Capa del fabricante", info.rom_display or "-"),
        ("Parche de seguridad", info.security_patch or "-"),
        ("Batería", f"{info.battery.level}% · salud {info.battery.health} · "
                    f"{info.battery.temperature_c} °C" + (f" · {info.battery.cycle_count} ciclos"
                                                         if info.battery.cycle_count else "")),
        ("Almacenamiento", f"{info.storage.free_mb} MB libres de {info.storage.total_mb} MB"),
        ("RAM", f"{info.ram_total_mb} MB"),
    ]
    if device_row is not None:
        rows.append(("Estado en inventario", device_row["status"]))
    width = max(len(k) for k, _ in rows)
    for key, value in rows:
        print(f"{key:<{width}}  {value}")


def cmd_info(cli: Cli) -> int:
    from droidops.fleet.inventory import get_device

    _, device_id, info = cli.connected_device()
    _print_device(info, get_device(cli.conn, device_id))
    return 0


def cmd_scan(cli: Cli) -> int:
    from collections import Counter

    from droidops.actions.engine import incomplete_sessions
    from droidops.adb.device import read_packages
    from droidops.core.enums import ScanKind
    from droidops.fleet.snapshots import (
        baseline_scan_id, returned_apps, save_scan, states_of,
    )

    client, device_id, info = cli.connected_device()
    cli.refresh_catalog_if_needed()
    first = baseline_scan_id(cli.conn, device_id) is None
    print(f"Escaneando {info.manufacturer} {info.model} ({info.serial})...")
    packages = read_packages(client, details=not cli.args.sin_detalles)
    kind = ScanKind.INICIAL if first else ScanKind.REESCANEO
    scan_id = save_scan(cli.conn, device_id, info, packages, kind)
    counts = Counter(p.state.value for p in packages)
    print(f"Escaneo #{scan_id} ({kind.value}): {len(packages)} paquetes - "
          f"{counts.get('enabled', 0)} activos, {counts.get('disabled', 0)} desactivados, "
          f"{counts.get('uninstalled_user0', 0)} desinstalados.")
    if first:
        print("Es el primer escaneo: queda como línea base para 'undo --baseline'.")
    back = returned_apps(cli.conn, device_id, states_of(packages))
    if back:
        print(f"\n¡ATENCIÓN! {len(back)} app(s) quitadas volvieron (actualización del fabricante o de Google):")
        for app in back:
            print(f"  - {app.package} (se aplicó {app.action} el {app.executed_at}; ahora: {app.state_now})")
        print("  Puede volver a aplicar el perfil con:  apply --profile NOMBRE")
    for s in incomplete_sessions(cli.conn, device_id):
        print(f"\n! La sesión {s['id']} quedó incompleta ({s['pending']} pendientes): "
              f"'resume --session {s['id']}' o 'undo --session {s['id']}'.")
    return 0


def cmd_catalog(cli: Cli) -> int:
    from droidops.catalog.uad import UAD_HOME, catalog_status, fetch_catalog

    if cli.args.catalog_command == "update":
        result = fetch_catalog(cli.conn, cli.paths, client=cli.http_client, force=cli.args.forzar)
        print(result.message)
    status = catalog_status(cli.conn)
    print(f"Catálogo: {status['entradas']} paquetes, descargado {status['descargado'] or 'nunca'}.")
    print(f"Fuente: listas de Universal Android Debloater Next Generation (GPL-3.0) - {UAD_HOME}")
    return 0


def cmd_list(cli: Cli) -> int:
    from droidops.catalog.resolver import CatalogResolver
    from droidops.catalog.uad import normalize_risk
    from droidops.core.errors import ActionError
    from droidops.fleet.snapshots import latest_scan_id, scan_packages

    device_id = cli.known_device_id()
    scan_id = latest_scan_id(cli.conn, device_id)
    if scan_id is None:
        raise ActionError("Este equipo no tiene escaneos: ejecute 'scan' primero.")
    resolver = CatalogResolver(cli.conn)
    risks = {normalize_risk(r) for r in cli.args.risk or []}
    lists = {l.lower() for l in cli.args.list or []}
    states = {s.lower() for s in cli.args.state or []}
    search = (cli.args.search or "").lower()
    rows = []
    for pkg, row in sorted(scan_packages(cli.conn, scan_id).items()):
        entry = resolver.get(pkg)
        if risks and (entry.removal or "") not in risks:
            continue
        if lists and (entry.list or "").lower() not in lists:
            continue
        if states and row["state"] not in states:
            continue
        if cli.args.sistema and not row["is_system"]:
            continue
        if cli.args.usuario and row["is_system"]:
            continue
        if search and search not in pkg.lower() and search not in (entry.description or "").lower():
            continue
        rows.append((pkg, row["state"], entry.risk_es, entry.list or "-",
                     (entry.description or "").replace("\n", " ")))
    print(table(rows[: cli.args.limite], ["Paquete", "Estado", "Riesgo", "Lista", "Descripción"]))
    print(f"\n{len(rows)} paquete(s) del escaneo #{scan_id}" +
          (f" (mostrando {cli.args.limite})" if len(rows) > cli.args.limite else ""))
    return 0


def _requests_from_args(cli: Cli):
    from droidops.actions.engine import ActionRequest
    from droidops.actions.types import ActionType
    from droidops.fleet.profiles import profile_requests

    args = cli.args
    if args.profile:
        return profile_requests(cli.conn, args.profile)
    requests = []
    for option, action in (
        ("uninstall", ActionType.UNINSTALL), ("disable", ActionType.DISABLE),
        ("restore", ActionType.RESTORE), ("enable", ActionType.ENABLE),
        ("restrict_bg", ActionType.RESTRICT_BG), ("allow_bg", ActionType.ALLOW_BG),
        ("standby", ActionType.STANDBY_RESTRICTED), ("prioritize", ActionType.PRIORITIZE),
    ):
        for pkg in getattr(args, option) or []:
            requests.append(ActionRequest(action, pkg))
    for setting in args.setting or []:
        key, _, value = setting.partition("=")
        requests.append(ActionRequest(ActionType.SETTING, key.strip(), value.strip() or None))
    return None, requests


def _print_plan(plan) -> None:
    from droidops.actions.types import ACTION_LABELS_ES

    rows = []
    for item in plan.items:
        status = {"aplicar": "APLICAR", "omitida": "omitida", "bloqueada": "BLOQUEADA"}[item.status]
        note = item.reason or "; ".join(item.warnings)
        risk = item.entry.risk_es if item.entry else ""
        rows.append((item.seq, status, ACTION_LABELS_ES[item.action], item.target,
                     item.current or "", risk, note))
    print(table(rows, ["#", "Resultado", "Acción", "Destino", "Ahora", "Riesgo", "Notas"], max_width=70))
    print(f"\nA aplicar: {len(plan.to_apply)} · omitidas: {len(plan.skipped)} · bloqueadas: {len(plan.blocked)}")


def cmd_apply(cli: Cli) -> int:
    from droidops.actions.engine import ActionEngine

    profile_id, requests = _requests_from_args(cli)
    if not requests:
        print("No se indicó ninguna acción (use --profile o --uninstall/--disable/...).")
        return 1
    expert = cli.expert_mode()
    client, device_id, info = cli.connected_device()
    engine = ActionEngine.for_device(cli.conn, client, device_id, expert=expert)
    print(f"Vista previa para {info.manufacturer} {info.model} ({info.serial}):\n")
    plan = engine.plan(requests, profile_id=profile_id)
    _print_plan(plan)
    if cli.args.dry_run or not plan.to_apply:
        if cli.args.dry_run:
            print("\n(--dry-run: no se aplicó nada)")
        return 0
    if not engine.has_baseline():
        print("\nPrimera acción en este equipo: se guardará antes la instantánea completa del estado.")
        print("Recuerde: DroidOps no respalda datos. Haga una copia con la nube del fabricante o Google.")
    if not cli.confirm(f"\n¿Aplicar {len(plan.to_apply)} acción(es)?"):
        print("Cancelado.")
        return 1
    result = engine.apply(plan, progress=_progress)
    print(f"\nSesión {result.session_id}: {result.status}. Hechas {result.done}, fallidas {result.failed}, "
          f"bloqueadas {result.blocked}, pendientes {result.pending}.")
    for message in result.messages:
        print(f"  - {message}")
    if result.status == "incompleta":
        print(f"Al reconectar: 'resume --session {result.session_id}' o 'undo --session {result.session_id}'.")
    else:
        print("Pruebe el equipo (llamadas, SMS, datos, Wi-Fi, cámara, apps corporativas...) y genere el reporte con 'report'.")
    return 0 if result.failed == 0 and result.status == "completa" else 2


def cmd_resume(cli: Cli) -> int:
    from droidops.actions.engine import ActionEngine

    client, device_id, _ = cli.connected_device()
    engine = ActionEngine.for_device(cli.conn, client, device_id, expert=cli.expert_mode())
    result = engine.resume(cli.args.session, progress=_progress)
    print(f"Sesión {result.session_id}: {result.status}. Hechas {result.done}, fallidas {result.failed}, "
          f"pendientes {result.pending}.")
    return 0 if result.status == "completa" else 2


def cmd_undo(cli: Cli) -> int:
    from droidops.actions.engine import ActionEngine

    client, device_id, _ = cli.connected_device()
    engine = ActionEngine.for_device(cli.conn, client, device_id)
    if cli.args.action:
        commands = engine.undo_action(cli.args.action)
        print("Acción deshecha:", "; ".join(commands) or "(ya estaba en el estado previo)")
        return 0
    if cli.args.session:
        question = f"¿Deshacer todas las acciones de la sesión {cli.args.session}?"
        runner = lambda: engine.undo_session(cli.args.session, progress=_progress)  # noqa: E731
    else:
        question = "¿Restaurar el equipo al estado del primer escaneo (deshace TODAS las sesiones)?"
        runner = lambda: engine.restore_baseline(progress=_progress)  # noqa: E731
    if not cli.confirm(question):
        return 1
    result = runner()
    print(f"Revertidas: {result.reverted}. {'Completo.' if result.complete else 'Con problemas:'}")
    for failure in result.failed:
        print(f"  - {failure}")
    return 0 if result.complete else 2


def cmd_history(cli: Cli) -> int:
    device_id = cli.known_device_id()
    sessions = cli.conn.execute(
        "SELECT s.*, p.name AS profile, "
        "(SELECT COUNT(*) FROM actions_log a WHERE a.session_id = s.id) AS actions, "
        "(SELECT COUNT(*) FROM actions_log a WHERE a.session_id = s.id AND a.reverted_at IS NOT NULL) AS reverted "
        "FROM sessions s LEFT JOIN profiles p ON p.id = s.profile_id WHERE s.device_id = ? ORDER BY s.id DESC",
        (device_id,),
    ).fetchall()
    print(table([(s["id"], s["started_at"], s["status"], s["profile"] or "-", s["windows_user"],
                  s["actions"], s["reverted"]) for s in sessions],
                ["Sesión", "Inicio", "Estado", "Perfil", "Usuario", "Acciones", "Deshechas"]))
    if cli.args.session:
        actions = cli.conn.execute(
            "SELECT * FROM actions_log WHERE session_id = ? ORDER BY id", (cli.args.session,)
        ).fetchall()
        print()
        print(table([(a["id"], a["action"], a["target"], a["previous_value"], a["new_value"],
                      a["exit_code"], a["reverted_at"] or "") for a in actions],
                    ["Acción", "Tipo", "Destino", "Antes", "Después", "Código", "Deshecha"]))
    if cli.args.csv:
        _export_history_csv(cli, device_id, Path(cli.args.csv))
    return 0


def _export_history_csv(cli: Cli, device_id: int, path: Path) -> None:
    from droidops.reports.history import export_history_csv

    count = export_history_csv(cli.conn, device_id, path)
    print(f"Historial exportado ({count} acciones): {path}")


def cmd_audit(cli: Cli) -> int:
    from droidops.adb.device import read_packages
    from droidops.audit.base import AuditContext, load_suspicious, run_audit, store_findings
    from droidops.core.enums import ScanKind, Severity
    from droidops.fleet.inventory import set_device_status
    from droidops.core.enums import DeviceStatus
    from droidops.fleet.snapshots import save_scan

    client, device_id, info = cli.connected_device()
    print("Auditando seguridad...")
    packages = read_packages(client)
    scan_id = save_scan(cli.conn, device_id, info, packages, ScanKind.REESCANEO)
    ctx = AuditContext(client, info, {p.package: p for p in packages}, suspicious=load_suspicious())
    findings = run_audit(ctx)
    store_findings(cli.conn, scan_id, findings)
    for severity in Severity:
        group = [f for f in findings if f.severity == severity]
        if not group:
            continue
        print(f"\n{severity.value.upper()} ({len(group)})")
        for finding in group:
            print(f"  - {finding.detail}\n      -> {finding.recommendation}")
    high = sum(1 for f in findings if f.severity == Severity.ALTA)
    if high:
        set_device_status(cli.conn, device_id, DeviceStatus.CON_ALERTAS)
    print(f"\n{len(findings)} hallazgo(s), {high} de severidad alta. Guardados en el escaneo #{scan_id}.")
    return 0


def cmd_report(cli: Cli) -> int:
    from datetime import date

    from droidops.fleet.inventory import get_device
    from droidops.reports.export import save_device_html, save_device_pdf, save_fleet_xlsx
    from droidops.reports.text_report import device_report_text

    folder = Path(cli.settings.get("reports_dir") or cli.paths.reports_dir)
    if cli.args.flota:
        path = Path(cli.args.salida) if cli.args.salida else folder / f"flota_{date.today():%Y%m%d}.xlsx"
        save_fleet_xlsx(cli.conn, path)
        print(f"Reporte de flota guardado en {path}")
        return 0
    device_id = cli.known_device_id()
    fmt = cli.args.formato
    if fmt == "txt" and not cli.args.salida:
        print(device_report_text(cli.conn, device_id))
        return 0
    serial = get_device(cli.conn, device_id)["serial"]
    path = Path(cli.args.salida) if cli.args.salida else folder / f"reporte_{serial}_{date.today():%Y%m%d}.{fmt}"
    if fmt == "pdf":
        save_device_pdf(cli.conn, device_id, path)
    elif fmt == "html":
        save_device_html(cli.conn, device_id, path)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(device_report_text(cli.conn, device_id), encoding="utf-8")
    print(f"Reporte guardado en {path}")
    return 0


def cmd_profile(cli: Cli) -> int:
    from droidops.fleet import profiles

    action = cli.args.profile_command
    if action == "ejemplos":
        from droidops.fleet.examples import install_examples

        added = install_examples(cli.conn)
        print("Perfiles de ejemplo agregados:\n" + "\n".join(f"  {n}" for n in added) if added
              else "Ya están todos los perfiles de ejemplo.")
        return 0
    if action == "list":
        rows = profiles.list_profiles(cli.conn)
        print(table([(p["id"], p["name"], p["brand_family"] or "-", p["items"], p["description"] or "")
                     for p in rows], ["Id", "Nombre", "Marca", "Items", "Descripción"]))
    elif action == "show":
        row = profiles.get_profile(cli.conn, cli.args.nombre)
        print(f"{row['name']}: {row['description'] or ''}")
        print(table([(i.action.value, i.target, i.value or "") for i in profiles.profile_items(cli.conn, row["id"])],
                    ["Acción", "Destino", "Valor"]))
    elif action == "export":
        path = profiles.export_profile_file(cli.conn, cli.args.nombre, Path(cli.args.archivo))
        print(f"Perfil exportado: {path}")
    elif action == "import":
        pid = profiles.import_profile(cli.conn, Path(cli.args.archivo), replace=cli.args.reemplazar)
        print(f"Perfil importado (id {pid}).")
    elif action == "from-session":
        pid = profiles.profile_from_session(cli.conn, cli.args.session, cli.args.nombre)
        print(f"Perfil '{cli.args.nombre}' creado desde la sesión {cli.args.session} (id {pid}).")
    elif action == "delete":
        if cli.confirm(f"¿Borrar el perfil {cli.args.nombre}?"):
            profiles.delete_profile(cli.conn, cli.args.nombre)
            print("Perfil borrado.")
    return 0


def cmd_battery(cli: Cli) -> int:
    from droidops.adb.device import read_packages
    from droidops.battery import usage

    client, _, _ = cli.connected_device()
    action = cli.args.battery_command
    if action == "top":
        ranking = usage.battery_ranking(client, top=cli.args.n)
        print(table([(a.label, a.mah) for a in ranking], ["App", "mAh desde la última carga"]))
    elif action == "unused":
        packages = read_packages(client, details=False)
        apps = usage.unused_apps(client, packages, days=cli.args.dias)
        print(table([(a.package, a.last_used.strftime("%Y-%m-%d") if a.last_used else "nunca",
                      a.days if a.days is not None else "-") for a in apps],
                    ["App", "Último uso", "Días"]))
        print(f"\n{len(apps)} app(s) sin uso hace más de {cli.args.dias} días. "
              "Congelar: apply --disable PAQUETE")
    elif action == "frozen":
        packages = read_packages(client, details=False)
        print("\n".join(p.package for p in usage.frozen_apps(packages)) or "Ninguna congelada.")
    elif action == "restricted":
        print("\n".join(sorted(usage.restricted_apps(client))) or "Ninguna restringida.")
    print(f"\nNota: {usage.AGGRESSIVE_TIPS}")
    return 0


def cmd_inventory(cli: Cli) -> int:
    from droidops.fleet.inventory import list_devices, update_device_metadata

    if cli.args.inventory_command == "set":
        device_id = cli.known_device_id()
        update_device_metadata(cli.conn, device_id, owner_name=cli.args.responsable,
                               area=cli.args.area, asset_tag=cli.args.activo, notes=cli.args.notas)
        print("Datos del equipo actualizados.")
        return 0
    rows = list_devices(cli.conn)
    print(table([(d["serial"], f"{d['manufacturer'] or ''} {d['model'] or ''}", d["owner_name"] or "-",
                  d["area"] or "-", d["asset_tag"] or "-", d["status"], d["last_scan_at"] or "-")
                 for d in rows], ["Serie", "Equipo", "Responsable", "Área", "Activo", "Estado", "Último escaneo"]))
    return 0


# --- parser ---------------------------------------------------------------------------


class _VersionAction(argparse.Action):
    """--version sin el reacomodo de líneas de argparse."""

    def __call__(self, parser, namespace, values, option_string=None):
        print(f"{APP_NAME} {__version__}\nCreado por {AUTHOR}\n{AUTHOR_TITLE}\n{AUTHOR_SPECIALTY}\n"
              f"Hecho en {COUNTRY}\n{COPYRIGHT}")
        parser.exit()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="droidops",
                                description=f"{APP_NAME}: optimización de celulares Android por ADB, sin root.")
    p.add_argument("--version", action=_VersionAction, nargs=0, help="mostrar la versión y el creador, y salir")
    p.add_argument("-v", "--verbose", action="store_true", help="mostrar mensajes de depuración")
    p.add_argument("-s", "--serial", help="serie del celular (si hay varios, o para equipos del inventario)")
    sub = p.add_subparsers(dest="command", metavar="comando")

    sub.add_parser("paths", help="carpetas de datos de la aplicación")
    pr = sub.add_parser("proteger", help="proteger apps de la empresa (conservar siempre); sin paquetes, las lista")
    pr.add_argument("paquetes", nargs="*", metavar="PAQUETE")
    pr.add_argument("--nota", help="nota (por defecto conserva la que tenga, o 'App de la empresa')")
    pr.add_argument("--quitar", action="store_true", help="quitar la protección")
    gu = sub.add_parser("guia", help="cómo activar la Depuración USB, por marca")
    gu.add_argument("marca", nargs="?", choices=["samsung", "xiaomi", "motorola", "oppo", "huawei", "other"],
                    help="marca (sin marca, lista las guías)")
    db = sub.add_parser("db", help="base de datos local")
    db_sub = db.add_subparsers(dest="db_command", metavar="acción", required=True)
    db_sub.add_parser("init", help="crear o migrar")
    db_sub.add_parser("info", help="versión y registros por tabla")

    sub.add_parser("status", help="adb, celulares conectados y catálogo")
    adb = sub.add_parser("adb", help="obtener o reiniciar adb")
    adb_sub = adb.add_subparsers(dest="adb_command", metavar="acción", required=True)
    for name, text in (("instalar", "dejar adb listo (incluido o descargado de Google)"),
                       ("empaquetar", "descargar platform-tools a vendor/ para compilar el .exe"),
                       ("reiniciar", "reiniciar el servidor de adb (adb kill-server)")):
        sp = adb_sub.add_parser(name, help=text)
        sp.add_argument("--si", action="store_true", help="no pedir confirmación")

    sub.add_parser("info", help="ficha del celular conectado")
    scan = sub.add_parser("scan", help="escanear paquetes y guardar la instantánea")
    scan.add_argument("--sin-detalles", action="store_true", help="no leer versión/fechas de cada app (más rápido)")

    cat = sub.add_parser("catalog", help="catálogo de bloatware (UAD-ng)")
    cat_sub = cat.add_subparsers(dest="catalog_command", metavar="acción", required=True)
    upd = cat_sub.add_parser("update", help="descargar o actualizar el catálogo")
    upd.add_argument("--forzar", action="store_true", help="descargar aunque no haya cambiado")
    cat_sub.add_parser("status", help="estado del catálogo")

    ls = sub.add_parser("list", help="paquetes del último escaneo con su riesgo")
    ls.add_argument("--risk", nargs="+", help="Recommended/Recomendado, Advanced, Expert, Unsafe")
    ls.add_argument("--list", nargs="+", help="Oem, Carrier, Google, Misc, Aosp")
    ls.add_argument("--state", nargs="+", help="enabled, disabled, uninstalled_user0")
    ls.add_argument("--search", help="texto en el paquete o la descripción")
    group = ls.add_mutually_exclusive_group()
    group.add_argument("--sistema", action="store_true", help="solo apps del sistema")
    group.add_argument("--usuario", action="store_true", help="solo apps de usuario")
    ls.add_argument("--limite", type=int, default=200, help="máximo de filas (200)")

    ap = sub.add_parser("apply", help="aplicar un perfil o acciones (con vista previa)")
    ap.add_argument("--profile", help="nombre o id del perfil")
    for flag, text in (("--uninstall", "desinstalar para el usuario 0"), ("--disable", "desactivar / congelar"),
                       ("--restore", "restaurar desinstaladas"), ("--enable", "reactivar / descongelar"),
                       ("--restrict-bg", "restringir segundo plano"), ("--allow-bg", "permitir segundo plano"),
                       ("--standby", "bucket de standby restringido"),
                       ("--prioritize", "dar prioridad: sin optimización de batería, 2.º plano permitido y standby activo")):
        ap.add_argument(flag, nargs="+", metavar="PAQUETE", help=text)
    ap.add_argument("--setting", nargs="+", metavar="CLAVE=VALOR",
                    help="ajuste global permitido, p. ej. global/window_animation_scale=0.5")
    ap.add_argument("--dry-run", action="store_true", help="solo mostrar la vista previa")
    ap.add_argument("--experto", action="store_true", help="modo experto (pide doble confirmación)")
    ap.add_argument("--si", action="store_true", help="no pedir confirmación")

    rs = sub.add_parser("resume", help="reanudar una sesión incompleta")
    rs.add_argument("--session", type=int, required=True)
    rs.add_argument("--experto", action="store_true")

    un = sub.add_parser("undo", help="deshacer una acción, una sesión o volver al primer escaneo")
    target = un.add_mutually_exclusive_group(required=True)
    target.add_argument("--action", type=int, help="id de la acción")
    target.add_argument("--session", type=int, help="id de la sesión")
    target.add_argument("--baseline", action="store_true", help="restaurar al estado del primer escaneo")
    un.add_argument("--si", action="store_true", help="no pedir confirmación")

    hi = sub.add_parser("history", help="sesiones y acciones del equipo")
    hi.add_argument("--session", type=int, help="ver las acciones de una sesión")
    hi.add_argument("--csv", help="exportar el historial del equipo a CSV")

    sub.add_parser("audit", help="auditoría de seguridad")
    rp = sub.add_parser("report", help="reporte del equipo (texto, HTML o PDF) o de la flota (XLSX)")
    rp.add_argument("--formato", choices=["txt", "html", "pdf"], default="txt",
                    help="formato del reporte del equipo (txt)")
    rp.add_argument("--flota", action="store_true", help="reporte de flota en XLSX")
    rp.add_argument("--salida", help="archivo de salida (por defecto, en la carpeta de reportes)")

    pr = sub.add_parser("profile", help="perfiles de flota")
    pr_sub = pr.add_subparsers(dest="profile_command", metavar="acción", required=True)
    pr_sub.add_parser("list", help="listar perfiles")
    pr_sub.add_parser("ejemplos", help="cargar los perfiles de ejemplo que falten")
    for name, text in (("show", "ver un perfil"), ("delete", "borrar un perfil")):
        sp = pr_sub.add_parser(name, help=text)
        sp.add_argument("nombre")
        sp.add_argument("--si", action="store_true")
    ex = pr_sub.add_parser("export", help="exportar a JSON")
    ex.add_argument("nombre")
    ex.add_argument("archivo")
    im = pr_sub.add_parser("import", help="importar desde JSON")
    im.add_argument("archivo")
    im.add_argument("--reemplazar", action="store_true", help="reemplazar si ya existe")
    fs = pr_sub.add_parser("from-session", help="guardar como perfil lo aplicado en una sesión")
    fs.add_argument("session", type=int)
    fs.add_argument("nombre")

    bt = sub.add_parser("battery", help="consumo y apps sin uso")
    bt_sub = bt.add_subparsers(dest="battery_command", metavar="acción", required=True)
    top = bt_sub.add_parser("top", help="apps que más gastan")
    top.add_argument("-n", type=int, default=15)
    un_ = bt_sub.add_parser("unused", help="apps sin uso hace N días")
    un_.add_argument("--dias", type=int, default=30)
    bt_sub.add_parser("frozen", help="apps congeladas")
    bt_sub.add_parser("restricted", help="apps con segundo plano restringido")

    inv = sub.add_parser("inventory", help="inventario de equipos")
    inv_sub = inv.add_subparsers(dest="inventory_command", metavar="acción", required=True)
    inv_sub.add_parser("list", help="listar equipos")
    st = inv_sub.add_parser("set", help="responsable, área, activo y notas del equipo")
    st.add_argument("--responsable")
    st.add_argument("--area")
    st.add_argument("--activo")
    st.add_argument("--notas")
    return p


COMMANDS = {
    "paths": cmd_paths, "guia": cmd_guide, "proteger": cmd_protect, "db": cmd_db, "status": cmd_status, "adb": cmd_adb, "info": cmd_info,
    "scan": cmd_scan, "catalog": cmd_catalog, "list": cmd_list, "apply": cmd_apply,
    "resume": cmd_resume, "undo": cmd_undo, "history": cmd_history, "audit": cmd_audit,
    "report": cmd_report, "profile": cmd_profile, "battery": cmd_battery, "inventory": cmd_inventory,
}


def main(argv: list[str] | None = None, *, transport=None, http_client=None,
         ask: Callable[[str], str] = input) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    paths = get_paths().ensure()
    setup_logging(
        paths.log_file,
        level=logging.DEBUG if args.verbose else logging.INFO,
        console_level=logging.DEBUG if args.verbose else logging.WARNING,
    )
    log.debug("%s %s, argumentos: %s", APP_NAME, __version__, argv if argv is not None else sys.argv[1:])
    if args.command is None:
        parser.print_help()
        return 0
    cli = Cli(args, transport=transport, http_client=http_client, ask=ask)
    try:
        return COMMANDS[args.command](cli)
    except DroidOpsError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        log.info("Error mostrado al usuario: %s", exc)
        return 1
    except KeyboardInterrupt:
        print("\nInterrumpido.", file=sys.stderr)
        return 130
    finally:
        cli.close()
