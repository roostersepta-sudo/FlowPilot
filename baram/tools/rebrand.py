#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
One-off: rebrand BARAM to Mahi Labs.

This is a migration script, not part of the product. It exists so the rename is
reviewable and repeatable rather than a pile of unverifiable substitutions.

Order matters:

  1. rename directories (packages and the two application trees);
  2. rewrite file *contents*, longest/most-specific token first so that e.g.
     ``BaramFlowChecked`` is not mangled by the ``BaramFlow`` rule;
  3. rename files;
  4. leave the case-file XML namespace alone — see the note in RENAMES.

Run it once, from the repository root of the vendored tree:

    python tools/rebrand.py --dry-run
    python tools/rebrand.py
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Application names.
APP_FLOW = ('BaramFlow', 'MahiFlow')
APP_MESH = ('BaramMesh', 'MahiMesh')

# The case-file XML namespace. Deliberately NOT renamed: it is the identity of
# the OpenFOAM-adjacent case format (``configuration.h5``), and every .bf/.bm
# case ever written carries it. Renaming it would make existing cases fail
# schema validation on open. Branding is a presentation concern; this string is
# a file-format constant. A comment at the definition says so.
NAMESPACE = 'http://www.baramcfd.org/baram'

TEXT_EXTENSIONS = {
    '.py', '.ui', '.qss', '.xml', '.xsd', '.yaml', '.yml', '.json',
    '.qrc', '.csv', '.sh', '.md', '.c', '.h', '.ts', '.txt', '.cfg',
}

# Ordered: every earlier rule must not be undone by a later one.
RENAMES = [
    # -- module paths -------------------------------------------------------
    ('baramFlow', 'mahiflow'),
    ('baramMesh', 'mahimesh'),
    ('libbaram', 'libmahi'),
    # -- product / brand names ---------------------------------------------
    (APP_FLOW[0], APP_FLOW[1]),
    (APP_MESH[0], APP_MESH[1]),
    ('BaramPresetColorSchemes', 'MahiPresetColorSchemes'),
    ('initializeBaram', 'initializeMahi'),
    ('BaramProject', 'MahiProject'),
    ('BaramFlowChecked', 'MahiFlowChecked'),
    ('Baram', 'Mahi'),
    # -- environment variables --------------------------------------------
    ('BARAM_MPI_PREFIX', 'MAHI_MPI_PREFIX'),
    ('BARAM', 'MAHI'),
    # -- binaries and config files ----------------------------------------
    ('baramd', 'mahid'),
    ('baram.cfg.xml', 'mahi.cfg.xml'),
    ('baram.cfg.xsd', 'mahi.cfg.xsd'),
    ('baram.cfg.yaml', 'mahi.cfg.yaml'),
    ('baram.lock', 'mahi.lock'),
    ('baram_', 'mahi_'),
    # -- anything left -----------------------------------------------------
    ('baram', 'mahi'),
    ('Baram', 'Mahi'),
    ('BARAM', 'MAHI'),
]

# Strings that must survive untouched, replaced back afterwards.
PROTECT = [NAMESPACE]

# Files that legitimately still talk about the upstream project.
SKIP_FILES = {'tools/rebrand.py'}

# Directories holding vendored third-party code that must not be touched.
SKIP_DIRS = {'PyFoam', '__pycache__', '.git'}


def isProtected(relPath: str) -> bool:
    return relPath in SKIP_FILES or any(
        relPath.startswith(d + os.sep) or f'/{d}/' in f'/{relPath}'
        for d in SKIP_DIRS)


def rewriteText(text: str) -> str:
    """Apply RENAMES, keeping PROTECT strings intact."""
    placeholders = {}
    for i, protected in enumerate(PROTECT):
        token = f'\x00PROTECTED{i}\x00'
        placeholders[token] = protected
        text = text.replace(protected, token)

    for old, new in RENAMES:
        text = text.replace(old, new)

    for token, original in placeholders.items():
        text = text.replace(token, original)

    return text


def iterFiles(dry_run: bool):
    for path in sorted(ROOT.rglob('*')):
        rel = path.relative_to(ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        yield path, str(rel)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Rebrand BARAM to Mahi Labs')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args(argv)

    report = {'contents': 0, 'files': 0, 'dirs': 0, 'samples': []}

    # ---- 1. directory renames (deepest first) ---------------------------
    dirs = [p for p, rel in iterFiles(args.dry_run)
            if p.is_dir() and any(t in p.name for t, _ in RENAMES)]
    for path in sorted(dirs, key=lambda p: len(p.parts), reverse=True):
        newName = rewriteText(path.name)
        if newName == path.name:
            continue
        target = path.with_name(newName)
        report['dirs'] += 1
        if not args.dry_run and not target.exists():
            path.rename(target)

    # ---- 2. file contents ----------------------------------------------
    for path, rel in iterFiles(args.dry_run):
        if path.is_dir() or path.suffix.lower() not in TEXT_EXTENSIONS:
            continue
        if isProtected(rel):
            continue

        try:
            text = path.read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue

        if 'aram' not in text and 'ARAM' not in text:
            continue

        updated = rewriteText(text)
        if updated == text:
            continue

        report['contents'] += 1
        if len(report['samples']) < 5:
            report['samples'].append(rel)
        if not args.dry_run:
            path.write_text(updated, encoding='utf-8')

    # ---- 3. file renames ------------------------------------------------
    for path, rel in iterFiles(args.dry_run):
        if path.is_dir():
            continue
        newName = rewriteText(path.name)
        if newName == path.name:
            continue
        target = path.with_name(newName)
        report['files'] += 1
        if not args.dry_run and not target.exists():
            path.rename(target)

    print(json.dumps(report, indent=2))
    if args.dry_run:
        print('(dry run — nothing changed)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
