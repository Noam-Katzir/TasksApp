"""Visual language for the app — colors, radii, spacing, and helpers.

Centralizing this keeps every view consistent and makes restyling (Phase E) a one-file
change. Colors are a modern indigo/violet accent on a soft neutral surface.
"""
from __future__ import annotations

import flet as ft

# ---- palette ---------------------------------------------------------------------
PRIMARY = "#6366F1"        # indigo-500
PRIMARY_DARK = "#4F46E5"   # indigo-600
ACCENT = "#8B5CF6"         # violet-500
DANGER = "#EF4444"
WARNING = "#F59E0B"
SUCCESS = "#10B981"

# neutral surfaces
BG_LIGHT = "#F5F6FA"
SURFACE_LIGHT = "#FFFFFF"
BG_DARK = "#14151A"
SURFACE_DARK = "#1E1F26"

# radii / spacing
RADIUS = 14
RADIUS_SM = 10
GAP = 12


def apply_theme(page: ft.Page, mode: str = "system") -> None:
    """Install light+dark themes and the seed color on the page."""
    page.theme = ft.Theme(color_scheme_seed=PRIMARY, use_material3=True)
    page.dark_theme = ft.Theme(color_scheme_seed=PRIMARY, use_material3=True)
    page.theme_mode = {
        "light": ft.ThemeMode.LIGHT,
        "dark": ft.ThemeMode.DARK,
    }.get(mode, ft.ThemeMode.SYSTEM)


def icon(name: str | None, fallback: str = "CIRCLE_OUTLINED"):
    """Resolve a stored icon name (e.g. 'STAR_ROUNDED') to an ft.Icons value."""
    if not name:
        return getattr(ft.Icons, fallback, ft.Icons.CIRCLE)
    return getattr(ft.Icons, name, getattr(ft.Icons, fallback, ft.Icons.CIRCLE))
