# Mahi Labs — ML predictions

Ten pre-trained surrogate models for post-processing: pick a model, adjust its
parameters, get a prediction without running a solver.

```
flowpilot/ml/
├── models.py     the surrogates (pure NumPy)
├── service.py    running a model, comparing with results, Colab export
└── test/         25 tests, headless
```

The desktop page lives at `mahiflow/view/results/ml/` (Results → ML Predictions).

## The models

| Model | Predicts | Physics it reproduces |
|---|---|---|
| `pipe-pressure-drop` | Δp, Re, friction factor | Darcy-Weisbach + Blasius |
| `pipe-flow-rate` | flow rate, Re | Hagen-Poiseuille / Blasius |
| `pipe-nusselt` | Nu, h, Colburn j | Dittus-Boelter |
| `flat-plate-convection` | h, Re, Nu | Churchill-Chu |
| `duct-friction` | friction factor, head loss | Swamee-Jain (Colebrook) |
| `airfoil-lift` | Cl, Cd, L/D | thin airfoil + finite AR |
| `heat-sink` | thermal resistance, area, h | fin efficiency + duct flow |
| `cavity-flow` | vortex strength, depth, wall shear | lid-driven cavity benchmark |
| `pump-power` | shaft/hydraulic power, specific speed | pump duty point |
| `boundary-layer` | δ, δ*, Cf | turbulent flat plate |

Predictions agree with hand-computed closed forms to within 1–2% (asserted in
the tests against formulas the models never saw).

## Accuracy

Ridge regression on engineered features — no GPU, no TensorFlow, no network,
which is what lets the same code run in Anaconda, Colab and the desktop app.

Each model reports its own **R²** and **median relative error**. Current worst
case is 6.1% (airfoil drag coefficient); the worst R² is 0.9546 (heat-sink
heat-transfer coefficient). Six of the ten models reproduce their correlation
to under 0.05%, and most outputs are within 1%. Recompute these from
`service.listModels()` rather than editing them by hand — this line previously
said 5.2% (heat-sink resistance) and was wrong on both the number and the model.

Three outputs are **computed, not fitted**, because a polynomial cannot
represent them: L/D (a ratio of two outputs), pump specific speed, and the
laminar/turbulent regime class.

## Honesty about range

Every parameter declares a trained range. A value outside it comes back with

```json
{"trustworthy": false,
 "warnings": ["Mean velocity (500 m/s) is outside the trained range 0.1-30"]}
```

A prediction that silently extrapolates is worse than no prediction.

## Checking a prediction against the simulation

`compareWithResults()` reads the case's solved time directories, parses the
field file and reports the deviation. When there is nothing to compare it says
which part is missing, rather than returning an empty result:

```python
service.compareWithResults('pipe-pressure-drop', 'pressureDrop', casePath,
                           {'diameter': 0.05, 'velocity': 3.0}, variable='pressure')
# {'comparable': True, 'predicted': 7223.9, 'simulated': 7110.2,
#  'relativeDeviation': 0.016, ...}
```

## Anaconda

```bash
conda create -n mahilabs python=3.11
conda activate mahilabs
pip install -r requirements.txt -r requirements-automation.txt
python -m mahiflow.main
```

`environmentInfo()` reports which environment you are in (conda / venv / Colab),
and the page shows it.

## Google Colab

```python
from flowpilot.ml import service
service.exportColabNotebook('/content/mahi_ml_playground.ipynb')
```

The generated notebook is self-contained: it inlines the model metadata,
provides **ipywidgets sliders** for every parameter (that is the "adjust values
with a UI" requirement, on Colab), and states each model's accuracy. Over HTTP:

```bash
curl -X POST "localhost:8734/ml/export/colab?directory=/content"
```

## Adjusting values without code

Three places, all driving the same models:

- **Desktop**: Results → ML Predictions — a slider *and* a spin box per
  parameter, kept in sync. The slider shows sensitivity at a glance; the spin
  box takes exact values. "Use case values" seeds parameters from the open case.
- **HTTP**: `POST /ml/models/{name}/predict` with `{"inputs": {...}}`.
- **MCP**: the `predict` tool, so an assistant can explore a design space.

Omitted parameters fall back to their defaults, so a partial input is valid.

## Tests

```bash
pytest flowpilot/ml/test/ -q
```

Beyond "the code runs", they assert the physics: Darcy-Weisbach, Dittus-Boelter,
thin-airfoil theory and the turbulent boundary-layer correlation, each computed
independently and compared. They also assert every model clears an accuracy bar,
that out-of-range inputs are flagged, and that a comparison with no results
explains why.

## What these are not

A surrogate is a fast first estimate and a sanity check, not a replacement for
a CFD solve. Use it to size a case, to see how a parameter moves the answer, or
to catch a mistake before spending an hour on a run.
