"""Cell-zone creation and id allocation.

Regions now come from an imported mesh, so these tests add the region element
the way the mesh import leaves it instead of calling the removed addRegion().
The default cell zone ("All") is created with the region.
"""

import unittest

from lxml import etree

from mahiflow.coredb import coredb
from resources import resource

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


class TestCellZones(unittest.TestCase):
    def setUp(self):
        self.db = coredb.createDB()

    def _addRegion(self, rname):
        """Add a region the way a mesh import does, with its "All" cell zone."""
        from mahiflow.coredb.libdb import ns, nsmap

        self.db.addElementFromString('/regions', REGION_XML.format(ns=ns, rname=rname))

        # Cell-zone ids are unique across regions, so take the next free one and
        # build the zone from the application's own template.
        zones = self.db.getElement(f'/regions/region[name="{rname}"]/cellZones')
        czid = 1
        for zone in self.db.getElement('/regions').iter(f'{{{ns}}}cellZone'):
            czid = max(czid, int(zone.get('czid')) + 1)

        zoneTree = etree.parse(resource.file('configurations/cell_zone.xml'),
                               self.db._xmlParser)
        zone = zoneTree.getroot()
        zone.set('czid', str(czid))
        zones.append(zone)

        self.db.increaseConfigCount()

    def tearDown(self) -> None:
        coredb.destroy()

    def testAddRegion(self):
        rname = 'testRegion_1'
        self._addRegion(rname)
        regions = self.db.getRegions()
        self.assertIn(rname, regions)
        self.assertEqual(1, len(regions))

    def testDefaultCellZone(self):
        rname = 'testRegion_1'
        self._addRegion(rname)
        path = f'.//region[name="{rname}"]/cellZones/cellZone[name="All"]/zoneType'
        self.assertEqual('none', self.db.getValue(path))

    def testAddCellZone(self):
        rname = 'testRegion_1'
        zname = 'testZone_1'
        self._addRegion(rname)
        czid = self.db.addCellZone(rname, zname)
        zones = self.db.getCellZones(rname)
        self.assertIn((czid, zname), zones)

    def testAddCellZoneId(self):
        rname = 'testRegion_1'
        zname = 'testZone_1'
        self._addRegion(rname)
        czid = self.db.addCellZone(rname, zname)
        self.assertEqual(2, czid)  # next to the region's 'All' zone

    def testCellZoneIdUniqueness(self):
        """Cell Zone index should be unique regardless of region
        """
        rname1 = 'testRegion_1'
        rname2 = 'testRegion_2'
        zname1 = 'testZone_1'
        zname2 = 'testZone_2'
        self._addRegion(rname1)
        self._addRegion(rname2)
        id1 = self.db.addCellZone(rname1, zname1)
        id2 = self.db.addCellZone(rname2, zname2)
        self.assertEqual(id1+1, id2)

    def testDefaultCellZoneType(self):
        rname = 'testRegion_1'
        zname = 'testZone_1'
        self._addRegion(rname)
        self.db.addCellZone(rname, zname)
        path = f'.//region[name="{rname}"]/cellZones/cellZone[name="{zname}"]/zoneType'
        self.assertEqual('none', self.db.getValue(path))

    def testFixedValue(self):
        rname = 'testRegion_1'
        zname = 'testZone_1'
        self._addRegion(rname)
        self.db.addCellZone(rname, zname)

        path = f'.//region[name="{rname}"]/cellZones/cellZone[name="{zname}"]/fixedValues/velocity/velocity/x'
        expected = '3'
        self.db.setValue(path, expected)
        value = self.db.getValue(path)
        self.assertEqual(expected, value)


if __name__ == '__main__':
    unittest.main()
