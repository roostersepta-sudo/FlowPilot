#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""Colormap names for rendering settings.

This enum is part of the case configuration — a graphic stores which colormap it
uses — so it lives here, free of Qt, and ``widgets.rendering.color_scheme``
re-exports it. Keeping it in the widget module meant that opening a case pulled
in QPainter and libGL, which fails headless.

The displayed names go through ``QCoreApplication.translate`` when a Qt
application exists, and fall back to the plain string when it does not.
"""

from enum import Enum


def _translate(text: str) -> str:
    try:
        from PySide6.QtCore import QCoreApplication
        return QCoreApplication.translate('Colormap', text)
    except Exception:
        return text


# The value of enumeration corresponds to VTK "ColorMaps.json" name
class ColormapScheme(Enum):
    BlueToRedRainbow = 'Blue to Red Rainbow'
    CoolToWarm = 'Cool to Warm'
    Gray    = 'Grayscale'
    Inferno = 'Inferno (matplotlib)'
    Jet     = 'Jet'
    Plasma  = 'Plasma (matplotlib)'
    RainbowBlendedWhite = 'Rainbow Blended White'
    Reds    = 'Reds'
    Turbo   = 'Turbo'
    Viridis = 'Viridis (matplotlib)'


colormapName = {
    ColormapScheme.BlueToRedRainbow: _translate(u'Blue to Red Rainbow'),
    ColormapScheme.CoolToWarm: _translate(u'Cool to Warm'),
    ColormapScheme.Gray:    _translate(u'Gray'),
    ColormapScheme.Inferno: _translate(u'Inferno'),
    ColormapScheme.Jet:     _translate(u'Jet'),
    ColormapScheme.Plasma:  _translate(u'Plasma'),
    ColormapScheme.RainbowBlendedWhite: _translate(u'Rainbow Blended White'),
    ColormapScheme.Reds:    _translate(u'Reds'),
    ColormapScheme.Turbo:   _translate(u'Turbo'),
    ColormapScheme.Viridis: _translate(u'Viridis'),
}


