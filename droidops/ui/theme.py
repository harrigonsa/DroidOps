"""Temas oscuro y claro.

Estilo Fusion + paleta completa: así ningún widget queda con el fondo blanco del sistema
en modo oscuro. Los colores de riesgo, severidad y resultado tienen versión por tema, con
texto y fondo elegidos juntos para que se lean en ambos.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

DARK, LIGHT = "oscuro", "claro"
PROTECT_GREEN = "#1f8a4c"   # 'Proteger apps de la empresa': verde en ambos temas (texto blanco encima)
THEMES = (DARK, LIGHT)


@dataclass(frozen=True)
class Colors:
    window: str
    base: str
    alt_base: str
    surface: str        # tarjetas y barra lateral
    border: str
    text: str
    muted: str
    button: str
    highlight: str
    highlight_text: str
    link: str
    # (fondo, texto) por tipo de aviso
    ok: tuple[str, str]
    info: tuple[str, str]
    warn: tuple[str, str]
    error: tuple[str, str]


PALETTES = {
    DARK: Colors(
        window="#1d1f23", base="#25282d", alt_base="#2b2e34", surface="#23262b", border="#3a3e46",
        text="#e7e9ee", muted="#9aa0ab", button="#30343b", highlight="#3b6fd8", highlight_text="#ffffff",
        link="#8db4ff",
        ok=("#1e4630", "#c9f2d6"), info=("#1f3554", "#cfe0ff"),
        warn=("#4d4116", "#ffeeb0"), error=("#5a2222", "#ffd0d0"),
    ),
    LIGHT: Colors(
        window="#eef0f3", base="#ffffff", alt_base="#f6f7f9", surface="#ffffff", border="#cfd4dc",
        text="#1c1f24", muted="#5d6470", button="#e4e7ec", highlight="#2f6ce0", highlight_text="#ffffff",
        link="#1a56c9",
        ok=("#dcf3e4", "#14532d"), info=("#dde8fb", "#173a7a"),
        warn=("#fbefc7", "#5c4300"), error=("#f9dcdc", "#7a1616"),
    ),
}

# Riesgo de UAD-ng (valores internos en inglés) → tipo de aviso.
_RISK_KIND = {"Recommended": "ok", "Advanced": "warn", "Expert": "error", "Unsafe": "error"}
_SEVERITY_KIND = {"alta": "error", "media": "warn", "baja": "info", "info": "ok"}
_PLAN_KIND = {"aplicar": "ok", "omitida": "info", "bloqueada": "error",
              "hecha": "ok", "fallida": "error", "pendiente": "warn"}


def colors(theme: str) -> Colors:
    return PALETTES.get(theme, PALETTES[DARK])


def kind_colors(theme: str, kind: str | None) -> tuple[QColor, QColor] | None:
    if kind is None:
        return None
    bg, fg = getattr(colors(theme), kind)
    return QColor(bg), QColor(fg)


def risk_colors(theme: str, removal: str | None) -> tuple[QColor, QColor] | None:
    return kind_colors(theme, _RISK_KIND.get(removal or ""))


def severity_colors(theme: str, severity: str | None) -> tuple[QColor, QColor] | None:
    return kind_colors(theme, _SEVERITY_KIND.get(severity or ""))


def plan_colors(theme: str, status: str | None) -> tuple[QColor, QColor] | None:
    return kind_colors(theme, _PLAN_KIND.get(status or ""))


def build_palette(theme: str) -> QPalette:
    c = colors(theme)
    p = QPalette()
    roles = {
        QPalette.Window: c.window, QPalette.WindowText: c.text, QPalette.Base: c.base,
        QPalette.AlternateBase: c.alt_base, QPalette.ToolTipBase: c.surface, QPalette.ToolTipText: c.text,
        QPalette.PlaceholderText: c.muted, QPalette.Text: c.text, QPalette.Button: c.button,
        QPalette.ButtonText: c.text, QPalette.BrightText: "#ff6b6b", QPalette.Highlight: c.highlight,
        QPalette.HighlightedText: c.highlight_text, QPalette.Link: c.link, QPalette.LinkVisited: c.link,
        QPalette.Light: c.border, QPalette.Midlight: c.border, QPalette.Mid: c.border,
        QPalette.Dark: c.window, QPalette.Shadow: "#000000",
    }
    for role, value in roles.items():
        p.setColor(role, QColor(value))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(c.muted))
    return p


def stylesheet(theme: str) -> str:
    c = colors(theme)
    banners = "\n".join(
        f'QLabel[banner="{kind}"] {{ background: {getattr(c, kind)[0]}; color: {getattr(c, kind)[1]}; '
        f"border-radius: 6px; padding: 8px 10px; }}"
        for kind in ("ok", "info", "warn", "error")
    )
    return f"""
QWidget {{ font-size: 10pt; }}
QToolTip {{ background: {c.surface}; color: {c.text}; border: 1px solid {c.border}; }}
QWidget#sidebarPanel {{ background: {c.surface}; border-right: 1px solid {c.border}; }}
QListWidget#sidebar {{ background: {c.surface}; border: none; padding-top: 8px; outline: 0; }}
QLabel#sidebarCredit {{ color: {c.muted}; font-size: 8pt; padding: 10px 14px 12px 14px; }}
QListWidget#sidebar::item {{ padding: 10px 16px; border-radius: 6px; margin: 2px 8px; color: {c.text}; }}
QListWidget#sidebar::item:selected {{ background: {c.highlight}; color: {c.highlight_text}; }}
QListWidget#sidebar::item:hover:!selected {{ background: {c.alt_base}; }}
QFrame[card="true"] {{ background: {c.surface}; border: 1px solid {c.border}; border-radius: 8px; }}
QLabel[role="title"] {{ font-size: 15pt; font-weight: 600; }}
QLabel[role="subtitle"] {{ font-size: 11pt; font-weight: 600; }}
QLabel[role="muted"] {{ color: {c.muted}; }}
QLabel[role="mode-expert"] {{ color: {c.error[1]}; background: {c.error[0]}; padding: 1px 8px;
    border-radius: 4px; font-weight: 600; }}
{banners}
QTableView, QTreeView, QListView, QTextBrowser, QPlainTextEdit, QTextEdit {{
    background: {c.base}; alternate-background-color: {c.alt_base}; color: {c.text};
    border: 1px solid {c.border}; border-radius: 4px; }}
QHeaderView::section {{ background: {c.button}; color: {c.text}; border: none;
    border-right: 1px solid {c.border}; border-bottom: 1px solid {c.border}; padding: 4px 6px; }}
QTabWidget::pane {{ border: 1px solid {c.border}; border-radius: 4px; top: -1px; }}
QTabBar::tab {{ background: {c.button}; color: {c.text}; padding: 6px 14px; border: 1px solid {c.border};
    border-bottom: none; border-top-left-radius: 4px; border-top-right-radius: 4px; margin-right: 2px; }}
QTabBar::tab:selected {{ background: {c.base}; }}
QPushButton {{ background: {c.button}; color: {c.text}; border: 1px solid {c.border}; border-radius: 5px;
    padding: 5px 12px; }}
QPushButton:hover {{ border-color: {c.highlight}; }}
QPushButton:disabled {{ color: {c.muted}; }}
QPushButton[primary="true"] {{ background: {c.highlight}; color: {c.highlight_text}; border-color: {c.highlight}; }}
QPushButton[danger="true"] {{ background: {c.error[0]}; color: {c.error[1]}; border-color: {c.error[0]}; }}
QFrame[protect="true"] {{ background: {c.ok[0]}; border: 2px solid {PROTECT_GREEN}; border-radius: 8px; }}
QFrame[protect="true"] QLabel {{ color: {c.ok[1]}; background: transparent; }}
QPushButton[protect="true"] {{ background: {PROTECT_GREEN}; color: #ffffff; border-color: {PROTECT_GREEN};
    font-weight: 600; padding: 6px 14px; }}
QPushButton[protect="true"]:hover {{ background: #24a35a; }}
QPushButton[protect="true"]:disabled {{ background: {c.button}; color: {c.muted}; border-color: {c.border}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {c.base}; color: {c.text};
    border: 1px solid {c.border}; border-radius: 4px; padding: 3px 6px; }}
QComboBox QAbstractItemView {{ background: {c.base}; color: {c.text}; selection-background-color: {c.highlight}; }}
QGroupBox {{ border: 1px solid {c.border}; border-radius: 6px; margin-top: 14px; padding-top: 6px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {c.text}; font-weight: 600; }}
QStatusBar {{ background: {c.surface}; border-top: 1px solid {c.border}; }}
QProgressBar {{ background: {c.base}; border: 1px solid {c.border}; border-radius: 4px; text-align: center;
    color: {c.text}; }}
QProgressBar::chunk {{ background: {c.highlight}; border-radius: 3px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
"""


def apply_theme(app: QApplication, theme: str) -> str:
    theme = theme if theme in THEMES else DARK
    app.setStyle("Fusion")
    app.setPalette(build_palette(theme))
    app.setStyleSheet(stylesheet(theme))
    return theme
