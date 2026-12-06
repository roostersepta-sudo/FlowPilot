#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FlowPilot MCP server.

Exposes the same case operations as the HTTP API through the Model Context
Protocol, so an MCP-capable assistant can open a case, read it, edit settings,
validate the result and guide the user — using the shared implementation in
:mod:`flowpilot.casekit`.

Transports:

    python -m flowpilot.mcp_server                  # stdio (for a desktop client)
    python -m flowpilot.mcp_server --transport sse --port 8735

Works with both MCP Python SDK generations: ``MCPServer`` (v2+, where FastMCP
was renamed) and ``FastMCP`` (v1). The tool signatures are identical, so the
assistant sees the same capabilities either way.
"""

import argparse
import sys
from typing import Any, Dict, List, Optional

import functools

from flowpilot import casekit
from flowpilot.session import CaseError, CaseSession

try:  # MCP >= 2
    from mcp.server.mcpserver import MCPServer as _Server
    _SDK = 'mcpserver'
except ImportError:  # pragma: no cover - MCP 1.x
    try:
        from mcp.server.fastmcp import FastMCP as _Server
        _SDK = 'fastmcp'
    except ImportError:
        _Server = None
        _SDK = None


_server = None
_session: Optional[CaseSession] = None


def _tool(fn):
    """Register a tool that reports failures as data instead of raising.

    An exception escaping a tool is surfaced by the MCP SDK as the opaque
    "Error executing tool X", which tells the assistant nothing and leaves it
    unable to correct the mistake. Catching CaseError and returning
    ``{"ok": false, "detail": ...}`` keeps the reason — "allowed values are
    [...]", "no such setting" — in front of the model, which is the difference
    between a dead end and a fixable error.
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except CaseError as e:
            return {'ok': False, 'error': type(e).__name__, 'detail': str(e)}
    return wrapper


def _requireServer():
    if _Server is None:
        raise RuntimeError(
            'the MCP Python SDK is not installed. Install it with: pip install mcp')
    return _Server


def build_server():
    """Create the MCP server with every FlowPilot tool registered."""
    global _server

    server = _requireServer()(
        name='flowpilot',
        instructions=(
            'FlowPilot drives MAHI CFD cases. The usual sequence is: '
            'open_case, then read_case / list_regions / search_settings to see '
            'what is there, then describe_setting to learn what a setting '
            'accepts, then edit_settings to change it (all-or-nothing), then '
            'diagnose_case or guide_case to check the case is ready. '
            'Prefer small, verified edits over large guesses.'))
    _server = server

    # -- session ---------------------------------------------------------
    @server.tool(description='Open an existing MAHI case directory.')
    @_tool
    def open_case(path: str, read_only: bool = False) -> Dict[str, Any]:
        global _session
        if _session is not None:
            _session.close()
        _session = CaseSession(path, read_only=read_only).open()
        return casekit.case_info(_session)

    @server.tool(description='Create a new case from MAHI defaults, optionally '
                            'applying settings up front.')
    @_tool
    def new_case(path: str, settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        global _session
        if _session is not None:
            _session.close()
        _session = casekit.create_case(path, settings or {})
        return casekit.case_info(_session)

    @server.tool(description='Close the open case.')
    @_tool
    def close_case() -> Dict[str, Any]:
        global _session
        if _session is not None:
            _session.close()
            _session = None
        return {'closed': True}

    @server.tool(description='Write the open case to disk.')
    @_tool
    def save_case() -> Dict[str, Any]:
        return {'saved': str(_current().save())}

    # -- reading ---------------------------------------------------------
    @server.tool(description='Summary of the open case: solver, models, regions, '
                            'boundaries, mesh presence.')
    @_tool
    def read_case() -> Dict[str, Any]:
        return casekit.case_info(_current())

    @server.tool(description='Regions with their cell zones and boundary conditions.')
    @_tool
    def list_regions() -> List[Dict[str, Any]]:
        return casekit.regions(_current())

    @server.tool(description='Read the value of one or more settings by path, '
                            'e.g. /general/solverType')
    @_tool
    def get_settings(paths: str) -> Dict[str, Any]:
        wanted = [p.strip() for p in paths.split(',') if p.strip()]
        return casekit.get(_current(), wanted)

    @server.tool(description='Read the whole configuration, or one subtree, as JSON.')
    @_tool
    def get_tree(path: str = '') -> Dict[str, Any]:
        return casekit.get_tree(_current(), path)

    @server.tool(description='Find settings whose path contains the query.')
    @_tool
    def search_settings(query: str, limit: int = 20) -> List[Dict[str, Any]]:
        return casekit.search_settings(query, limit)

    @server.tool(description='Explain one setting: type, allowed values, numeric '
                            'range and its current value in the open case.')
    @_tool
    def describe_setting(path: str) -> Dict[str, Any]:
        return casekit.describe_setting(path, _session)

    # -- writing ---------------------------------------------------------
    @server.tool(description='Change one or more settings atomically. Either every '
                            'value is accepted or none are applied. Values are '
                            'validated against the case schema; a rejection names '
                            'the path and the allowed values.')
    @_tool
    def edit_settings(settings: Dict[str, Any], save: bool = True) -> Dict[str, Any]:
        return dict(casekit.set_values(_current(), settings, save=save))

    @server.tool(description='What this server can do, including anything '
                            'unavailable (such as exporting the OpenFOAM case, '
                            'which runs inside the GUI).')
    @_tool
    def capabilities() -> Dict[str, Any]:
        return casekit.capabilities()

    # -- machine learning ------------------------------------------------
    @server.tool(description='List the pre-trained surrogate models for '
                             'post-processing, with their inputs, outputs and '
                             'measured accuracy.')
    @_tool
    def list_ml_models() -> Dict[str, Any]:
        from flowpilot.ml import service
        return {'models': service.listModels(), 'environment': service.environmentInfo()}

    @server.tool(description='Explain one surrogate model: parameters, ranges, '
                             'defaults, outputs and accuracy.')
    @_tool
    def describe_ml_model(name: str) -> Dict[str, Any]:
        from flowpilot.ml import service
        return service.getModel(name)

    @server.tool(description='Run a surrogate model. Omitted parameters fall back '
                             'to the model defaults. Predictions outside the '
                             'trained range are flagged in "warnings".')
    @_tool
    def predict(model: str, inputs: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        from flowpilot.ml import service
        return service.predict(model, inputs or {})

    @server.tool(description='Compare a prediction with the solved results in the '
                             'open case, reporting the deviation.')
    @_tool
    def compare_with_results(model: str, metric: str,
                             inputs: Optional[Dict[str, float]] = None,
                             variable: str = 'pressure') -> Dict[str, Any]:
        from flowpilot.ml import service
        return service.compareWithResults(model, metric, _current().path,
                                          inputs or {}, variable=variable)

    @server.tool(description='Recommend which ML models fit the open case, with a '
                             '0-100 score, the reasons behind it, and the '
                             'parameters to use. Call this before predict().')
    @_tool
    def recommend_models(includeExternal: bool = True,
                         includeDatasets: bool = False) -> Dict[str, Any]:
        from flowpilot.ml import service
        return service.recommendModels(_current(), includeExternal=includeExternal,
                                       includeDatasets=includeDatasets)

    @server.tool(description='Recommend models for a case described by hand, when '
                             'no case is open: solverType, transient, timeSteps, '
                             'turbulenceModel, multiphase, energy, boundaryTypes.')
    @_tool
    def recommend_models_for_setup(solverType: str = 'pressureBased',
                                   transient: bool = False,
                                   timeSteps: int = 1,
                                   turbulenceModel: str = '',
                                   multiphase: bool = False,
                                   energy: bool = False,
                                   boundaryTypes: Optional[List[str]] = None,
                                   includeExternal: bool = True) -> Dict[str, Any]:
        from flowpilot.ml import service
        return service.recommendModels(
            None,
            profile={'solverType': solverType, 'transient': transient,
                     'timeSteps': timeSteps, 'turbulenceModel': turbulenceModel,
                     'multiphase': multiphase, 'energy': energy,
                     'boundaryTypes': boundaryTypes or []},
            includeExternal=includeExternal)

    @server.tool(description='List every model and dataset Mahi Labs knows about, '
                             'including external ones (NVIDIA PhysicsNeMo, DeepMind '
                             'MeshGraphNets, FNO, DeepXDE) and the benchmarks '
                             '(AirfRANS, DrivAerML, CFDBench, PDEBench).')
    @_tool
    def ml_inventory() -> Dict[str, Any]:
        from flowpilot.ml import service
        return service.modelInventory()

    # -- guidance --------------------------------------------------------
    @server.tool(description='Report problems that would stop the case from running.')
    @_tool
    def diagnose_case() -> Dict[str, Any]:
        return casekit.diagnose(_current())

    @server.tool(description='Ordered, concrete next steps to make the case runnable.')
    @_tool
    def guide_case() -> Dict[str, Any]:
        return casekit.guide(_current())

    return server


def _current() -> CaseSession:
    if _session is None:
        raise CaseError('no case is open; call open_case first')
    return _session


def main(argv=None):
    parser = argparse.ArgumentParser(description='FlowPilot MCP server')
    parser.add_argument('--transport', default='stdio',
                        choices=['stdio', 'sse', 'streamable-http'])
    parser.add_argument('--port', type=int, default=8735)
    parser.add_argument('--host', default='127.0.0.1')
    args = parser.parse_args(argv)

    server = build_server()

    if args.transport == 'stdio':
        server.run('stdio')
    else:
        server.run(args.transport, host=args.host, port=args.port)
    return 0


build_server.__doc__ = (
    'Build the MCP server. Exposed separately from main() so tests can '
    'inspect the registered tools without starting a transport.')

if __name__ == '__main__':
    sys.exit(main())
