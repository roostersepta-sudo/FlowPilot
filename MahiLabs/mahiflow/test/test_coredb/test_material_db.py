"""Material property evaluation.

The evaluation functions moved from MaterialDB (class methods taking a material
id) to CoreDBReader (instance methods taking a materials list, so mixtures can
be evaluated). The tests are rewritten against the current API — the physics
they check, the polynomials and the Sutherland law, is unchanged.
"""

import unittest

from mahiflow.base.material.constants import UNIVERSAL_GAS_CONSTANT
from mahiflow.coredb import coredb
from mahiflow.coredb.coredb_reader import CoreDBReader
from mahiflow.coredb.material_db import MaterialDB


class TestMaterialProperties(unittest.TestCase):
    def setUp(self):
        self.db = coredb.createDB()
        self.reader = CoreDBReader()
        # Default configuration ships one material, air.
        self.mid = MaterialDB.getMaterials()[0][0]
        self.materials = [(self.mid, 1)]
        self.xpath = MaterialDB.getXPath(self.mid)

    def _reload(self):
        # CoreDBReader caches the configuration tree; Project reloads it after
        # an edit, so the test has to as well.
        self.reader.reloadCoreDB()

    def tearDown(self) -> None:
        coredb.destroy()

    # -- density --------------------------------------------------------- #

    def testGetDensityConstant(self):
        density = 21.1
        self.db.setValue(self.xpath + '/density/specification', 'constant')
        self.db.setValue(self.xpath + '/density/constant', str(density))

        self._reload()
        self.assertAlmostEqual(density,
                               self.reader.getDensity(self.materials, 25.0, 123456.7))

    def testGetDensityPerfectGas(self):
        t, p = 25.0, 123456.7
        self.db.setValue(self.xpath + '/density/specification', 'perfectGas')

        # rho = MW * P / (R * T)
        mw = float(self.db.getValue(self.xpath + '/molecularWeight'))
        pressure = float(self.db.getValue('.//operatingConditions/pressure'))
        expected = (p + pressure) * mw / (UNIVERSAL_GAS_CONSTANT * t)

        self._reload()
        self.assertAlmostEqual(expected, self.reader.getDensity(self.materials, t, p))

    def testGetDensityPolynomial(self):
        t = 25.0
        coeffs = [1.2, 1.3, 1.5]      # rho = c0 + c1 T + c2 T^2
        self.db.setValue(self.xpath + '/density/specification', 'polynomial')
        self.db.setValue(self.xpath + '/density/polynomial', ' '.join(map(str, coeffs)))

        expected = sum(c * t ** i for i, c in enumerate(coeffs))
        self._reload()
        self.assertAlmostEqual(expected, self.reader.getDensity(self.materials, t, 0))

    # -- specific heat --------------------------------------------------- #

    def testGetSpecificHeatConstant(self):
        cp = 21.1
        self.db.setValue(self.xpath + '/specificHeat/specification', 'constant')
        self.db.setValue(self.xpath + '/specificHeat/constant', str(cp))

        self._reload()
        self.assertAlmostEqual(cp, self.reader.getSpecificHeat(self.materials, 25.0))

    def testGetSpecificHeatPolynomial(self):
        t = 25.0
        cs = [1.2, 1.3, 1.5, 1.5]
        self.db.setValue(self.xpath + '/specificHeat/specification', 'polynomial')
        self.db.setValue(self.xpath + '/specificHeat/polynomial', ' '.join(map(str, cs)))

        expected = sum(c * t ** i for i, c in enumerate(cs))
        self._reload()
        self.assertAlmostEqual(expected, self.reader.getSpecificHeat(self.materials, t))

    # -- viscosity ------------------------------------------------------- #

    def testGetViscosityConstant(self):
        mu = 21.1e-6
        self.db.setValue(self.xpath + '/transport/specification', 'constant')
        self.db.setValue(self.xpath + '/transport/viscosity', str(mu))

        self._reload()
        self.assertAlmostEqual(mu, self.reader.getViscosity(self.materials, 25.0))

    def testGetViscosityPolynomial(self):
        t = 25.0
        cs = [1.2e-6, 1.3e-6, 1.5e-6, 1.5e-6]
        self.db.setValue(self.xpath + '/transport/specification', 'polynomial')
        self.db.setValue(self.xpath + '/transport/polynomial/viscosity',
                         ' '.join(map(str, cs)))

        expected = sum(c * t ** i for i, c in enumerate(cs))
        self._reload()
        self.assertAlmostEqual(expected, self.reader.getViscosity(self.materials, t))

    def testGetViscositySutherland(self):
        t = 300.0
        c1, s = 1.485e-6, 110.4
        self.db.setValue(self.xpath + '/transport/specification', 'sutherland')
        self.db.setValue(self.xpath + '/transport/sutherland/coefficient', str(c1))
        self.db.setValue(self.xpath + '/transport/sutherland/temperature', str(s))

        # mu = C1 T^(3/2) / (T + S)
        expected = c1 * t ** 1.5 / (t + s)
        self._reload()
        self.assertAlmostEqual(expected, self.reader.getViscosity(self.materials, t))


if __name__ == '__main__':
    unittest.main()
