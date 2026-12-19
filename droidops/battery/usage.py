"""Batería: ranking de consumo, apps sin uso, congeladas y restringidas (solo lectura).

Congelar/descongelar y restringir se hacen con el motor de acciones (ActionType.DISABLE /
ENABLE / RESTRICT_BG / STANDBY_RESTRICTED) para que queden en el historial y sean reversibles.

No se ofrece "doze agresivo" ni matar procesos en bucle: suelen gastar MÁS batería
(las apps se relanzan una y otra vez).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from droidops.actions.types import BG_OP
from droidops.adb import parsers
from droidops.adb.client import AdbClient
from droidops.core.enums import PackageState
from droidops.core.models import PackageInfo

AGGRESSIVE_TIPS = (
    "No se fuerza 'doze' agresivo ni se matan procesos en bucle: Android los vuelve a abrir "
    "y eso gasta más batería. Es mejor congelar lo que no se usa y restringir el segundo plano."
)


@dataclass
class AppPower:
    uid: int
    mah: float
    packages: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        if not self.packages:
            return f"uid {self.uid}"
        extra = f" (+{len(self.packages) - 1})" if len(self.packages) > 1 else ""
        return self.packages[0] + extra


def battery_ranking(client: AdbClient, top: int = 15) -> list[AppPower]:
    """Apps que más gastan desde la última carga completa (dumpsys batterystats --charged)."""
    power = parsers.parse_batterystats_power(
        client.shell_text("dumpsys", "batterystats", "--charged", timeout=90)
    )
    uid_map = parsers.parse_uid_map(
        client.shell_text("pm", "list", "packages", "-U", "--user", "0")
    )
    by_uid: dict[int, list[str]] = {}
    for pkg, uid in uid_map.items():
        by_uid.setdefault(uid % 100000, []).append(pkg)
    ranking = [
        AppPower(uid, round(mah, 2), sorted(by_uid.get(uid % 100000, [])))
        for uid, mah in power.items()
        if mah > 0
    ]
    ranking.sort(key=lambda a: a.mah, reverse=True)
    return ranking[:top]


@dataclass
class UnusedApp:
    package: str
    last_used: datetime | None      # None = nunca usada (según usagestats)
    days: int | None


def unused_apps(
    client: AdbClient, packages: list[PackageInfo], days: int = 30, now: datetime | None = None
) -> list[UnusedApp]:
    """Apps con ícono, activas, que no se usan hace ``days`` días (o nunca)."""
    now = now or datetime.now()
    launchable = parsers.parse_launcher_packages(
        client.shell_text(
            "cmd", "package", "query-activities", "--brief",
            "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
        )
    )
    last_used = parsers.parse_usagestats_last_used(
        client.shell_text("dumpsys", "usagestats", timeout=90)
    )
    limit = now - timedelta(days=days)
    result = []
    for pkg in packages:
        if pkg.state != PackageState.ENABLED or pkg.package not in launchable:
            continue
        when = last_used.get(pkg.package)
        if when is None or when < limit:
            result.append(UnusedApp(pkg.package, when, (now - when).days if when else None))
    result.sort(key=lambda u: (u.last_used is not None, u.last_used or datetime.min))
    return result


def frozen_apps(packages: list[PackageInfo]) -> list[PackageInfo]:
    return [p for p in packages if p.state == PackageState.DISABLED]


def restricted_apps(client: AdbClient) -> set[str]:
    """Apps con el segundo plano restringido (RUN_ANY_IN_BACKGROUND ignore)."""
    return parsers.parse_query_op(client.shell_text("cmd", "appops", "query-op", BG_OP, "ignore"))


# Ajuste avanzado opcional (reversible: el motor guarda el valor previo).
ANIMATION_SETTINGS = (
    "global/window_animation_scale",
    "global/transition_animation_scale",
    "global/animator_duration_scale",
)
