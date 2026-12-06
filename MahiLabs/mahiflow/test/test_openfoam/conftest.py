"""Shared fixtures for the OpenFOAM writer tests.

The configuration database is a process-wide singleton, and a test that raises
in setUp otherwise poisons every test after it. Resetting it around each test
keeps failures local.

These tests were written when the database itself created regions, boundary
conditions and monitors (``db.addRegion()``, ``db.addForceMonitor()``, ...).
Regions now arrive with the imported mesh and monitors are dataclasses, but the
writers under test still read exactly that configuration. The compatibility
methods below build it from the application's own templates, so the tests keep
testing the writers rather than being rewritten one by one.
"""

import pytest
from lxml import etree

from mahiflow.coredb import coredb
from mahiflow.coredb.libdb import ns, nsmap
from resources import resource

REGION_XML = f'''
    <region xmlns="{ns}">
        <name>{{rname}}</name>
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


def _parseTemplate(db, name):
    return etree.parse(resource.file(f'configurations/{name}'),
                       db._xmlParser).getroot()


def addRegion(db, rname):
    db.addElementFromString('/regions', REGION_XML.format(rname=rname))

    zones = db.getElement(f'/regions/region[name="{rname}"]/cellZones')
    czid = 1
    for zone in db.getElement('/regions').iter(f'{{{ns}}}cellZone'):
        czid = max(czid, int(zone.get('czid')) + 1)

    zone = _parseTemplate(db, 'cell_zone.xml')
    zone.set('czid', str(czid))
    zones.append(zone)
    db._xmlSchema.assertValid(db._xmlTree)


def addBoundaryCondition(db, rname, bname, geometricalType=None, physicalType='wall'):
    bc = _parseTemplate(db, 'boundary_condition.xml')
    bc.find('name', namespaces=nsmap).text = bname
    if geometricalType is not None:
        bc.find('geometricalType', namespaces=nsmap).text = geometricalType
    bc.find('physicalType', namespaces=nsmap).text = physicalType or 'wall'

    bcid = 1
    for existing in db.getElement('/regions').iter(f'{{{ns}}}boundaryCondition'):
        bcid = max(bcid, int(existing.get('bcid')) + 1)
    bc.set('bcid', str(bcid))

    db.getElement(f'/regions/region[name="{rname}"]/boundaryConditions').append(bc)
    db._xmlSchema.assertValid(db._xmlTree)
    return bcid


def addMonitor(db, kind):
    monitor = _parseTemplate(db, MONITOR_TEMPLATES[kind])
    db.getElement(f'/monitors/{MONITOR_SECTIONS[kind]}').append(monitor)
    db._xmlSchema.assertValid(db._xmlTree)
    return monitor.find('name', namespaces=nsmap).text


def _addBoundaryConditionShim(self, rname, bname, geometricalType=None, physicalType='wall'):
    return addBoundaryCondition(self, rname, bname, geometricalType, physicalType)


_COMPAT = [
    ('addRegion', lambda self, rname: addRegion(self, rname)),
    ('addBoundaryCondition', _addBoundaryConditionShim),
]
for _kind in MONITOR_SECTIONS:
    _COMPAT.append((f'add{_kind}Monitor', lambda self, k=_kind: addMonitor(self, k)))


@pytest.fixture(autouse=True)
def _databaseWithLegacyHelpers():
    coredb.destroy()

    # addBoundaryCondition() still exists but its signature gained physicalType,
    # so the older tests need the shim to take precedence, not just fill gaps.
    originals = {name: coredb._CoreDB.__dict__.get(name) for name, _ in _COMPAT}
    for name, function in _COMPAT:
        setattr(coredb._CoreDB, name, function)

    yield

    for name, original in originals.items():
        if original is None:
            try:
                delattr(coredb._CoreDB, name)
            except AttributeError:
                pass
        else:
            setattr(coredb._CoreDB, name, original)
    coredb.destroy()
