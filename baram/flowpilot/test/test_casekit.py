#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Tests for the FlowPilot automation layer.

These exercise the real case database — the same ``coredb`` the GUI uses —
against a case created in a temporary directory. No display, no OpenGL and no
OpenFOAM installation is required, so they run in CI.

Run with:  pytest baram/flowpilot/test/ -q
"""

import json
import shutil
import sys
from pathlib import Path

import pytest

BARAM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BARAM))

# coredb loads configuration files from the compiled Qt resource file.
try:
    import resource_rc  # noqa: F401
except ImportError:  # pragma: no cover
    pytest.skip('resource_rc.py not generated — run convertUi.py first',
                allow_module_level=True)

from PySide6.QtCore import QCoreApplication  # noqa: E402

from flowpilot import casekit  # noqa: E402
from flowpilot.session import CaseError, CaseNotFound, CaseSession  # noqa: E402


@pytest.fixture(scope='session', autouse=True)
def qtApplication():
    """coredb constructs QObjects, so a QCoreApplication must exist.

    QCoreApplication, not QApplication: nothing here draws anything.
    """
    app = QCoreApplication.instance() or QCoreApplication([])
    return app


@pytest.fixture
def case(tmp_path):
    """A fresh case, created from BARAM's defaults, cleaned up afterwards."""
    session = casekit.create_case(str(tmp_path / 'case'))
    yield session
    session.close()


# --------------------------------------------------------------------------- #
# catalog
# --------------------------------------------------------------------------- #

def test_catalog_is_generated_and_non_empty():
    settings = casekit.settings()
    assert len(settings) > 200
    assert '/general/solverType' in settings


def test_catalog_enums_match_the_schema():
    """The catalog must describe real constraints, not guesses.

    /general/solverType has exactly two legal values in baram.cfg.xsd.
    """
    info = casekit.settings()['/general/solverType']
    assert info['enum'] == ['pressureBased', 'densityBased']


def test_catalog_carries_numeric_bounds():
    """Under-relaxation factors are bounded (0, 1]; the catalog should say so."""
    info = casekit.settings().get('/numericalConditions/underRelaxationFactors/pressure')
    assert info is not None
    assert info.get('max') == 1.0


def test_search_ranks_name_matches_first():
    results = casekit.search_settings('solverType', limit=10)
    assert results, 'expected matches'
    assert results[0]['path'].endswith('/solverType')


def test_describe_unknown_setting_suggests_alternatives():
    with pytest.raises(CaseError) as exc:
        casekit.describe_setting('/general/solverTypo')
    assert 'solverType' in str(exc.value)


def test_describe_includes_current_value(case):
    info = casekit.describe_setting('/general/solverType', case)
    assert info['currentValue'] == 'pressureBased'


# --------------------------------------------------------------------------- #
# reading
# --------------------------------------------------------------------------- #

def test_read_settings(case):
    values = casekit.get(case, '/general/solverType')
    assert values == {'/general/solverType': 'pressureBased'}


def test_read_unknown_setting_raises(case):
    with pytest.raises(CaseError):
        casekit.get(case, '/general/doesNotExist')


def test_case_info(case):
    info = casekit.case_info(case)
    assert info['readOnly'] is False
    assert info['hasMesh'] is False
    assert info['solverType'] == 'pressureBased'
    assert info['regions'] == []


def test_tree_is_nested(case):
    tree = casekit.get_tree(case, '/general')
    assert tree['solverType'] == 'pressureBased'
    assert 'operatingConditions' in tree


# --------------------------------------------------------------------------- #
# writing — the important guarantees
# --------------------------------------------------------------------------- #

def test_edit_changes_value(case):
    result = casekit.set_values(case, {'/general/solverType': 'densityBased'})
    assert result.ok
    assert result['changed']['/general/solverType'] == {
        'from': 'pressureBased', 'to': 'densityBased'}
    assert casekit.get(case, '/general/solverType')['/general/solverType'] == 'densityBased'


def test_edit_rejects_out_of_range_value(case):
    with pytest.raises(CaseError) as exc:
        casekit.set_values(case, {'/numericalConditions/underRelaxationFactors/pressure': '5'})
    assert 'range' in str(exc.value).lower()


def test_edit_rejects_wrong_type(case):
    with pytest.raises(CaseError):
        casekit.set_values(case, {'/numericalConditions/underRelaxationFactors/pressure': 'abc'})


def test_edit_rejects_unknown_path(case):
    with pytest.raises(CaseError) as exc:
        casekit.set_values(case, {'/general/noSuchSetting': 'x'})
    assert 'no such setting' in str(exc.value).lower()


def test_edits_are_atomic(case):
    """One bad value must leave *every* value in the batch untouched.

    This is the guarantee that makes an assistant's multi-setting edit safe:
    a partially applied configuration is never observable.
    """
    before = casekit.get(case, ['/general/solverType', '/general/timeTransient'])

    with pytest.raises(CaseError):
        casekit.set_values(case, {
            '/general/solverType': 'densityBased',
            '/general/timeTransient': 'true',
            '/general/flowType': 'not-a-real-flow-type',
        })

    after = casekit.get(case, ['/general/solverType', '/general/timeTransient'])
    assert after == before, 'a rejected edit left the case partially modified'


def test_edit_persists_when_saved(case, tmp_path):
    casekit.set_values(case, {'/general/solverType': 'densityBased'}, save=True)
    case.close()

    reopened = CaseSession(str(tmp_path / 'case')).open()
    try:
        assert (casekit.get(reopened, '/general/solverType')
                ['/general/solverType']) == 'densityBased'
    finally:
        reopened.close()


def test_save_takes_a_backup(case, tmp_path):
    casekit.set_values(case, {'/general/solverType': 'densityBased'}, save=True)
    backup = tmp_path / 'case' / 'configuration.h5.bak'
    assert backup.is_file()


# --------------------------------------------------------------------------- #
# read-only safety
# --------------------------------------------------------------------------- #

def test_read_only_edits_a_copy_and_blocks_writes(tmp_path):
    source = casekit.create_case(str(tmp_path / 'original'))
    casekit.set_values(source, {'/general/solverType': 'densityBased'}, save=True)
    source.close()

    originalBytes = (tmp_path / 'original' / 'configuration.h5').read_bytes()

    session = CaseSession(str(tmp_path / 'original'), read_only=True).open()
    try:
        assert session.readOnly
        assert session.path != session.requestedPath, 'should edit a temporary copy'
        with pytest.raises(CaseError):
            casekit.set_values(session, {'/general/solverType': 'pressureBased'})
    finally:
        session.close()

    assert (tmp_path / 'original' / 'configuration.h5').read_bytes() == originalBytes


def test_opening_a_non_case_directory_fails(tmp_path):
    (tmp_path / 'empty').mkdir()
    with pytest.raises(CaseError):
        CaseSession(str(tmp_path / 'empty')).open()


def test_opening_a_missing_directory_fails(tmp_path):
    with pytest.raises(CaseNotFound):
        CaseSession(str(tmp_path / 'nope')).open()


# --------------------------------------------------------------------------- #
# guidance
# --------------------------------------------------------------------------- #

def test_diagnose_reports_missing_mesh(case):
    report = casekit.diagnose(case)
    assert report['ok'] is False
    codes = [i['code'] for i in report['issues']]
    assert 'no-mesh' in codes


def test_guide_gives_an_action(case):
    report = casekit.guide(case)
    assert report['ok'] is False
    assert report['steps']
    step = report['steps'][0]
    assert step['code'] == 'no-mesh'
    assert 'mesh' in step['action'].lower()


# --------------------------------------------------------------------------- #
# capabilities
# --------------------------------------------------------------------------- #

def test_capabilities_are_honest():
    caps = casekit.capabilities()
    assert caps['editSettings'] is True
    # Documented as unavailable: the exporter is GUI-bound.
    assert caps['exportOpenFOAM']['available'] is False
    assert caps['exportOpenFOAM']['reason']


# --------------------------------------------------------------------------- #
# connections
# --------------------------------------------------------------------------- #

def test_default_connection_exists_without_configuration(tmp_path):
    from flowpilot.connections import DEFAULT_NAME, ConnectionRegistry

    registry = ConnectionRegistry(tmp_path / 'none.yaml').load()
    assert registry.get().name == DEFAULT_NAME
    assert registry.get().url


def test_custom_connections_round_trip(tmp_path):
    from flowpilot.connections import Connection, ConnectionRegistry

    path = tmp_path / 'connections.yaml'
    registry = ConnectionRegistry(path).load()
    registry.upsert(Connection(name='lab', url='http://10.0.0.2:8734', apiKey='k'))

    reloaded = ConnectionRegistry(path).load()
    assert reloaded.get('lab').url == 'http://10.0.0.2:8734'
    assert reloaded.get('lab').apiKey == 'k'


def test_connection_describe_hides_the_key(tmp_path):
    from flowpilot.connections import Connection

    described = Connection(name='x', url='http://h', apiKey='supersecret').describe()
    assert 'supersecret' not in json.dumps(described)
    assert described['hasApiKey'] is True


def test_default_connection_cannot_be_removed(tmp_path):
    from flowpilot.connections import ConnectionRegistry

    registry = ConnectionRegistry(tmp_path / 'c.yaml').load()
    with pytest.raises(ValueError):
        registry.remove('default')


def test_environment_overrides_default_url(tmp_path, monkeypatch):
    from flowpilot.connections import ConnectionRegistry

    monkeypatch.setenv('FLOWPILOT_API_URL', 'http://custom-host:9000')
    registry = ConnectionRegistry(tmp_path / 'c.yaml').load()
    assert registry.get().url == 'http://custom-host:9000'
