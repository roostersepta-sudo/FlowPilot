# Which model fits my case?

Ten models bundled, six published ones listed, five benchmarks. This document is
the map; the application answers the question for your actual case.

## The short version

- **Steady internal flow** (pipe, duct, channel) → the pipe and duct models.
- **Steady external flow** (aerofoil, wing, car) → `airfoil-lift`,
  `boundary-layer`. For a whole surface and volume field rather than a number,
  NVIDIA's DoMINO.
- **Transient anything** → a learned mesh simulator (MeshGraphNet, X-MeshGraphNet,
  Transolver). The bundled correlations answer "what is the steady state?" and
  nothing else.
- **Heat** → turn on the energy equation first, then `pipe-nusselt`,
  `flat-plate-convection`, `heat-sink`.
- **No data at all, new geometry** → a PINN (DeepXDE), which needs no training
  set.

## How a fit is scored

Every model declares what it assumes: physics classes, solver family, steady or
transient, turbulence range, single or multiphase, and what it needs from the
case (an energy equation, an external flow). The application reads the open
case, compares, and scores out of 100:

| Criterion | Weight | What a miss means |
|---|---|---|
| Physics class | 30 | the model solves something the case does not have |
| Solver family | 20 | pressure-based model on a density-based case |
| Steady / transient | 20 | a time history asked of a steady correlation |
| Turbulence range | 10 | RANS correlation on an LES case |
| Phase | 10 | single-phase model on a multiphase case |
| Requirements | 10 | no energy equation, wrong flow topology |

Two rules override the arithmetic:

- **A stated requirement the case does not meet is not a weak match, it is the
  wrong model.** A duct correlation scores 0 on an aerofoil case, not 40. A
  heat-transfer model on a case with no energy equation does not appear at all.
- **A bundled model on a transient case is capped at 60**, however well
  everything else matches, because it cannot follow the solution in time.

Every score carries its reasons as `(text, points)` pairs, and the UI shows
them. A ranking you cannot interrogate is worse than no ranking.

## Bundled (runs here, now, NumPy only)

| Model | Applies to | Requires |
|---|---|---|
| `pipe-pressure-drop` | steady internal single-phase | — |
| `pipe-flow-rate` | steady internal single-phase | — |
| `pipe-nusselt` | steady internal, with heat | energy equation |
| `flat-plate-convection` | flow over a plate, with heat | energy equation |
| `duct-friction` | steady internal, non-circular | — |
| `airfoil-lift` | steady external, lifting surface | external flow |
| `heat-sink` | fin array in a duct | energy equation |
| `cavity-flow` | lid-driven cavity (benchmark) | internal flow |
| `pump-power` | pump duty point | — (also multiphase) |
| `boundary-layer` | steady external, wall boundary layer | external flow |

Accuracy: worst R² 0.9546, worst median relative error 6.1%; three outputs are
computed rather than fitted (L/D, pump specific speed, regime class).

## Published elsewhere (listed, not bundled)

These are real and downloadable. None ships with the application: each needs
PyTorch, most need a GPU, and the checkpoints are gigabytes. The application
lists them with the command that installs them rather than pretending they run.

| Model | Family | Best for | Install |
|---|---|---|---|
| NVIDIA DoMINO | neural operator | surface + volume fields of a car from its STL | `pip install nvidia-physicsnemo torch` |
| NVIDIA GeoTransolver | transformer | changing geometry, external aero | ditto |
| NVIDIA X-MeshGraphNet | graph network | transient on the simulation mesh | ditto |
| DeepMind MeshGraphNets | graph network | FSI, deforming solids, vortex shedding | TensorFlow reference / PyTorch reimplementation |
| FNO / SFNO / UNO | neural operator | regular grids, Darcy and Navier-Stokes | `pip install neuraloperator torch` |
| DeepXDE / PhysicsNeMo Sym | PINN | no training data exists | `pip install deepxde` |

## Benchmarks (what you would train on)

| Dataset | Size | Covers |
|---|---|---|
| AirfRANS | 1,000 2-D NACA cases, 15 GB | steady RANS on aerofoils, Re 2–6 M |
| DrivAerML | 484 car cases | automotive aero, surface and volume |
| DeepMind cylinder / plate / flag | 2-D trajectories | transient and FSI |
| CFDBench | 739 cases, 301 k frames | cavity, tube, dam break, cylinder |
| PDEBench | 15+ PDE systems | standard SciML benchmark |

## Using this from each front end

**Desktop** — Results → ML Predictions. The page ranks the models for the open
case, shows why, and "use this model with the case values" fills the parameters
from the case.

**HTTP**

```bash
curl localhost:8734/ml/recommend                 # rank against the open case
curl localhost:8734/ml/inventory                 # everything on the shelf
curl -X POST localhost:8734/ml/recommend \
     -H 'Content-Type: application/json' \
     -d '{"transient": true, "timeSteps": 5000, "turbulenceModel": "LES"}'
```

**MCP** — `recommend_models` (open case) or `recommend_models_for_setup`
(described by hand), then `predict`. Calling `recommend_models` first is the
difference between an assistant guessing and an assistant knowing which model
applies.

**Python**

```python
from flowpilot.ml import service
service.recommendModels(session)                 # from an open case
service.recommendModels(None, profile={...})     # from a description
```
