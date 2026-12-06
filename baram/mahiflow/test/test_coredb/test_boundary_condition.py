"""Boundary-condition creation and id allocation.

Regions are no longer created through ``db.addRegion()``; they come from the
mesh (``Regions.replace(polyMeshRegions)``). ``addBoundaryCondition()`` is still
on the database, so these tests create the region element directly, the way a
mesh import leaves it, and then exercise boundary creation.
"""

import unittest
from uuid import uuid4

from mahiflow.base.region.regions_cache import Regions
from mahiflow.base.region.region_data import RegionModel
from mahiflow.coredb import coredb


class TestBoundaryCondition(unittest.TestCase):
    def setUp(self):
        self.db = coredb.createDB()
        self.regions = Regions()

    def tearDown(self) -> None:
        coredb.destroy()

    def _addRegion(self, rname):
        self.regions.regions[rname] = RegionModel(name=rname, material='1')
        self.db.addElement('/regions', self.regions.regions[rname].toElement())
        self.db.increaseConfigCount()

    def testAddBoundaryCondition(self):
        rname = 'testRegion_1'
        self._addRegion(rname)

        index = self.db.addBoundaryCondition(rname, 'testBC_1', 'patch', 'wall')
        bcs = self.db.getBoundaryConditions(rname)

        self.assertIn((index, 'testBC_1', 'wall'), bcs)
        self.assertEqual(1, len(bcs))

    def testIndexIncrements(self):
        rname = 'testRegion_1'
        self._addRegion(rname)

        first = self.db.addBoundaryCondition(rname, 'bc1', 'patch', 'wall')
        second = self.db.addBoundaryCondition(rname, 'bc2', 'patch', 'wall')

        self.assertEqual(first + 1, second)

    def testIndexIsUniqueAcrossRegions(self):
        for rname in ('region_1', 'region_2'):
            self._addRegion(rname)

        i1 = self.db.addBoundaryCondition('region_1', 'bc1', 'patch', 'wall')
        i2 = self.db.addBoundaryCondition('region_2', 'bc2', 'patch', 'wall')

        self.assertEqual(i1 + 1, i2)

    def testDuplicateNameIsRejected(self):
        rname = 'region_1'
        self._addRegion(rname)
        self.db.addBoundaryCondition(rname, 'bc1', 'patch', 'wall')

        with self.assertRaises(FileExistsError):
            self.db.addBoundaryCondition(rname, 'bc1', 'patch', 'wall')

    def testBoundaryCanBeReadBackByType(self):
        rname = 'region_1'
        self._addRegion(rname)
        bcid = self.db.addBoundaryCondition(rname, 'inlet', 'patch', 'velocityInlet')

        self.assertEqual('inlet', self.db.getValue(
            f'/regions/region[name="{rname}"]/boundaryConditions/'
            f'boundaryCondition[@bcid="{bcid}"]/name'))
        self.assertEqual('velocityInlet', self.db.getValue(
            f'/regions/region[name="{rname}"]/boundaryConditions/'
            f'boundaryCondition[@bcid="{bcid}"]/physicalType'))


if __name__ == '__main__':
    unittest.main()
