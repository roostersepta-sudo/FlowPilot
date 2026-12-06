import unittest

from lxml import etree

from mahiflow.base.constants import FieldCategory
from mahiflow.coredb import coredb
from mahiflow.coredb.monitor_db import MonitorDB
from resources import resource
from mahiflow.openfoam.function_objects.vol_field_value import VolumeReportType
from mahiflow.openfoam.function_objects.surface_field_value import SurfaceReportType
from mahiflow.coredb.reference_values_db import ReferenceValuesDB
from mahiflow.openfoam.system.control_dict import ControlDict

rname = 'testRegion_1'
boundary = 'testBoundary_1'
cellZone = 'testCellZone_1'


REGION_XML = '''
    <region xmlns="{ns}">
        <name>{rname}</name>
        <material>1</material>
        <secondaryMaterials/>
        <phaseInteractions><surfaceTensions/><massTransfers/></phaseInteractions>
        <cellZones/>
        <boundaryConditions/>
        <initialization>
            <initialValues>
                <velocity><x>0</x><y>0</y><z>0</z></velocity>
                <pressure>0</pressure><temperature>300</temperature>
                <scaleOfVelocity>1</scaleOfVelocity>
                <turbulentIntensity>1</turbulentIntensity>
                <turbulentViscosity>10</turbulentViscosity>
                <intermittency>1</intermittency>
                <momentumThicknessRe>200</momentumThicknessRe>
                <volumeFractions/><userDefinedScalars/><species/>
            </initialValues>
            <advanced><sections/></advanced>
        </initialization>
    </region>
'''

MONITOR_SECTIONS = {'Force': 'forces', 'Point': 'points',
                    'Surface': 'surfaces', 'Volume': 'volumes'}
MONITOR_TEMPLATES = {'Force': 'force_monitor.xml', 'Point': 'point_monitor.xml',
                     'Surface': 'surface_monitor.xml', 'Volume': 'volume_monitor.xml'}


def addRegion(db, rname):
    """Add a region the way a mesh import leaves it."""
    from mahiflow.coredb.libdb import ns
    db.addElementFromString('/regions', REGION_XML.format(ns=ns, rname=rname))

    zones = db.getElement(f'/regions/region[name="{rname}"]/cellZones')
    czid = 1
    for zone in db.getElement('/regions').iter(f'{{{ns}}}cellZone'):
        czid = max(czid, int(zone.get('czid')) + 1)

    zone = etree.parse(resource.file('configurations/cell_zone.xml'),
                       db._xmlParser).getroot()
    zone.set('czid', str(czid))
    zones.append(zone)


def addBoundaryCondition(db, rname, bname, physicalType):
    from mahiflow.coredb.libdb import ns, nsmap
    bc = etree.parse(resource.file('configurations/boundary_condition.xml'),
                     db._xmlParser).getroot()
    bc.find('name', namespaces=nsmap).text = bname
    bc.find('physicalType', namespaces=nsmap).text = physicalType

    bcid = 1
    for existing in db.getElement('/regions').iter(f'{{{ns}}}boundaryCondition'):
        bcid = max(bcid, int(existing.get('bcid')) + 1)
    bc.set('bcid', str(bcid))

    db.getElement(f'/regions/region[name="{rname}"]/boundaryConditions').append(bc)
    db._xmlSchema.assertValid(db._xmlTree)
    return bcid


def addMonitor(db, kind):
    """Add a monitor from the application's own template."""
    from mahiflow.coredb.libdb import nsmap
    monitor = etree.parse(
        resource.file(f'configurations/{MONITOR_TEMPLATES[kind]}'),
        db._xmlParser).getroot()
    db.getElement(f'/monitors/{MONITOR_SECTIONS[kind]}').append(monitor)
    db._xmlSchema.assertValid(db._xmlTree)
    return monitor.find('name', namespaces=nsmap).text


class TestSolver(unittest.TestCase):
    def setUp(self):
        self._db = coredb.createDB()

    # The tests below read more naturally with these on the database object.
    def _addRegion(self, rname):
        return addRegion(self._db, rname)

    def _addBoundaryCondition(self, rname, bname, physicalType):
        return addBoundaryCondition(self._db, rname, bname, physicalType)

    def _addMonitor(self, kind):
        return addMonitor(self._db, kind)

    def testTransientFixedTimeStep(self):
        self._db.setValue('.//general/timeTransient', 'true')
        self._db.setValue('.//runConditions/timeSteppingMethod', 'fixed')

        content = ControlDict().build().asDict()

        self.assertEqual(self._db.getValue('.//runConditions/endTime'), content['endTime'])
        self.assertEqual(self._db.getValue('.//runConditions/timeStepSize'), content['deltaT'])
        self.assertEqual('runTime', content['writeControl'])
        self.assertEqual(self._db.getValue('.//runConditions/reportIntervalSeconds'), content['writeInterval'])
        self.assertEqual('no', content['adjustTimeStep'])
        self.assertEqual(self._db.getValue('.//runConditions/maxCourantNumber'), content['maxCo'])

    def testTransientAdaptiveTimeStep(self):
        self._db.setValue('.//general/timeTransient', 'true')
        self._db.setValue('.//runConditions/timeSteppingMethod', 'adaptive')

        content = ControlDict().build().asDict()

        self.assertEqual(self._db.getValue('.//runConditions/endTime'), content['endTime'])
        self.assertEqual(0.001, content['deltaT'])
        self.assertEqual('adjustableRunTime', content['writeControl'])
        self.assertEqual(self._db.getValue('.//runConditions/reportIntervalSeconds'), content['writeInterval'])
        self.assertEqual('yes', content['adjustTimeStep'])

    def testSteady(self):
        self._db.setValue('.//general/timeTransient', 'false')
        self._db.setValue('.//runConditions/retainOnlyTheMostRecentFiles', 'false')

        content = ControlDict().build().asDict()

        self.assertEqual(self._db.getValue('.//runConditions/numberOfIterations'), content['endTime'])
        self.assertEqual(1, content['deltaT'])
        self.assertEqual('runTime', content['writeControl'])
        self.assertEqual(self._db.getValue('.//runConditions/reportIntervalSteps'), content['writeInterval'])
        self.assertEqual(0, content['purgeWrite'])
        self.assertEqual(self._db.getValue('.//runConditions/dataWriteFormat'), content['writeFormat'])
        self.assertEqual(self._db.getValue('.//runConditions/dataWritePrecision'), content['writePrecision'])
        self.assertEqual(self._db.getValue('.//runConditions/timePrecision'), content['timePrecision'])

    def testPurgeWrite(self):
        self._db.setValue('.//runConditions/retainOnlyTheMostRecentFiles', 'true')

        content = ControlDict().build().asDict()

        self.assertEqual(self._db.getValue('.//runConditions/maximumNumberOfDataFiles'), content['purgeWrite'])

    def testForceMonitor(self):
        self._addRegion('')
        bcid = self._addBoundaryCondition('', boundary, 'wall')
        name = self._addMonitor('Force')
        xpath = MonitorDB.getForceMonitorXPath(name)
        self._db.setValue(xpath + '/boundaries', str(bcid))
        self._db.setValue(xpath + '/region', '')

        content = ControlDict().build().asDict()
        forcesName = name + '_forces'

        self.assertEqual('forces', content['functions'][forcesName]['type'])
        self.assertEqual('"libforces.so"', content['functions'][forcesName]['libs'][0])
        self.assertEqual(boundary, content['functions'][forcesName]['patches'][0])
        self.assertEqual('timeStep', content['functions'][forcesName]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][forcesName]['writeInterval'])

        self.assertEqual('forceCoeffs', content['functions'][name]['type'])
        self.assertEqual('"libforces.so"', content['functions'][name]['libs'][0])
        self.assertEqual(boundary, content['functions'][name]['patches'][0])
        self.assertEqual('rhoInf', content['functions'][name]['rho'])
        self.assertEqual(self._db.getValue(ReferenceValuesDB.REFERENCE_VALUES_XPATH + '/area'),
                         content['functions'][name]['Aref'])
        self.assertEqual(self._db.getValue(ReferenceValuesDB.REFERENCE_VALUES_XPATH + '/length'),
                         content['functions'][name]['lRef'])
        self.assertEqual(self._db.getValue(ReferenceValuesDB.REFERENCE_VALUES_XPATH + '/velocity'),
                         content['functions'][name]['magUInf'])
        self.assertEqual(self._db.getValue(ReferenceValuesDB.REFERENCE_VALUES_XPATH + '/density'),
                         content['functions'][name]['rhoInf'])
        self.assertEqual(self._db.getVector(xpath + '/dragDirection'), content['functions'][name]['dragDir'])
        self.assertEqual(self._db.getVector(xpath + '/liftDirection'), content['functions'][name]['liftDir'])
        self.assertEqual(self._db.getVector(xpath + '/centerOfRotation'), content['functions'][name]['CofR'])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])

    def testForceMonitorMultiRegion(self):
        self._addRegion(rname)
        bcid = self._addBoundaryCondition(rname, boundary, 'wall')
        name = self._addMonitor('Force')
        xpath = MonitorDB.getForceMonitorXPath(name)
        self._db.setValue(xpath + '/boundaries', str(bcid))
        self._db.setValue(xpath + '/region', rname)

        content = ControlDict().build().asDict()
        forcesName = name + '_forces'

        self.assertEqual('forces', content['functions'][forcesName]['type'])
        self.assertEqual('"libforces.so"', content['functions'][forcesName]['libs'][0])
        self.assertEqual(boundary, content['functions'][forcesName]['patches'][0])
        self.assertEqual('timeStep', content['functions'][forcesName]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][forcesName]['writeInterval'])
        self.assertEqual(rname, content['functions'][forcesName]['region'])

        self.assertEqual('forceCoeffs', content['functions'][name]['type'])
        self.assertEqual('"libforces.so"', content['functions'][name]['libs'][0])
        self.assertEqual(boundary, content['functions'][name]['patches'][0])
        self.assertEqual('rhoInf', content['functions'][name]['rho'])
        self.assertEqual(self._db.getValue(ReferenceValuesDB.REFERENCE_VALUES_XPATH + '/area'),
                         content['functions'][name]['Aref'])
        self.assertEqual(self._db.getValue(ReferenceValuesDB.REFERENCE_VALUES_XPATH + '/length'),
                         content['functions'][name]['lRef'])
        self.assertEqual(self._db.getValue(ReferenceValuesDB.REFERENCE_VALUES_XPATH + '/velocity'),
                         content['functions'][name]['magUInf'])
        self.assertEqual(self._db.getValue(ReferenceValuesDB.REFERENCE_VALUES_XPATH + '/density'),
                         content['functions'][name]['rhoInf'])
        self.assertEqual(self._db.getVector(xpath + '/dragDirection'), content['functions'][name]['dragDir'])
        self.assertEqual(self._db.getVector(xpath + '/liftDirection'), content['functions'][name]['liftDir'])
        self.assertEqual(self._db.getVector(xpath + '/centerOfRotation'), content['functions'][name]['CofR'])
        self.assertEqual(rname, content['functions'][name]['region'])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])

    def testPointMonitor(self):
        name = self._addMonitor('Point')
        xpath = MonitorDB.getPointMonitorXPath(name)
        self._db.setValue(xpath + '/field/fieldCategory', FieldCategory.BASIC.value)

        content = ControlDict().build().asDict()

        self.assertEqual('probes', content['functions'][name]['type'])
        self.assertEqual('"libsampling.so"', content['functions'][name]['libs'][0])
        self.assertEqual('p', content['functions'][name]['fields'][0])
        self.assertEqual(self._db.getVector(xpath + '/coordinate'), content['functions'][name]['probeLocations'][0])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])

    def testPointMonitorSnapOntoBoundary(self):
        self._addRegion('')
        bcid = self._addBoundaryCondition('', boundary, 'wall')
        name = self._addMonitor('Point')
        xpath = MonitorDB.getPointMonitorXPath(name)
        self._db.setValue(xpath + '/field/fieldCategory', FieldCategory.BASIC.value)
        self._db.setValue(xpath + '/snapOntoBoundary', 'true')
        self._db.setValue(xpath + '/boundary', str(bcid))

        content = ControlDict().build().asDict()

        self.assertEqual('patchProbes', content['functions'][name]['type'])
        self.assertEqual('"libsampling.so"', content['functions'][name]['libs'][0])
        self.assertEqual(boundary, content['functions'][name]['patches'][0])
        self.assertEqual('mag(U)', content['functions'][name]['fields'][0])
        self.assertEqual(self._db.getVector(xpath + '/coordinate'), content['functions'][name]['probeLocations'][0])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])

        self.assertEqual('mag', content['functions']['mag1']['type'])
        self.assertEqual('fieldFunctionObjects', content['functions']['mag1']['libs'][0])
        self.assertEqual('"U"', content['functions']['mag1']['field'])
        self.assertEqual('true', content['functions']['mag1']['enabled'])
        self.assertEqual('false', content['functions']['mag1']['log'])
        self.assertEqual('timeStep', content['functions']['mag1']['executeControl'])
        self.assertEqual(1, content['functions']['mag1']['executeInterval'])
        self.assertEqual('none', content['functions']['mag1']['writeControl'])

    def testPointMaterialMonitor(self):
        mid = self._db.addMaterial('water-liquid')
        name = self._addMonitor('Point')
        xpath = MonitorDB.getPointMonitorXPath(name)
        self._db.setValue(xpath + '/field/fieldCategory', FieldCategory.PHASE.value)
        self._db.setValue(xpath + '/field/mid', str(mid))

        self._db.setValue('.//models/multiphaseModels/model', 'volumeOfFluid')

        content = ControlDict().build().asDict()

        self.assertEqual('probes', content['functions'][name]['type'])
        self.assertEqual('"libsampling.so"', content['functions'][name]['libs'][0])
        self.assertEqual('alpha.water-liquid', content['functions'][name]['fields'][0])
        self.assertEqual(self._db.getVector(xpath + '/coordinate'), content['functions'][name]['probeLocations'][0])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])

    def testSurfaceMonitor(self):
        self._addRegion(rname)
        bcid = self._addBoundaryCondition(rname, boundary, 'wall')
        name = self._addMonitor('Surface')
        xpath = MonitorDB.getSurfaceMonitorXPath(name)
        self._db.setValue(xpath + '/reportType', SurfaceReportType.AREA_WEIGHTED_AVERAGE.value)
        self._db.setValue(xpath + '/field/fieldCategory', FieldCategory.BASIC.value)
        self._db.setValue(xpath + '/surface', str(bcid))

        content = ControlDict().build().asDict()

        self.assertEqual('surfaceFieldValue', content['functions'][name]['type'])
        self.assertEqual('"libfieldFunctionObjects.so"', content['functions'][name]['libs'][0])
        self.assertEqual('patch', content['functions'][name]['regionType'])
        self.assertEqual(boundary, content['functions'][name]['name'])
        self.assertEqual('none', content['functions'][name]['surfaceFormat'])
        self.assertEqual('Ux', content['functions'][name]['fields'][0])
        self.assertEqual('areaAverage', content['functions'][name]['operation'])
        self.assertEqual(rname, content['functions'][name]['region'])
        self.assertEqual('false', content['functions'][name]['writeFields'])
        self.assertEqual('timeStep', content['functions'][name]['executeControl'])
        self.assertEqual(1, content['functions'][name]['executeInterval'])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])

        self.assertEqual('components', content['functions']['components1']['type'])
        self.assertEqual('fieldFunctionObjects', content['functions']['components1']['libs'][0])
        self.assertEqual('"U"', content['functions']['components1']['field'])
        self.assertEqual('true', content['functions']['components1']['enabled'])
        self.assertEqual('false', content['functions']['components1']['log'])
        self.assertEqual('timeStep', content['functions']['components1']['executeControl'])
        self.assertEqual(1, content['functions']['components1']['executeInterval'])
        self.assertEqual('none', content['functions']['components1']['writeControl'])

    def testSurfaceMonitorMassWeightedAverage(self):
        self._addRegion('')
        bcid = self._addBoundaryCondition('', boundary, 'wall')
        name = self._addMonitor('Surface')
        xpath = MonitorDB.getSurfaceMonitorXPath(name)
        self._db.setValue(xpath + '/reportType', SurfaceReportType.MASS_WEIGHTED_AVERAGE.value)
        self._db.setValue(xpath + '/field/field', Field.TURBULENT_KINETIC_ENERGY.value)
        self._db.setValue(xpath + '/surface', str(bcid))

        content = ControlDict().build().asDict()

        self.assertEqual('surfaceFieldValue', content['functions'][name]['type'])
        self.assertEqual('"libfieldFunctionObjects.so"', content['functions'][name]['libs'][0])
        self.assertEqual('patch', content['functions'][name]['regionType'])
        self.assertEqual(boundary, content['functions'][name]['name'])
        self.assertEqual('none', content['functions'][name]['surfaceFormat'])
        self.assertEqual('k', content['functions'][name]['fields'][0])
        self.assertEqual('average', content['functions'][name]['operation'])
        self.assertEqual('phi', content['functions'][name]['weightField'])
        self.assertEqual('false', content['functions'][name]['writeFields'])
        self.assertEqual('timeStep', content['functions'][name]['executeControl'])
        self.assertEqual(1, content['functions'][name]['executeInterval'])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])

    def testSurfaceMonitorMassFlowRate(self):
        self._addRegion(rname)
        bcid = self._addBoundaryCondition(rname, boundary, 'wall')
        name = self._addMonitor('Surface')
        xpath = MonitorDB.getSurfaceMonitorXPath(name)
        self._db.setValue(xpath + '/reportType', SurfaceReportType.MASS_FLOW_RATE.value)
        self._db.setValue(xpath + '/surface', str(bcid))

        content = ControlDict().build().asDict()

        self.assertEqual('surfaceFieldValue', content['functions'][name]['type'])
        self.assertEqual('"libfieldFunctionObjects.so"', content['functions'][name]['libs'][0])
        self.assertEqual('patch', content['functions'][name]['regionType'])
        self.assertEqual(boundary, content['functions'][name]['name'])
        self.assertEqual('none', content['functions'][name]['surfaceFormat'])
        self.assertEqual('phi', content['functions'][name]['fields'][0])
        self.assertEqual('sum', content['functions'][name]['operation'])
        self.assertEqual(rname, content['functions'][name]['region'])
        self.assertEqual('false', content['functions'][name]['writeFields'])
        self.assertEqual('timeStep', content['functions'][name]['executeControl'])
        self.assertEqual(1, content['functions'][name]['executeInterval'])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])

    def testSurfaceMonitorVolumeFlowRate(self):
        self._addRegion('')
        bcid = self._addBoundaryCondition('', boundary, 'wall')
        name = self._addMonitor('Surface')
        xpath = MonitorDB.getSurfaceMonitorXPath(name)
        self._db.setValue(xpath + '/reportType', SurfaceReportType.VOLUME_FLOW_RATE.value)
        self._db.setValue(xpath + '/surface', str(bcid))

        content = ControlDict().build().asDict()

        self.assertEqual('surfaceFieldValue', content['functions'][name]['type'])
        self.assertEqual('"libfieldFunctionObjects.so"', content['functions'][name]['libs'][0])
        self.assertEqual('patch', content['functions'][name]['regionType'])
        self.assertEqual(boundary, content['functions'][name]['name'])
        self.assertEqual('none', content['functions'][name]['surfaceFormat'])
        self.assertEqual('U', content['functions'][name]['fields'][0])
        self.assertEqual('areaNormalIntegrate', content['functions'][name]['operation'])
        self.assertEqual('false', content['functions'][name]['writeFields'])
        self.assertEqual('timeStep', content['functions'][name]['executeControl'])
        self.assertEqual(1, content['functions'][name]['executeInterval'])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])

    def testVolumeMonitorAll(self):
        self._addRegion(rname)
        name = self._addMonitor('Volume')
        xpath = MonitorDB.getVolumeMonitorXPath(name)
        self._db.setValue(xpath + '/reportType', VolumeReportType.VOLUME_AVERAGE.value)
        self._db.setValue(xpath + '/field/field', Field.TURBULENT_DISSIPATION_RATE.value)
        self._db.setValue(xpath + '/volume', '1')     # 'All' of the first region

        content = ControlDict().build().asDict()

        self.assertEqual('volFieldValue', content['functions'][name]['type'])
        self.assertEqual('"libfieldFunctionObjects.so"', content['functions'][name]['libs'][0])
        self.assertEqual('epsilon', content['functions'][name]['fields'][0])
        self.assertEqual('volAverage', content['functions'][name]['operation'])
        self.assertEqual('all', content['functions'][name]['regionType'])
        self.assertEqual(rname, content['functions'][name]['region'])
        self.assertEqual('false', content['functions'][name]['writeFields'])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])

    def testVolumeMonitorCellZone(self):
        self._addRegion('')
        czid = self._db.addCellZone('', cellZone)
        name = self._addMonitor('Volume')
        xpath = MonitorDB.getVolumeMonitorXPath(name)
        self._db.setValue(xpath + '/reportType', VolumeReportType.VOLUME_INTEGRAL.value)
        self._db.setValue(xpath + '/field/field', Field.SPECIFIC_DISSIPATION_RATE.value)
        self._db.setValue(xpath + '/volume', str(czid))

        content = ControlDict().build().asDict()

        self.assertEqual('volFieldValue', content['functions'][name]['type'])
        self.assertEqual('"libfieldFunctionObjects.so"', content['functions'][name]['libs'][0])
        self.assertEqual('omega', content['functions'][name]['fields'][0])
        self.assertEqual('volIntegrate', content['functions'][name]['operation'])
        self.assertEqual('cellZone', content['functions'][name]['regionType'])
        self.assertEqual(cellZone, content['functions'][name]['name'])
        self.assertEqual('false', content['functions'][name]['writeFields'])
        self.assertEqual('timeStep', content['functions'][name]['writeControl'])
        self.assertEqual(self._db.getValue(xpath + '/writeInterval'), content['functions'][name]['writeInterval'])


if __name__ == '__main__':
    unittest.main()
