"""Monitor configuration round trips.

These tests used to call ``db.addForceMonitor()`` and friends, which no longer
exist: monitors are now dataclasses in ``mahiflow.base.monitor`` that serialise
themselves and are added through ``addElement()``. The tests are rewritten
against that API, so they exercise the code the application actually uses.
"""

import unittest
from uuid import uuid4

from lxml import etree

from mahiflow.base.monitor.monitor import (ForceMonitorConfiguration,
                                           MonitorBaseConfiguration,
                                           MonitorType, PointMonitorConfiguration,
                                           SurfaceMonitorConfiguration,
                                           VolumeMonitorConfiguration)
from mahiflow.coredb import coredb
from mahiflow.coredb.libdb import nsmap

MONITORS = '/monitors'


def _base(name, monitorType):
    return MonitorBaseConfiguration(type=monitorType, uuid=uuid4(), name=name,
                                    writeInterval='100')


class TestMonitors(unittest.TestCase):
    def setUp(self):
        self.db = coredb.createDB()

    def _add(self, section, element):
        self.db.addElement(f'{MONITORS}/{section}', element)

    def _names(self, section):
        return [e.find('name', namespaces=nsmap).text
                for e in self.db.getElements(f'{MONITORS}/{section}/*')]

    def testAddForceMonitor(self):
        config = ForceMonitorConfiguration(monitorBase=_base('f1', MonitorType.FORCE),
                                           region='.')
        self._add('forces', config.toElement())
        self.assertIn('f1', self._names('forces'))

    def testForceMonitorRoundTrip(self):
        config = ForceMonitorConfiguration(monitorBase=_base('f2', MonitorType.FORCE),
                                           region='.',
                                           boundaries=['1', '2'])   # boundary ids
        self._add('forces', config.toElement())

        element = self.db.getElement(f"{MONITORS}/forces/forceMonitor[name='f2']")
        parsed = ForceMonitorConfiguration.fromElement(element)
        self.assertEqual(parsed.monitorBase.name, 'f2')
        self.assertEqual(parsed.boundaries, ['1', '2'])
        self.assertEqual(parsed.region, '.')

    def testRemoveForceMonitor(self):
        config = ForceMonitorConfiguration(monitorBase=_base('f3', MonitorType.FORCE),
                                           region='.')
        self._add('forces', config.toElement())
        self.db.removeElement(f"{MONITORS}/forces/forceMonitor[name='f3']")
        self.assertNotIn('f3', self._names('forces'))

    def testPointMonitor(self):
        config = PointMonitorConfiguration(monitorBase=_base('p1', MonitorType.POINT))
        self._add('points', config.toElement())
        self.assertIn('p1', self._names('points'))

    def testSurfaceMonitor(self):
        config = SurfaceMonitorConfiguration(monitorBase=_base('s1', MonitorType.SURFACE))
        self._add('surfaces', config.toElement())
        self.assertIn('s1', self._names('surfaces'))

    def testVolumeMonitor(self):
        config = VolumeMonitorConfiguration(monitorBase=_base('v1', MonitorType.VOLUME))
        self._add('volumes', config.toElement())
        self.assertIn('v1', self._names('volumes'))

    def testInvalidScenarioIsRejectedByTheSchema(self):
        # A monitor without its required children must not be accepted.
        bad = etree.Element(f'{{{nsmap[""]}}}forceMonitor')
        with self.assertRaises(Exception):
            self._add('forces', bad)


if __name__ == '__main__':
    unittest.main()
