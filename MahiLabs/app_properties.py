#!/usr/bin/env python
# -*- coding: utf-8 -*-

from dataclasses import dataclass

from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication

from resources import resource


APP_VERSION = '0.1.0'

# --- brand -----------------------------------------------------------------
# One place for the product identity, so a rename never means hunting strings.
BRAND_NAME = 'Mahi Labs'
BRAND_TAGLINE = 'Computational Fluid Dynamics'
BRAND_COPYRIGHT = '\u00a9 2026 Mahi Labs'
BRAND_EMAIL = 'support@mahilabs.com'

# Documentation home. Left as the project site rather than a guessed deep
# link: the upstream tutorial URLs pointed into a site this project does not
# own, and inventing a replacement would give users a 404.
DOCS_URL = 'https://mahilabs.com/docs'


@dataclass
class AppProperties:
    name: str
    fullName: str
    iconResource: str
    logoResource: str
    version: str            = APP_VERSION
    projectSuffix: str      = None
    analyticsEnabled: bool  = True  # OEM variants can disable analytics entirely

    def icon(self):
        return QIcon(str(resource.file(self.iconResource)))

    def logo(self):
        return QPixmap(str(resource.file(self.logoResource)))


flowAppProperties = AppProperties(
    name='MahiFlow',
    fullName=QApplication.translate('AppProperties', 'MahiFlow'),
    iconResource='mahiflow.ico',
    logoResource='mahiflow.ico',
    projectSuffix='.bf'
)


@dataclass
class MeshAppProperties(AppProperties):
    flowAppName: str    = flowAppProperties.fullName
    exportSuffix: str   = flowAppProperties.projectSuffix
    flowExecutable: str = flowAppProperties.name + '.exe'


meshAppProperties = MeshAppProperties(
    name='MahiMesh',
    fullName=QApplication.translate('AppProperties', 'MahiMesh'),
    iconResource='mahimesh.ico',
    logoResource='mahimesh.ico',
    projectSuffix='.bm',
    flowExecutable='mahiflow.exe'
)
