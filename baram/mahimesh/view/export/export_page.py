#!/usr/bin/env python
# -*- coding: utf-8 -*-

import shutil
import subprocess
import sys

import qasync

from app_properties import meshAppProperties
from libmahi.app_path import APP_PATH
from libmahi.openfoam.constants import Directory
from libmahi.openfoam.polymesh import removeVoidBoundaries
from libmahi.process import ProcessError
from libmahi.run import RunParallelUtility, RunUtility
from libmahi.utils import rmtree
from resources import resource
from widgets.progress_dialog import ProgressDialog

from mahimesh.app import app
from mahimesh.db.configurations_schema import CFDType
from mahimesh.openfoam.file_system import FileSystem
from mahimesh.openfoam.constant.region_properties import RegionProperties
from mahimesh.openfoam.redistribution_task import RedistributionTask
from mahimesh.openfoam.system.collapse_dict import CollapseDict
from mahimesh.openfoam.system.create_patch_dict import CreatePatchDict
from mahimesh.openfoam.system.extrude_mesh_dict import ExtrudeMeshDict
from mahimesh.openfoam.system.topo_set_dict import TopoSetDict
from mahimesh.openfoam.utility.restore_cyclic_patch_names import RestoreCyclicPatchNames
from mahimesh.view.step_page import StepPage
from .export_dialog import ExportDialog
from .export_2D_plane_dialog import Export2DPlaneDialog
from .export_2D_wedge_dialog import Export2DWedgeDialog


class ExportPage(StepPage):
    OUTPUT_TIME = 4

    def __init__(self, ui):
        super().__init__(ui, ui.exportPage)

        self._dialog = None

        self._ui.export_.setText(self.tr('Export as {} project').format(meshAppProperties.flowAppName))

        self._connectSignalsSlots()

    def isNextStepAvailable(self):
        return False

    def _connectSignalsSlots(self):
        self._ui.export_.clicked.connect(self._openExport3DDialog)
        self._ui.export2DPlane.clicked.connect(self._openExport2DPlaneDialog)
        self._ui.export2DWedge.clicked.connect(self._openExport2DWedgeDialog)

    def _openExport3DDialog(self):
        self._openExportDialog(ExportDialog(self._widget))

    def _openExport2DPlaneDialog(self):
        self._openExportDialog(Export2DPlaneDialog(self._widget), True)

    def _openExport2DWedgeDialog(self):
        self._openExportDialog(Export2DWedgeDialog(self._widget), True)

    def _openExportDialog(self, dialog, to2d=False):
        self._dialog = dialog
        self._dialog.accepted.connect(lambda: self._export(to2d))
        self._dialog.rejected.connect(self._ui.menubar.repaint)
        self._dialog.open()

    @qasync.asyncSlot()
    async def _export(self, to2d=False):
        path = self._dialog.projectPath()

        progressDialog = ProgressDialog(self._widget, self.tr('Mesh Exporting'))
        progressDialog.setLabelText(self.tr('Preparing'))
        progressDialog.open()

        try:
            self.lock()

            self.clearResult()

            console = app.consoleView
            console.clear()

            fileSystem = app.fileSystem
            parallel = app.project.parallelEnvironment()

            if app.db.elementCount('region') > 1:
                progressDialog.setLabelText(self.tr('Splitting Mesh Regions'))

                cm = RunParallelUtility('splitMeshRegions', '-cellZonesOnly', cwd=fileSystem.caseRoot(), parallel=parallel)
                cm.output.connect(console.append)
                cm.errorOutput.connect(console.appendError)
                await cm.start()
                rc = await cm.wait()
                if rc != 0:
                    raise ProcessError(rc)

            else:  # Single Region. "4" folder was not created by "splitMeshRegions"
                progressDialog.setLabelText(self.tr('Copying Files'))

                lastMeshTime = self.OUTPUT_TIME - 1  # Boundary Layer step
                if not fileSystem.hasPolyMesh(lastMeshTime, parallel.isParallelOn()):
                    lastMeshTime = self.OUTPUT_TIME - 2  # Snap step

                if parallel.isParallelOn():
                    for n in range(parallel.np()):
                        await fileSystem.copyTimeDirectory(lastMeshTime, self.OUTPUT_TIME, n)
                else:
                    await fileSystem.copyTimeDirectory(lastMeshTime, self.OUTPUT_TIME)

            topoSetDict = TopoSetDict().build(TopoSetDict.Mode.CREATE_CELL_ZONES)
            regions = app.db.getElements('region')
            if topoSetDict.isBuilt():
                progressDialog.setLabelText(self.tr('Processing Cell Zones'))
                if len(regions) == 1:
                    topoSetDict.write()

                    cm = RunParallelUtility('topoSet', cwd=fileSystem.caseRoot(), parallel=parallel)
                    cm.output.connect(console.append)
                    cm.errorOutput.connect(console.appendError)
                    await cm.start()
                    rc = await cm.wait()
                    if rc != 0:
                        raise ProcessError(rc)

                else:
                    for region in regions.values():
                        rname = region.value('name')
                        topoSetDict.setRegion(rname).write()

                        cm = RunParallelUtility('topoSet', '-region', rname, cwd=fileSystem.caseRoot(), parallel=parallel)
                        cm.output.connect(console.append)
                        cm.errorOutput.connect(console.appendError)
                        await cm.start()
                        rc = await cm.wait()
                        if rc != 0:
                            raise ProcessError(rc)
            path.mkdir(parents=True, exist_ok=True)
            mahiSystem = FileSystem(path)
            mahiSystem.createCase(resource.file('openfoam/case'))

            if len(regions) > 1:
                RegionProperties(mahiSystem.caseRoot()).build().write()

            progressDialog.setLabelText(self.tr('Exporting Files'))

            if parallel.isParallelOn():
                for n in range(parallel.np()):
                    p = mahiSystem.processorPath(n, False)
                    p.mkdir()
                    shutil.move(fileSystem.timePath(self.OUTPUT_TIME, n), p / Directory.CONSTANT_DIRECTORY_NAME)

                redistributionTask = RedistributionTask(mahiSystem)
                redistributionTask.progress.connect(progressDialog.setLabelText)
                await redistributionTask.reconstruct()
            else:
                if len(regions) > 1:
                    for region in regions.values():
                        shutil.move(self._outputPath() / region.value('name'), mahiSystem.constantPath())
                else:
                    shutil.move(self._outputPath() / Directory.POLY_MESH_DIRECTORY_NAME, mahiSystem.polyMeshPath())

            # Reorder faces in conformal interfaces
            # (Faces in cyclic boundary pair should match in order)

            NumberOfConformalInterfaces = app.db.elementCount(
                'geometry', lambda i, e: e['cfdType'] == CFDType.INTERFACE.value and not e['interRegion'] and not e['nonConformal'])

            if NumberOfConformalInterfaces > 0:
                prefix = 'NFBRM_'
                CreatePatchDict(prefix, mahiSystem).build().write()
                self._cm = RunParallelUtility('createPatch', '-allRegions', '-overwrite', '-case', mahiSystem.caseRoot(),
                                              cwd=mahiSystem.caseRoot())
                self._cm.output.connect(console.append)
                self._cm.errorOutput.connect(console.appendError)
                await self._cm.start()
                await self._cm.wait()

                rpn = RestoreCyclicPatchNames(prefix, mahiSystem)
                rpn.restore()

            if to2d:
                progressDialog.setLabelText(self.tr('Extruding Mesh'))

                regionBoundaries, options = self._dialog.extrudeOptions()
                if len(regions) > 1:
                    for rname, p1, p2 in regionBoundaries:
                        await mahiSystem.createRegionSystemDirectory(rname)
                        ExtrudeMeshDict(mahiSystem).build(p1, p2, options).write()
                        cm = RunUtility('extrudeMesh', '-region', rname, '-dict', 'system/extrudeMeshDict',
                                                cwd=mahiSystem.caseRoot())
                        cm.output.connect(console.append)
                        cm.errorOutput.connect(console.appendError)
                        await cm.start()
                        rc = await cm.wait()
                        if rc != 0:
                            raise ProcessError(rc)
                else:
                    ExtrudeMeshDict(mahiSystem).build(regionBoundaries[0][1], regionBoundaries[0][2], options).write()
                    cm = RunUtility('extrudeMesh', cwd=mahiSystem.caseRoot())
                    cm.output.connect(console.append)
                    cm.errorOutput.connect(console.appendError)
                    await cm.start()
                    rc = await cm.wait()
                    if rc != 0:
                        raise ProcessError(rc)

                    CollapseDict(mahiSystem).create()
                    cm = RunUtility('collapseEdges', '-overwrite', cwd=mahiSystem.caseRoot())
                    cm.output.connect(console.append)
                    cm.errorOutput.connect(console.appendError)
                    await cm.start()
                    rc = await cm.wait()
                    if rc != 0:
                        raise ProcessError(rc)

            rmtree(self._outputPath())

            rmtree(mahiSystem.polyMeshPath() / 'sets')

            removeVoidBoundaries(mahiSystem.caseRoot())

            if self._dialog.isRunMahiFlowChecked():
                progressDialog.close()

                if getattr(sys, 'frozen', False):
                    subprocess.Popen([APP_PATH / meshAppProperties.flowExecutable, path])
                else:
                    subprocess.Popen([sys.executable, '-m', 'mahiflow.main', path])
            else:
                await progressDialog.finish(self.tr('Export completed'))
        except ProcessError as e:
            self.clearResult()
            await progressDialog.finish(self.tr('Export failed. [') + str(e.returncode) + ']')
        finally:
            self.unlock()
