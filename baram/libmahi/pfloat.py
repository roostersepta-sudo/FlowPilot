#!/usr/bin/env python
# -*- coding: utf-8 -*-


import sys

from mahiflow.coredb.libdb import E
from mahiflow.services.user_parameters import UserParameters


def _tr(message: str) -> str:
    """Translate a message without requiring a GUI.

    PFloat is a validation type used by the configuration layer, which has to
    work headless (tests, the HTTP API, batch runs). Importing QtWidgets at
    module scope for QApplication.translate made every import of it need a
    display, so Qt is imported here only when a message actually has to be
    translated.
    """
    try:
        from PySide6.QtCore import QCoreApplication
        return QCoreApplication.translate('PFloat', message)
    except Exception:            # Qt not installed, or no application object
        return message


class PFloat():
    def __init__(self,
                 text: str,
                 name: str = '',
                 low:  float = -sys.float_info.max,
                 high: float =  sys.float_info.max,
                 lowInclusive:bool  = True,
                 highInclusive:bool = True):

        self._text = text.strip()

        if self._text.startswith('$'):  # Parametric value
            if len(self._text) < 2:
                raise ValueError(f"{name} - {_tr('Invalid Parameter Name')}")

            try:
                resolvedText = UserParameters().getValue(self._text[1:])
                if resolvedText is None:
                    raise LookupError

                value = float(resolvedText)
            except LookupError:
                raise ValueError(f"{name} - {_tr('Invalid User Parameter')}")

            self._isParam = True
            self._resolvedText = resolvedText

        else:
            try:
                value = float(self._text)
            except ValueError as e:
                raise ValueError(f'{name} - {str(e)}')

            self._isParam = False
            self._resolvedText = self._text

        if value < low:
            raise ValueError(_tr('{0} is less than {1}.').format(name, low))
        elif value == low and not lowInclusive:
            raise ValueError(_tr('{0} should be greater than {1}.').format(name, low))

        if value > high:
            raise ValueError(_tr('{0} is greater than {1}.').format(name, high))
        elif value == high and not highInclusive:
            raise ValueError(_tr('{0} should be less than {1}').format(name, high))

        self._value = value

    @staticmethod
    def fromElement(e):
        # Round-trip the legacy ``batchParameter`` attribute. Older project files
        # encode parametric values as ``<tag batchParameter="NAME">resolvedValue</tag>``;
        # the element text holds a numeric default so the XSD (xs:double) stays valid.
        if parameter := e.get('batchParameter'):
            return PFloat('$' + parameter)
        return PFloat(e.text)

    def toElement(self, tag):
        # For parametric values write the resolved numeric value as element text and
        # the parameter name as ``batchParameter`` so the result validates as xs:double.
        # ``$NAME`` as raw text would fail XSD validation on the next project load.
        if self._isParam:
            return E(tag, self._resolvedText, batchParameter=self._text[1:])
        return E(tag, self._text)

    def __str__(self):
        return self._text

    def __float__(self):
        return self._value

    def __gt__(self, other):
        if isinstance(other, PFloat):
            return self._value > other._value

        return self._value > other

    def __ge__(self, other):
        if isinstance(other, PFloat):
            return self._value >= other._value

        return self._value >= other

    def __lt__(self, other):
        if isinstance(other, PFloat):
            return self._value < other._value

        return self._value < other

    def __le__(self, other):
        if isinstance(other, PFloat):
            return self._value <= other._value

        return self._value <= other

    def __eq__(self, other):
        if isinstance(other, PFloat):
            return self._text == other._text

        return self._value == other
