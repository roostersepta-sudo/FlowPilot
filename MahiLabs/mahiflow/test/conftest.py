"""Shared fixtures for the MahiFlow test suite.

The configuration database is a process-wide singleton: ``createDB()`` asserts
that no instance exists and ``destroy()`` clears it. A single test that raises
in ``setUp`` therefore poisons every test that follows, which is exactly what
happened — one module called a method that does not exist and 62 unrelated
tests failed as a consequence.

Resetting the singleton around every test makes a failure local to the test
that caused it.
"""

import pytest

from mahiflow.coredb import coredb


@pytest.fixture(autouse=True)
def _resetConfigurationDatabase():
    coredb.destroy()
    yield
    coredb.destroy()
