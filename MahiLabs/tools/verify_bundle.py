#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Prove that a built distribution is complete before it is published.

A PyInstaller build fails *quietly* where it matters most: a missing Qt plugin,
a message catalog that never made it into the archive, or a shared library that
was not resolved. The build "succeeds", the artifact ships, and the application
dies on someone else's machine with a message about a plugin directory.

This checks the artifact, not the build log:

  * the Qt platform plugin for the target OS is present
  * every package that ships shared libraries was collected
  * the packages the application imports are reachable, whether they live in the
    embedded archive or as directories (PyInstaller puts pure-Python modules in
    the archive, so a directory-only check rejects correct builds)
  * the compiled Qt resource module is present, which is what carries both
    themes and every icon

Usage:
    python tools/verify_bundle.py <dist-dir-or-archive> [--platform linux|windows]

Exit code 0 means every check passed; 1 means at least one failed, and each
failure is printed with what to do about it. Nothing here is advisory.
"""

import argparse
import re
import struct
import sys
import tarfile
import zipfile
from pathlib import Path

# Packages whose shared libraries must exist as real files on disk.
REQUIRED_BINARY_PACKAGES = ['PySide6', 'PySide6QtAds', 'vtkmodules']

# Packages that must be reachable from the bundle. Satisfied either by a
# collected directory or by an entry in the embedded archive.
REQUIRED_MODULES_BY_APP = {
    'MahiFlow': ['libmahi', 'mahiflow', 'mahimesh', 'widgets', 'flowpilot',
                 'resource_rc'],
    'MahiMesh': ['libmahi', 'mahimesh', 'widgets', 'resource_rc'],
}

# Platform plugins that must be present for the app to start at all.
PLATFORM_PLUGINS = {
    'linux': ['libqxcb.so'],
    'windows': ['qwindows.dll'],
}

ARCHIVE_MAGIC = b'MEI\x0c\x0b\x0a\x0b\x0e'
COOKIE_FORMAT = '!8sIIII64s'
TOC_ENTRY_FORMAT = '!IIIIBc'


class Report:
    def __init__(self):
        self.failures = []
        self.checks = 0

    def check(self, condition, message, remedy=''):
        self.checks += 1
        if not condition:
            self.failures.append((message, remedy))
        return condition

    def done(self, subject):
        print()
        if self.failures:
            print(f'{len(self.failures)} of {self.checks} checks FAILED for {subject}')
            for message, remedy in self.failures:
                print(f'  FAIL  {message}')
                if remedy:
                    print(f'        -> {remedy}')
            return 1

        print(f'All {self.checks} checks passed for {subject}')
        return 0


def _names_in(root: Path) -> set:
    """Every file and directory name under ``root``, lower-cased."""
    return {p.name.lower() for p in root.rglob('*')}


def _names_in_zip(path: Path) -> set:
    with zipfile.ZipFile(path) as archive:
        return {Path(n.rstrip('/')).name.lower() for n in archive.namelist()}


def _names_in_tar(path: Path) -> set:
    with tarfile.open(path) as archive:
        return {Path(n.rstrip('/')).name.lower() for n in archive.getnames()}


def _archive_toc(tree: Path) -> dict:
    """The table of contents of PyInstaller's embedded archive, or {}.

    Prefers PyInstaller's own reader: the TOC is a binary struct with padded,
    variable-length names, and a hand-rolled parser gets the offsets wrong. The
    fallback mirrors that reader for environments without PyInstaller installed.
    """
    # No size filter: an arbitrary threshold skips small archives, and the
    # magic-byte check below is what actually identifies a CArchive.
    candidates = [p for p in list(tree.glob('*')) + list(tree.glob('*/*'))
                  if p.is_file()]

    try:
        from PyInstaller.archive.readers import CArchiveReader
    except ImportError:
        CArchiveReader = None

    for candidate in candidates:
        try:
            data = candidate.read_bytes()
        except OSError:
            continue
        if ARCHIVE_MAGIC not in data:
            continue

        if CArchiveReader is not None:
            try:
                return CArchiveReader(str(candidate)).toc
            except Exception:
                continue

        cookie_length = struct.calcsize(COOKIE_FORMAT)
        position = data.rfind(ARCHIVE_MAGIC)
        if position < 0 or position + cookie_length > len(data):
            continue
        try:
            (_magic, archive_length, toc_offset, toc_length,
             _py, libname) = struct.unpack(
                COOKIE_FORMAT, data[position:position + cookie_length])
        except struct.error:
            continue
        if not libname:
            continue

        start = position + cookie_length - archive_length
        blob = data[start + toc_offset:start + toc_offset + toc_length]

        toc = {}
        entry_length_size = struct.calcsize(TOC_ENTRY_FORMAT)
        cursor = 0
        while cursor + entry_length_size <= len(blob):
            (entry_length, offset, length, _ulen, _cflag,
             typecode) = struct.unpack(
                TOC_ENTRY_FORMAT, blob[cursor:cursor + entry_length_size])
            if entry_length <= 0:
                break
            raw = blob[cursor + entry_length_size:cursor + entry_length]
            name = raw.split(b'\0', 1)[0].decode('utf-8', 'ignore')
            if name:
                toc[name] = (offset, length, typecode.decode('latin-1'))
            cursor += entry_length
        if toc:
            return toc

    return {}


def _module_names_in_archive(tree: Path) -> set:
    """Top-level module and package names reachable from the embedded archive."""
    found = set()
    for name in _archive_toc(tree):
        found.add(name.split('.')[0].split('/')[0].lower())
    return found


def verify(dist: Path, platform: str) -> int:
    report = Report()

    # A .deb, .zip or AppImage is an archive; so is the .tar.gz the Linux build
    # emits, and that is the primary artifact, so it must be inspected rather
    # than guessed at from its size.
    is_zip = dist.is_file() and zipfile.is_zipfile(dist)
    is_tar = dist.is_file() and tarfile.is_tarfile(dist)
    archive_names = set()

    if dist.is_dir():
        names = _names_in(dist)
        archive_names = _module_names_in_archive(dist)
        subject = str(dist)
    elif is_zip:
        names = _names_in_zip(dist)
        subject = f'{dist.name} (zip archive)'
    elif is_tar:
        names = _names_in_tar(dist)
        subject = f'{dist.name} (tar archive)'
    else:
        report.check(dist.is_file(), f'{dist} does not exist',
                     'point at the dist directory')
        report.check(
            dist.stat().st_size > 1_000_000 if dist.exists() else False,
            f'{dist} is too small to be a full build',
            'the bundle is probably missing Qt or vtk')
        return report.done(dist.name)

    app = 'MahiMesh' if 'mahimesh' in dist.name.lower() else 'MahiFlow'

    for module in REQUIRED_BINARY_PACKAGES:
        report.check(
            any(n.startswith(module.lower()) for n in names),
            f'{module} is missing from the {app} bundle',
            f'{module} ships shared libraries; check the PyInstaller hooks for it')

    for module in REQUIRED_MODULES_BY_APP[app]:
        report.check(
            any(n.startswith(module.lower()) for n in names)
            or module.lower() in archive_names,
            f'module {module} is missing from the {app} bundle',
            'pure-Python modules live in the embedded archive; check that the '
            f'package is in hiddenimports or --collect-all {module}')

    for plugin in PLATFORM_PLUGINS.get(platform, []):
        report.check(
            plugin.lower() in names,
            f'Qt platform plugin {plugin} is missing',
            'PyInstaller normally collects it via the PySide6 hook; if not, add '
            'the platform plugin directory with --add-data')

    # The compiled resource module carries both themes and every icon: nothing
    # imports it for its data, so a stale build is invisible until a user
    # switches theme or opens a page with an icon.
    report.check(
        'resource_rc' in archive_names
        or any(n.startswith('resource_rc') for n in names),
        'the compiled Qt resource module is missing',
        'regenerate it with: pyside6-rcc resource.qrc -o resource_rc.py')

    return report.done(subject)


def main():
    parser = argparse.ArgumentParser(
        description='Verify a FlowPilot build is complete')
    parser.add_argument('dist', type=Path,
                        help='dist directory, archive, or binary')
    parser.add_argument('--platform', default='linux',
                        choices=['linux', 'windows'])
    args = parser.parse_args()

    if not args.dist.exists():
        print(f'not found: {args.dist}')
        return 1

    return verify(args.dist, args.platform)


if __name__ == '__main__':
    sys.exit(main())
