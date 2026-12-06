import unittest

from mahiflow.coredb import coredb
from mahiflow.coredb.libdb import DBError, ValueException


class TestInputNumberTypeWithRestriction(unittest.TestCase):
    """Numeric input validation against the schema restriction.

    The setUp used to call ``db.addRegion()``, which no longer exists, and point
    at ``.//initialValues/turbulentIntensity``, which is not in the default configuration.
    The field lives under a region's initialization, laid out exactly as the
    application writes it when a mesh is imported, so the case exercised here is
    the real one.
    """

    REGION = 'testRegion'

    def setUp(self):
        self.db = coredb.createDB()
        self._addRegion()
        self.path = (f'/regions/region[name="{self.REGION}"]/initialization/'
                     f'initialValues/turbulentIntensity')

    def _addRegion(self):
        self.db.addElementFromString('/regions', f'''
            <region xmlns="http://www.mahilabs.com/flow">
                <name>{self.REGION}</name>
                <material>1</material>
                <secondaryMaterials/>
                <phaseInteractions>
                    <surfaceTensions/><massTransfers/>
                </phaseInteractions>
                <cellZones/>
                <boundaryConditions/>
                <initialization>
                    <initialValues>
                        <velocity><x>0</x><y>0</y><z>0</z></velocity>
                        <pressure>0</pressure>
                        <temperature>300</temperature>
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
        ''')
        self.db.increaseConfigCount()

    def tearDown(self) -> None:
        coredb.destroy()

    def testValidDecimalNotation(self):
        written = '10'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual('10', read)

    def testValidScientificNotation(self):
        written = '1.234e-5'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

    def testUnalignedScientificNotation(self):
        written = '12.345e-6'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

    def testLessThanMinimumValue(self):
        written = '-1'
        # setValue() raises ValueException carrying the DBError; it does not
        # return an error code.
        with self.assertRaises(ValueException) as caught:
            self.db.setValue(self.path, written)
        self.assertEqual(caught.exception.args[0], DBError.OUT_OF_RANGE)

    def testBiggerThanMaximumValue(self):
        written = '101'
        # setValue() raises ValueException carrying the DBError; it does not
        # return an error code.
        with self.assertRaises(ValueException) as caught:
            self.db.setValue(self.path, written)
        self.assertEqual(caught.exception.args[0], DBError.OUT_OF_RANGE)

    def testBigEScientificNotation(self):
        written = '12.345E-6'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written.lower(), read)

    def testMalformedString(self):
        written = '10E'
        # setValue() raises ValueException carrying the DBError; it does not
        # return an error code.
        with self.assertRaises(ValueException) as caught:
            self.db.setValue(self.path, written)
        self.assertEqual(caught.exception.args[0], DBError.FLOAT_ONLY)

    def testNotationChange(self):
        # 1. Write in Scientific Notation
        written = '1.234e1'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

        # 2. Write in Decimal Notation
        written = '78.654321'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

        # 3. Write in Scientific Notation again
        written = '5.678e-1'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

    def tearDown(self) -> None:
        coredb.destroy()


if __name__ == '__main__':
    unittest.main()
