"""Análisis con IA (Claude): exportar el equipo, el prompt y la importación de la respuesta como perfil.

Claude no se conecta al celular: trabaja sobre el archivo que exporta DroidOps. Lo que devuelve es un
perfil JSON de DroidOps, que se importa y se aplica como cualquier otro: con vista previa y guardarraíles.
La exportación no incluye la serie del equipo, el responsable ni las notas del inventario.
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date
from pathlib import Path

from droidops import APP_NAME, __version__
from droidops.actions.types import ALLOWED_SETTINGS
from droidops.audit.base import INCOMPLETE, SEVERITY_ORDER, AuditContext, load_suspicious, run_audit
from droidops.audit.checks import ALL_CHECKS, STORED_CHECKS
from droidops.catalog.resolver import CatalogResolver
from droidops.core.enums import PackageState
from droidops.core.errors import ProfileError
from droidops.core.models import DeviceInfo
from droidops.core.protected import load_never_remove
from droidops.core.validation import is_package_name
from droidops.fleet.inventory import get_device
from droidops.fleet.profiles import FORMAT, FORMAT_VERSION, import_profile
from droidops.fleet.snapshots import latest_scan_id, stored_packages
from droidops.reports.data import SEVERITY_ES, latest_findings, patch_age_months

EXPORT_FORMAT = "droidops-analisis-ia"

AI_ACTIONS = {
    "uninstall": "desinstalar para el usuario 0 (reversible con Restaurar)",
    "disable": "desactivar o congelar (reversible con Reactivar)",
    "restrict_bg": "impedir que corra en segundo plano (la app sigue abriendo)",
    "keep": "conservar: no se toca (para dejar constancia de una app importante)",
    "prioritize": "dar prioridad: sin optimización de batería, segundo plano permitido y standby activo "
                  "(para apps de trabajo que deben funcionar siempre y recibir notificaciones)",
    "setting": "ajuste global; solo las claves permitidas, con su valor",
}

PROMPT = """Eres un experto en optimización de celulares Android de empresa. Te adjunto el archivo JSON que exportó DroidOps de un celular de la oficina (formato "droidops-analisis-ia"). Trae el modelo, la versión de Android, cada app con su estado, su riesgo según el catálogo UAD-ng, su descripción completa, si está protegida y los hallazgos de seguridad.

Tu tarea:
1. Analiza las apps y resume en español, en pocas líneas, qué sobra, qué gasta batería o datos sin necesidad y qué riesgos de seguridad ves.
2. Propón cambios para un celular de trabajo: quitar bloatware, publicidad, telemetría y juegos; restringir en segundo plano lo que se usa poco; conservar lo necesario para trabajar (llamadas, SMS, correo, WhatsApp, cámara, apps corporativas y de banco, actualizaciones del sistema).
3. Al final, entrega UN SOLO bloque ```json``` con un perfil de DroidOps.

Antes de proponer:
- Lee completa la descripción de cada app que pienses quitar, desactivar o restringir: las advertencias (qué deja de funcionar, reinicios en bucle, bloqueo del equipo) suelen ir al final. Si trae "descripcion_original" (texto del catálogo en inglés), léelo también: puede advertir cosas que el resumen en español no menciona.
- Si con el cambio se pierde alguna función, dilo en "motivo". Si la advertencia es grave (emergencias, llamadas, reinicios en bucle, bloqueo del equipo), no propongas el cambio.
- Para la seguridad usa "hallazgos_seguridad" y "auditoria_seguridad". Si su "estado" es "parcial", di qué falta revisar ("sin_revisar") y no concluyas que el equipo está bien en esos puntos.

Reglas obligatorias:
- Las apps con "empresa": true son de la empresa: nunca las quites ni las restrinjas; propón "prioritize" para ellas si están activas.
- Con apps "protegida": true solo puedes usar "prioritize" o "keep". No quites ni restrinjas apps con riesgo "Inseguro" o "Experto".
- Usa "prioritize" solo con pocas apps de trabajo que deban funcionar siempre (las de la empresa, mensajería o correo corporativo, MDM); no con juegos, redes sociales ni apps que sobran.
- Usa "uninstall" solo con riesgo "Recomendado" o "Avanzado"; si dudas, usa "disable" o "restrict_bg".
- No toques el teclado, la pantalla de inicio, la app de SMS ni la de teléfono que el equipo esté usando.
- Incluye solo apps que aparezcan en el archivo y que hoy estén "activa" (no las ya desinstaladas).
- Las acciones válidas son: {acciones}.
- Para "setting" las únicas claves permitidas son: {ajustes} (valor entre "0" y "10"; "0.5" acelera las animaciones).
- En cada elemento agrega "motivo": una frase en español que explique por qué.

Formato exacto del JSON:
{{
  "formato": "droidops-perfil",
  "version": 1,
  "nombre": "IA - {equipo} - {fecha}",
  "descripcion": "Resumen de 1 o 2 frases de lo que hace el perfil",
  "marca": "{marca}",
  "modelo": null,
  "items": [
    {{"target": "com.ejemplo.app", "action": "uninstall", "value": null, "motivo": "..."}},
    {{"target": "global/window_animation_scale", "action": "setting", "value": "0.5", "motivo": "..."}}
  ]
}}
"""

SHORT_MESSAGE = "Analiza este archivo de DroidOps y sigue las instrucciones que trae en \"instrucciones_para_claude\"."

INSTRUCTIONS = [
    "Conecte el celular y pulse <b>Escanear</b> en Dispositivo. "
    "<b>Déjelo conectado</b>: al exportar, DroidOps audita también la seguridad.",
    "Aquí, pulse <b>Exportar equipo para IA</b> y guarde el archivo JSON. Es un informe completo: todas "
    "las apps con estado, riesgo, descripción con sus advertencias y si están protegidas, los hallazgos de "
    "seguridad y <b>el prompt para Claude ya incluido</b>. No incluye la serie del equipo ni los datos del "
    "responsable.",
    "Abra Claude (<a href='https://claude.ai'>claude.ai</a> o la app de escritorio), inicie una "
    "conversación nueva, <b>adjunte el archivo exportado</b> y escriba: <i>Analiza este archivo de "
    "DroidOps y sigue las instrucciones que trae</i> (botón <b>Copiar mensaje corto</b>). Si prefiere, "
    "<b>Copiar prompt</b> copia el prompt completo para pegarlo. Claude no se conecta al celular: trabaja "
    "sobre ese archivo.",
    "Lea el análisis. Copie el bloque JSON que entrega Claude (o guárdelo como archivo .json).",
    "Vuelva aquí, pegue la respuesta en el cuadro de abajo y pulse <b>Importar respuesta</b> (o "
    "<b>Importar desde archivo</b>). Se crea un perfil nuevo en Flota y perfiles.",
    "Pulse <b>Aplicar al celular conectado</b>: DroidOps muestra la <b>vista previa</b>. Lo protegido sale "
    "BLOQUEADO y no se aplica. Revise cada línea antes de confirmar.",
    "Pruebe el celular (Historial &gt; Lista de pruebas). Si algo falla, <b>Historial &gt; Deshacer "
    "sesión</b> lo deja como estaba.",
]


def build_prompt(conn: sqlite3.Connection, device_id: int | None, today: date | None = None) -> str:
    device = get_device(conn, device_id) if device_id else None
    equipo = f"{device['manufacturer'] or ''} {device['model'] or ''}".strip() if device else "equipo"
    return PROMPT.format(
        acciones=", ".join(f'"{k}" ({v})' for k, v in AI_ACTIONS.items()),
        ajustes=", ".join(f'"{k}"' for k in ALLOWED_SETTINGS),
        equipo=equipo or "equipo",
        fecha=(today or date.today()).isoformat(),
        marca=(device["brand_family"] if device else None) or "other",
    )


def _security(conn: sqlite3.Connection, device: sqlite3.Row, scan_id: int, today: date) -> tuple[dict, list[dict]]:
    """(estado de la auditoría, hallazgos) para el informe.

    Los hallazgos de la última auditoría se completan con los chequeos que no necesitan el celular, repetidos
    hoy sobre el último escaneo. Así el atraso del parche sale aunque nadie haya auditado el equipo, y
    ``sin_revisar`` dice qué falta: una lista vacía no debe leerse como "no hay problemas".
    """
    packages = stored_packages(conn, device["id"], scan_id)

    def gone(target: str | None) -> bool:
        if not target or not is_package_name(target):
            return False
        return target not in packages or packages[target].state == PackageState.UNINSTALLED_USER0

    recalculated = {check.CODE for check in STORED_CHECKS}
    stored, when = latest_findings(conn, device["id"])
    stored = [f for f in stored if f["check_code"] not in recalculated]
    if when is None:
        pending = [check.TITLE for check in ALL_CHECKS if check.CODE not in recalculated]
    else:
        failed = {f["check_code"] for f in stored if f["detail"].startswith(INCOMPLETE)}
        pending = [check.TITLE for check in ALL_CHECKS if check.CODE in failed]

    info = DeviceInfo(serial=device["serial"], sdk=device["sdk"], security_patch=device["security_patch"])
    fresh = run_audit(AuditContext(None, info, packages, today, load_suspicious()), checks=STORED_CHECKS)
    rows = [(f["severity"], f["detail"], f["recommendation"]) for f in stored if not gone(f["target"])]
    rows += [(f.severity.value, f.detail, f.recommendation) for f in fresh]
    rows.sort(key=lambda row: SEVERITY_ORDER.get(row[0], 9))
    status = {"estado": "parcial" if pending else "completa", "fecha": when, "sin_revisar": pending}
    return status, [
        {"severidad": SEVERITY_ES.get(severity, severity), "detalle": detail, "recomendacion": recommendation}
        for severity, detail, recommendation in rows if severity != "info"
    ]


def export_for_ai(conn: sqlite3.Connection, device_id: int, today: date | None = None) -> dict:
    today = today or date.today()
    device = get_device(conn, device_id)
    if device is None:
        raise ProfileError(f"No existe el equipo {device_id}.")
    scan_id = latest_scan_id(conn, device_id)
    if scan_id is None:
        raise ProfileError("Este equipo no tiene escaneos: escanéelo antes de exportarlo.")
    scan = conn.execute("SELECT * FROM scans WHERE id = ?", (scan_id,)).fetchone()
    resolver = CatalogResolver(conn)
    general, brands = load_never_remove()
    state_es = {"enabled": "activa", "disabled": "desactivada", "uninstalled_user0": "desinstalada"}
    known = stored_packages(conn, device_id, scan_id)
    apps = []
    for row in conn.execute("SELECT * FROM scan_packages WHERE scan_id = ? ORDER BY package", (scan_id,)):
        entry = resolver.get(row["package"])
        protected = bool(general.lookup(row["package"]) or brands.lookup(row["package"]) or entry.keep_always)
        app = {
            "paquete": row["package"],
            "nombre": entry.friendly_name if (entry.in_catalog or entry.description) else None,
            "estado": state_es.get(row["state"], row["state"]),
            "tipo": "sistema" if row["is_system"] else "usuario",
            "riesgo": entry.risk_es if entry.removal else "Sin clasificar",
            "lista": entry.list,
            # Completa: las advertencias suelen ir al final del texto.
            "descripcion": entry.description or None,
            "protegida": protected,
            "empresa": entry.keep_always,
        }
        if entry.description_catalog and entry.description_catalog != entry.description:
            # El resumen en español es corto; el original puede traer advertencias que no menciona.
            app["descripcion_original"] = entry.description_catalog
        if not row["is_system"]:
            app["instalador"] = known[row["package"]].installer
        if entry.needed_by:
            app["la_necesitan"] = entry.needed_by
        if entry.notes:
            app["notas_empresa"] = entry.notes
        apps.append(app)
    audit, findings = _security(conn, device, scan_id, today)
    return {
        "formato": EXPORT_FORMAT,
        "version": 1,
        # El prompt va dentro del archivo: en Claude basta con adjuntarlo y escribir SHORT_MESSAGE.
        "instrucciones_para_claude": build_prompt(conn, device_id, today),
        "generado_por": f"{APP_NAME} {__version__}",
        "fecha": today.isoformat(),
        "equipo": {
            "marca": device["manufacturer"], "familia": device["brand_family"], "modelo": device["model"],
            "android": device["android_release"], "sdk": device["sdk"], "capa": device["rom_display"],
            "parche_seguridad": device["security_patch"],
            "parche_meses_de_atraso": patch_age_months(device["security_patch"], today),
            "bateria": {"nivel": scan["battery_level"], "salud": scan["battery_health"]},
            "almacenamiento_libre_mb": scan["storage_free_mb"], "almacenamiento_total_mb": scan["storage_total_mb"],
        },
        "resumen": {
            "apps": len(apps),
            "activas": sum(a["estado"] == "activa" for a in apps),
            "protegidas": sum(a["protegida"] for a in apps),
            "de_la_empresa": sum(a["empresa"] for a in apps),
        },
        "auditoria_seguridad": audit,
        "hallazgos_seguridad": findings,
        "acciones_permitidas": AI_ACTIONS,
        "ajustes_permitidos": list(ALLOWED_SETTINGS),
        "apps": apps,
    }


def save_export(conn: sqlite3.Connection, device_id: int, path: Path) -> dict:
    """Guarda el informe y devuelve lo exportado."""
    data = export_for_ai(conn, device_id)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def security_summary(data: dict) -> str:
    """Una frase para el usuario: qué lleva el informe de seguridad y qué le falta."""
    audit, count = data["auditoria_seguridad"], len(data["hallazgos_seguridad"])
    when = f" (auditoría del {audit['fecha']})" if audit["fecha"] else ""
    text = f"Seguridad: {count} hallazgo(s){when}."
    if audit["estado"] == "parcial":
        text += (f" Falta revisar: {', '.join(audit['sin_revisar'])}. Para incluirlo, conecte el celular y "
                 "exporte de nuevo.")
    return text


def read_answer_file(path: Path) -> str:
    """Texto de la respuesta guardada en un archivo, en la codificación que haya usado Windows."""
    raw = Path(path).read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")          # "ANSI" del Bloc de notas


def extract_profile_json(text: str) -> dict:
    """Saca el perfil de la respuesta de Claude: un bloque ```json``` o el primer objeto { ... }."""
    text = (text or "").strip()
    if not text:
        raise ProfileError("La respuesta está vacía: pegue el bloque JSON que entregó Claude.")
    candidates = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if not candidates and "{" in text and "}" in text:
        candidates = [text[text.index("{"): text.rindex("}") + 1]]
    for candidate in reversed(candidates):           # el último bloque suele ser el definitivo
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data
    raise ProfileError("No encontré un perfil JSON válido en la respuesta. Copie el bloque completo que "
                       "empieza con { y termina con }.")


def import_ai_profile(conn: sqlite3.Connection, text: str) -> tuple[int, str, int]:
    """Importa la respuesta como perfil nuevo. Devuelve (id, nombre, elementos)."""
    data = extract_profile_json(text)
    data.setdefault("formato", FORMAT)
    data.setdefault("version", FORMAT_VERSION)
    base = str(data.get("nombre") or f"IA - {date.today().isoformat()}").strip()[:80]
    existing = {row[0] for row in conn.execute("SELECT name FROM profiles")}
    name, n = base, 2
    while name in existing:
        name, n = f"{base} ({n})", n + 1
    # Las explicaciones de Claude ("motivo") se guardan en la descripción para poder revisarlas después.
    reasons = [f"{i.get('target')}: {i['motivo']}" for i in data["items"]
               if isinstance(i, dict) and i.get("motivo")]
    if reasons:
        description = str(data.get("descripcion") or "").strip()
        data["descripcion"] = (description + "\n\nMotivos:\n" + "\n".join(f"- {r}" for r in reasons)).strip()
    profile_id = import_profile(conn, data, name=name)
    return profile_id, name, len(data["items"])
