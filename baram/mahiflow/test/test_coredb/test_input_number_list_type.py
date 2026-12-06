import unittest

from mahiflow.coredb import coredb
from mahiflow.coredb.libdb import DBError, ValueException


class TestInputNumberListType(unittest.TestCase):
    def setUp(self):
        self.db = coredb.createDB()
        self.path = './/material[name="air"]/specificHeat/polynomial'

    def testSingleDecimalNotation(self):
        written = '10000.0'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

    def testSingleScientificNotation(self):
        written = '1.234e23'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

    def testMultipleMixedNotations(self):
        written = '2.345e21 1000.1 5.678e-10 0.001'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(written, read)

    def testInvalidNotation(self):
        written = '2.345 1.234e 4.567'
        # setValue() raises ValueException carrying the DBError; it does not
        # return an error code.
        with self.assertRaises(ValueException) as caught:
            self.db.setValue(self.path, written)
        self.assertEqual(caught.exception.args[0], DBError.FLOAT_ONLY)

    def tearDown(self) -> None:
        coredb.destroy()


if __name__ == '__main__':
    unittest.main()
