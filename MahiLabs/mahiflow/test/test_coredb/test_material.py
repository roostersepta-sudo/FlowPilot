"""Material list management.

Materials used to be added with ``db.addMaterial(name)``. They are now created
through MaterialService, which copies a definition out of the shared materials
database (air, nitrogen, oxygen, aluminium, ...) into the case. These tests use
that path, and initialise the materials database the same way the application
does — without AppSettings.setup() it is empty and every lookup fails.
"""

import unittest

from mahiflow.coredb import coredb
from mahiflow.coredb.app_settings import AppSettings
from mahiflow.coredb.material_db import MaterialDB
from mahiflow.services.material.material_service import MaterialService


class TestMaterial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Materials, not the case configuration, but it is a process-wide
        # database that the case-level code reads from.
        AppSettings.setup('mahiflow-test')

    def setUp(self):
        self.db = coredb.createDB()

    def tearDown(self) -> None:
        coredb.destroy()

    def testDefaultMaterial(self):
        materials = MaterialDB.getMaterials()
        self.assertEqual(1, len(materials))
        self.assertEqual('air', materials[0][1])

    def testMaterialsDatabaseHasTheCommonFluids(self):
        from mahiflow.base.material.database import materialsBase

        # A material that exists for several phases is stored once per phase
        # under '<name><Phase>' — water is waterLiquid and waterVapor.
        names = materialsBase.getMaterials()
        for name in ('air', 'nitrogen', 'oxygen', 'aluminum',
                     'waterLiquid', 'waterVapor'):
            self.assertIn(name, names)

        self.assertEqual('liquid', materialsBase.getMaterial('waterLiquid')['phase'].value)

    def testAddMaterials(self):
        mids = MaterialService.addNonMixtures(['nitrogen', 'oxygen', 'aluminum'])
        self.assertEqual(3, len(mids))

        materials = MaterialDB.getMaterials()
        self.assertEqual(4, len(materials))
        self.assertIn(('nitrogen', 'nonmixture', 'gas'),
                      [(m[1], m[2], m[3]) for m in materials])
        self.assertIn(('aluminum', 'nonmixture', 'solid'),
                      [(m[1], m[2], m[3]) for m in materials])

    def testUnknownMaterialIsRejected(self):
        with self.assertRaises(KeyError):
            MaterialService.addNonMixtures(['thisMaterialDoesNotExist'])

    def testAddedMaterialGetsTheNextFreeId(self):
        self.assertEqual(['2'], MaterialService.addNonMixtures(['nitrogen']))

    def testMaterialPropertiesComeFromTheDatabase(self):
        MaterialService.addNonMixtures(['nitrogen'])
        materials = MaterialDB.getMaterials()
        mid = next(m[0] for m in materials if m[1] == 'nitrogen')

        xpath = MaterialDB.getXPath(mid)
        # Nitrogen's molar mass, as defined in resources/materials.yaml.
        self.assertAlmostEqual(28.0134,
                               float(self.db.getValue(xpath + '/molecularWeight')),
                               places=3)

    def testMaterialRemoval(self):
        MaterialService.addNonMixtures(['nitrogen'])
        materials = MaterialDB.getMaterials()
        mid = next(m[0] for m in materials if m[1] == 'nitrogen')

        MaterialDB.removeMaterial(self.db, mid)

        self.assertEqual(1, len(MaterialDB.getMaterials()))

    def testLastMaterialCannotBeRemoved(self):
        mid = MaterialDB.getMaterials()[0][0]
        with self.assertRaises(Exception):
            MaterialDB.removeMaterial(self.db, mid)


if __name__ == '__main__':
    unittest.main()
