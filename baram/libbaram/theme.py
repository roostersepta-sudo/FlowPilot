#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Dark theme for BARAM.

Two halves make up the theme and they must agree:

* a :class:`QPalette`, applied to the application, which colours everything Qt
  paints natively (VTK-backed views, QtAds docks, native sub-controls). Without
  it those areas fall back to the OS palette and you get light-on-light text.
* a stylesheet (``resources/ElegantDark.qss``) refining the look of the widgets
  we do control.

:func:`apply_theme` installs both. Call it once, right after the
``QApplication`` is constructed and before any window is created, so that
constructors which read colours (e.g. themed SVG icons) see the dark values.

The colour constants below are the single source of truth for the palette; the
stylesheet repeats them as literals. Keep them in sync —
``tools/contrast_audit.py`` fails the build if either half drifts into
illegible territory.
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
    """The BARAM dark palette.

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


def _read_stylesheet() -> str:
    f = QFile(':/ElegantDark.qss')
    if not f.open(QIODevice.OpenModeFlag.ReadOnly | QIODevice.OpenModeFlag.Text):
        return ''
    try:
        return bytes(f.readAll().data()).decode('utf-8')
    finally:
        f.close()


def apply_theme(application: QApplication) -> None:
    """Install the Fusion style, the dark palette and the dark stylesheet.

    Fusion is required, not cosmetic: the platform-native styles (Windows
    ``windowsvista``/``macos``) ignore large parts of the palette and paint
    their own light chrome, which is what produces unreadable text when the
    stylesheet is layered on top of them.
    """
    application.setStyle(QStyleFactory.create('Fusion'))

    application.setPalette(dark_palette())
    application.setStyleSheet(_read_stylesheet())
