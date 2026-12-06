#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Tests for the HTTP API and the MCP server.

Both are thin wrappers over :mod:`flowpilot.casekit`, so these check the
seam — that errors arrive in a usable shape, that the tools are registered,
and that the two front ends cannot disagree.
"""

import sys
from pathlib import Path

import pytest

BARAM = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BARAM))

try:
    import resource_rc  # noqa: F401
except ImportError:  # pragma: no cover
    pytest.skip('resource_rc.py not generated', allow_module_level=True)

from PySide6.QtCore import QCoreApplication  # noqa: E402

from flowpilot import casekit  # noqa: E402


@pytest.fixture(scope='session', autouse=True)
def qtApplication():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient
    from flowpilot import api

    api._session = None
    with TestClient(api.app) as testClient:
        yield testClient
    api._session = None


@pytest.fixture
def caseDir(tmp_path):
    session = casekit.create_case(str(tmp_path / 'case'))
    session.close()
    return str(tmp_path / 'case')


# --------------------------------------------------------------------------- #
# HTTP API
# --------------------------------------------------------------------------- #

def test_health(client):
    response = client.get('/health')
    assert response.status_code == 200
    assert response.json()['status'] == 'ok'


def test_capabilities_report_limits(client):
    body = client.get('/capabilities').json()
    assert body['editSettings'] is True
    assert body['exportOpenFOAM']['available'] is False


def test_open_requires_a_case(client):
    response = client.get('/case')
    assert response.status_code == 422
    assert 'no case is open' in response.json()['detail']


def test_open_and_read(client, caseDir):
    assert client.post('/case/open', json={'path': caseDir}).status_code == 200

    body = client.get('/case/settings',
                      params=[('paths', '/general/solverType')]).json()
    assert body['/general/solverType'] == 'pressureBased'


def test_edit_round_trip(client, caseDir):
    client.post('/case/open', json={'path': caseDir})
    response = client.patch('/case/settings',
                            json={'settings': {'/general/solverType': 'densityBased'}})

    assert response.status_code == 200
    body = response.json()
    assert body['ok'] is True
    assert body['changed']['/general/solverType']['to'] == 'densityBased'


def test_rejected_edit_returns_a_usable_message(client, caseDir):
    """A 422 must say *why*, so a client can correct itself."""
    client.post('/case/open', json={'path': caseDir})
    response = client.patch('/case/settings',
                            json={'settings': {'/general/solverType': 'nonsense'}})

    assert response.status_code == 422
    detail = response.json()['detail']
    assert 'allowed values are' in detail
    assert 'pressureBased' in detail


def test_rejected_edit_leaves_the_case_unchanged(client, caseDir):
    client.post('/case/open', json={'path': caseDir})
    client.patch('/case/settings', json={'settings': {
        '/general/timeTransient': 'true',
        '/general/flowType': 'not-valid',
    }})

    body = client.get('/case/settings', params=[
        ('paths', '/general/timeTransient')]).json()
    assert body['/general/timeTransient'] == 'false'


def test_guide_and_diagnose(client, caseDir):
    client.post('/case/open', json={'path': caseDir})
    assert client.get('/case/diagnose').json()['ok'] is False
    steps = client.get('/case/guide').json()['steps']
    assert steps and steps[0]['code'] == 'no-mesh'


def test_catalog_describe(client):
    body = client.get('/catalog/general/solverType').json()
    assert body['enum'] == ['pressureBased', 'densityBased']


def test_open_read_only_flag(client, caseDir):
    body = client.post('/case/open', json={'path': caseDir, 'readOnly': True}).json()
    assert body['readOnly'] is True


def test_missing_case_returns_404(client, tmp_path):
    response = client.post('/case/open', json={'path': str(tmp_path / 'missing')})
    assert response.status_code == 404


# --------------------------------------------------------------------------- #
# MCP
# --------------------------------------------------------------------------- #

def test_mcp_registers_every_tool():
    import asyncio
    from flowpilot.mcp_server import build_server

    server = build_server()
    tools = {t.name for t in asyncio.run(server.list_tools())}

    expected = {'open_case', 'new_case', 'close_case', 'save_case', 'read_case',
                'list_regions', 'get_settings', 'get_tree', 'search_settings',
                'describe_setting', 'edit_settings', 'diagnose_case',
                'guide_case', 'capabilities'}
    assert expected <= tools


def test_mcp_returns_failure_as_data(tmp_path):
    """A failed edit must come back as {"ok": false, "detail": ...}.

    If it raised, the MCP SDK would reduce it to "Error executing tool X" and
    the assistant would lose the reason it needs to try again.
    """
    import asyncio
    from flowpilot.mcp_server import build_server

    session = casekit.create_case(str(tmp_path / 'case'))
    session.close()

    server = build_server()
    asyncio.run(server.call_tool('open_case', {'path': str(tmp_path / 'case')}))

    result = asyncio.run(server.call_tool(
        'edit_settings', {'settings': {'/general/solverType': 'bogus'}}))
    body = result.content[0].text

    assert '"ok": false' in body
    assert 'allowed values' in body

    asyncio.run(server.call_tool('close_case', {}))


def test_mcp_and_api_share_one_implementation():
    """Neither front end may implement case logic itself."""
    import inspect

    from flowpilot import api, mcp_server

    for module in (api, mcp_server):
        source = inspect.getsource(module)
        assert 'setValue' not in source, f'{module.__name__} writes settings directly'
        assert 'getValue' not in source, f'{module.__name__} reads settings directly'
