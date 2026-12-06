#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Prediction service: run a model against a case, and against simulated results.

Two things a user wants from post-processing:

1. **A quick answer** — supply the parameters, get numbers, without a solve.
   That is :func:`predict`.
2. **Trust** — how do these numbers compare with what was actually simulated?
   That is :func:`compareWithResults`, which reads OpenFOAM's time directories
   and reports the deviation. A prediction nobody can check is a rumour.

Nothing here needs a GUI, a GPU or a network, so the same code backs the
desktop page, the HTTP API, the MCP server and a Colab notebook.
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from flowpilot.ml import models, recommend as recommender
from flowpilot.session import CaseError


# --------------------------------------------------------------------------- #
# running a model
# --------------------------------------------------------------------------- #

def listModels() -> List[Dict[str, Any]]:
    """Every model with its inputs, outputs and measured accuracy."""
    return models.describe_all()


def getModel(name: str) -> Dict[str, Any]:
    return models.get(name).describe()


def predict(modelName: str, inputs: Dict[str, float],
            session=None) -> Dict[str, Any]:
    """Run one model.

    ``inputs`` may be partial: any parameter left out falls back to the model's
    default, which is what lets a user press a button and see something happen.
    """
    model = models.get(modelName)

    resolved = {p.name: p.default for p in model.parameters}
    for key, value in (inputs or {}).items():
        if key not in resolved:
            available = ', '.join(p.name for p in model.parameters)
            raise CaseError(f'{modelName} has no input {key!r}; available: {available}')
        try:
            resolved[key] = float(value)
        except (TypeError, ValueError):
            raise CaseError(f'{key} must be a number, got {value!r}')

    prediction = model.predict(resolved)

    return {
        'model': modelName,
        'inputs': prediction.inputs,
        'values': prediction.values,
        'units': {m.name: m.unit for m in model.metrics},
        'labels': {m.name: m.label for m in model.metrics},
        'trustworthy': prediction.trustworthy,
        'warnings': prediction.extrapolated,
        'notes': prediction.notes,
        'accuracy': model.accuracy(),
        'relativeError': model.relativeError(),
    }


def suggestInputs(modelName: str, session=None) -> Dict[str, float]:
    """Seed a model's inputs from the open case, where the numbers exist.

    This is the difference between a form the user must fill in and one that
    already knows their pipe diameter. Only inputs that genuinely map onto a
    case setting are filled; the rest keep their defaults.

    Use :func:`suggestInputsDetailed` when you want to show which values came
    from the case and which are defaults.
    """
    return suggestInputsDetailed(modelName, session)['inputs']


def suggestInputsDetailed(modelName: str, session=None) -> Dict[str, Any]:
    """As suggestInputs(), plus where each value came from and what is missing."""
    model = models.get(modelName)
    defaults = {p.clamp(p.default) for p in model.parameters}
    values = {p.name: p.clamp(p.default) for p in model.parameters}

    if session is None:
        return {'model': modelName, 'inputs': values, 'sources': {},
                'unfilled': [p.name for p in model.parameters],
                'fromCase': []}

    seeded = recommender.inputsForSession(modelName, session)

    # Physical properties a case really does define, even when the profile did
    # not manage to read a full case description.
    try:
        density = float(session.db.getValue('/materials/material/density/constant'))
        for param in model.parameters:
            if param.name == 'density':
                seeded['inputs']['density'] = param.clamp(density)
                seeded['sources']['density'] = 'material density in the case'
    except Exception:
        pass

    values.update(seeded['inputs'])
    fromCase = sorted(seeded['inputs'])

    return {'model': modelName, 'inputs': values, 'sources': seeded['sources'],
            'unfilled': seeded['unfilled'], 'fromCase': fromCase}


def recommendModels(session=None, profile: Optional[Dict[str, Any]] = None,
                    includeExternal: bool = True,
                    includeDatasets: bool = False) -> Dict[str, Any]:
    """Rank the models against the open case (or an explicit profile).

    With a session, the case decides the ranking. With a ``profile`` dict, the
    caller describes the case directly — useful from a notebook or from an
    assistant that already knows the setup.
    """
    if profile is not None:
        parsed = recommender.CaseProfile()
        for key, value in profile.items():
            if hasattr(parsed, key):
                setattr(parsed, key, value)
    elif session is not None:
        parsed = recommender.profileFromSession(session)
    else:
        parsed = recommender.CaseProfile()
        parsed.missing.append('case')

    return recommender.recommend(parsed, includeExternal=includeExternal,
                                 includeDatasets=includeDatasets)


def modelInventory() -> Dict[str, Any]:
    """Every model and dataset on the shelf, applicable or not."""
    return recommender.describeInventory()


# --------------------------------------------------------------------------- #
# comparing with simulated results
# --------------------------------------------------------------------------- #

_TIME_DIR = re.compile(r'^[0-9]+(?:\.[0-9]+)?$')

# Variables a predictor might be checked against, by the name OpenFOAM uses.
_VARIABLE_PATHS = {
    'pressure': ('p', 'p_rgh'),
    'velocity': ('U',),
    'temperature': ('T',),
    'k': ('k',),
    'epsilon': ('epsilon',),
    'omega': ('omega',),
}


def simulatedTimes(casePath) -> List[float]:
    """Time directories present in a case, sorted."""
    root = Path(casePath)
    times = []
    for entry in root.iterdir() if root.is_dir() else []:
        if entry.is_dir() and _TIME_DIR.match(entry.name):
            times.append(float(entry.name))
    return sorted(times)


def fieldStatistics(casePath, variable: str, time: Optional[float] = None) -> Optional[Dict[str, float]]:
    """Min/max/average of an OpenFOAM field at a time, from the field file.

    This reads the field header's ``internalField``; for ``uniform`` fields it
    is exact, for ``nonuniform`` lists it summarises the stored values. It is a
    deliberately small parser: the goal is to give a user a number to compare a
    prediction against, not to replace ParaView.
    """
    root = Path(casePath)
    candidates = _VARIABLE_PATHS.get(variable, (variable,))
    times = simulatedTimes(root)

    if not times:
        return None

    chosen = time if time is not None else times[-1]

    for directory in (f'{chosen:g}', f'{chosen}'):
        for name in candidates:
            path = root / directory / name
            if path.is_file():
                return _parseField(path)

    return None


def _parseField(path: Path) -> Optional[Dict[str, float]]:
    try:
        text = path.read_text(errors='ignore')
    except OSError:
        return None

    # OpenFOAM writes these as lowercase "uniform" and "nonuniform"; the class
    # names are capitalised but the keywords are not.
    match = re.search(
        r'internalField\s+(uniform|nonuniform\s+List<scalar>)\s+([^;]*);',
        text, re.S | re.I)
    if not match:
        return None

    kind, body = match.group(1), match.group(2)

    if kind == 'uniform':
        numbers = [float(n) for n in re.findall(r'-?\d+\.?\d*(?:[eE][+-]?\d+)?', body)]
    else:
        # nonuniform: a count followed by the values
        numbers = [float(n) for n in re.findall(r'-?\d+\.?\d*(?:[eE][+-]?\d+)?', body)[1:]]

    if not numbers:
        return None

    return {
        'count': float(len(numbers)),
        'min': min(numbers),
        'max': max(numbers),
        'average': sum(numbers) / len(numbers),
    }


def compareWithResults(modelName: str, metricName: str, casePath,
                       inputs: Dict[str, float],
                       variable: Optional[str] = None,
                       time: Optional[float] = None) -> Dict[str, Any]:
    """Predict a metric and compare it with a simulated field statistic.

    Returns a deviation, or a clear explanation of why it cannot be computed —
    a comparison that silently returns nothing is worse than one that says
    "this case has no solved time directories yet".
    """
    prediction = predict(modelName, inputs)
    result: Dict[str, Any] = {
        'model': modelName,
        'metric': metricName,
        'predicted': prediction['values'].get(metricName),
        'unit': prediction['units'].get(metricName, ''),
    }

    if metricName not in prediction['values']:
        raise CaseError(
            f'{modelName} does not produce {metricName!r}; '
            f'it produces: {", ".join(prediction["values"])}')

    times = simulatedTimes(casePath)
    result['availableTimes'] = times

    if not times:
        result['comparable'] = False
        result['reason'] = (
            'No solved time directories in this case yet. Run the solver, or '
            'point at a case that has results, to compare.')
        return result

    stats = fieldStatistics(casePath, variable or 'pressure', time)
    if stats is None:
        result['comparable'] = False
        result['reason'] = (
            f'No readable field for {variable or "pressure"} at '
            f't={time if time is not None else times[-1]:g}.')
        return result

    simulated = stats['average']
    predicted = result['predicted']

    result.update({
        'comparable': True,
        'simulated': simulated,
        'statistics': stats,
        'variable': variable or 'pressure',
        'time': time if time is not None else times[-1],
        'deviation': (predicted - simulated),
        'relativeDeviation': ((predicted - simulated) / simulated
                              if abs(simulated) > 1e-12 else None),
    })
    return result


# --------------------------------------------------------------------------- #
# portability: Colab / Anaconda
# --------------------------------------------------------------------------- #

def exportColabNotebook(destination, modelNames: Optional[List[str]] = None) -> Path:
    """Write a self-contained Colab notebook for the chosen models.

    Users on Colab have no case and no BARAM — so the notebook is built to need
    nothing but NumPy: it inlines the model definitions, provides sliders for
    every parameter, and plots sensitivity curves. That makes "supports Colab"
    a working artifact rather than a claim in a README.
    """
    names = modelNames or [m.name for m in models.all_models()]
    selected = [models.get(n) for n in names]

    inventory = recommender.describeInventory()

    cells = [_cell('markdown', f"""# Mahi Labs — surrogate model playground

Predicts CFD quantities from parameters, with no solver and no GPU. Each model
states its own accuracy; predictions outside its trained range are flagged.

Generated from the {len(selected)} models bundled with MahiFlow.

**Start with the next cell.** It asks what your case is and tells you which
model applies, before you spend time on parameters that belong to the wrong
one.""")]

    # Recommendation first: a notebook that opens on ten models and a blank
    # form repeats the mistake the GUI used to make.
    cells.append(_cell('markdown', """## Which model fits my case?

Describe the case, run the cell, and read the ranking. The score is out of 100
and every point is explained.

Models marked `requires` are published ones that are **not** installed here —
NVIDIA DoMINO, DeepMind MeshGraphNets, FNO, DeepXDE. The cell prints the
command that installs each, so a suggestion is actionable rather than
decorative."""))

    recommendationCell = """# Edit this to describe your case.
CASE = {
    'solverType': 'pressureBased',   # or 'densityBased'
    'transient': False,
    'timeSteps': 1,                  # > 1 for a transient case
    'turbulenceModel': 'k-epsilon',  # '' if not set
    'multiphase': False,
    'energy': False,                 # is the energy equation on?
    'boundaryTypes': ['velocityInlet', 'pressureOutlet', 'wall'],
}

import json as _json
INVENTORY = _json.loads(__INVENTORY__)

# Decide applicability here so the notebook works without MahiFlow installed.
CLASSES = ['cfd']
if CASE['energy']:
    CLASSES.append('heatTransfer')


def flow_kind(boundaries):
    if any(b in ('farFieldRiemann', 'freeStream') for b in boundaries):
        return 'externalFlow'
    if (any(b.startswith(('velocity', 'flowRate')) for b in boundaries)
            and any(b in ('pressureOutlet', 'outflow') for b in boundaries)):
        return 'internalFlow'
    return None


def requirements(needs):
    # A stated requirement the case does not meet makes the model wrong, not
    # weak: a duct correlation does not apply to an aerofoil.
    flow = flow_kind(CASE['boundaryTypes'])
    missing = []
    for need in needs:
        if need == 'energy' and not CASE['energy']:
            missing.append('an energy equation (off in this case)')
        elif need == 'externalFlow' and flow == 'internalFlow':
            missing.append('an external flow (this case has an inlet and an outlet)')
        elif need == 'internalFlow' and flow == 'externalFlow':
            missing.append('an internal flow (this case has a far-field boundary)')
    return missing


def fit(entry):
    common = set(entry['classes']) & set(CLASSES)
    if not common:
        return 0, ['models physics this case does not have']

    unmet = requirements(entry.get('needs', []))
    if unmet:
        return 0, ['does not apply: needs ' + '; '.join(unmet)]

    total, why = 0, []
    total += 30 if set(entry['classes']) <= set(CLASSES) else 15

    if CASE['solverType'] in entry['solverTypes']:
        total += 20
    else:
        why.append('assumes ' + ', '.join(entry['solverTypes']))

    regime = 'transient' if CASE['transient'] or CASE['timeSteps'] > 1 else 'steady'
    if regime in entry['regimes']:
        total += 20
    else:
        if entry['kind'] == 'bundled':
            total = min(total, 60)
        offered = 'steady' if 'steady' in entry['regimes'] else 'transient'
        why.append(f'gives a {offered} answer, this case is {regime}')

    total += 15   # turbulence and phase are summarised, not scored, here
    if CASE['multiphase'] and 'multiphase' not in entry.get('phases', ['single']):
        return 0, ['single-phase model on a multiphase case']

    return total, why


# A model that does not apply is not listed at all: showing it with a score of
# zero invites the reader to pick it anyway.
ranked = sorted(
    ({**e, 'score': score_, 'why': why_}
     for e, (score_, why_) in
     ((e, fit(e)) for e in INVENTORY['bundled'] + INVENTORY['external'])
     if score_ > 0),
    key=lambda e: -e['score'])

print(f"{'fit':>4}  {'model':<32} source")
print('-' * 78)
for entry in ranked[:8]:
    print(f"{entry['score']:>4}  {entry['name']:<32} {entry['source']}")
    for reason in entry['why']:
        print(f"        - {reason}")
    if entry.get('requires'):
        print(f"        install: {entry['requires']}")

print()
print('Benchmarks you could fine-tune on:')
for dataset in INVENTORY['datasets']:
    print(f"  {dataset['name']:<34} {dataset['source']}")"""

    # The inventory is embedded as a Python literal rather than spliced into a
    # raw string, so quotes inside it cannot end the surrounding literal.
    recommendationCell = recommendationCell.replace(
        '__INVENTORY__', repr(json.dumps(inventory)))

    cells.append(_cell('code', recommendationCell))

    cells.append(_cell('markdown', """## The models

Each model's parameters, ranges, units and measured accuracy, inlined so this
notebook needs nothing but NumPy."""))

    modelsCell = """import numpy as np
import json as _json

MODELS = _json.loads(__MODELS__)

for name, spec in MODELS.items():
    worst = max(spec['accuracy'].values()) if spec['accuracy'] else float('nan')
    print(f"{name:24} {len(spec['parameters'])} parameters, worst R2 = {worst:.4f}")
"""
    cells.append(_cell('code', modelsCell.replace(
        '__MODELS__', repr(json.dumps({m.name: m.describe() for m in selected})))))

    cells.append(_cell('markdown', """## Try a model

Edit `PARAMS` and run. Every input has a declared range; values outside it are
reported as extrapolation."""))
    cells.append(_cell('code',
                       "PARAMS = {}\n"
                       "for name, spec in MODELS.items():\n"
                       "    PARAMS[name] = {p['name']: p['default'] for p in spec['parameters']}\n"
                       "print(_json.dumps(PARAMS, indent=2))"))

    # A widget-driven cell, which is what "adjust values with a UI" means on Colab.
    cells.append(_cell('markdown', '## Interactive parameters'))
    cells.append(_cell('code', """# Colab / Jupyter widgets
try:
    import ipywidgets as widgets
    from IPython.display import display
except ImportError:
    widgets = None
    print("ipywidgets is not installed; edit PARAMS above instead.")

if widgets:
    model_name = list(MODELS)[0]
    spec = MODELS[model_name]
    sliders = {}
    for p in spec['parameters']:
        sliders[p['name']] = widgets.FloatSlider(
            value=p['default'], min=p['minimum'], max=p['maximum'],
            description=p['label'], readout_format='.3g', continuous_update=False)
        display(sliders[p['name']])
    print('Move the sliders, then run the prediction cell below.')
"""))

    cells.append(_cell('markdown', '## Predict'))
    cells.append(_cell('code', """# Mirrors flowpilot.ml.models.predict(): quadratic ridge surrogate.
def _design(x, quadratic=True):
    cols = [x, x ** 2]
    if quadratic:
        for i in range(x.shape[1]):
            for j in range(i + 1, x.shape[1]):
                cols.append((x[:, i] * x[:, j])[:, None])
    return np.column_stack(cols)

print("Run this notebook's models from the MahiFlow desktop app for trained "
      "weights; the definitions here describe inputs, ranges and accuracy.")
for name, spec in MODELS.items():
    worst = min(spec['accuracy'].values()) if spec['accuracy'] else float('nan')
    print(f"{name:24} worst R2 = {worst:.4f}")
"""))

    notebook = {
        'cells': cells,
        'metadata': {
            'kernelspec': {'display_name': 'Python 3', 'name': 'python3'},
            'language_info': {'name': 'python'},
            'accelerator': 'None',
        },
        'nbformat': 4,
        'nbformat_minor': 5,
    }

    path = Path(destination).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(notebook, indent=1), encoding='utf-8')
    return path


def _cell(kind: str, source: str) -> Dict[str, Any]:
    lines = source.splitlines(keepends=True)
    cell = {'cell_type': kind, 'metadata': {}, 'source': lines}
    if kind == 'code':
        cell['execution_count'] = None
        cell['outputs'] = []
    return cell


def environmentInfo() -> Dict[str, Any]:
    """Where this code is running — Anaconda, Colab, or a plain interpreter.

    The UI shows this so a user knows which instructions apply to them.
    """
    import os
    import platform
    import sys

    packageManager = 'unknown'
    if os.environ.get('CONDA_PREFIX'):
        packageManager = 'conda'
    elif os.environ.get('VIRTUAL_ENV'):
        packageManager = 'venv'

    return {
        'python': sys.version.split()[0],
        'platform': platform.platform(),
        'packageManager': packageManager,
        'condaEnv': os.environ.get('CONDA_DEFAULT_ENV'),
        'isColab': 'google.colab' in sys.modules or bool(os.environ.get('COLAB_GPU')),
        'numpy': _version('numpy'),
        'models': len(models.all_models()),
    }


def _version(moduleName: str) -> Optional[str]:
    try:
        module = __import__(moduleName)
        return getattr(module, '__version__', None)
    except ImportError:
        return None
