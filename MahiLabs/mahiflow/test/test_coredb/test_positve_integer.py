import unittest

from mahiflow.coredb import coredb
from mahiflow.coredb.libdb import DBError, ValueException


class TestPositiveInteger(unittest.TestCase):
    def setUp(self):
        self.db = coredb.createDB()
        self.path = './/runConditions/reportIntervalSteps'

    def test_validInteger(self):
        written = '10'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(read, written)

    def test_validBigInteger(self):
        written = '100000'
        self.db.setValue(self.path, written)
        read = self.db.getValue(self.path)
        self.assertEqual(read, written)

    def test_zero(self):
        written = '0'
        with self.assertRaises(ValueException) as caught:
            self.db.setValue(self.path, written)
        self.assertEqual(caught.exception.args[0], DBError.OUT_OF_RANGE)

    def test_negativeValue(self):
        written = '-1'
        with self.assertRaises(ValueException) as caught:
            self.db.setValue(self.path, written)
        self.assertEqual(caught.exception.args[0], DBError.OUT_OF_RANGE)

    def test_malformedString(self):
        written = '10E'
        with self.assertRaises(ValueException) as caught:
            self.db.setValue(self.path, written)
        self.assertEqual(caught.exception.args[0], DBError.INTEGER_ONLY)

    def tearDown(self) -> None:
        coredb.destroy()


if __name__ == '__main__':
    unittest.main()
