#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Shared chart styling for residual/monitor plots.

The plots are painted by pyqtgraph, which knows nothing about Qt palettes — its
defaults are a white background with dark grey text, which turns into an
unreadable smear once the app runs in the dark theme. Every colour used here is
read from the application palette instead, so the plots follow the theme.
"""

import pyqtgraph as pg
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication


def paletteColor(role: QPalette.ColorRole, fallback: str) -> str:
    """Colour of ``role`` from the application palette, as a hex string."""
    app = QApplication.instance()
    if app is None:
        return fallback

    color = app.palette().color(role)
    return color.name() if color.isValid() else fallback


def chartBackground() -> str:
    return paletteColor(QPalette.ColorRole.Base, '#1e1e1e')


def chartForeground() -> str:
    return paletteColor(QPalette.ColorRole.Text, '#e8e8e8')


def chartAxisText() -> str:
    """Slightly dimmed foreground: readable, but a step behind the plot lines."""
    return paletteColor(QPalette.ColorRole.PlaceholderText, '#a8a8a8')


def chartGrid() -> QColor:
    color = QColor(chartAxisText())
    color.setAlpha(90)
    return color


def chartSeriesColors() -> list:
    """Categorical series colours, lightened so they read on a dark background.

    The classic ``tab10`` palette is tuned for white; several of its shades are
    too dark against #1e1e1e, so each is blended toward white until it clears
    the contrast bar while keeping its hue.
    """
    base = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd',
            '#8c564b', '#e377c2', '#7f7f7f', '#bcbd22', '#17becf']

    if QColor(chartBackground()).lightness() > 128:  # light theme
        return base

    lightened = []
    for name in base:
        color = QColor(name)
        while color.lightness() < 130:
            color = color.lighter(115)
        lightened.append(color.name())
    return lightened
