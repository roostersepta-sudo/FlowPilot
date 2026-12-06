#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""An entry of a selector list.

This lives in the model layer because BoundaryDB and CellZoneDB describe the
choices they offer as SelectorItem lists. It used to be defined in the dialog
module, which meant importing the database layer pulled in QtWidgets and
therefore needed a display — tests, the HTTP API and batch runs all failed
without one. ``multi_selector_dialog`` re-exports it for the view code.
"""

from dataclasses import dataclass


@dataclass
class SelectorItem:
    label: str
    text: str
    data: str
