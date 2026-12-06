#!/usr/bin/env python
# -*- coding: utf-8 -*-

import asyncio
import ctypes
import logging
import platform
from pathlib import Path

import qasync

from filelock import Timeout

from PySide6.QtCore import Qt, QObject
from PySide6.QtWidgets import QApplication, QDialog

from libmahi.openfoam.constants import isMahiProject
from widgets.async_message_box import AsyncMessageBox
from libmahi import vtk_threads

from mahiflow.app import app
from mahiflow.coredb.app_settings import AppSettings
from mahiflow.coredb.filedb import FileDB
from mahiflow.coredb.project import Project, ProjectOpenType
from mahiflow.view.widgets.project_selector import ProjectSelector


logger = logging.getLogger(__name__)


class Mahi(QObject):
    def __init__(self):
        super().__init__()

        self._projectSelector = None
        self._applicationLock = None

        app.restarted.connect(self._restart)
        app.projectCreated.connect(self._openProjectSlot)

    async def start(self, path=None):
        vtk_threads.vtkThreadLock = asyncio.Lock()

        if path is not None:
            await self._projectSelected(path)

            return

        try:
            self._applicationLock = AppSettings.acquireLock(5)
        except Timeout:
            return

        self._projectSelector = ProjectSelector()
        self._projectSelector.finished.connect(self._projectSelectorClosed, type=Qt.ConnectionType.QueuedConnection)
        self._projectSelector.actionNewSelected.connect(self._createProject)
        self._projectSelector.projectSelected.connect(self._projectSelectedSlot)
        self._projectSelector.open()

    def _projectSelectorClosed(self, result):
        self._applicationLock.release()

        if result == QDialog.DialogCode.Rejected:
            QApplication.quit()

    @qasync.asyncSlot()
    async def _restart(self):
        await self.start()

    # Create a MahiFlow project by generating a CoreDB.
    # path: None for project creation, or an exported MahiMesh project path for conversion.
    def _createProject(self, path=None):
        app.plug.createProject(self._projectSelector, path)

    # A MahiFlow project or an exported MahiMesh project directory is selected.
    @qasync.asyncSlot()
    async def _projectSelectedSlot(self, directory):
        await self._projectSelected(directory)

    async def _projectSelected(self, directory):
        path = Path(directory)
        if not FileDB.exists(path) and isMahiProject(path):
            # Start Case Wizard if a project exported from mahimesh
            self._createProject(path)
        else:
            await self._openProject(path, ProjectOpenType.EXISTING)

    @qasync.asyncSlot()
    async def _openProjectSlot(self, path, openType):
        await self._openProject(path, openType)

    async def _openProject(self, path, openType):
        openedProject = None

        try:
            openedProject = await Project.open(path.resolve(), openType)

            batchCases = openedProject.fileDB().getDataFrame(FileDB.Key.BATCH_CASES.value)
            if (batchCases is not None and not batchCases.empty
                    and platform.system() == 'Windows' and not ctypes.windll.shell32.IsUserAnAdmin()):
                # Symbolic link requires administrator permission on Windows platform
                openedProject = None
                await AsyncMessageBox().warning(
                    self._projectSelector, self.tr('Permission Error'),
                    self.tr('Run MAHI as administrator to use batch mode'))
        except FileNotFoundError:
            await AsyncMessageBox().warning(self._projectSelector, self.tr('Project Open Error'),
                                            self.tr(f'{path.name} is not a mahi project.'))
        except Timeout:
            await AsyncMessageBox().warning(self._projectSelector, self.tr('Project Open Error'),
                                            self.tr(f'{path.name} is open in another program.'))
        except Exception as ex:
            await AsyncMessageBox().warning(self._projectSelector, self.tr('Project Open Error'),
                                            self.tr('Fail to open case\n' + str(ex)))

        if openedProject is None:
            await Project.close()
            return

        if self._projectSelector is not None:
            self._projectSelector.accept()  # To close project selector dialog
        app.openMainWindow()


