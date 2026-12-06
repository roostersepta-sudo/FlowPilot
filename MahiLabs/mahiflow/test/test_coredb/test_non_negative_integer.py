import unittest

from mahiflow.coredb import coredb
from mahiflow.coredb.libdb import DBError, ValueException


class TestNonNegativeInteger(unittest.TestCase):
    def setUp(self):
        self.db = coredb.createDB()
        self.path = './/runConditions/numberOfIterations'

    def testValidInteger(self):
        written = '10'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

    def testValidBigInteger(self):
        written = '100000'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

    def testZero(self):
        written = '0'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

    def testNegativeValue(self):
        written = '-1'
        with self.assertRaises(ValueException) as caught:
            self.db.setValue(self.path, written)
        self.assertEqual(caught.exception.args[0], DBError.OUT_OF_RANGE)

    def testMalformedString(self):
        written = '10E'
        with self.assertRaises(ValueException) as caught:
            self.db.setValue(self.path, written)
        self.assertEqual(caught.exception.args[0], DBError.INTEGER_ONLY)

    def tearDown(self) -> None:
        coredb.destroy()


if __name__ == '__main__':
    unittest.main()
