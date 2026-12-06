#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
The MAHI themes: dark (default) and light.

Two halves make up each theme and they must agree:

* a :class:`QPalette`, applied to the application, which colours everything Qt
  paints natively (VTK-backed views, QtAds docks, native sub-controls). Without
  it those areas fall back to the OS palette and you get light-on-light text.
* a stylesheet (``resources/ElegantDark.qss`` / ``resources/ElegantLight.qss``)
  refining the look of the widgets we do control.

:func:`apply_theme` installs both. Call it once, right after the
``QApplication`` is constructed and before any window is created, so that
constructors which read colours (e.g. themed SVG icons) see the right values.
Call it again with a different theme to switch at runtime — it replaces the
palette and stylesheet in place.

The colour constants below are the single source of truth for the palette; the
stylesheet repeats them as literals. Keep them in sync —
``tools/contrast_audit.py`` fails the build if either half drifts into
illegible territory, for either theme.
"""

from PySide6.QtCore import QFile, QIODevice
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QStyleFactory

# --- colour roles ----------------------------------------------------------
# Mirrored in resources/ElegantDark.qss — see the header comment there.
WINDOW = QColor(0x2B, 0x2B, 0x2B)
BASE = QColor(0x1E, 0x1E, 0x1E)
ALT_BASE = QColor(0x26, 0x26, 0x26)
BUTTON = QColor(0x35, 0x35, 0x35)
SURFACE = QColor(0x30, 0x30, 0x30)
BORDER = QColor(0x4A, 0x4A, 0x4A)
TEXT = QColor(0xE8, 0xE8, 0xE8)
TEXT_DIM = QColor(0xA8, 0xA8, 0xA8)
TEXT_DISABLED = QColor(0x8A, 0x8A, 0x8A)
ACCENT = QColor(0x2F, 0x6F, 0xE4)
ON_ACCENT = QColor(0xFF, 0xFF, 0xFF)
TOOLTIP_BASE = QColor(0x3C, 0x3C, 0x3C)
BRIGHT_TEXT = QColor(0x00, 0xFF, 0x00)


def dark_palette() -> QPalette:
    """The MAHI dark palette.

    Every ``ColorRole`` that carries text is set explicitly: the ``WindowText``
    and ``ButtonText`` roles are what widgets fall back to when the stylesheet
    does not name a colour, so leaving any of them at the OS default is exactly
    how dark-on-dark text happens.
    """
    p = QPalette()

    p.setColor(QPalette.ColorRole.Window, WINDOW)
    p.setColor(QPalette.ColorRole.WindowText, TEXT)

    p.setColor(QPalette.ColorRole.Base, BASE)
    p.setColor(QPalette.ColorRole.AlternateBase, ALT_BASE)

    p.setColor(QPalette.ColorRole.Text, TEXT)
    p.setColor(QPalette.ColorRole.BrightText, BRIGHT_TEXT)
    p.setColor(QPalette.ColorRole.PlaceholderText, TEXT_DIM)

    p.setColor(QPalette.ColorRole.Button, BUTTON)
    p.setColor(QPalette.ColorRole.ButtonText, TEXT)

    p.setColor(QPalette.ColorRole.ToolTipBase, TOOLTIP_BASE)
    p.setColor(QPalette.ColorRole.ToolTipText, TEXT)

    p.setColor(QPalette.ColorRole.Highlight, ACCENT)
    p.setColor(QPalette.ColorRole.HighlightedText, ON_ACCENT)

    p.setColor(QPalette.ColorRole.Link, ACCENT)
    p.setColor(QPalette.ColorRole.LinkVisited, ACCENT)

    # 3D frame roles drive native borders, splitters and dock title bars.
    p.setColor(QPalette.ColorRole.Light, SURFACE)
    p.setColor(QPalette.ColorRole.Midlight, QColor(0x3C, 0x3C, 0x3C))
    p.setColor(QPalette.ColorRole.Mid, BORDER)
    p.setColor(QPalette.ColorRole.Dark, QColor(0x1A, 0x1A, 0x1A))
    p.setColor(QPalette.ColorRole.Shadow, QColor(0x10, 0x10, 0x10))

    # Disabled group: all three roles, or disabled text inherits the OS colour.
    for role in (QPalette.ColorRole.WindowText,
                 QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, TEXT_DISABLED)

    return p


# --- light theme -----------------------------------------------------------
# Same roles, inverted. Not a mechanical inversion of the numbers above: the
# accent had to darken to keep white text AAA-ish on it, secondary text had to
# darken rather than lighten to stay readable on a light surface, and disabled
# text sits at #777777 so it clears 3:1 on the *darkest* light surface (BUTTON),
# not just on the window. Audited by tools/contrast_audit.py --theme light.
LIGHT_WINDOW = QColor(0xF2, 0xF2, 0xF2)
LIGHT_BASE = QColor(0xFF, 0xFF, 0xFF)
LIGHT_ALT_BASE = QColor(0xF7, 0xF7, 0xF7)
LIGHT_BUTTON = QColor(0xE4, 0xE4, 0xE4)
LIGHT_SURFACE = QColor(0xEA, 0xEA, 0xEA)
LIGHT_BORDER = QColor(0xC4, 0xC4, 0xC4)
LIGHT_TEXT = QColor(0x1B, 0x1B, 0x1B)
LIGHT_TEXT_DIM = QColor(0x55, 0x55, 0x55)
LIGHT_TEXT_DISABLED = QColor(0x77, 0x77, 0x77)
LIGHT_ACCENT = QColor(0x1A, 0x56, 0xC8)
LIGHT_ON_ACCENT = QColor(0xFF, 0xFF, 0xFF)
LIGHT_TOOLTIP_BASE = QColor(0xFF, 0xFF, 0xE1)


def light_palette() -> QPalette:
    """The MAHI light palette. Same roles as :func:`dark_palette`."""
    p = QPalette()

    p.setColor(QPalette.ColorRole.Window, LIGHT_WINDOW)
    p.setColor(QPalette.ColorRole.WindowText, LIGHT_TEXT)

    p.setColor(QPalette.ColorRole.Base, LIGHT_BASE)
    p.setColor(QPalette.ColorRole.AlternateBase, LIGHT_ALT_BASE)

    p.setColor(QPalette.ColorRole.Text, LIGHT_TEXT)
    p.setColor(QPalette.ColorRole.BrightText, QColor(0x00, 0x60, 0x00))
    p.setColor(QPalette.ColorRole.PlaceholderText, LIGHT_TEXT_DIM)

    p.setColor(QPalette.ColorRole.Button, LIGHT_BUTTON)
    p.setColor(QPalette.ColorRole.ButtonText, LIGHT_TEXT)

    p.setColor(QPalette.ColorRole.ToolTipBase, LIGHT_TOOLTIP_BASE)
    p.setColor(QPalette.ColorRole.ToolTipText, LIGHT_TEXT)

    p.setColor(QPalette.ColorRole.Highlight, LIGHT_ACCENT)
    p.setColor(QPalette.ColorRole.HighlightedText, LIGHT_ON_ACCENT)

    p.setColor(QPalette.ColorRole.Link, LIGHT_ACCENT)
    p.setColor(QPalette.ColorRole.LinkVisited, LIGHT_ACCENT)

    p.setColor(QPalette.ColorRole.Light, LIGHT_BASE)
    p.setColor(QPalette.ColorRole.Midlight, QColor(0xE8, 0xE8, 0xE8))
    p.setColor(QPalette.ColorRole.Mid, LIGHT_BORDER)
    p.setColor(QPalette.ColorRole.Dark, QColor(0xB0, 0xB0, 0xB0))
    p.setColor(QPalette.ColorRole.Shadow, QColor(0x90, 0x90, 0x90))

    for role in (QPalette.ColorRole.WindowText,
                 QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, LIGHT_TEXT_DISABLED)

    return p


def _read_stylesheet(dark: bool = True) -> str:
    f = QFile(':/ElegantDark.qss' if dark else ':/ElegantLight.qss')
    if not f.open(QIODevice.OpenModeFlag.ReadOnly | QIODevice.OpenModeFlag.Text):
        return ''
    try:
        return bytes(f.readAll().data()).decode('utf-8')
    finally:
        f.close()


#: Name used in settings and on the command line.
THEMES = ('dark', 'light')


def apply_theme(application: QApplication, theme: str = 'dark') -> None:
    """Install the Fusion style and the palette + stylesheet for ``theme``.

    Fusion is required, not cosmetic: the platform-native styles (Windows
    ``windowsvista``/``macos``) ignore large parts of the palette and paint
    their own light chrome, which is what produces unreadable text when the
    stylesheet is layered on top of them.
    """
    if theme not in THEMES:
        raise ValueError(f'unknown theme {theme!r}; expected one of {THEMES}')

    application.setStyle(QStyleFactory.create('Fusion'))

    dark = theme == 'dark'
    application.setPalette(dark_palette() if dark else light_palette())
    application.setStyleSheet(_read_stylesheet(dark))
