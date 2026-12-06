# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec for MahiFlow, shared by all three installers.

Windows and Linux build from this same file: PyInstaller's Qt hook pulls the
platform plugin for the host it runs on, so nothing here is OS-specific except
the onefile/onedir choice, which each installer target makes for itself.

Why onedir: Qt, VTK and the 2,600 bundled SVG icons add up to a few hundred
megabytes. Onefile would unpack all of it into a temp directory on every launch,
which costs seconds each time and defeats page cache. The installers lay the
directory out properly instead.

Build:
    pyinstaller packaging/MahiFlow.spec --noconfirm
"""

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, collect_data_files

# The spec is evaluated with this file's directory as cwd only sometimes, so
# resolve everything against the spec's own location.
SPEC_DIR = Path(SPECPATH).resolve()
ROOT = SPEC_DIR.parent                      # MahiLabs/
APP_ICON = ROOT / 'resources' / 'mahiflow.ico'
PNG_ICON = ROOT / 'resources' / 'mahiflow_256.png'

# Generated modules (*_ui.py, resource_rc.py) are imported by name from sources
# that PyInstaller's static analysis cannot follow, because the import happens
# through the generated files themselves. Collect the whole package trees.
hiddenimports = []
# Imported by name from generated *_ui.py modules and from main, so static
# analysis misses it. Without it the app starts with no icons or styles.
hiddenimports += ['resource_rc']
# mahimesh is deliberately absent: it ships as its own installer, and no
# module in mahiflow imports it. Collecting it added 127 modules to the
# bundle and nothing else.
for package in ('mahiflow', 'widgets', 'libmahi', 'flowpilot'):
    hiddenimports += collect_submodules(package)

# Qt's own plugins: platform, styles, imageformats, iconengines.
datas = []
datas += collect_data_files('PySide6', includes=['plugins/**/*', 'translations/**/*'])
# VTK resolves its factories and font data through files, not imports.
datas += collect_data_files('vtkmodules', includes=['*.json', '*.ttf', '*.xml'])
# Icons, stylesheets and XML schemas are all compiled into resource_rc.py and
# read back through QFile(":/..."), so they do not need to be copied. What does
# not go through Qt's resource system and therefore must be copied as files:
#   * resources/materials.yaml  - the material database, opened with open()
#   * tools/settings_catalog.json - flowpilot.casekit reads it by path
# Both are resolved relative to the package, which app_path.APP_PATH handles
# for a frozen build.
for extra in ('resources/materials.yaml', 'tools/settings_catalog.json'):
    path = ROOT / extra
    if path.exists():
        datas.append((str(path), str(path.parent.relative_to(ROOT))))

block_cipher = None

a = Analysis(
    [str(ROOT / '__main_mahiflow__.py')],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Keep the bundle honest: excluding these would silently drop features
    # (thermo/janaf uses scipy, results use matplotlib).
    excludes=['tkinter', 'PyQt5', 'PyQt6', 'PySide2'],
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='mahiflow',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX corrupts some Qt DLLs on Windows; not worth it.
    console=False,      # It is a GUI application.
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
    name='MahiFlow',
)
