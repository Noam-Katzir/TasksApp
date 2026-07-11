"""Small reusable UI building blocks shared across views."""
from __future__ import annotations

from datetime import date
from typing import Callable, Optional

import flet as ft

from .. import theme


def format_due_date(d: date) -> str:
    """Human-friendly due-date label: Today / Tomorrow / weekday / 'Jul 15'."""
    today = date.today()
    delta = (d - today).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Tomorrow"
    if delta == -1:
        return "Yesterday"
    if 1 < delta < 7:
        return d.strftime("%A")
    if -7 < delta < -1:
        return "Last " + d.strftime("%A")
    label = f"{d:%b} {d.day}"
    if d.year != today.year:
        label += f", {d.year}"
    return label


def section_header(text: str) -> ft.Container:
    return ft.Container(
        content=ft.Text(text.upper(), size=11, weight=ft.FontWeight.BOLD,
                        color=ft.Colors.ON_SURFACE_VARIANT),
        padding=ft.Padding.only(left=14, top=14, bottom=6),
    )


def sidebar_item(
    *,
    label: str,
    icon_name: Optional[str],
    color: Optional[str],
    count: Optional[int],
    selected: bool,
    on_click: Callable,
    trailing: Optional[ft.Control] = None,
) -> ft.Container:
    """A single navigation row in the sidebar."""
    row_children = [
        ft.Icon(theme.icon(icon_name), color=color or ft.Colors.ON_SURFACE_VARIANT, size=20),
        ft.Text(label, size=14, weight=ft.FontWeight.W_500 if selected else ft.FontWeight.W_400,
                expand=True, no_wrap=True),
    ]
    if count:
        row_children.append(
            ft.Container(
                content=ft.Text(str(count), size=12, color=ft.Colors.ON_SURFACE_VARIANT),
                padding=ft.Padding.symmetric(horizontal=8, vertical=1),
                bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.ON_SURFACE),
                border_radius=ft.BorderRadius.all(10),
            )
        )
    if trailing is not None:
        row_children.append(trailing)

    return ft.Container(
        content=ft.Row(row_children, spacing=12,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(horizontal=12, vertical=9),
        margin=ft.Margin.symmetric(horizontal=8, vertical=1),
        border_radius=ft.BorderRadius.all(theme.RADIUS_SM),
        bgcolor=ft.Colors.with_opacity(0.12, theme.PRIMARY) if selected else None,
        on_click=lambda e: on_click(),
        ink=True,
    )


def empty_state(icon_name: str, title: str, subtitle: str) -> ft.Container:
    return ft.Container(
        expand=True,
        alignment=ft.Alignment.CENTER,
        content=ft.Column(
            [
                ft.Icon(theme.icon(icon_name), size=64,
                        color=ft.Colors.with_opacity(0.25, ft.Colors.ON_SURFACE)),
                ft.Text(title, size=18, weight=ft.FontWeight.W_600),
                ft.Text(subtitle, size=13, color=ft.Colors.ON_SURFACE_VARIANT,
                        text_align=ft.TextAlign.CENTER),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=8,
            tight=True,
        ),
    )
