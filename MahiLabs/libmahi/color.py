#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""A colour value that does not require Qt.

Graphic settings (colormap limits, viewport background) are part of the case
configuration, and are read by batch runs and the HTTP API as well as by the
GUI. Storing them as ``QColor`` meant importing ``PySide6.QtGui`` — and with it
libGL — just to open a case, which fails on headless machines.

``Color`` keeps the same interface the view code uses (``getRgb``, ``getRgbF``,
``name``, ``fromString``), so widgets can wrap it in a QColor when they need one,
but the model layer stays Qt-free.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Color:
    r: int = 0
    g: int = 0
    b: int = 0
    a: int = 255

    @classmethod
    def fromString(cls, text: str) -> 'Color':
        text = (text or '').strip().lstrip('#')
        if len(text) == 8:                      # #AARRGGBB
            a, r, g, b = (int(text[i:i + 2], 16) for i in (0, 2, 4, 6))
            return cls(r, g, b, a)
        if len(text) == 6:                      # #RRGGBB
            r, g, b = (int(text[i:i + 2], 16) for i in (0, 2, 4))
            return cls(r, g, b, 255)
        if len(text) == 3:                      # #RGB
            r, g, b = (int(c * 2, 16) for c in text)
            return cls(r, g, b, 255)
        raise ValueError(f'Invalid colour: {text!r}')

    def name(self) -> str:
        return f'#{self.r:02x}{self.g:02x}{self.b:02x}'

    def getRgb(self) -> tuple[int, int, int, int]:
        return self.r, self.g, self.b, self.a

    def getRgbF(self) -> tuple[float, float, float, float]:
        return self.r / 255, self.g / 255, self.b / 255, self.a / 255

    def __str__(self) -> str:
        return self.name()
