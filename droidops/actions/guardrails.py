"""Guardarraíles (especificación sección 6). No negociables.

Orden de decisión para toda acción que quita, desactiva o restringe:
1. Lista general "nunca tocar" o protección viva del equipo (teclado, launcher, SMS,
   teléfono) → NUNCA, ni en modo experto.
2. Lista de la marca, "conservar siempre en esta oficina" o riesgo Unsafe → solo con
   modo experto activado con doble confirmación.
3. Lo demás se permite, con advertencias (neededBy, riesgo Experto/Avanzado, fuera del catálogo).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from droidops.actions.types import ActionType, is_reductive, validate_setting
from droidops.catalog.resolver import ResolvedEntry
from droidops.core.errors import ActionError, GuardrailError
from droidops.core.protected import NeverRemoveList, load_never_remove
from droidops.core.validation import is_package_name

NEVER = "nunca"
EXPERT = "experto"
ALLOWED = "permitido"


class ExpertMode:
    """Modo experto: solo se activa escribiendo la frase de confirmación dos veces."""

    PHRASE = "EXPERTO"

    def __init__(self) -> None:
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    @classmethod
    def activate(cls, first: str, second: str) -> "ExpertMode":
        if (first or "").strip() != cls.PHRASE or (second or "").strip() != cls.PHRASE:
            raise GuardrailError(
                f"Modo experto no activado: debe escribir {cls.PHRASE} en las dos confirmaciones."
            )
        mode = cls()
        mode._active = True
        return mode

    def deactivate(self) -> None:
        self._active = False


@dataclass
class Verdict:
    allowed: bool
    level: str                      # permitido, experto, nunca
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)


class Guardrails:
    def __init__(
        self,
        general: NeverRemoveList,
        brands: NeverRemoveList,
        device_protected: dict[str, str] | None = None,
        expert: ExpertMode | None = None,
    ):
        self.general = general
        self.brands = brands
        self.device_protected = dict(device_protected or {})
        self.expert = expert or ExpertMode()

    @classmethod
    def load(
        cls, device_protected: dict[str, str] | None = None, expert: ExpertMode | None = None
    ) -> "Guardrails":
        general, brands = load_never_remove()
        return cls(general, brands, device_protected, expert)

    def protection(self, package: str) -> tuple[str, str] | None:
        """(nivel, motivo) si el paquete está protegido."""
        entry = self.general.lookup(package)
        if entry:
            return NEVER, f"Lista nunca tocar (general): {entry.reason}"
        if package in self.device_protected:
            return NEVER, f"Protegido en este equipo: {self.device_protected[package]}"
        entry = self.brands.lookup(package)
        if entry:
            return EXPERT, f"Lista nunca tocar ({entry.source}): {entry.reason}"
        return None

    def check(
        self,
        action: ActionType,
        target: str,
        value: str | None = None,
        entry: ResolvedEntry | None = None,
    ) -> Verdict:
        if action == ActionType.SETTING:
            try:
                validate_setting(target, value)
            except ActionError as exc:
                return Verdict(False, NEVER, str(exc))
            return Verdict(True, ALLOWED)
        if not is_package_name(target):
            return Verdict(False, NEVER, f"Nombre de paquete inválido: {target!r}")

        warnings = self._warnings(entry)
        if not is_reductive(action, value):
            return Verdict(True, ALLOWED, warnings=warnings)

        protected = self.protection(target)
        level, reason = protected if protected else (ALLOWED, None)
        if level == ALLOWED and entry is not None:
            if entry.keep_always:
                level, reason = EXPERT, "Marcado como 'conservar siempre en esta oficina'."
            elif (entry.removal or "") == "Unsafe":
                level, reason = EXPERT, "Riesgo Inseguro según el catálogo."

        if level == NEVER:
            return Verdict(False, NEVER, reason, warnings)
        if level == EXPERT:
            if self.expert.active:
                return Verdict(True, EXPERT, reason, warnings + [f"Permitido por modo experto: {reason}"])
            return Verdict(False, EXPERT, f"{reason} Requiere modo experto.", warnings)
        return Verdict(True, ALLOWED, None, warnings)

    def require(self, action: ActionType, target: str, value: str | None = None,
                entry: ResolvedEntry | None = None) -> Verdict:
        verdict = self.check(action, target, value, entry)
        if not verdict.allowed:
            raise GuardrailError(f"{target}: {verdict.reason}")
        return verdict

    @staticmethod
    def _warnings(entry: ResolvedEntry | None) -> list[str]:
        if entry is None:
            return []
        warnings = []
        if not entry.in_catalog:
            warnings.append("No está en el catálogo: revíselo antes de tocarlo.")
        if entry.needed_by:
            warnings.append("Lo necesitan: " + ", ".join(entry.needed_by))
        if entry.removal in ("Expert", "Advanced"):
            warnings.append(f"Riesgo {entry.risk_es}.")
        return warnings
