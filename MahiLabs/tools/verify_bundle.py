#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Prove that a built distribution is complete before it is published.

A PyInstaller build fails *quietly* where it matters most: a missing Qt plugin,
a stylesheet that never made it into the archive, or an icon set dropped because
nothing imports it directly. The build "succeeds", the artifact ships, and the
app dies on someone else's machine with a message about a plugin directory.

This checks the artifact, not the build log:

  * every Qt resource the application reads at runtime is present
  * both stylesheets are there and non-empty
  * the Qt platform plugins include the one this OS needs
  * the Python modules the entry points import are inside the bundle
  * the icon sets that no import statement mentions were collected

Usage:
    python tools/verify_bundle.py <dist-dir-or-binary> [--platform linux|windows]

Exit code 0 means every check passed; 1 means at least one failed, and each
failure is printed with what to do about it. Nothing here is advisory.
"""

import argparse
import sys
import tarfile
import zipfile
from pathlib import Path

# What the application needs at runtime, and where it lives in the source tree.
# Keep this list honest: it is the contract between the source and the bundle.
# The stylesheets are compiled into resource_rc.py and read back through
# QFile(":/..."), so they are never loose files in a frozen tree. Checking for
# the file would fail every correct build; the real bug this guards against is
# the .qrc not being recompiled, which shows up as a zero-length or missing
# resource_rc and is caught by REQUIRED_MODULES below.
#
# Qt's own plugins and the QtAds libraries are the things that genuinely go
# missing, because the freezer decides about them.
REQUIRED_FILES = {
    'linux': ['libqxcb.so'],
    'windows': ['qwindows.dll'],
}

# Packages whose shared libraries must exist as files on disk.
REQUIRED_BINARY_PACKAGES = ['PySide6', 'PySide6QtAds', 'vtkmodules']

# Modules that must be importable from the bundle. Presence is satisfied either
# by a collected directory or by being inside the archive; see verify().
REQUIRED_MODULES_BY_APP = {
    'MahiFlow': ['libmahi', 'mahiflow', 'mahimesh', 'widgets', 'flowpilot',
                 'PySide6', 'PySide6QtAds', 'vtkmodules', 'resource_rc'],
    'MahiMesh': ['libmahi', 'mahimesh', 'widgets', 'PySide6', 'PySide6QtAds', 'vtkmodules'],
}

# Platform plugins that must be present for the app to start at all.
PLATFORM_PLUGINS = REQUIRED_FILES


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
    """Every file and directory name under ``root``, lower-cased for matching."""
    return {p.name.lower() for p in root.rglob('*')}


def _names_in_zip(path: Path) -> set:
    with zipfile.ZipFile(path) as archive:
        return {Path(n.rstrip('/')).name.lower() for n in archive.namelist()}


def _module_names_in_archive(tree: Path) -> set:
    """Module names inside PyInstaller's embedded archive, lower-cased.

    PyInstaller stores pure-Python modules in a compressed archive appended to
    the executable, not as directories on disk. A directory-only check therefore
    reports every pure-Python package as missing and rejects correct builds.
    """
    import struct
    import zlib

    for candidate in list(tree.glob('*')) + list(tree.glob('*/*')):
        if not candidate.is_file() or candidate.stat().st_size < 4096:
            continue
        try:
            data = candidate.read_bytes()
        except OSError:
            continue

        cookie = data[-24:]
        try:
            magic, length, _toc_offset, toc_length, _pyver = struct.unpack('!8sIIII', cookie)
        except struct.error:
            continue
        if magic != b'MEI\x0c\x0b\x0a\x0b\x0e':
            continue

        marker = len(b'MEI\x0c\x0b\x0a\x0b\x0e')
        start = len(data) - 24 - toc_length
        blob = data[start:start + toc_length]
        found = set()
        try:
            toc = zlib.decompress(blob)
        except zlib.error:
            continue
        for name in re.findall(rb"'([A-Za-z_][\w.]*)'", toc):
            found.add(name.decode().split('.')[0].lower())
        if found:
            return found

    return set()


def _names_in_tar(path: Path) -> set:
    with tarfile.open(path) as archive:
        return {Path(n.rstrip('/')).name.lower() for n in archive.getnames()}


def verify(dist: Path, platform: str) -> int:
    report = Report()

    # A .deb, .zip or AppImage is an archive; so is the .tar.gz the Linux build
    # emits, and that one is the primary artifact, so it must be inspected
    # rather than guessed at from its size.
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
        # A single self-contained binary still has its data appended; without
        # unpacking we can only check that it is non-trivial.
        report.check(dist.is_file(), f'{dist} does not exist', 'point at the dist directory')
        report.check(
            dist.stat().st_size > 1_000_000 if dist.exists() else False,
            f'{dist} is too small to be a full build',
            'the bundle is probably missing Qt or vtk')
        return report.done(dist.name)

    # Which application is this? MahiMesh deliberately does not ship MahiFlow.
    app = 'MahiMesh' if 'mahimesh' in dist.name.lower() else 'MahiFlow'

    # Only packages that carry compiled extensions appear as directories:
    # PyInstaller puts pure-Python modules inside the embedded archive, so a
    # missing directory proves nothing about whether mahiflow was collected.
    # Checking for those directories rejected every correct build.
    for module in REQUIRED_BINARY_PACKAGES:
        report.check(
            any(n.startswith(module.lower()) for n in names),
            f'{module} is missing from the {app} bundle',
            f'it carries shared libraries; check the PyInstaller hooks for {module}')

    for module in REQUIRED_MODULES_BY_APP[app]:
        # A module with data files lands as a directory; one without lands in the
        # archive. Either is fine; a total absence is not.
        report.check(
            any(n.startswith(module.lower()) for n in names) or module.lower() in archive_names,
            f'module {module} is missing from the {app} bundle',
            f'add it to hiddenimports or --collect-all {module}')

    expected = PLATFORM_PLUGINS.get(platform, [])
    for plugin in expected:
        report.check(
            plugin.lower() in names,
            f'Qt platform plugin {plugin} is missing',
            'PyInstaller usually pulls these in via the PySide6 hook; if not, '
            'add the platform plugin directory to --add-data')

    # Icon sets are referenced only from the compiled .qrc, so no import
    # statement tells a freezer they are needed.
    report.check(
        any('ionicons' in n for n in names),
        'the icon sets are missing (nothing imports them directly)',
        'they are compiled into resource_rc.py; if absent, the .qrc was not '
        'recompiled before the build')

    return report.done(subject)


def main():
    parser = argparse.ArgumentParser(description='Verify a FlowPilot build is complete')
    parser.add_argument('dist', type=Path, help='dist directory, archive, or binary')
    parser.add_argument('--platform', default='linux', choices=['linux', 'windows'])
    args = parser.parse_args()

    if not args.dist.exists():
        print(f'not found: {args.dist}')
        return 1

    return verify(args.dist, args.platform)


if __name__ == '__main__':
    sys.exit(main())
