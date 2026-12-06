import unittest

from mahiflow.coredb import coredb


class TestContextManager(unittest.TestCase):
    """A change made inside ``with coredb.CoreDB():`` is rolled back unless it
    completes cleanly.

    The setUp used to call ``db.addRegion('dummyRegion')``, which does not
    exist; every test in the module then errored in setUp and the suite left a
    database instance behind, which cascaded into failures across the rest of
    test_coredb. It also pointed at ``.//initialValues/turbulentIntensity``,
    which is no longer in the schema. Both are corrected here.
    """

    def setUp(self):
        self.db = coredb.createDB()
        self.path = './/runConditions/numberOfIterations'   # xs:nonNegativeInteger

    def tearDown(self) -> None:
        coredb.destroy()

    def testValidChangeIsKept(self):
        self.db.setValue(self.path, '10')
        with coredb.CoreDB() as db:
            db.setValue(self.path, '20')

        self.assertEqual('20', self.db.getValue(self.path))

    def testInvalidValueRollsBack(self):
        self.db.setValue(self.path, '10')
        with self.assertRaises(coredb.ValueException):
            with coredb.CoreDB() as db:
                db.setValue(self.path, '20')
                db.setValue(self.path, '-1')     # out of range

        self.assertEqual('10', self.db.getValue(self.path))

    def testExceptionRollsBack(self):
        self.db.setValue(self.path, '10')
        with self.assertRaises(UserWarning):
            with coredb.CoreDB() as db:
                db.setValue(self.path, '20')
                raise UserWarning

        self.assertEqual('10', self.db.getValue(self.path))

    def testCancelRollsBackAndIsSuppressed(self):
        # Cancel is a deliberate abandon: the changes are rolled back like any
        # other exception, but the exception itself is swallowed so the caller
        # does not have to handle it.
        self.db.setValue(self.path, '10')
        with coredb.CoreDB() as db:
            db.setValue(self.path, '30')
            raise coredb.Cancel

        self.assertEqual('10', self.db.getValue(self.path))


if __name__ == '__main__':
    unittest.main()
