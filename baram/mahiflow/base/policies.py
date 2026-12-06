#!/usr/bin/env python
# -*- coding: utf-8 -*-

from mahiflow.services.monitor.monitor_policy import MonitorPolicy
from mahiflow.services.region.region_service import RegionService


def connectSignalsToPolicies():
    RegionService.materialsUpdateRequested.connect(MonitorPolicy.checkRegionMaterialUpdateRequest)