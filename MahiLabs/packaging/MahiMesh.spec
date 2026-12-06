# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for MahiMesh — the standalone mesh generator.

Shares the data collection rules with MahiFlow.spec. MahiMesh does not embed the
CFD application, so it is meaningfully smaller; the two are separate installers
because a user who only meshes should not download a solver GUI.

Build:
    pyinstaller packaging/MahiMesh.spec --noconfirm
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, collect_data_files

SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent
APP_ICON = ROOT / 'resources' / 'mahimesh.ico'
PNG_ICON = ROOT / 'resources' / 'mahimesh_256.png'

hiddenimports = []
# Imported by name from generated *_ui.py modules and from main, so static
# analysis misses it. Without it the app starts with no icons or styles.
hiddenimports += ['resource_rc']
for package in ('mahimesh', 'widgets', 'libmahi'):
    hiddenimports += collect_submodules(package)

datas = []
datas += collect_data_files('PySide6', includes=['plugins/**/*', 'translations/**/*'])
datas += collect_data_files('vtkmodules', includes=['*.json', '*.ttf', '*.xml'])

block_cipher = None

a = Analysis(
    [str(ROOT / '__main_mahimesh__.py')],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'PyQt5', 'PyQt6', 'PySide2', 'mahiflow'],
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='mahimesh',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(APP_ICON) if APP_ICON.exists() else (str(PNG_ICON) if PNG_ICON.exists() else None),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    name='MahiMesh',
)
