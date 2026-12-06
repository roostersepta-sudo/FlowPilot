#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Cases written before the rebrand must still open.

The XML namespace doubled as the brand name, so it was renamed with the
application. That is only safe if existing cases are converted on the way in —
these tests write a case in the current format, rewrite it to the old
namespace, and check that loading it produces a valid, usable configuration.
"""

import os
import tempfile
import unittest
import warnings

import h5py
from lxml import etree

from mahiflow.coredb import coredb, migrate
from mahiflow.coredb.libdb import ns, nsLegacy, legacyNamespaces


def _rewriteNamespace(path, source, target):
    """Rewrite a saved case's namespace, simulating a file from another era."""
    with h5py.File(path, 'r') as f:
        xml = f['configuration'][()]
    with h5py.File(path, 'w') as f:
        f.create_dataset('configuration',
                         data=xml.replace(source.encode(), target.encode()),
                         dtype=h5py.string_dtype(encoding='utf-8'))


class TestCaseNamespace(unittest.TestCase):
    def setUp(self):
        warnings.simplefilter('ignore')
        self.db = coredb.createDB()
        self.path = os.path.join(tempfile.mkdtemp(), 'configuration.h5')

    def tearDown(self):
        coredb.destroy()

    def testSaveAsCanBeLoadedAgain(self):
        # saveAs() used to write a one-element array while load() read a
        # scalar, so a case saved with Save As could not be opened.
        self.db.saveAs(self.path)
        self.db.load(self.path)
        self.assertEqual(self.db.getValue('/general/solverType'), 'pressureBased')

    def testSavedCaseUsesCurrentNamespace(self):
        self.db.saveAs(self.path)
        with h5py.File(self.path, 'r') as f:
            self.assertIn(ns.encode(), f['configuration'][()])

    def testPreRebrandCaseIsConvertedOnLoad(self):
        self.db.saveAs(self.path)
        _rewriteNamespace(self.path, ns, nsLegacy)

        self.db.load(self.path)      # validates against the current schema

        root = self.db._xmlTree.getroot()
        self.assertEqual(root.nsmap.get(None), ns)
        self.assertEqual(int(root.get('version')), migrate.currentVersion)
        self.assertNotIn(nsLegacy, etree.tostring(self.db._xmlTree).decode())
        self.assertEqual(self.db.getValue('/general/solverType'), 'pressureBased')

    def testConvertedCaseSavesInTheNewFormat(self):
        self.db.saveAs(self.path)
        _rewriteNamespace(self.path, ns, nsLegacy)
        self.db.load(self.path)
        self.db.save(self.path)

        with h5py.File(self.path, 'r') as f:
            blob = f['configuration'][()]
        self.assertIn(ns.encode(), blob)
        self.assertNotIn(nsLegacy.encode(), blob)

    def testCurrentCaseMigratesNothing(self):
        self.db.saveAs(self.path)
        with h5py.File(self.path, 'r') as f:
            xml = f['configuration'][()]
        root = etree.fromstring(xml)
        self.assertNotIn(root.nsmap.get(None), legacyNamespaces)


if __name__ == '__main__':
    unittest.main()
