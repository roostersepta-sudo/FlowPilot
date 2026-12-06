#!/usr/bin/env python
# -*- coding: utf-8 -*-

import unittest
from pathlib import Path

from lxml import etree

from mahiflow.coredb import migrate
from mahiflow.coredb import coredb


class TestMigration(unittest.TestCase):
    def setUp(self):
        self.db = coredb.createDB()
        self.dataFolder = Path(__file__).parent / 'coredb_xml'

    def tearDown(self) -> None:
        coredb.destroy()

    def testV1(self):
        tree = etree.parse(self.dataFolder/'v1.xml')
        # migrate() returns the root: a pre-rebrand file is re-namespaced, and
        # that returns a new element rather than editing the parsed one.
        root = migrate.migrate(tree.getroot(), None)

        self.db._xmlSchema.assertValid(root)

    def testV1a(self):
        tree = etree.parse(self.dataFolder/'v1a.xml')
        root = migrate.migrate(tree.getroot(), None)

        self.db._xmlSchema.assertValid(root)


if __name__ == '__main__':
    unittest.main()
