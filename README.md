# FlowPilot

A CFD desktop suite and an automation layer for MAHI cases.

FlowPilot is the repository. Everything that runs lives in [`MahiLabs/`](MahiLabs/):

- **MahiFlow** — the graphical CFD application: case setup, mesh handling, solver
  control, visualisation, and results post-processing.
- **MahiMesh** — the companion mesh generator.
- **`flowpilot/`** — an HTTP API, an MCP server and a Python client over the same
  case database, so a script or an assistant can do what the GUI does.
- **ML predictions** — ten pre-trained surrogate models that answer common
  engineering questions without running a solver, plus a recommender that says
  which models apply to the case you have open.

FlowPilot is not approved or endorsed by OpenCFD Limited, producer and
distributor of the OpenFOAM software and owner of the OPENFOAM® and OpenCFD®
trademarks.

---

## Contents

- [Quick start](#quick-start)
- [Requirements](#requirements)
- [Running the application](#running-the-application)
- [Case files](#case-files)
- [The automation layer](#the-automation-layer)
  - [HTTP API](#http-api)
  - [MCP server](#mcp-server)
  - [Python client](#python-client)
  - [Connections](#connections)
- [ML predictions](#ml-predictions)
  - [Which model fits my case?](#which-model-fits-my-case)
  - [Bundled surrogate models](#bundled-surrogate-models)
  - [External models](#external-models)
  - [How to use them](#how-to-use-them)
- [Repository layout](#repository-layout)
- [Tests](#tests)
- [Headless and remote machines](#headless-and-remote-machines)
- [What does not work outside the GUI](#what-does-not-work-outside-the-gui)
- [Version pins](#version-pins)
- [License](#license)

---

## Quick start

```bash
cd MahiLabs

python -m venv venv
source venv/bin/activate                  # Windows: venv\Scripts\activate

pip install -r requirements.txt              # the GUI
pip install -r requirements-automation.txt   # API, MCP, ML, tests

# The sources import generated files that are not in version control.
# Generate them once, before the first run.
python convertUi.py
pyside6-rcc resource.qrc -o resource_rc.py

python -m mahiflow.main                   # the CFD application
python -m mahimesh.main                   # the mesh generator
```

The application will not start until `convertUi.py` and `pyside6-rcc` have run.
They produce `*_ui.py` and `resource_rc.py`, which are ignored by Git because
they are derived from the `.ui` and `.qrc` files.

`mahiflow.sh` and `mahimesh.sh` do the same thing if you created the virtualenv
at `MahiLabs/venv` (they activate it and launch the corresponding module).

## Requirements

- **Python 3.11.** The pinned dependencies are tested on 3.11; other versions are
  untested.
- **A working OpenGL stack.** The main window embeds a VTK render window, which
  needs GL, EGL or OSMesa plus an X server (or Xvfb). See
  [Headless and remote machines](#headless-and-remote-machines).
- **MPI and OpenFOAM**, to generate cases and run solvers. FlowPilot drives
  them; it does not ship them. `mpirun`/`mpiexec` is discovered at runtime.
- **Linux, Windows or macOS.** All three are handled in the platform-dependent
  code paths; the suite is verified on Linux.

Dependencies are in two files:

| File | Contents |
|---|---|
| `requirements.txt` | The application: PySide6, VTK, QtAds, lxml, xmlschema, numpy, pandas, h5py, thermo, … |
| `requirements-automation.txt` | FastAPI, uvicorn, httpx, mcp, pytest — only needed for the API, MCP server and tests. The GUI imports none of these. |

## Running the application

| Command | What it starts |
|---|---|
| `python -m mahiflow.main` | MahiFlow — the CFD application |
| `python -m mahimesh.main` | MahiMesh — the mesh generator |
| `python convertUi.py` | Regenerates `*_ui.py` from every `.ui` file (`-f` forces a rebuild) |
| `pyside6-rcc resource.qrc -o resource_rc.py` | Compiles icons and images into the Qt resource system |

ML predictions are reached from **Results → ML Predictions** inside MahiFlow.

## Case files

A case is a directory. Its configuration lives in an XML file validated against
the XSD in `MahiLabs/resources/configurations/`, with a schema version that the
application migrates forward when an older case is opened.

```
mycase/
├── <case>.cfg.xml     the configuration (schema v14)
├── local.cfg          per-case local settings
└── …                  mesh and solver output
```

The configuration database (`mahiflow/coredb/`) is a process-wide singleton in
the GUI. The automation layer wraps the same primitives in a per-session object
(`flowpilot/session.py`) so a server can answer requests without the GUI.

## The automation layer

```
MahiLabs/flowpilot/
├── casekit.py       the only code that touches the case database
├── session.py       one open case: open/edit/save, read-only safety
├── connections.py   default + custom server connections
├── api.py           HTTP API    — a thin wrapper over casekit
├── mcp_server.py    MCP server  — a thin wrapper over casekit
├── client.py        Python client and CLI for either
└── ml/              surrogate models, recommendations, Colab export
```

Both front ends call the same functions, so they cannot disagree about what a
case contains, and a guard rail added in `casekit` applies to both at once.
Edits are validated against the schemas and applied atomically: a rejected
change leaves the case exactly as it was.

### HTTP API

```bash
PYTHONPATH=. python -m flowpilot.api --host 0.0.0.0 --port 8734
```

Binds `127.0.0.1` by default. Use `0.0.0.0` deliberately — the server logs a
warning if you bind a public interface without `FLOWPILOT_API_KEY` set, because
anyone who can reach the port can edit your cases.

Interactive documentation is at **`/docs`** (OpenAPI at `/openapi.json`). There
is no landing page at `/`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness, version, whether a case is open |
| `GET` | `/capabilities` | What this build can and cannot do |
| `GET`/`POST` | `/connections` | List / add connections |
| `POST` | `/case/open` | Open a case directory |
| `POST` | `/case/new` | Create a case from defaults |
| `POST` | `/case/close` | Close the open case |
| `POST` | `/case/save` | Write the open case to disk |
| `GET` | `/case` | Summary of the open case |
| `GET` | `/case/settings` | Read settings by path |
| `GET` | `/case/tree` | The configuration subtree as JSON |
| `GET` | `/case/regions` | Regions, cell zones, boundary conditions |
| `GET` | `/case/diagnose` | Everything wrong with the case, as a list |
| `GET` | `/case/guide` | Ordered steps to make the case runnable |
| `GET` | `/catalog` | Every setting this build knows (241 at v14) |
| `GET` | `/catalog/{path}` | Describe one setting: type, units, range, default |
| `GET` | `/ml/models` | The bundled models |
| `GET` | `/ml/models/{name}` | Inputs, outputs, accuracy for one model |
| `POST` | `/ml/models/{name}/predict` | Run a model on given inputs |
| `GET` | `/ml/models/{name}/suggest` | Inputs prefilled from the open case |
| `POST` | `/ml/models/{name}/compare` | Model against solver results |
| `GET`/`POST` | `/ml/recommend` | Ranked models for the open case |
| `GET` | `/ml/inventory` | Every model known, bundled and external |
| `POST` | `/ml/export/colab` | Write a self-contained Colab notebook |

### MCP server

```bash
python -m flowpilot.mcp_server                        # stdio, for a desktop client
python -m flowpilot.mcp_server --transport sse --port 8735
```

Works with both MCP Python SDK generations (`MCPServer` v2+, `FastMCP` v1); the
tool signatures are identical either way.

21 tools: `open_case`, `new_case`, `close_case`, `save_case`, `read_case`,
`list_regions`, `get_settings`, `get_tree`, `search_settings`,
`describe_setting`, `edit_settings`, `capabilities`, `list_ml_models`,
`describe_ml_model`, `predict`, `compare_with_results`, `recommend_models`,
`recommend_models_for_setup`, `ml_inventory`, `diagnose_case`, `guide_case`.

### Python client

```bash
python -m flowpilot.client health
python -m flowpilot.client open ~/cases/wing
python -m flowpilot.client case
python -m flowpilot.client regions
python -m flowpilot.client get /general/solverType
python -m flowpilot.client tree models
python -m flowpilot.client search turbulence
python -m flowpilot.client describe /general/solverType
python -m flowpilot.client set /general/solverType densityBased   # path/value pairs
python -m flowpilot.client diagnose
python -m flowpilot.client guide
```

Or from Python:

```python
from flowpilot.client import connect

with connect() as server:
    server.open_case('/home/me/cases/wing')
    print(server.case_info())
    server.edit({'/general/solverType': 'densityBased'})
```

### Connections

A **default** connection (`http://127.0.0.1:8734`) always exists, so nothing
needs configuring to reach your own machine. Custom connections live in
`~/.FlowPilot/connections.yaml`, created with mode `0600` because it can hold
API keys:

```yaml
connections:
- name: default
  url: http://127.0.0.1:8734
  description: Local FlowPilot server on this machine
- name: workshop
  url: http://10.0.0.5:8734
  apiKey: ...
  verifyTls: true
```

```bash
python -m flowpilot.client --list
python -m flowpilot.client -c workshop health
```

## ML predictions

Ten pre-trained surrogate models for post-processing: pick a model, adjust its
parameters, get a prediction without running a solver. They are pure NumPy — no
PyTorch, no network access, no downloaded checkpoints — so they work offline and
on a laptop.

The worst-case accuracy across the bundle is **R² 0.9546**, worst median relative
error **6.1%**. Three of the outputs are computed from first principles rather
than fitted (L/D, pump specific speed, flow regime class). Each model reports its
own figures, and a prediction outside the range the model was built for is
flagged rather than silently returned.

### Which model fits my case?

Open a case and ask. The recommender reads the actual configuration — solver,
steady or transient, turbulence model, phases, energy, boundaries, fluid
properties — and ranks every model that applies, with the reasons and the points
each one earned:

```bash
curl "http://127.0.0.1:8734/ml/recommend"
```

or in the GUI, the panel at **Results → ML Predictions**. Models that do not meet
a requirement are dropped rather than shown at zero: an energy model will not
appear on a case with no energy equation. Bundled models are capped at 60 on a
transient case, because they answer steady-state questions only.

Scoring weights: physics class 30, solver family 20, steady/transient 20,
turbulence assumption 10, phase assumption 10, requirements met 10.

### Bundled surrogate models

| Model | Predicts |
|---|---|
| `pipe-pressure-drop` | pressure drop, Reynolds number, friction factor |
| `pipe-flow-rate` | flow rate, Reynolds number |
| `pipe-nusselt` | Nusselt number, heat-transfer coefficient, Colburn j |
| `flat-plate-convection` | heat-transfer coefficient, Reynolds, Nusselt |
| `duct-friction` | friction factor, head loss (non-circular ducts) |
| `airfoil-lift` | lift and drag coefficients, L/D |
| `heat-sink` | thermal resistance, area, heat-transfer coefficient |
| `cavity-flow` | lid-driven cavity behaviour |
| `pump-power` | pump power, specific speed (single and multiphase) |
| `boundary-layer` | boundary-layer thickness and skin friction |

All ten are steady-state. `flowpilot/ml/MODELS.md` explains the physics behind
each one and how the ranking is decided; `flowpilot/ml/README.md` has the
accuracy table.

### External models

Real learned CFD surrogates that are **not** bundled — they need PyTorch or
TensorFlow and a checkpoint. They are listed with `available: false` and the
install command, so you can see the whole landscape from inside the case:

| Model | Needs |
|---|---|
| NVIDIA DoMINO (automotive aero) | `pip install nvidia-physicsnemo torch` |
| NVIDIA GeoTransolver | `pip install nvidia-physicsnemo torch` |
| NVIDIA X-MeshGraphNet | `pip install nvidia-physicsnemo torch` |
| DeepMind MeshGraphNets | `pip install tensorflow` (reference) or PyTorch (reimplementation) |
| Fourier Neural Operator / SFNO / UNO | `pip install neuraloperator torch` |
| PINNs (DeepXDE / PhysicsNeMo Sym) | `pip install deepxde` |

For time-accurate predictions on a transient case these, not the bundled
correlations, are the right family.

### How to use them

| Interface | Command |
|---|---|
| GUI | Results → ML Predictions |
| HTTP | `POST /ml/models/{name}/predict` with `{"inputs": {...}}` |
| MCP | the `predict` tool |
| Python | `flowpilot.ml.service.predict('pipe-pressure-drop', {...})` |
| Colab | `POST /ml/export/colab` writes a notebook that runs without FlowPilot installed |

The generated notebook reimplements the scoring standalone, so it ranks models
the same way the application does without needing MahiFlow, PySide6 or a case
database. A test enforces that the two agree.

## Repository layout

```
FlowPilot/
├── README.md
└── MahiLabs/
    ├── app_properties.py      product identity, version, brand strings
    ├── convertUi.py           .ui → *_ui.py
    ├── resource.qrc           Qt resource manifest
    ├── requirements*.txt
    ├── INSTALL.md             installation detail and pin rationale
    ├── LICENSE                GPL-3.0
    ├── mahiflow/              MahiFlow application
    │   ├── coredb/            the case database, schema, migration
    │   ├── view/              the Qt UI (setup, boundary conditions, results)
    │   │   └── results/ml/    the ML Predictions page
    │   ├── openfoam/          solver control and case generation
    │   ├── mesh/              mesh handling
    │   └── test/              database and UI tests
    ├── mahimesh/              MahiMesh application
    ├── flowpilot/             HTTP API, MCP server, client, ML
    │   ├── ml/                surrogates, recommender, Colab export
    │   └── test/
    ├── libmahi/               shared infrastructure (MPI, process, theme, VTK)
    ├── widgets/               shared Qt widgets
    ├── resources/             icons, images, configuration schemas
    ├── tools/                 maintenance scripts, e.g. rebrand.py
    ├── misc/, analytics/, PyFoam/
    └── pytest.ini
```

> The `README.md` inside `MahiLabs/` is the upstream MAHI project description and
> describes the application this one is built from.

## Tests

Run from `MahiLabs/` with both requirement files installed:

```bash
pip install -r requirements.txt -r requirements-automation.txt
python -m pytest -q
```

**207 tests**, roughly 50 seconds. Coverage:

| Area | What is checked |
|---|---|
| `mahiflow/test/test_coredb/` | The case database: attributes, materials, boundary conditions, cell zones, monitors, schema validation, namespace migration, config paths |
| `mahiflow/test/test_theme.py` | Contrast and theming: no black-on-dark text, stylesheet well-formedness |
| `flowpilot/test/` | The automation layer's safety guarantees — atomic edits, rollback, read-only sessions — and both server front ends |
| `flowpilot/ml/test/` | Every surrogate against its correlation, the recommender's ranking rules, the Colab notebook executing cell by cell |

`pytest.ini` deliberately filters only `ImportWarning`. Do not reintroduce
`ignore::FutureWarning` or `ignore::DeprecationWarning`: it previously hid a real
lxml deprecation that would have silently emptied the configuration database. A
test asserts the filter stays narrow.

## Headless and remote machines

The configuration database, the automation layer and the ML pages run with no
display. The GUI does not: its VTK viewport needs OpenGL.

On a headless Linux box, install the system libraries and a virtual display:

```bash
sudo apt-get install libgl1 libegl1 libxkbcommon0 libxrender1 \
                     libxfixes3 libxtst6 libdbus-1-3 libfontconfig1
sudo apt-get install xvfb
xvfb-run -a python -m mahiflow.main
```

Without a GL stack the application aborts while constructing the main window.
This is an environment requirement, not a configuration problem.

## What does not work outside the GUI

Stated plainly, because `/capabilities` reports it too:

- **OpenFOAM case generation** and **solver execution** are available only inside
  MahiFlow. They need the open project, the console view and an MPI environment.
  The API returns `available: false` with that reason rather than pretending.
- The API reads, validates and edits cases, diagnoses them, and guides you to a
  runnable state — it does not run the solver for you.

## Version pins

Two pins are load-bearing and should not be bumped casually:

- **`lxml==4.9.4`** — lxml 5 and later change how a leading `/` in an ElementPath
  is resolved. `coredb._relative()` exists for exactly that reason; upgrading
  without re-running the suite risks empty reads.
- **`xmlschema==1.10.0`** — the 1.x and 4.x lines resolve schema paths
  differently. The XSD lookups depend on root-anchored paths.

`PySide6-QtAds` is pinned to 4.4.1 to match Qt 6.9.2; the 5.x releases install
their own newer PySide6 and conflict.

**When you move any of these, run the full suite.** `INSTALL.md` records the
reasoning and the clean-venv recipe that was verified.

## License

GNU General Public License v3.0 — see [`MahiLabs/LICENSE`](MahiLabs/LICENSE).

MAHI is a separate, upstream project; this repository vendors it under `MahiLabs/`
and layers the FlowPilot automation and ML work on top. OpenFOAM® is a registered
trademark of OpenCFD Limited.
