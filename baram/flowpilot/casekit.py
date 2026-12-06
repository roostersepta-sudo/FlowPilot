#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Case operations: read, edit, validate, generate.

This is the only module that talks to the case database. The HTTP API and the
MCP server are thin wrappers over it, so both always behave identically.

Design points that matter:

* **Edits are atomic.** :meth:`CaseSession.edit` validates and rolls back the
  whole block, so an assistant changing five settings either applies all five
  or none. Nothing is written to disk until :meth:`CaseKit.save`, and a backup
  is taken first.
* **Edits are checked against the schema.** The database validates every write
  (`setValue` raises on an illegal enum, an out-of-range number, or an unknown
  path), and those errors are turned into readable messages rather than
  tracebacks, so a client can correct itself.
* **Settings are discoverable.** ``tools/settings_catalog.json`` is generated
  from the XSD and the default case, so ``describe_setting`` can say what a
  path means, what values it accepts and what it currently holds.
* **Guidance is data-driven.** :func:`diagnose` inspects a case and reports
  what is missing or inconsistent, which is what lets the assistant guide a
  user instead of guessing.
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from flowpilot.session import CaseError, CaseSession, InvalidCase  # noqa: F401 (re-export)

CATALOG_PATH = Path(__file__).resolve().parent.parent / 'tools' / 'settings_catalog.json'

_catalogCache: Optional[Dict[str, Any]] = None


# --------------------------------------------------------------------------- #
# catalog
# --------------------------------------------------------------------------- #

def load_catalog() -> Dict[str, Any]:
    global _catalogCache
    if _catalogCache is None:
        if not CATALOG_PATH.is_file():
            _catalogCache = {'settings': {}}
        else:
            _catalogCache = json.loads(CATALOG_PATH.read_text(encoding='utf-8'))
    return _catalogCache


def settings() -> Dict[str, Any]:
    return load_catalog().get('settings', {})


def search_settings(query: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Find settings whose path or name matches ``query``.

    Substring match on the path, ranked so that a match in the last segment
    (the setting's own name) beats a match somewhere in an ancestor.
    """
    query = (query or '').strip().lower()
    if not query:
        return []

    scored = []
    for path, info in settings().items():
        lower = path.lower()
        if query not in lower:
            continue
        name = lower.rsplit('/', 1)[-1]
        if name == query:
            score = 0
        elif name.startswith(query):
            score = 1
        elif query in name:
            score = 2
        else:
            score = 3 + lower.count('/')
        scored.append((score, path, info))

    scored.sort(key=lambda item: (item[0], item[1]))
    return [_entry(path, info) for _, path, info in scored[:limit]]


def suggest_paths(path: str, limit: int = 5) -> List[str]:
    """Closest real setting paths to a mistyped one.

    Substring search cannot help with an actual typo (``solverTypo``), so this
    falls back to sequence similarity on the setting's own name and keeps the
    full path so the suggestion is directly usable.
    """
    import difflib

    wanted = _normalisePath(path)
    name = wanted.rsplit('/', 1)[-1]

    names = {}
    for candidate in settings():
        names.setdefault(candidate.rsplit('/', 1)[-1], []).append(candidate)

    suggestions = []
    for close in difflib.get_close_matches(name, list(names), n=limit, cutoff=0.6):
        suggestions.extend(names[close][:1])

    if not suggestions:  # fall back to a loose substring match
        suggestions = [m['path'] for m in search_settings(name, limit)]

    return suggestions[:limit]


def describe_setting(path: str, session: Optional[CaseSession] = None) -> Dict[str, Any]:
    """Everything known about one setting: schema, current value, legal range."""
    wanted = _normalisePath(path)
    info = settings().get(wanted)

    if info is None:
        matches = suggest_paths(wanted)
        raise CaseError(
            f'unknown setting: {path}'
            + ('. Did you mean: ' + ', '.join(matches) if matches else '')
        )

    result = _entry(wanted, info)

    if session is not None:
        try:
            result['currentValue'] = _get(session, wanted)
        except CaseError:
            result['currentValue'] = None

    return result


def _entry(path: str, info: Dict[str, Any]) -> Dict[str, Any]:
    entry = {'path': path, 'type': info.get('type', 'string'),
             'default': info.get('default', '')}
    for key in ('enum', 'min', 'max', 'minExclusive', 'maxExclusive', 'pattern'):
        if key in info:
            entry[key] = info[key]
    return entry


# --------------------------------------------------------------------------- #
# reading
# --------------------------------------------------------------------------- #

def _normalisePath(path: str) -> str:
    path = (path or '').strip()
    if not path.startswith('/'):
        path = '/' + path
    return re.sub(r'/+', '/', path)


def _get(session: CaseSession, path: str) -> Any:
    try:
        return session.db.getValue(path)
    except LookupError as e:
        raise CaseError(f'no such setting: {path}') from e


def get(session: CaseSession, paths) -> Dict[str, Any]:
    if isinstance(paths, str):
        paths = [paths]
    return {p: _get(session, _normalisePath(p)) for p in paths}


def get_tree(session: CaseSession, path: str = '') -> Dict[str, Any]:
    """The configuration as nested dicts, optionally just one subtree.

    Built from the catalog paths so the result is JSON-shaped and stable.
    """
    prefix = _normalisePath(path).rstrip('/') if path else ''
    out: Dict[str, Any] = {}

    for settingPath in settings():
        if prefix and not (settingPath == prefix or settingPath.startswith(prefix + '/')):
            continue

        relative = settingPath[len(prefix):].lstrip('/') if prefix else settingPath.lstrip('/')
        parts = relative.split('/')

        node = out
        for part in parts[:-1]:
            node = node.setdefault(part, {})

        try:
            node[parts[-1]] = _get(session, settingPath)
        except CaseError:
            node[parts[-1]] = None

    return out


def regions(session: CaseSession) -> List[Dict[str, Any]]:
    """Regions, their cell zones and their boundary conditions."""
    result = []
    for region in session.db.getRegions():
        result.append({
            'name': region,
            'cellZones': [{'id': czid, 'name': name}
                          for czid, name in session.db.getCellZones(region)],
            'boundaries': [{'id': bcid, 'name': name, 'type': physicalType}
                           for bcid, name, physicalType in session.db.getBoundaryConditions(region)],
        })
    return result


def case_info(session: CaseSession) -> Dict[str, Any]:
    db = session.db
    info = {
        'path': str(session.path),
        'requestedPath': str(session.requestedPath),
        'readOnly': session.readOnly,
        'hasMesh': bool(db.hasMesh()),
        'modified': session.isModified(),
        'regions': regions(session),
    }
    for key, path in (('solverType', '/general/solverType'),
                      ('flowType', '/general/flowType'),
                      ('timeTransient', '/general/timeTransient'),
                      ('turbulenceModel', '/models/turbulenceModels/model')):
        try:
            info[key] = _get(session, path)
        except CaseError:
            info[key] = None
    return info


# --------------------------------------------------------------------------- #
# writing
# --------------------------------------------------------------------------- #

class EditResult(dict):
    """Outcome of an edit batch: what changed and what it is now."""

    @property
    def ok(self) -> bool:
        return bool(self.get('ok'))


def set_values(session: CaseSession, changes: Dict[str, Any],
               save: bool = False) -> EditResult:
    """Apply several settings atomically.

    ``changes`` maps a setting path to its new value. All of them are applied
    inside one validated block: if any value is rejected — wrong enum, out of
    range, unknown path — nothing is written and the error names the offending
    path.
    """
    if not changes:
        return EditResult(ok=True, changed={}, saved=False)

    normalised = {_normalisePath(k): v for k, v in changes.items()}

    if save:
        session.backup()

    before = {}
    for path in normalised:
        try:
            before[path] = _get(session, path)
        except CaseError:
            before[path] = None

    try:
        with session.edit() as db:
            for path, value in normalised.items():
                try:
                    db.setValue(path, '' if value is None else str(value))
                except LookupError as e:
                    raise CaseError(f'no such setting: {path}') from e
                except ValueError as e:
                    raise CaseError(
                        f'rejected value {value!r} for {path}: {_explain(path, value)}') from e
    except CaseError:
        raise
    except Exception as e:  # ValueException and validation failures from coredb
        raise CaseError(f'the edit was rolled back: {e}') from e

    after = get(session, list(normalised))
    changed = {p: {'from': before[p], 'to': after[p]}
               for p in normalised if before[p] != after[p]}

    if save and changed:
        session.save()

    return EditResult(ok=True, changed=changed, saved=save and bool(changed))


def _explain(path: str, value: Any) -> str:
    """Turn a bare rejection into something a client can act on."""
    info = settings().get(path, {})
    if 'enum' in info:
        return f'allowed values are {info["enum"]}'
    if 'min' in info or 'max' in info:
        return (f'range is {info.get("min", "-inf")} to {info.get("max", "inf")}'
                + (f', exclusive of {info["minExclusive"]}' if 'minExclusive' in info else ''))
    if info.get('type') == 'number':
        return 'a number is required'
    if info.get('type') == 'boolean':
        return 'true or false is required'
    return 'the value is not allowed by the case schema'


def create_case(directory: str, settings_: Optional[Dict[str, Any]] = None) -> CaseSession:
    """Create a new case in ``directory`` from BARAM's default configuration."""
    from baramFlow.coredb import coredb

    target = Path(directory).expanduser().resolve()
    if target.exists() and any(target.iterdir()):
        raise CaseError(f'{target} already exists and is not empty')
    target.mkdir(parents=True, exist_ok=True)

    if coredb.loaded():
        raise CaseError('another case is already open in this process')

    db = coredb.createDB()
    session = CaseSession(target)
    session._db = db
    session._path = target

    try:
        if settings_:
            set_values(session, settings_)
        session.save()
    except Exception:
        session.close()
        raise

    return session


# --------------------------------------------------------------------------- #
# guidance
# --------------------------------------------------------------------------- #

def diagnose(session: CaseSession) -> Dict[str, Any]:
    """Report what is missing or inconsistent, so the user can be guided.

    Checks are deliberately about the things that actually stop a CFD run from
    starting — no mesh, no boundary conditions, transient without a time step,
    turbulence without a wall treatment — rather than restating the schema.
    """
    db = session.db
    issues: List[Dict[str, str]] = []

    def issue(severity, code, message, path=None):
        item = {'severity': severity, 'code': code, 'message': message}
        if path:
            item['path'] = path
        issues.append(item)

    if not db.hasMesh():
        issue('error', 'no-mesh',
              'The case has no mesh. Generate or import a mesh before running.',
              '/regions')
    else:
        for region in db.getRegions():
            boundaries = db.getBoundaryConditions(region)
            if not boundaries:
                issue('error', 'no-boundaries',
                      f'Region {region!r} has no boundary conditions.',
                      '/regions/region/boundaryConditions')
            types = [t for _, _, t in boundaries]
            if types and not any(t in ('velocityInlet', 'flowRateInlet', 'pressureInlet',
                                       'massFlowInlet', 'freeStream', 'subsonicInlet')
                                for t in types):
                issue('warning', 'no-inlet',
                      f'Region {region!r} has no inlet boundary condition; '
                      'the flow may have nowhere to enter.',
                      '/regions/region/boundaryConditions')

    try:
        transient = str(db.getValue('/general/timeTransient')).lower() == 'true'
    except CaseError:
        transient = False

    if transient:
        try:
            delta_t = db.getValue('/numericalConditions/timeStepping/deltaT')
            if not delta_t or float(delta_t) <= 0:
                issue('error', 'bad-time-step',
                      'The case is transient but the time step is not positive.',
                      '/numericalConditions/timeStepping/deltaT')
        except (CaseError, ValueError, LookupError):
            pass

    try:
        turbulence = db.getValue('/models/turbulenceModels/model')
    except (CaseError, LookupError):
        turbulence = 'laminar'

    if turbulence and turbulence not in ('INVALID', 'laminar', 'inviscid'):
        # Near-wall treatment lives under the model that provides it, so this
        # checks the ones that actually define it rather than guessing a
        # common path that does not exist.
        near_wall_path = f'/models/turbulenceModels/{turbulence}/realizable/nearWallTreatment'
        if near_wall_path in settings():
            try:
                near_wall = db.getValue(near_wall_path)
                if not near_wall:
                    issue('warning', 'no-wall-treatment',
                          f'Turbulence model {turbulence!r} is on but no wall treatment is set.',
                          near_wall_path)
            except (CaseError, LookupError):
                pass

    errors = [i for i in issues if i['severity'] == 'error']
    return {'ok': not errors, 'issueCount': len(issues), 'issues': issues}


def guide(session: CaseSession) -> Dict[str, Any]:
    """Turn a diagnosis into ordered, concrete next steps."""
    report = diagnose(session)
    steps = []

    for issue in report['issues']:
        steps.append({
            'code': issue['code'],
            'severity': issue['severity'],
            'action': _ACTION_FOR.get(issue['code'], issue['message']),
            'path': issue.get('path'),
        })

    if not steps:
        steps.append({
            'code': 'ready',
            'severity': 'info',
            'action': 'The case looks complete. Validate the mesh and run the solver.',
        })

    return {'ok': report['ok'], 'steps': steps}


_ACTION_FOR = {
    'no-mesh': 'Open the case in BaramMesh, generate a mesh, then reopen it here.',
    'no-boundaries': 'Assign a physical type to each boundary in the case settings.',
    'no-inlet': 'Set at least one boundary as an inlet so the flow has an entry point.',
    'bad-time-step': 'Set a positive deltaT under /numericalConditions/timeStepping.',
    'no-wall-treatment': 'Choose a near-wall treatment that matches your mesh y+.',
}


# --------------------------------------------------------------------------- #
# capabilities
# --------------------------------------------------------------------------- #

def capabilities() -> Dict[str, Any]:
    """What this build can actually do, so clients can plan around it.

    The OpenFOAM exporter is part of the GUI: it reads ``app.window`` and
    writes through ``FileSystem`` bound to an open project, so it cannot run in
    a headless server process. Rather than exposing a tool that fails with a
    stack trace, this says so up front.
    """
    from flowpilot import __version__

    return {
        'version': __version__,
        'readSettings': True,
        'editSettings': True,
        'atomicEdits': True,
        'validate': True,
        'guidance': True,
        'createCase': True,
        'catalog': {'settings': len(settings()),
                    'schemaVersion': load_catalog().get('schemaVersion')},
        'exportOpenFOAM': {
            'available': False,
            'reason': ('Case generation runs inside the BaramFlow GUI: it needs '
                       'the open project, the console view and an MPI environment. '
                       'Open the case in BaramFlow and use Run, or drive the '
                       'solver directly with OpenFOAM utilities.'),
        },
        'runSolver': {
            'available': False,
            'reason': 'Solver execution is managed by the GUI process.',
        },
    }
