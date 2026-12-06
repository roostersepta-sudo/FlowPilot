#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FlowPilot HTTP API.

A thin FastAPI layer over :mod:`flowpilot.casekit`, so every rule about what
may be read or written — validation, atomicity, rollback, guidance — lives in
one place and applies to HTTP, MCP and the GUI alike.

Run it with:

    python -m flowpilot.api --port 8734

Security: the server is meant for the local machine. It binds to 127.0.0.1 by
default and, if ``FLOWPILOT_API_KEY`` is set, requires that key on every
request as ``X-API-Key``. Bind to 0.0.0.0 only deliberately, and set a key when
you do.
"""

import argparse
import logging
import os
import sys
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from pathlib import Path

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from flowpilot import casekit
from flowpilot.connections import ConnectionRegistry
from flowpilot.session import CaseError, CaseNotFound, CaseSession, InvalidCase

logger = logging.getLogger('flowpilot.api')

API_KEY = os.environ.get('FLOWPILOT_API_KEY')

# The case currently open, if any. One server process serves one case at a
# time; opening a different case closes the previous one.
_session: Optional[CaseSession] = None


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #

class OpenCaseRequest(BaseModel):
    path: str = Field(..., description='Case directory containing configuration.h5')
    readOnly: bool = Field(False, description='Edit a temporary copy instead of the original')


class ChangeSet(BaseModel):
    settings: Dict[str, Any] = Field(..., description='setting path -> new value')
    save: bool = Field(True, description='Write to disk immediately')


class NewCaseRequest(BaseModel):
    path: str
    settings: Dict[str, Any] = Field(default_factory=dict)


class ConnectionRequest(BaseModel):
    name: str
    url: str
    apiKey: Optional[str] = None
    description: str = ''
    verifyTls: bool = True


# --------------------------------------------------------------------------- #
# auth
# --------------------------------------------------------------------------- #

def require_key(x_api_key: Optional[str] = Header(default=None)):
    """Enforce the API key when one is configured.

    With no key set the server is local-only by design, so requests are
    allowed; that keeps `curl localhost:8734` usable out of the box.
    """
    if API_KEY and x_api_key != API_KEY:
        raise HTTPException(status_code=401, detail='invalid or missing X-API-Key')


# --------------------------------------------------------------------------- #
# app
# --------------------------------------------------------------------------- #

@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    global _session
    if _session is not None:
        _session.close()
        _session = None


app = FastAPI(
    title='FlowPilot API',
    version='0.1.0',
    description='Inspect, edit and validate MAHI CFD cases, with guidance.',
    lifespan=lifespan,
)


@app.exception_handler(CaseError)
async def case_error_handler(request, exc: CaseError):
    status = 404 if isinstance(exc, CaseNotFound) else 422
    if isinstance(exc, InvalidCase):
        status = 400
    return JSONResponse(status_code=status, content={'error': type(exc).__name__,
                                                     'detail': str(exc)})


def currentSession() -> CaseSession:
    if _session is None:
        raise CaseError('no case is open; POST /case/open first')
    return _session


# --------------------------------------------------------------------------- #
# health and connections
# --------------------------------------------------------------------------- #

@app.get('/health', dependencies=[Depends(require_key)])
def health():
    return {
        'status': 'ok',
        'version': app.version,
        'caseOpen': _session is not None,
        'casePath': str(_session.path) if _session else None,
        'authRequired': bool(API_KEY),
    }


@app.get('/capabilities', dependencies=[Depends(require_key)])
def get_capabilities():
    return casekit.capabilities()


@app.get('/connections', dependencies=[Depends(require_key)])
def list_connections():
    registry = ConnectionRegistry().load()
    return {
        'default': registry.get().describe(),
        'connections': [c.describe() for c in registry.all()],
        'registryFile': str(registry.path),
    }


@app.post('/connections', dependencies=[Depends(require_key)])
def add_connection(body: ConnectionRequest):
    from flowpilot.connections import Connection

    registry = ConnectionRegistry().load()
    connection = registry.upsert(Connection(**body.model_dump()))
    return connection.describe()


@app.delete('/connections/{name}', dependencies=[Depends(require_key)])
def delete_connection(name: str):
    registry = ConnectionRegistry().load()
    try:
        registry.remove(name)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {'removed': name, 'connections': [c.describe() for c in registry.all()]}


# --------------------------------------------------------------------------- #
# case lifecycle
# --------------------------------------------------------------------------- #

@app.post('/case/open', dependencies=[Depends(require_key)])
def open_case(body: OpenCaseRequest):
    global _session

    if _session is not None:
        _session.close()

    session = CaseSession(body.path, read_only=body.readOnly).open()
    _session = session

    return casekit.case_info(session)


@app.post('/case/new', dependencies=[Depends(require_key)])
def new_case(body: NewCaseRequest):
    global _session

    if _session is not None:
        _session.close()

    _session = casekit.create_case(body.path, body.settings)
    return casekit.case_info(_session)


@app.post('/case/close', dependencies=[Depends(require_key)])
def close_case():
    global _session
    if _session is not None:
        _session.close()
        _session = None
    return {'closed': True}


@app.post('/case/save', dependencies=[Depends(require_key)])
def save_case():
    session = currentSession()
    return {'saved': str(session.save())}


@app.get('/case', dependencies=[Depends(require_key)])
def get_case():
    return casekit.case_info(currentSession())


# --------------------------------------------------------------------------- #
# reading
# --------------------------------------------------------------------------- #

@app.get('/case/settings', dependencies=[Depends(require_key)])
def get_settings(paths: Optional[List[str]] = Query(default=None)):
    session = currentSession()
    if not paths:
        raise HTTPException(status_code=400, detail='provide ?paths=/a&paths=/b')
    return casekit.get(session, paths)


@app.get('/case/tree', dependencies=[Depends(require_key)])
def get_tree(path: str = Query(default='')):
    return casekit.get_tree(currentSession(), path)


@app.get('/case/regions', dependencies=[Depends(require_key)])
def get_regions():
    return {'regions': casekit.regions(currentSession())}


@app.get('/catalog', dependencies=[Depends(require_key)])
def catalog_search(q: str = Query(default=''), limit: int = Query(default=20, le=200)):
    if not q:
        return {'count': len(casekit.settings()), 'settings': []}
    return {'query': q, 'settings': casekit.search_settings(q, limit)}


@app.get('/catalog/{path:path}', dependencies=[Depends(require_key)])
def catalog_describe(path: str):
    session = _session
    return casekit.describe_setting('/' + path, session)


# --------------------------------------------------------------------------- #
# writing
# --------------------------------------------------------------------------- #

@app.patch('/case/settings', dependencies=[Depends(require_key)])
def patch_settings(body: ChangeSet):
    """Apply a batch of settings atomically.

    Either every value is accepted and the case is saved, or nothing changes
    and the response says which path was rejected and why.
    """
    session = currentSession()
    result = casekit.set_values(session, body.settings, save=body.save)
    return dict(result)


# --------------------------------------------------------------------------- #
# machine learning
# --------------------------------------------------------------------------- #

class PredictRequest(BaseModel):
    inputs: Dict[str, float] = Field(default_factory=dict,
                                     description='parameter name -> value; omitted '
                                                 'parameters use the model default')


@app.get('/ml/models', dependencies=[Depends(require_key)])
def list_ml_models():
    from flowpilot.ml import service
    return {'models': service.listModels(), 'environment': service.environmentInfo()}


@app.get('/ml/models/{name}', dependencies=[Depends(require_key)])
def describe_ml_model(name: str):
    from flowpilot.ml import service
    try:
        return service.getModel(name)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post('/ml/models/{name}/predict', dependencies=[Depends(require_key)])
def predict_with_model(name: str, body: PredictRequest = Body(default=None)):
    from flowpilot.ml import service
    try:
        return service.predict(name, (body.inputs if body else {}) or {})
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get('/ml/models/{name}/suggest', dependencies=[Depends(require_key)])
def suggest_ml_inputs(name: str):
    from flowpilot.ml import service
    # Includes which values came from the case and which are defaults, so a
    # client can show "6 of 6 filled from the case" instead of silently
    # presenting defaults as facts.
    return service.suggestInputsDetailed(name, _session)


@app.get('/ml/recommend', dependencies=[Depends(require_key)])
def recommend_ml_models(includeExternal: bool = True, includeDatasets: bool = False):
    """Rank models against the open case."""
    from flowpilot.ml import service
    return service.recommendModels(currentSession() if _session is not None else None,
                                   includeExternal=includeExternal,
                                   includeDatasets=includeDatasets)


@app.post('/ml/recommend', dependencies=[Depends(require_key)])
def recommend_ml_models_for_profile(profile: Dict[str, Any] = Body(default=None),
                                    includeExternal: bool = True,
                                    includeDatasets: bool = False):
    """Rank models against a case described explicitly.

    For a notebook or an assistant that knows the setup but has no case open:
    pass solverType, transient, timeSteps, turbulenceModel, multiphase, energy
    and boundaryTypes.
    """
    from flowpilot.ml import service
    return service.recommendModels(None, profile=profile or {},
                                   includeExternal=includeExternal,
                                   includeDatasets=includeDatasets)


@app.get('/ml/inventory', dependencies=[Depends(require_key)])
def ml_inventory():
    """Every model and dataset known to Mahi Labs, bundled or external."""
    from flowpilot.ml import service
    return service.modelInventory()


@app.post('/ml/models/{name}/compare', dependencies=[Depends(require_key)])
def compare_with_results(name: str, metric: str, inputs: PredictRequest = Body(default=None),
                         variable: str = 'pressure'):
    from flowpilot.ml import service
    session = currentSession()
    return service.compareWithResults(
        name, metric, session.path, (inputs.inputs if inputs else {}) or {},
        variable=variable)


@app.post('/ml/export/colab', dependencies=[Depends(require_key)])
def export_colab(directory: str):
    """Write a self-contained Colab notebook for every bundled model."""
    from flowpilot.ml import service
    path = service.exportColabNotebook(Path(directory).expanduser() / 'mahi_ml_playground.ipynb')
    return {'written': str(path)}


# --------------------------------------------------------------------------- #
# guidance
# --------------------------------------------------------------------------- #

@app.get('/case/diagnose', dependencies=[Depends(require_key)])
def diagnose_case():
    return casekit.diagnose(currentSession())


@app.get('/case/guide', dependencies=[Depends(require_key)])
def guide_case():
    return casekit.guide(currentSession())


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #

def main(argv=None):
    parser = argparse.ArgumentParser(description='FlowPilot HTTP API')
    parser.add_argument('--host', default='127.0.0.1',
                        help='bind address (default 127.0.0.1; use 0.0.0.0 deliberately)')
    parser.add_argument('--port', type=int, default=8734)
    parser.add_argument('--log-level', default='info')
    args = parser.parse_args(argv)

    if args.host not in ('127.0.0.1', 'localhost') and not API_KEY:
        logger.warning('binding to %s without FLOWPILOT_API_KEY set — anyone who '
                       'can reach this port can edit your cases', args.host)

    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
    return 0


if __name__ == '__main__':
    sys.exit(main())
