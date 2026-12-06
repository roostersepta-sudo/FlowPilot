#!/usr/bin/env python
# -*- coding: utf-8 -*-

from libmahi.mpi import ParallelType, ParallelEnvironment

from mahiflow.coredb import coredb
from mahiflow.coredb.project import Project


def getNP() -> int:
    numCoresStr = Project.instance().np
    return int(numCoresStr)


def getParallelType() -> ParallelType:
    ptypeStr = Project.instance().pType
    try:
        return ParallelType(int(ptypeStr))
    except ValueError:
        return ParallelType[ptypeStr]


def getHostfile() -> str:
    return Project.instance().hostfile


def getEnvironment():
    return ParallelEnvironment(getNP(), getParallelType(), getHostfile())


def setEnvironment(environment: ParallelEnvironment):
    Project.instance().setParallelEnvironment(environment)
