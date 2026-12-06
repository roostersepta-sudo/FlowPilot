#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
A headless case session: one BARAM case, opened outside the GUI.

The GUI keeps a single global case database (``coredb.CoreDB()``) plus the
project layer around it. That is fine for one window but useless for a server
answering several requests, so this module wraps the same primitives in a small
object that owns one case and can be opened, edited, validated and saved.

Everything here is Qt-light: it imports ``PySide6.QtCore`` only (no widgets),
so the API and MCP servers run without a display.
"""

import shutil
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

CONFIGURATION_FILE = 'configuration.h5'


class CaseError(Exception):
    """Base class for errors surfaced to API/MCP clients."""


class CaseNotFound(CaseError):
    pass


class InvalidCase(CaseError):
    pass


class CaseSession:
    """One open case, addressed by its directory.

    A case is a directory containing ``configuration.h5``. When the directory
    is not writable — or when ``read_only`` is set — the file is copied to a
    private temporary directory so that experiments cannot damage the user's
    case.
    """

    def __init__(self, path, read_only: bool = False):
        self._requestedPath = Path(path).expanduser().resolve()
        self._readOnly = read_only
        self._tempDir: Optional[tempfile.TemporaryDirectory] = None
        self._db = None
        self._lock = threading.RLock()

    # -- lifecycle --------------------------------------------------------
    @property
    def requestedPath(self) -> Path:
        return self._requestedPath

    @property
    def readOnly(self) -> bool:
        return self._readOnly

    @property
    def configurationPath(self) -> Path:
        return self.path / CONFIGURATION_FILE

    def open(self) -> 'CaseSession':
        from baramFlow.coredb import coredb

        if not self._requestedPath.is_dir():
            raise CaseNotFound(f'case directory does not exist: {self._requestedPath}')
        if not self.configurationPath.is_file():
            raise InvalidCase(
                f'{self._requestedPath} is not a BARAM case: '
                f'{CONFIGURATION_FILE} is missing')

        writable = self._requestedPath.is_dir() and _isWritable(self._requestedPath)
        if self._readOnly or not writable:
            # Copy first: loading must never touch the original in read-only mode.
            self._tempDir = tempfile.TemporaryDirectory(prefix='flowpilot-')
            target = Path(self._tempDir.name) / self._requestedPath.name
            shutil.copytree(self._requestedPath, target,
                            ignore=shutil.ignore_patterns('processor*', '*.log'))
            self._path = target
        else:
            self._path = self._requestedPath

        if coredb.loaded():
            raise CaseError('another case is already open in this process')

        self._db = coredb.loadDB(self.configurationPath)
        return self

    @property
    def path(self) -> Path:
        """Directory actually in use (a temp copy when read-only)."""
        return getattr(self, '_path', self._requestedPath)

    def close(self) -> None:
        from baramFlow.coredb import coredb

        with self._lock:
            if coredb.loaded():
                coredb.destroy()
            self._db = None

            if self._tempDir is not None:
                self._tempDir.cleanup()
                self._tempDir = None

    def __enter__(self):
        return self.open() if self._db is None else self

    def __exit__(self, *exc):
        self.close()
        return False

    # -- raw access -------------------------------------------------------
    @property
    def db(self):
        if self._db is None:
            raise CaseError('case is not open')
        return self._db

    @contextmanager
    def edit(self):
        """Group writes so that the whole block is validated or rolled back.

        ``CoreDB.__exit__`` restores the pre-block document when an exception
        escapes, which is what makes an assistant's multi-step edit safe: it
        either applies completely and validates, or has no effect at all.
        """
        if self._readOnly:
            raise CaseError('case is open read-only')
        with self._lock, self.db as db:
            yield db

    # -- persistence ------------------------------------------------------
    def save(self) -> Path:
        with self._lock:
            self.db.save(str(self.configurationPath))
            return self.configurationPath

    def isModified(self) -> bool:
        try:
            return bool(self.db.isModified)
        except Exception:
            return True

    # -- convenience ------------------------------------------------------
    def backup(self, directory: Optional[Path] = None) -> Path:
        """Copy the configuration next to the case, so a mistake is recoverable."""
        directory = Path(directory) if directory else self.path
        target = directory / (CONFIGURATION_FILE + '.bak')
        shutil.copyfile(self.configurationPath, target)
        return target


def _isWritable(path: Path) -> bool:
    import os
    return os.access(path, os.W_OK)
