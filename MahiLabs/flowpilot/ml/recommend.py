#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Which model should I use?

Throwing ten models at a user and letting them guess is not a feature. This
module reads the case that is open — solver type, flow regime, turbulence model,
number of time steps, physics involved — and answers three questions:

1. **Which models apply to this case at all?** Anything that needs a quantity
   the case does not have is out; anything that assumes steady RANS should say
   so when the case is a transient LES run.
2. **How well does each fit?** A score in 0-100 from how completely the case
   matches what the model was built for, reported with the reasons behind it,
   not just a number.
3. **What should I type in?** The parameter values taken from the case itself,
   so "use these values" is one click instead of ten.

The scoring is deliberately transparent: every contribution to the score is
listed in ``reasons`` as ``(text, delta)``. A ranking nobody can interrogate is
worse than no ranking.

This module is also the inventory of models that exist elsewhere — NVIDIA
PhysicsNeMo's DoMINO and GeoTransolver, DeepMind's MeshGraphNet, DeepXGeo
neural operators — which are listed with the conditions under which they apply
and what it would take to run them here. They are *not* bundled: they are deep
models needing GPUs and gigabytes of checkpoints, and claiming otherwise would
be a lie in a dropdown. ``requires`` on each external entry says exactly what
has to be installed.
"""

from typing import Any, Dict, List, Optional, Sequence, Tuple

from flowpilot.ml import models as mlModels


# --------------------------------------------------------------------------- #
# what a case looks like, in the terms the scoring uses
# --------------------------------------------------------------------------- #

#: Physics a case can involve. These map onto the categories the inventory uses.
CLASSES = ('cfd', 'heatTransfer', 'fea', 'fsi', 'acoustics')

#: Solver families, coarse enough to compare against a model's ``solverTypes``.
SOLVER_KINDS = ('pressureBased', 'densityBased', 'multiphase', 'solidMechanics',
                'unknown')


def _asFloat(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _asInt(value, default=0):
    value = _asFloat(value)
    return int(value) if value is not None else default


class CaseProfile:
    """The facts about an open case that decide which models apply.

    Built from a ``CaseSession`` (the same object the HTTP API and MCP server
    use) so recommendations are identical whichever front end asks. Every
    attribute has a safe default, so an incomplete case still produces a
    profile — with ``missing`` saying what was not found, rather than an
    exception.
    """

    def __init__(self):
        self.solverType: str = 'pressureBased'
        self.transient: bool = False
        self.timeSteps: int = 0
        self.turbulenceModel: str = ''
        self.flowType: str = 'incompressible'
        self.multiphase: bool = False
        self.phases: List[str] = []
        self.energy: bool = False
        self.radiation: bool = False
        self.hasSolidRegion: bool = False
        self.boundaryTypes: List[str] = []
        self.reynolds: Optional[float] = None
        self.velocity: Optional[float] = None
        self.density: Optional[float] = None
        self.viscosity: Optional[float] = None
        self.missing: List[str] = []

    # -- derived --------------------------------------------------------- #

    @property
    def solverKind(self) -> str:
        if self.multiphase:
            return 'multiphase'
        if self.hasSolidRegion:
            return 'solidMechanics'
        if self.solverType in ('pressureBased', 'densityBased'):
            return self.solverType
        return 'unknown'

    @property
    def classes(self) -> List[str]:
        found = ['cfd']
        if self.energy or self.radiation:
            found.append('heatTransfer')
        if self.hasSolidRegion:
            found.append('fea')
        if self.hasSolidRegion and (self.energy or self.radiation):
            # A solid that also conducts heat while the fluid flows past it is
            # the conjugate case; FSI needs a moving wall, checked separately.
            found.append('fsi')
        return found

    @property
    def isTransient(self) -> bool:
        return self.transient or self.timeSteps > 1

    def asDict(self) -> Dict[str, Any]:
        return {
            'solverType': self.solverType,
            'solverKind': self.solverKind,
            'transient': self.isTransient,
            'timeSteps': self.timeSteps,
            'turbulenceModel': self.turbulenceModel,
            'flowType': self.flowType,
            'multiphase': self.multiphase,
            'phases': self.phases,
            'energy': self.energy,
            'radiation': self.radiation,
            'hasSolidRegion': self.hasSolidRegion,
            'classes': self.classes,
            'boundaryTypes': self.boundaryTypes,
            'reynolds': self.reynolds,
            'missing': self.missing,
        }


def profileFromSession(session) -> CaseProfile:
    """Build a :class:`CaseProfile` from a CaseSession.

    Uses the application's own database classes rather than hand-written
    xpaths: those moved when the configuration schema changed, and duplicating
    them here would break silently the next time they move. A case that is only
    half set up still produces a profile, with ``missing`` recording what could
    not be read instead of raising.
    """
    profile = CaseProfile()

    # session.db raises CaseError when the case is not open, so a closed or
    # unopened session is handled the same way as a missing case.
    try:
        db = session.db
    except Exception:
        profile.missing.append('case')
        return profile

    profile.solverType = _solverType(db) or 'unknown'
    if profile.solverType == 'unknown':
        profile.missing.append('solverType')

    profile.flowType = _read(db, '/general/flowType') or profile.flowType
    profile.transient = str(_read(db, '/general/timeTransient')).lower() == 'true'
    profile.timeSteps = _asInt(_read(db, './/runConditions/numberOfIterations'), 0)
    if profile.timeSteps <= 0:
        profile.missing.append('timeSteps')

    profile.turbulenceModel = _turbulenceModel(db)
    if profile.turbulenceModel.lower() in ('', 'inviscid', 'laminar'):
        profile.missing.append('turbulenceModel')

    profile.multiphase = _isOn(db, 'multiphase')
    profile.energy = _isOn(db, 'energy')
    profile.radiation = _isOn(db, 'radiation')

    profile.hasSolidRegion = _hasSolidRegion(db)
    profile.boundaryTypes = _boundaryTypes(db)
    _physicalProperties(profile, db)

    return profile


def _read(db, path: str) -> Optional[str]:
    """Read one configuration value, or None when the case does not have it."""
    try:
        value = db.getValue(path)
    except Exception:
        return None
    return value if isinstance(value, str) and value else None


def _solverType(db) -> Optional[str]:
    try:
        from mahiflow.coredb.general_db import GeneralDB
        return GeneralDB.getSolverType().value
    except Exception:
        return _read(db, '/general/solverType')


def _turbulenceModel(db) -> str:
    """The turbulence model in use, as its configuration value ('k-epsilon')."""
    try:
        from mahiflow.coredb.turbulence_model_db import TurbulenceModelsDB
        model = TurbulenceModelsDB.getModel()
        return getattr(model, 'value', str(model))
    except Exception:
        return _read(db, '/models/turbulenceModels/model') or ''


def _isOn(db, model: str) -> bool:
    try:
        from mahiflow.coredb.models_db import ModelsDB
        if model == 'multiphase':
            return ModelsDB.isMultiphaseModelOn()
        if model == 'energy':
            return ModelsDB.isEnergyModelOn()
        if model == 'radiation':
            return ModelsDB.isRadiationModelOn()
    except Exception:
        pass

    # Fall back to the raw value: 'on' / anything-not-'off' means it is active.
    value = _read(db, f'/models/{model}Models')
    if value is None:
        value = _read(db, f'/models/{model}Models/model')
    return bool(value) and value.lower() not in ('off', 'none', 'false')


def _regions(db) -> list:
    try:
        return db.getElement('/regions').findall('region')
    except Exception:
        return []


def _hasSolidRegion(db) -> bool:
    from mahiflow.coredb.libdb import nsmap
    for region in _regions(db):
        name = region.find('name', namespaces=nsmap)
        if name is not None and name.text and 'solid' in name.text.lower():
            return True
    return False


def _boundaryTypes(db) -> List[str]:
    from mahiflow.coredb.libdb import nsmap
    types = set()
    for region in _regions(db):
        for bc in region.iterfind('boundaryConditions/boundaryCondition',
                                  namespaces=nsmap):
            physical = bc.find('physicalType', namespaces=nsmap)
            if physical is not None and physical.text:
                types.add(physical.text)
    return sorted(types)


def _physicalProperties(profile: CaseProfile, db) -> None:
    """Density and viscosity from the first material, when they are constant."""
    try:
        material = db.getElement('/materials/material')
    except Exception:
        return

    def read(*path):
        try:
            return float(db.getValue('/materials/material/' + path[0]))
        except Exception:
            return None

    density = read('density/constant')
    if density:
        profile.density = density
    viscosity = read('transport/viscosity')
    if viscosity:
        profile.viscosity = viscosity


# --------------------------------------------------------------------------- #
# the inventory
# --------------------------------------------------------------------------- #
#
# Each entry says what it is, where it comes from, what a case needs to have for
# it to apply, and — for models that are not bundled — what installing it takes.
# ``kind`` is 'bundled' (runs here, now, with NumPy), 'external' (a real
# published model that has to be installed), or 'dataset' (training data, not a
# model: listed because the user asked for it and because it is what you would
# fine-tune on).

INVENTORY: List[Dict[str, Any]] = [
    # -- bundled ---------------------------------------------------------- #
    {
        'name': 'pipe-pressure-drop',
        'kind': 'bundled',
        'classes': ['cfd'], 'solverTypes': ['pressureBased', 'densityBased'],
        'regimes': ['steady'], 'turbulence': ['any'],
        'phases': ['single'], 'needs': ['internalFlow'],
        'source': 'Mahi Labs (bundled)',
        'description': 'Pressure drop, Reynolds number and friction factor for '
                       'internal pipe flow; reproduces Darcy-Weisbach.',
    },
    {
        'name': 'pipe-flow-rate',
        'kind': 'bundled',
        'classes': ['cfd'], 'solverTypes': ['pressureBased', 'densityBased'],
        'regimes': ['steady'], 'turbulence': ['any'],
        'phases': ['single'], 'needs': ['internalFlow'],
        'source': 'Mahi Labs (bundled)',
        'description': 'Flow rate through a pipe from a known pressure drop.',
    },
    {
        'name': 'pipe-nusselt',
        'kind': 'bundled',
        'classes': ['cfd', 'heatTransfer'], 'solverTypes': ['pressureBased'],
        'regimes': ['steady'], 'turbulence': ['any'],
        'phases': ['single'], 'needs': ['energy', 'internalFlow'],
        'source': 'Mahi Labs (bundled)',
        'description': 'Nusselt number and heat-transfer coefficient for pipe '
                       'flow; reproduces Dittus-Boelter.',
    },
    {
        'name': 'flat-plate-convection',
        'kind': 'bundled',
        'classes': ['cfd', 'heatTransfer'], 'solverTypes': ['pressureBased'],
        'regimes': ['steady'], 'turbulence': ['any'],
        'phases': ['single'], 'needs': ['energy'],
        'source': 'Mahi Labs (bundled)',
        'description': 'Convection over a flat plate; reproduces Churchill-Chu.',
    },
    {
        'name': 'duct-friction',
        'kind': 'bundled',
        'classes': ['cfd'], 'solverTypes': ['pressureBased', 'densityBased'],
        'regimes': ['steady'], 'turbulence': ['any'],
        'phases': ['single'], 'needs': ['internalFlow'],
        'source': 'Mahi Labs (bundled)',
        'description': 'Duct friction factor and head loss; reproduces Swamee-Jain.',
    },
    {
        'name': 'airfoil-lift',
        'kind': 'bundled',
        'classes': ['cfd'], 'solverTypes': ['pressureBased', 'densityBased'],
        'regimes': ['steady'], 'turbulence': ['rans', 'les', 'any'],
        'phases': ['single'], 'needs': ['externalFlow'],
        'source': 'Mahi Labs (bundled)',
        'description': 'Lift and drag of a finite wing; thin-airfoil theory with '
                       'a finite-aspect-ratio correction.',
    },
    {
        'name': 'heat-sink',
        'kind': 'bundled',
        'classes': ['cfd', 'heatTransfer'], 'solverTypes': ['pressureBased'],
        'regimes': ['steady'], 'turbulence': ['any'],
        'phases': ['single'], 'needs': ['energy'],
        'source': 'Mahi Labs (bundled)',
        'description': 'Fin thermal resistance and the convection coefficient '
                       'that drives it.',
    },
    {
        'name': 'cavity-flow',
        'kind': 'bundled',
        'classes': ['cfd'], 'solverTypes': ['pressureBased'],
        'regimes': ['steady'], 'turbulence': ['laminar', 'rans', 'any'],
        'phases': ['single'], 'needs': ['internalFlow'],
        'source': 'Mahi Labs (bundled)',
        'description': 'Lid-driven cavity: vortex strength, depth and wall shear.',
    },
    {
        'name': 'pump-power',
        'kind': 'bundled',
        'classes': ['cfd'], 'solverTypes': ['pressureBased', 'densityBased'],
        'regimes': ['steady'], 'turbulence': ['any'],
        'phases': ['single', 'multiphase'], 'needs': [],
        'source': 'Mahi Labs (bundled)',
        'description': 'Shaft and hydraulic power at a pump duty point, with '
                       'specific speed.',
    },
    {
        'name': 'boundary-layer',
        'kind': 'bundled',
        'classes': ['cfd'], 'solverTypes': ['pressureBased', 'densityBased'],
        'regimes': ['steady'],
        'turbulence': ['rans', 'les', 'dns', 'any'],
        'phases': ['single'], 'needs': ['externalFlow'],
        'source': 'Mahi Labs (bundled)',
        'description': 'Turbulent boundary-layer thickness, displacement '
                       'thickness and skin friction.',
    },
]

# -- models that exist elsewhere ------------------------------------------- #
#
# These are real, published, and downloadable. None of them is bundled: they
# need PyTorch (and usually a GPU) plus a checkpoint measured in gigabytes. The
# point of listing them is that a user can see what is available for their case
# and what it takes to use it, instead of being told a general-purpose model
# "supports CFD".

EXTERNAL: List[Dict[str, Any]] = [
    {
        'name': 'nvidia-domino',
        'kind': 'external',
        'displayName': 'NVIDIA DoMINO (automotive aerodynamics)',
        'classes': ['cfd'], 'solverTypes': ['pressureBased'],
        'regimes': ['steady'], 'turbulence': ['rans'],
        'phases': ['single'], 'needs': ['externalFlow', 'geometry'],
        'source': 'NVIDIA PhysicsNeMo / NGC',
        'url': 'https://github.com/NVIDIA/physicsnemo',
        'requires': 'pip install nvidia-physicsnemo torch',
        'hardware': 'GPU recommended (checkpoint is large)',
        'description': 'Decomposable multi-scale neural operator that predicts '
                       'surface pressure, wall shear stress and volume velocity '
                       'from a vehicle STL. Trained on DrivAerML.',
        'why': 'Predicts whole surface and volume fields from geometry, not a '
               'single number — the strongest fit for external aero.',
    },
    {
        'name': 'nvidia-geotransolver',
        'kind': 'external',
        'displayName': 'NVIDIA GeoTransolver',
        'classes': ['cfd'], 'solverTypes': ['pressureBased'],
        'regimes': ['steady'], 'turbulence': ['rans'],
        'phases': ['single'], 'needs': ['externalFlow', 'geometry'],
        'source': 'NVIDIA PhysicsNeMo / Hugging Face',
        'url': 'https://huggingface.co/nvidia',
        'requires': 'pip install nvidia-physicsnemo torch',
        'hardware': 'GPU recommended',
        'description': 'Transformer surrogate on point clouds; geometry-aware '
                       'attention. Published checkpoints on Hugging Face.',
        'why': 'Good when the geometry changes between runs, which is when a '
               'correlation-based estimate stops being valid.',
    },
    {
        'name': 'nvidia-meshgraphnet',
        'kind': 'external',
        'displayName': 'NVIDIA X-MeshGraphNet',
        'classes': ['cfd', 'fea'], 'solverTypes': ['pressureBased', 'solidMechanics'],
        'regimes': ['transient'], 'turbulence': ['any'],
        'phases': ['single', 'multiphase'], 'needs': ['mesh'],
        'source': 'NVIDIA PhysicsNeMo / DeepMind MeshGraphNets',
        'url': 'https://github.com/NVIDIA/physicsnemo',
        'requires': 'pip install nvidia-physicsnemo torch',
        'hardware': 'GPU',
        'description': 'Graph network on the simulation mesh; predicts the next '
                       'state of a transient from the current one.',
        'why': 'The right family for transient cases: it steps a mesh forward '
               'instead of relating inputs to a steady answer.',
    },
    {
        'name': 'deepmind-meshgraphnet',
        'kind': 'external',
        'displayName': 'DeepMind MeshGraphNets',
        'classes': ['cfd', 'fea', 'fsi'], 'solverTypes': ['pressureBased', 'solidMechanics'],
        'regimes': ['transient'], 'turbulence': ['any'], 'phases': ['single'],
        'needs': ['mesh'],
        'phases': ['single'], 'needs': ['mesh'],
        'source': 'Google DeepMind',
        'url': 'https://github.com/deepmind/deepmind-research/tree/master/meshgraphnets',
        'requires': 'pip install tensorflow (reference) or torch (reimplementation)',
        'hardware': 'GPU',
        'description': 'The original learned mesh simulator: cylinder flow, plate '
                       'and flag FSI, deforming solids.',
        'why': 'Best documented choice for fluid-structure interaction and '
               'deforming solids; the flag/plate datasets are FSI benchmarks.',
    },
    {
        'name': 'fno',
        'kind': 'external',
        'displayName': 'Fourier Neural Operator (FNO / SFNO / UNO)',
        'classes': ['cfd', 'heatTransfer'],
        'solverTypes': ['pressureBased'], 'regimes': ['steady', 'transient'],
        'turbulence': ['any'], 'phases': ['single'], 'needs': [], 'phases': ['single'], 'needs': ['regularGrid'],
        'source': 'NeuralOperator (Caltech / NVIDIA)',
        'url': 'https://github.com/NeuralOperator/neuraloperator',
        'requires': 'pip install neuraloperator torch',
        'hardware': 'GPU for training; inference runs on CPU',
        'description': 'Learns the solution operator of a PDE on a regular grid; '
                       'checkpoints exist for Darcy flow, Navier-Stokes and '
                       'weather.',
        'why': 'Efficient when your case is on a structured mesh, and the one '
               'neural-operator family with a pip install and published weights.',
    },
    {
        'name': 'deeplx-pinns',
        'kind': 'external',
        'displayName': 'Physics-informed neural networks (DeepXDE / PhysicsNeMo Sym)',
        'classes': ['cfd', 'heatTransfer', 'fea'],
        'solverTypes': ['pressureBased', 'densityBased'], 'regimes': ['steady', 'transient'],
        'turbulence': ['any'], 'phases': ['single'], 'needs': [],
        'source': 'DeepXDE / NVIDIA PhysicsNeMo-Sym',
        'url': 'https://github.com/lululxvi/deepxde',
        'requires': 'pip install deepxde',
        'hardware': 'CPU is enough for small problems',
        'description': 'Solves the PDE directly by penalising residuals; no '
                       'training data needed.',
        'why': 'Applies where no data exists — a new geometry, an unusual '
               'boundary condition. Slower than a surrogate but valid without a '
               'dataset.',
    },
]

# -- datasets --------------------------------------------------------------- #
#
# Not models. Listed because they are what a surrogate would be trained or
# fine-tuned on, and because "which benchmark covers my case?" is the question
# that comes right after "which model?".

DATASETS: List[Dict[str, Any]] = [
    {
        'name': 'AirfRANS',
        'kind': 'dataset',
        'classes': ['cfd'], 'solverTypes': ['pressureBased'],
        'regimes': ['steady'], 'turbulence': ['rans'], 'phases': ['single'],
        'needs': ['externalFlow', 'geometry'],
        'source': 'Sorbonne Université / Extrality (NeurIPS 2022)',
        'url': 'https://huggingface.co/datasets/OneScience-Group/airfrans',
        'size': '1,000 2-D NACA airfoil RANS cases, 15 GB',
        'description': 'Full velocity, pressure and turbulent-viscosity fields '
                       'with force coefficients. Re = 2e6 to 6e6, AoA -5 to 15.',
    },
    {
        'name': 'DrivAerML',
        'kind': 'dataset',
        'classes': ['cfd'], 'solverTypes': ['pressureBased'],
        'regimes': ['steady'], 'turbulence': ['rans'], 'phases': ['single'],
        'needs': ['externalFlow', 'geometry'],
        'source': 'NVIDIA / OpenFOAM automotive benchmark',
        'url': 'https://huggingface.co/datasets/neashton/drivaerml',
        'size': '484 DrivAer car cases, surface and volume fields',
        'description': 'The dataset behind the DoMINO and Transolver '
                       'checkpoints; the standard automotive aero benchmark.',
    },
    {
        'name': 'DeepMind cylinder flow / plate / flag',
        'kind': 'dataset',
        'classes': ['cfd', 'fea', 'fsi'], 'solverTypes': ['pressureBased', 'solidMechanics'],
        'regimes': ['transient'], 'turbulence': ['any'], 'phases': ['single'],
        'needs': ['mesh'],
        'source': 'Google DeepMind',
        'url': 'https://github.com/deepmind/deepmind-research/tree/master/meshgraphnets',
        'size': '2-D mesh trajectories, TFRecord',
        'description': 'Vortex shedding, transient plate and FSI flag. The '
                       'standard test for learned mesh dynamics.',
    },
    {
        'name': 'CFDBench',
        'kind': 'dataset',
        'classes': ['cfd'], 'solverTypes': ['pressureBased'],
        'regimes': ['transient'], 'turbulence': ['laminar'], 'phases': ['single'],
        'needs': [],
        'source': 'Tsinghua University',
        'url': 'https://github.com/laihaoran/CFDBench',
        'size': '739 cases, 301,671 frames (ANSYS Fluent)',
        'description': 'Lid-driven cavity, tube flow, dam break and cylinder '
                       'flow, varying boundary conditions, properties and geometry.',
    },
    {
        'name': 'PDEBench',
        'kind': 'dataset',
        'classes': ['cfd', 'heatTransfer'],
        'solverTypes': ['pressureBased'], 'regimes': ['steady', 'transient'],
        'turbulence': ['any'], 'phases': ['single'], 'needs': [],
        'source': 'PDEBench consortium (NeurIPS 2024)',
        'url': 'https://github.com/pdebench/PDEBench',
        'size': '15+ PDE systems with baseline models',
        'description': 'Standardised benchmark for scientific ML, including '
                       'incompressible Navier-Stokes and diffusion-reaction.',
    },
]


# --------------------------------------------------------------------------- #
# scoring
# --------------------------------------------------------------------------- #

#: Weight of each criterion. Fit is a judgement, so the weights are stated here
#: rather than buried in the code, and each one is explained in the reasons.
REQUIRED_KEYS = ('name', 'kind', 'classes', 'solverTypes', 'regimes',
                 'turbulence', 'phases', 'source')

WEIGHTS = {
    'class': 30,          # does it model the physics this case has
    'solver': 20,         # does it assume the solver family in use
    'regime': 20,         # steady vs transient
    'turbulence': 10,     # RANS vs LES/DNS assumptions
    'phase': 10,          # single vs multiphase
    'requirements': 10,   # data the model needs (geometry, mesh, energy...)
}


def _classMatch(modelClasses: Sequence[str], caseClasses: Sequence[str]) -> Tuple[float, str]:
    common = set(modelClasses) & set(caseClasses)
    if not common:
        return 0.0, 'models physics this case does not have'
    if set(modelClasses) <= set(caseClasses):
        return 1.0, f'covers all case physics ({", ".join(sorted(common))})'
    # The model covers every class the case has, but also does physics the case
    # does not contain. Saying "covers cfd, not " left the sentence hanging
    # whenever the case happened to be a subset, so word the two cases apart.
    missing = sorted(set(caseClasses) - set(modelClasses))
    if not missing:
        extra = ', '.join(sorted(set(modelClasses) - set(caseClasses)))
        return 0.5, f'covers {", ".join(sorted(common))}, and also {extra}'
    return 0.5, f'covers {", ".join(sorted(common))}, not {", ".join(missing)}'


def _solverMatch(modelSolvers: Sequence[str], caseSolver: str) -> Tuple[float, str]:
    if caseSolver == 'unknown':
        return 0.5, 'solver type not known for this case'
    if caseSolver in modelSolvers:
        return 1.0, f'built for {caseSolver}'
    return 0.0, f'assumes {", ".join(modelSolvers)}, case is {caseSolver}'


def _regimeMatch(modelRegimes: Sequence[str], profile: CaseProfile) -> Tuple[float, str]:
    caseRegime = 'transient' if profile.isTransient else 'steady'
    if caseRegime in modelRegimes:
        return 1.0, f'{caseRegime} case'
    return 0.2, (f'{caseRegime} case, but the model gives a {", ".join(modelRegimes)} '
                 'answer only — it cannot follow the solution in time')


def _turbulenceMatch(modelTurbulence: Sequence[str], profile: CaseProfile) -> Tuple[float, str]:
    if 'any' in modelTurbulence:
        return 1.0, 'no turbulence-model assumption'
    model = (profile.turbulenceModel or '').lower()
    if not model:
        return 0.5, 'turbulence model not set in the case'
    if any(t in model for t in modelTurbulence):
        return 1.0, f'{profile.turbulenceModel} is inside its range'
    return 0.5, f'trained around {", ".join(modelTurbulence)}, case uses {profile.turbulenceModel}'


def _phaseMatch(modelPhases: Sequence[str], profile: CaseProfile) -> Tuple[float, str]:
    casePhase = 'multiphase' if profile.multiphase else 'single'
    if casePhase in modelPhases or 'any' in modelPhases:
        return 1.0, 'phase assumption matches'
    if casePhase == 'multiphase':
        return 0.0, 'multiphase case, single-phase model'
    return 0.6, 'single-phase model used on a single-phase case'


def _requirementsMatch(needs: Sequence[str], profile: CaseProfile) -> Tuple[bool, str]:
    """Does the case have what the model needs?

    Returns (met, explanation). ``met=False`` means the model does not apply —
    an energy-equation model on a case with no energy equation, or a duct
    correlation on an aerofoil. Half-marks here hide exactly the mistakes a
    recommendation is supposed to prevent.
    """
    if not needs:
        return True, 'nothing beyond the case parameters'

    flow = _flowNeeds(profile)
    missing = []
    for need in needs:
        if need == 'energy' and not (profile.energy or profile.radiation):
            missing.append('an energy equation (off in this case)')
        elif need == 'externalFlow' and 'internalFlow' in flow:
            missing.append('an external flow (this case has an inlet and an outlet, '
                           'so it looks internal)')
        elif need == 'internalFlow' and 'externalFlow' in flow:
            missing.append('an internal flow (this case has a far-field boundary)')
        elif need == 'geometry' or need == 'mesh':
            pass        # every case has one; only the format differs
        elif need == 'regularGrid':
            pass        # the format is a training detail, not a case property
    if missing:
        return False, 'does not apply: needs ' + '; '.join(missing)
    return True, 'the case has what it needs'


def _flowNeeds(profile: CaseProfile) -> List[str]:
    """Guess internal vs external from the boundary types present."""
    hasInlet = any(t.startswith(('velocity', 'flowRate', 'pressureInlet', 'subsonicInlet'))
                   for t in profile.boundaryTypes)
    hasOutlet = any(t in ('pressureOutlet', 'outflow', 'flowRateOutlet',
                          'subsonicOutflow', 'openChannelOutlet')
                    for t in profile.boundaryTypes)
    hasFarField = any(t in ('farFieldRiemann', 'freeStream') for t in profile.boundaryTypes)
    if hasFarField:
        return ['externalFlow']
    if hasInlet and hasOutlet:
        return ['internalFlow']
    return []


def score(entry: Dict[str, Any], profile: CaseProfile) -> Dict[str, Any]:
    """Score one inventory entry against a case profile.

    Returns the score out of 100, a verdict word, and every contribution to it.
    """
    reasons: List[Tuple[str, int]] = []
    total = 0.0

    fraction, text = _classMatch(entry['classes'], profile.classes)
    points = round(fraction * WEIGHTS['class'])
    total += points
    reasons.append((text, points))

    fraction, text = _solverMatch(entry['solverTypes'], profile.solverKind)
    points = round(fraction * WEIGHTS['solver'])
    total += points
    reasons.append((text, points))

    fraction, text = _regimeMatch(entry['regimes'], profile)
    points = round(fraction * WEIGHTS['regime'])
    total += points
    reasons.append((text, points))

    fraction, text = _turbulenceMatch(entry['turbulence'], profile)
    points = round(fraction * WEIGHTS['turbulence'])
    total += points
    reasons.append((text, points))

    fraction, text = _phaseMatch(entry['phases'], profile)
    points = round(fraction * WEIGHTS['phase'])
    total += points
    reasons.append((text, points))

    met, text = _requirementsMatch(entry.get('needs', ()), profile)
    if not met:
        # A stated requirement that the case does not satisfy is not a weak
        # match, it is the wrong model. Say so and score it accordingly.
        return {
            'name': entry['name'],
            'kind': entry['kind'],
            'displayName': entry.get('displayName', entry['name']),
            'source': entry.get('source', ''),
            'score': 0,
            'verdict': 'notApplicable',
            'reasons': [(text, 0)],
            'description': entry.get('description', ''),
            'url': entry.get('url'),
            'requires': entry.get('requires'),
            'hardware': entry.get('hardware'),
            'why': entry.get('why'),
        }
    reasons.append((text, WEIGHTS['requirements']))
    total += WEIGHTS['requirements']

    if (entry['kind'] == 'bundled' and profile.isTransient
            and 'transient' not in entry['regimes']):
        # These models answer "what is the steady state?" — on a case with
        # thousands of time steps that is a useful end estimate and nothing
        # more. Do not let the other criteria push it to "excellent".
        total = min(total, 60)
        reasons.append(('steady-state answer only: use it as the final state, '
                        'not as a time history', 0))

    if total >= 85:
        verdict = 'excellent'
    elif total >= 65:
        verdict = 'good'
    elif total >= 40:
        verdict = 'partial'
    else:
        verdict = 'poor'

    return {
        'name': entry['name'],
        'kind': entry['kind'],
        'displayName': entry.get('displayName', entry['name']),
        'source': entry.get('source', ''),
        'score': int(total),
        'verdict': verdict,
        'reasons': reasons,
        'description': entry.get('description', ''),
        'url': entry.get('url'),
        'requires': entry.get('requires'),
        'hardware': entry.get('hardware'),
        'why': entry.get('why'),
    }


# --------------------------------------------------------------------------- #
# public API
# --------------------------------------------------------------------------- #

def recommend(profile: CaseProfile,
              includeExternal: bool = True,
              includeDatasets: bool = False,
              limit: Optional[int] = None) -> Dict[str, Any]:
    """Rank every applicable model against the case.

    Bundled models always appear. External models appear when asked for, and are
    marked ``available: False`` — they are suggestions for what to install, not
    something the application can run.
    """
    entries = list(INVENTORY)
    if includeExternal:
        entries += EXTERNAL
    if includeDatasets:
        entries += DATASETS

    results = []
    for entry in entries:
        result = score(entry, profile)
        result['available'] = entry['kind'] == 'bundled'
        if result['verdict'] != 'notApplicable':
            results.append(result)

    results.sort(key=lambda r: (-r['score'], r['name']))

    if limit:
        results = results[:limit]

    return {
        'profile': profile.asDict(),
        'recommendations': results,
        'counts': {
            'bundled': len(INVENTORY),
            'external': len(EXTERNAL),
            'datasets': len(DATASETS),
        },
        'notes': _notes(profile, results),
    }


def _notes(profile: CaseProfile, results: Sequence[Dict[str, Any]]) -> List[str]:
    """Plain statements about what the case does or does not have."""
    notes = []
    if profile.missing:
        notes.append('Could not read: ' + ', '.join(sorted(set(profile.missing)))
                     + '. The ranking is less certain without it.')
    if profile.isTransient and profile.timeSteps > 1:
        notes.append(f'This is a transient case with {profile.timeSteps} time steps. '
                     'The bundled models answer steady-state questions; for a '
                     'time-accurate prediction a mesh-based learned simulator is '
                     'the right family.')
    if profile.multiphase:
        notes.append('Multiphase case: only the pump model makes a multiphase '
                     'assumption, so treat the rest as single-phase estimates.')
    if not any(r['score'] >= 65 for r in results):
        notes.append('Nothing fits this case closely. That is information too: '
                     'the correlations here are for pipe and duct flows, plates '
                     'and aerofoils, and this case is none of those.')
    if any(r['kind'] == 'external' and r['score'] >= 65 for r in results):
        notes.append('The best fits here are external models that need PyTorch '
                     'and a checkpoint; they are listed with their install '
                     'command rather than bundled.')
    return notes


def validateInventory() -> List[str]:
    """Check the inventory against REQUIRED_KEYS.

    A missing key used to score as zero instead of failing, which made a typo
    look like a considered judgement. Returns a list of problems, empty when the
    inventory is sound; the tests assert it is empty.
    """
    problems = []
    for entries in (INVENTORY, EXTERNAL, DATASETS):
        for entry in entries:
            for key in REQUIRED_KEYS:
                if key not in entry:
                    problems.append(f"{entry.get('name', '?')}: missing {key}")
            for key in ('classes', 'solverTypes', 'regimes', 'turbulence', 'phases'):
                value = entry.get(key)
                if value is not None and not isinstance(value, (list, tuple)):
                    problems.append(f"{entry.get('name', '?')}: {key} is not a list")
            if entry.get('kind') == 'bundled' and entry.get('requires'):
                problems.append(f"{entry['name']}: a bundled model cannot require "
                                'an install')
    return problems


def describeInventory() -> Dict[str, Any]:
    """Everything on the shelf, whether or not it fits a case."""
    def summarise(entries):
        return [{
            'name': e['name'],
            'displayName': e.get('displayName', e['name']),
            'kind': e['kind'],
            'classes': e['classes'],
            'solverTypes': e['solverTypes'],
            'regimes': e['regimes'],
            'turbulence': e['turbulence'],
            'phases': e['phases'],
            'needs': e.get('needs', []),
            'source': e.get('source', ''),
            'url': e.get('url'),
            'requires': e.get('requires'),
            'description': e.get('description', ''),
        } for e in entries]

    return {
        'bundled': summarise(INVENTORY),
        'external': summarise(EXTERNAL),
        'datasets': summarise(DATASETS),
    }


def inputsForSession(modelName: str, session) -> Dict[str, Any]:
    """Seed a model's parameters from the case, with a note on each value.

    Returns ``{name: value}`` for parameters that could be filled in, plus
    ``unfilled`` listing the ones the case says nothing about.
    """
    profile = profileFromSession(session)
    model = mlModels.get(modelName)

    values: Dict[str, float] = {}
    sources: Dict[str, str] = {}

    try:
        settings = session.getSettings(['/materials/material/molecularWeight',
                                        '/general/operatingConditions'])
    except Exception:
        settings = {}

    for parameter in model.parameters:
        value, source = _seed(parameter.name, profile, settings)
        if value is not None:
            values[parameter.name] = parameter.clamp(value)
            sources[parameter.name] = source

    unfilled = [p.name for p in model.parameters if p.name not in values]
    return {'model': modelName, 'inputs': values, 'sources': sources,
            'unfilled': unfilled}


def _seed(name: str, profile: CaseProfile, settings) -> Tuple[Optional[float], str]:
    """A first guess for one parameter, and where it came from."""
    if name in ('velocity', 'lidVelocity') and profile.velocity:
        return profile.velocity, 'inlet velocity in the case'
    if name in ('density',) and profile.density:
        return profile.density, "material density in the case"
    if name in ('viscosity', 'dynamicViscosity') and profile.viscosity:
        return profile.viscosity, 'material viscosity in the case'
    if name == 'reynolds' and profile.reynolds:
        return profile.reynolds, 'computed from the case'
    return None, ''
