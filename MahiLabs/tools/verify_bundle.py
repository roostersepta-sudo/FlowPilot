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
import tempfile
import zipfile
from pathlib import Path

# Packages whose shared libraries must exist as real files on disk.
REQUIRED_BINARY_PACKAGES = ['PySide6', 'PySide6QtAds', 'vtkmodules']

# Packages that must be reachable from the bundle. Satisfied either by a
# collected directory or by an entry in the embedded archive.
REQUIRED_MODULES_BY_APP = {
    'MahiFlow': ['libmahi', 'mahiflow', 'widgets', 'flowpilot', 'resource_rc'],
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


def _modules_in_zlib_archive(path: Path, offset: int = None) -> set:
    """Module names inside a ZlibArchive (a .pyz file, standalone or embedded)."""
    try:
        from PyInstaller.archive.readers import ZlibArchiveReader
    except ImportError:
        return set()
    try:
        reader = ZlibArchiveReader(str(path), start_offset=offset)
    except Exception:
        return set()
    return {str(name).split('.')[0].lower() for name in reader.toc}


def _raw_carchive_names(tree: Path) -> set:
    """Entry names from a CArchive TOC, without PyInstaller installed.

    This is only a fallback: PyInstaller 6 keeps Python modules inside a nested
    PYZ archive, so the CArchive TOC holds the PYZ entry and data files, not the
    application's modules.
    """
    names = set()
    for candidate in [p for p in list(tree.glob('*')) + list(tree.glob('*/*'))
                      if p.is_file()]:
        try:
            data = candidate.read_bytes()
        except OSError:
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

        begin = position + cookie_length - archive_length
        blob = data[begin + toc_offset:begin + toc_offset + toc_length]
        cursor = 0
        entry_size = struct.calcsize(TOC_ENTRY_FORMAT)
        while cursor + entry_size <= len(blob):
            (entry_length, _offset, _length, _ulen, _cflag,
             _typecode) = struct.unpack(
                TOC_ENTRY_FORMAT, blob[cursor:cursor + entry_size])
            if entry_length <= 0:
                break
            raw = blob[cursor + entry_size:cursor + entry_length]
            name = raw.split(b'\0', 1)[0].decode('utf-8', 'ignore')
            if name:
                names.add(name)
            cursor += entry_length
    return names


def _carchive_reader():
    """PyInstaller's CArchive reader, or None when PyInstaller is absent."""
    try:
        from PyInstaller.archive.readers import CArchiveReader
    except ImportError:
        return None
    return CArchiveReader


def _module_names_in_archive(tree: Path) -> set:
    """Every top-level module and package name inside the frozen application.

    PyInstaller 6 stores pure-Python modules in a nested ``PYZ-00.pyz`` inside
    the executable's CArchive. Reading only the CArchive TOC — or worse, looking
    for package directories — reports every pure-Python package as missing,
    which is what two earlier versions of this check did.
    """
    found = set()

    # A standalone .pyz, as some layouts produce.
    for pyz in tree.rglob('*.pyz'):
        found |= _modules_in_zlib_archive(pyz)

    # The PYZ embedded in the executable's CArchive.
    CArchiveReader = _carchive_reader()
    if CArchiveReader is not None:
        for candidate in [p for p in list(tree.glob('*')) + list(tree.glob('*/*'))
                          if p.is_file()]:
            try:
                reader = CArchiveReader(str(candidate))
            except Exception:
                continue
            for name in reader.toc:
                if not str(name).lower().endswith('.pyz'):
                    continue
                # The PYZ offset is relative to the archive start, not the file
                # start; opening at the bare entry offset reads garbage and the
                # PYZ magic check fails. open_embedded_archive applies the
                # correct base, which is why it is used here.
                try:
                    embedded = reader.open_embedded_archive(name)
                except Exception:
                    continue
                found |= {str(module).split('.')[0].lower() for module in embedded.toc}

    if found:
        return found

    # Fallback, and correct for the layouts that keep modules in the CArchive.
    return {name.split('/')[0].split('.')[0].lower()
            for name in _raw_carchive_names(tree)}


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
    elif is_zip or is_tar:
        # An archive cannot be judged by its file list alone: the modules live
        # inside an executable inside the archive. Extract it and run the same
        # checks as for a directory, otherwise every pure-Python package looks
        # missing and a correct release artifact is rejected.
        with tempfile.TemporaryDirectory() as staging:
            staged = Path(staging)
            if is_zip:
                with zipfile.ZipFile(dist) as archive:
                    archive.extractall(staged)
                subject = f'{dist.name} (zip archive)'
            else:
                with tarfile.open(dist) as archive:
                    archive.extractall(staged)
                subject = f'{dist.name} (tar archive)'

            # PyInstaller puts its support files in a directory called
            # _internal, and one of those is what makes a directory a bundle.
            # The Linux tarball also carries wrapper scripts called mahiflow and
            # mahimesh at its root, so "contains a file named mahiflow" is not
            # the test it looks like: it made the archive root an application
            # tree with no payload, and everything was then reported missing.
            # A bundle is the directory that holds _internal, so it is the
            # parent of a directory called _internal. (The obvious inversion,
            # asking which directory contains _internal as a child, is wrong.)
            app_dirs = sorted(p.parent for p in staged.rglob('_internal')
                              if p.is_dir())
            if not app_dirs:
                report.check(False, f'{subject} does not contain a frozen '
                                     'application tree (no _internal directory)',
                             'the package was built without its payload')
                return report.done(subject)

            for app_dir in app_dirs:
                names = _names_in(app_dir)
                archive_names = _module_names_in_archive(app_dir)
                _check_tree(report, app_dir.name, names, archive_names, platform)
            return report.done(subject)
    else:
        report.check(dist.is_file(), f'{dist} does not exist',
                     'point at the dist directory')
        report.check(
            dist.stat().st_size > 1_000_000 if dist.exists() else False,
            f'{dist} is too small to be a full build',
            'the bundle is probably missing Qt or vtk')
        return report.done(dist.name)

    _check_tree(report, dist.name, names, archive_names, platform)
    return report.done(subject)


def _check_tree(report, name, names, archive_names, platform):
    """Run the per-application checks against one application tree."""
    app = 'MahiMesh' if 'mahimesh' in name.lower() else 'MahiFlow'

    for module in REQUIRED_BINARY_PACKAGES:
        report.check(
            any(n.startswith(module.lower()) for n in names),
            f'{module} is missing from the {app} bundle',
            f'{module} ships shared libraries; check the PyInstaller hooks for it')

    # Without PyInstaller the nested PYZ cannot be opened, so every pure-Python
    # package looks missing and a correct bundle is rejected. This is not a
    # property of the bundle, so it is reported once and plainly.
    report.check(_carchive_reader() is not None,
                 'PyInstaller is not installed, so the frozen archive cannot be '
                 'read and the module checks below are meaningless',
                 'pip install pyinstaller in this environment')

    # A frozen executable is a bootloader with an archive appended, so its name
    # proves nothing about what it contains.
    executable_names = {app.lower(), ('mahimesh' if app == 'MahiMesh' else 'mahiflow')}
    names = {n for n in names if n not in executable_names}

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


def describe(dist: Path) -> int:
    """Print what the verifier can see, for diagnosing an unexpected failure."""
    print(f'inspecting: {dist}')
    if not dist.is_dir():
        print('  not a directory')
        return 1

    files = sorted(p for p in list(dist.glob('*')) + list(dist.glob('*/*'))
                   if p.is_file())
    for candidate in files[:15]:
        print(f'  file: {candidate.relative_to(dist)}  {candidate.stat().st_size} bytes')

    try:
        from PyInstaller.archive.readers import CArchiveReader
    except ImportError:
        print('  PyInstaller not importable; cannot read the archive')
        return 1

    for candidate in files:
        try:
            toc = CArchiveReader(str(candidate)).toc
        except Exception as exc:
            continue
        print(f'  CArchive in {candidate.name}: {len(toc)} entries')
        for name, entry in list(toc.items())[:12]:
            print(f'    {name!r} -> {entry[:3] if isinstance(entry, tuple) else entry}')
        for name, entry in toc.items():
            if str(name).lower().endswith('.pyz'):
                try:
                    from PyInstaller.archive.readers import ZlibArchiveReader
                    inner = ZlibArchiveReader(str(candidate), start_offset=entry[0]).toc
                    print(f'    nested {name}: {len(inner)} modules: '
                          f'{sorted(inner)[:10]}')
                except Exception as exc:
                    print(f'    nested {name}: could not read ({exc})')
    print(f'  module names found: {sorted(_module_names_in_archive(dist))}')
    return 0


def main():
    parser = argparse.ArgumentParser(
        description='Verify a FlowPilot build is complete')
    parser.add_argument('--describe', action='store_true',
                        help='print what is inside the bundle, for diagnosis')
    parser.add_argument('dist', type=Path,
                        help='dist directory, archive, or binary')
    parser.add_argument('--platform', default='linux',
                        choices=['linux', 'windows'])
    args = parser.parse_args()

    if not args.dist.exists():
        print(f'not found: {args.dist}')
        return 1

    if args.describe:
        return describe(args.dist)

    return verify(args.dist, args.platform)


if __name__ == '__main__':
    sys.exit(main())
