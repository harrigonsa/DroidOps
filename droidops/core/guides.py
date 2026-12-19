"""Guías de conexión por marca (resources/connect_guides/guias.json): carga y formato HTML o texto."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from html import escape

from droidops.config import resource_path

log = logging.getLogger(__name__)

FALLBACK_BRAND = "other"


@dataclass
class GuideStep:
    text: str
    screen: list[str] = field(default_factory=list)


@dataclass
class Guide:
    brand: str
    title: str
    steps: list[GuideStep]
    problems: list[tuple[str, str]] = field(default_factory=list)
    tested_on: str = ""
    link: tuple[str, str] | None = None


@dataclass
class Guides:
    guides: list[Guide]
    common_problems: list[tuple[str, str]] = field(default_factory=list)
    when_done: list[str] = field(default_factory=list)

    def for_brand(self, brand: str | None) -> Guide | None:
        by_brand = {g.brand: g for g in self.guides}
        return by_brand.get(brand or "") or by_brand.get(FALLBACK_BRAND) or (self.guides[0] if self.guides else None)


def _problems(items) -> list[tuple[str, str]]:
    return [(str(p.get("sintoma", "")), str(p.get("solucion", ""))) for p in items or []
            if isinstance(p, dict) and p.get("sintoma")]


def parse_guides(data: dict) -> Guides:
    guides = []
    for raw in data.get("guias", []):
        if not isinstance(raw, dict) or not raw.get("pasos") or not raw.get("marca"):
            continue
        steps = []
        for step in raw["pasos"]:
            if isinstance(step, str):                       # formato v1: solo texto
                steps.append(GuideStep(step))
            elif isinstance(step, dict) and step.get("texto"):
                steps.append(GuideStep(str(step["texto"]), [str(line) for line in step.get("pantalla") or []]))
        link = raw.get("enlace")
        guides.append(Guide(
            brand=str(raw["marca"]),
            title=str(raw.get("titulo") or raw["marca"]),
            steps=steps,
            problems=_problems(raw.get("problemas")),
            tested_on=str(raw.get("probado_en") or ""),
            link=(str(link["texto"]), str(link["url"])) if isinstance(link, dict) and link.get("url") else None,
        ))
    common = data.get("comunes") or {}
    return Guides(guides, _problems(common.get("problemas")), [str(x) for x in common.get("al_terminar") or []])


def load_guides() -> Guides:
    try:
        data = json.loads(resource_path("connect_guides", "guias.json").read_text(encoding="utf-8"))
        return parse_guides(data)
    except (OSError, ValueError) as exc:
        log.warning("No se pudieron leer las guías de conexión: %s", exc)
        return Guides([])


def guide_html(guide: Guide, guides: Guides) -> str:
    parts = [f"<h3 style='margin:0'>{escape(guide.title)}</h3>"]
    if guide.tested_on:
        parts.append(f"<p style='margin:2px 0 8px 0; color:gray'>Versiones: {escape(guide.tested_on)}</p>")
    parts.append("<ol>")
    for step in guide.steps:
        parts.append(f"<li style='margin-bottom:6px'>{escape(step.text)}")
        if step.screen:
            screen = escape("\n".join(step.screen))
            parts.append(f"<pre style='font-family:Consolas,monospace; font-size:9pt; margin:4px 0 0 0'>{screen}</pre>")
        parts.append("</li>")
    parts.append("</ol>")
    if guide.link:
        parts.append(f"<p><a href='{escape(guide.link[1])}'>{escape(guide.link[0])}</a></p>")
    problems = guide.problems + guides.common_problems
    if problems:
        parts.append("<h4 style='margin:8px 0 4px 0'>Si algo falla</h4><ul>")
        parts += [f"<li><b>{escape(s)}</b><br>{escape(f)}</li>" for s, f in problems]
        parts.append("</ul>")
    if guides.when_done:
        parts.append("<h4 style='margin:8px 0 4px 0'>Al terminar</h4><ul>")
        parts += [f"<li>{escape(x)}</li>" for x in guides.when_done]
        parts.append("</ul>")
    return "".join(parts)


def guide_text(guide: Guide, guides: Guides) -> str:
    lines = [guide.title]
    if guide.tested_on:
        lines.append(f"Versiones: {guide.tested_on}")
    lines.append("")
    for number, step in enumerate(guide.steps, start=1):
        lines.append(f"{number}. {step.text}")
        lines += [f"     {line}" for line in step.screen]
    if guide.link:
        lines += ["", f"{guide.link[0]}: {guide.link[1]}"]
    problems = guide.problems + guides.common_problems
    if problems:
        lines += ["", "Si algo falla:"]
        for symptom, fix in problems:
            lines += [f"  - {symptom}", f"      {fix}"]
    if guides.when_done:
        lines += ["", "Al terminar:"] + [f"  - {x}" for x in guides.when_done]
    return "\n".join(lines)
