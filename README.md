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

## Screenshots

Every image below is the running application, captured from this repository — not
a mockup. Case configuration: a steady, pressure-based pipe with `k-epsilon`
turbulence, one region, three boundaries and two monitors.

Each page is shown in **both** themes, because both are a first-class part of the
application rather than a filter applied to a screenshot. The light theme is the
same widgets with the same layout and a different palette and stylesheet
(`resources/ElegantLight.qss`); see [Themes](#themes).

### Setup → General

Steady/transient selection, gravity, and operating pressure.

| Dark | Light |
|---|---|
| ![Setup → General, dark](docs/screenshots/setup-general-dark.png) | ![Setup → General, light](docs/screenshots/setup-general-light.png) |

### Setup → Models

Which physics models the case uses. The greyed rows are fixed by the solver type
and shown for completeness rather than to be edited.

| Dark | Light |
|---|---|
| ![Setup → Models, dark](docs/screenshots/setup-models-dark.png) | ![Setup → Models, light](docs/screenshots/setup-models-light.png) |

### Setup → Materials

The fluid, with the properties the solver actually reads.

| Dark | Light |
|---|---|
| ![Setup → Materials, dark](docs/screenshots/setup-materials-dark.png) | ![Setup → Materials, light](docs/screenshots/setup-materials-light.png) |

### Setup → Boundary Conditions

Regions and their boundaries, with the physical type of each.

| Dark | Light |
|---|---|
| ![Setup → Boundary Conditions, dark](docs/screenshots/setup-boundaries-dark.png) | ![Setup → Boundary Conditions, light](docs/screenshots/setup-boundaries-light.png) |

### Solution → Monitors

Force and surface monitors, each showing what it measures and where.

| Dark | Light |
|---|---|
| ![Solution → Monitors, dark](docs/screenshots/solution-monitors-dark.png) | ![Solution → Monitors, light](docs/screenshots/solution-monitors-light.png) |

### Solution → Run Conditions

Iteration count, save interval, write format and precision.

| Dark | Light |
|---|---|
| ![Solution → Run Conditions, dark](docs/screenshots/solution-run-dark.png) | ![Solution → Run Conditions, light](docs/screenshots/solution-run-light.png) |

### Results: ML Predictions

The recommender ranks the models that fit the open case, with the reason and the
points each one earned. Selecting a row loads that model's inputs, prefilled from
the case where it can — here, density and viscosity came from the material.

| Dark | Light |
|---|---|
| ![Results → ML Predictions, dark](docs/screenshots/results-ml-dark.png) | ![Results → ML Predictions, light](docs/screenshots/results-ml-light.png) |

> The 3D viewport and the mesh/solution pages are not pictured: they need a
> working OpenGL stack, which the machine these were rendered on did not have.
> See [Headless and remote machines](#headless-and-remote-machines).

---

## Themes

MahiFlow and MahiMesh ship two themes and apply one at startup.

| | Dark (default) | Light |
|---|---|---|
| Window | `#2b2b2b` | `#f2f2f2` |
| Inputs | `#1e1e1e` | `#ffffff` |
| Buttons | `#353535` | `#e4e4e4` |
| Primary text | `#e8e8e8` | `#1b1b1b` |
| Secondary text | `#a8a8a8` | `#555555` |
| Accent | `#2f6fe4` | `#1a56c8` |

Precedence at startup is: the `--theme` flag, then the value stored in the
user's `mahi.cfg.yaml`, then dark.

```bash
python -m mahiflow.main --theme light      # this run only
python -m mahiflow.main --theme=light      # the same, joined form
```

```python
# Or persist it, the way the application does:
from mahiflow.coredb.app_settings import AppSettings
AppSettings.setTheme('light')

apply_theme(application, 'light')          # libmahi.theme
```

Switching at runtime is the same call again — `apply_theme` replaces the palette
and the stylesheet in place, so already-created windows repaint.

Both themes are checked for legibility rather than eyeballed. `tools/contrast_audit.py`
measures every text/background pair in the palette and the stylesheet against the
WCAG AA and AAA ratios and exits non-zero if one falls short:

```bash
python tools/contrast_audit.py --theme dark
python tools/contrast_audit.py --theme light
python tools/contrast_audit.py --all       # both, for CI
```

This is what keeps the light theme honest: primary text is 15.4:1 on the window
and 17.2:1 in an input, secondary text 6.7:1, white on the accent 6.5:1, and
disabled text still clears 3.5:1 on the darkest light surface. The tests in
`mahiflow/test/test_theme.py` run the same audit for both themes.

---

## Contents

- [Screenshots](#screenshots)
- [Themes](#themes)
- [Download (no Python required)](#download-no-python-required)
- [Quick start](#quick-start)
- [Installation](#installation)
  - [1. Prerequisites](#1-prerequisites)
  - [2. The application](#2-the-application)
  - [3. Generated files (required before first run)](#3-generated-files-required-before-first-run)
  - [4. The automation layer](#4-the-automation-layer)
  - [5. Verify the install](#5-verify-the-install)
  - [Windows and macOS](#windows-and-macos)
  - [Troubleshooting](#troubleshooting)
- [Running the application](#running-the-application)
- [Features](#features)
  - [Case setup](#case-setup)
  - [Solution control](#solution-control)
  - [Results](#results)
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
- [Building the installers](#building-the-installers)
- [Version pins](#version-pins)
- [License](#license)

---

## Download (no Python required)

Prebuilt installers are on the [Releases](https://github.com/roostersepta-sudo/FlowPilot/releases)
page. They bundle Python, Qt, VTK and both themes, so nothing needs installing
first.

| Platform | Download | Install |
|---|---|---|
| Windows | `FlowPilot-<version>-windows-x64-setup.exe` | Run it. Chooses per-user or all-users. |
| Windows | `FlowPilot-<version>-windows-x64.msi` | `msiexec /i FlowPilot-<version>-windows-x64.msi /qn` for silent/GPO deployment |
| Linux | `FlowPilot-<version>-linux-x86_64.tar.gz` | `tar -xzf …` and run `./mahiflow`. No root, no install. |
| Linux | `flowpilot_<version>_amd64.deb` | `sudo dpkg -i …` — Debian, Ubuntu, Mint |
| Linux | `FlowPilot-<version>-x86_64.AppImage` | `chmod +x` and run it |

Two things the packages cannot do for you:

- **The Windows builds are not code-signed.** SmartScreen will warn on first
  run: *More info* → *Run anyway*. Signing needs a certificate this project does
  not have.
- **No solver is included.** MahiFlow drives OpenFOAM, it does not contain it.
  Install OpenFOAM separately to solve; everything else works without it.

Builds require glibc 2.28 or newer on Linux — any distribution from 2019 on.

## Quick start

```bash
cd MahiLabs

python3.11 -m venv venv
source venv/bin/activate                  # Windows: venv\Scripts\activate

pip install -r requirements.txt              # the GUI
pip install -r requirements-automation.txt   # API, MCP, ML, tests

# Required once, before the first run:
python convertUi.py
pyside6-rcc resource.qrc -o resource_rc.py

python -m mahiflow.main                   # the CFD application
python -m mahimesh.main                   # the mesh generator
```

The application will not start until `convertUi.py` and `pyside6-rcc` have run.
See [step 3](#3-generated-files-required-before-first-run) for why.

## Installation

### 1. Prerequisites

| Requirement | Why |
|---|---|
| **Python 3.11** | The pinned dependencies are tested on 3.11. Other versions are untested. |
| **OpenGL + a display** | The main window embeds a VTK render window. Needs GL/EGL/OSMesa and an X server or Xvfb. |
| **MPI** (`mpirun` / `mpiexec`) | Case generation and solver execution. Discovered at runtime; FlowPilot drives it, it does not ship it. |
| **OpenFOAM** | The solver itself. FlowPilot is a front end. |

On Debian/Ubuntu the system libraries are:

```bash
sudo apt-get install libgl1 libegl1 libxkbcommon0 libxrender1 \
                     libxfixes3 libxtst6 libdbus-1-3 libfontconfig1
sudo apt-get install xvfb        # only if you have no display
```

### 2. The application

```bash
cd MahiLabs
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Dependencies are split in two files, and the split matters:

| File | Contents | Needed for |
|---|---|---|
| `requirements.txt` | PySide6, VTK, QtAds, lxml, xmlschema, numpy, pandas, h5py, thermo, … | The GUI |
| `requirements-automation.txt` | FastAPI, uvicorn, httpx, mcp, pytest | The API, MCP server and tests |

The GUI imports none of the automation stack, so a desktop-only install does not
need FastAPI. Install both if you want the API or intend to run the tests.

### 3. Generated files (required before first run)

Two kinds of file are derived and therefore **not in version control**:

| Generated | From | By |
|---|---|---|
| `*_ui.py` | every `.ui` file in `mahiflow/view`, `mahimesh/view`, `widgets` | `python convertUi.py` |
| `resource_rc.py` | `resource.qrc` (icons, images, config schemas) | `pyside6-rcc resource.qrc -o resource_rc.py` |

```bash
python convertUi.py                          # add -f to force a full rebuild
pyside6-rcc resource.qrc -o resource_rc.py
```

Skipping this gives an import error on the first launch, because the sources
import the generated modules directly. Regenerate `convertUi.py`'s output after
editing any `.ui` file.

### 4. The automation layer

```bash
pip install -r requirements-automation.txt

python -m flowpilot.api --port 8734        # HTTP API
python -m flowpilot.mcp_server             # MCP server over stdio
python -m flowpilot.client health          # CLI, against a running server
```

### 5. Verify the install

```bash
python -m pytest -q
```

**207 tests, about 50 seconds.** If that passes, the database, the automation
layer and the ML models all work on your machine. This exact combination — a
clean virtualenv built from the two requirement files — is verified on Python
3.11.

A quick manual check:

```bash
python -m flowpilot.api --port 8734 &
curl -s localhost:8734/health
# {"status":"ok","version":"0.1.0","caseOpen":false,"casePath":null,"authRequired":false}
```

### Windows and macOS

Both are handled in the platform-dependent code paths (MPI discovery, process
creation, application paths). On macOS, Homebrew's `bin` is added to `PATH` for
child processes automatically. The test suite is verified on Linux only — if you
hit a platform-specific failure, that is a real finding, not a documented
limitation.

### Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `ModuleNotFoundError: No module named 'resource_rc'` | Generated files missing — run [step 3](#3-generated-files-required-before-first-run). |
| `ImportError: libGL.so.1` | No OpenGL system library. Install `libgl1`, or use the package list in [prerequisites](#1-prerequisites). |
| `ModuleNotFoundError: No module named 'PySide6QtAds'` | The main window imports it directly. `pip install -r requirements.txt` installs it; do not skip it as an optional extra. |
| Aborts while building the main window | VTK has no GL/EGL/OSMesa backend. See [Headless and remote machines](#headless-and-remote-machines). |
| `ImportError: cannot import name 'MCPServer'` | Your `mcp` is older than 2.0. The server falls back to `FastMCP` automatically; if neither is present, `pip install -r requirements-automation.txt`. |
| Tests pass but the GUI is blank | Expected on a machine without a display. Use `xvfb-run -a python -m mahiflow.main`. |

## Running the application

| Command | What it starts |
|---|---|
| `python -m mahiflow.main` | MahiFlow — the CFD application |
| `python -m mahimesh.main` | MahiMesh — the mesh generator |
| `python convertUi.py` | Regenerates `*_ui.py` from every `.ui` file (`-f` forces a rebuild) |
| `pyside6-rcc resource.qrc -o resource_rc.py` | Compiles icons and images into the Qt resource system |

`mahiflow.sh` and `mahimesh.sh` do the same as the first two if your virtualenv
is at `MahiLabs/venv` — they activate it and launch the corresponding module.

## Features

### Case setup

- **General** — steady or transient, gravity, operating pressure.
- **Models** — turbulence (including RANS and LES families), energy, multiphase,
  species, user-defined scalars, and the solver type.
- **Materials** — fluids and solids with editable properties, a JANAF and
  thermophysical database, non-Newtonian viscosity models (power law, Cross,
  Carreau, Herschel-Bulkley), and mixtures.
- **Cell zone conditions** — per-zone sources and conditions.
- **Boundary conditions** — typed boundaries per region (velocity inlet,
  pressure outlet, wall, symmetry, …) with an atmospheric-boundary-layer
  inlet and a boundary-type picker.
- **Dynamic mesh**, **Reference values**.

### Solution control

- **Numerical conditions** — discretisation schemes, relaxation, limits.
- **Monitors** — force, point, surface and volume; plots as the solver runs.
- **Initialization** — hybrid and standard.
- **Run conditions** — iterations, save interval, write format and precision.
- **Run** — single, batch and snapshot cases, with live residuals.
- **Reduced Order Model**.

### Results

- **ML Predictions** — ten surrogates and a recommender for the open case
  (see [ML predictions](#ml-predictions)).
- **Graphics** — contours, vectors, streamlines over the mesh.
- **Reports**, **Scaffolds**.

Underneath all of it is a schema-validated configuration database: every setting
has a declared type, range and default, shown by `/catalog`, and a rejected edit
leaves the case untouched.

## Case files

A case is a directory. Its configuration is an XML file validated against the
XSD in `MahiLabs/resources/configurations/`, with a schema version the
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
Edits are validated and applied atomically: a rejected change leaves the case
exactly as it was.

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
python -m flowpilot.mcp_server --transport streamable-http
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

The worst-case accuracy across the bundle is **R² 0.9546** (heat-sink
heat-transfer coefficient) and the worst median relative error is **6.13%**
(airfoil drag). Six of the ten reproduce their reference correlation to under
0.05%. Three outputs are computed from first principles rather than fitted (L/D,
pump specific speed, flow regime class). Each model reports its own figures, and
a prediction outside the model's trained range is flagged rather than silently
returned.

### Which model fits my case?

Open a case and ask. The recommender reads the actual configuration — solver,
steady or transient, turbulence model, phases, energy, boundaries, fluid
properties — and ranks every model that applies, with the reasons and the points
each one earned:

```bash
curl "http://127.0.0.1:8734/ml/recommend"
```

or in the GUI, the panel at **Results → ML Predictions** shown
[above](#results-ml-predictions). Models that do not meet a requirement are
dropped rather than shown at zero: an energy model will not appear on a case
with no energy equation. Bundled models are capped at 60 on a transient case,
because they answer steady-state questions only.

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
install command, so the whole landscape is visible from inside the case:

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
├── docs/screenshots/        the images above, dark and light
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

## Building the installers

The release artifacts are produced from one frozen tree per application, by
scripts in [`MahiLabs/packaging/`](MahiLabs/packaging/), and published by
[`.github/workflows/release.yml`](.github/workflows/release.yml).

```bash
# Linux: tarball, .deb, and AppImage when appimagetool is reachable
pip install -r requirements.txt pyinstaller
bash packaging/build_linux.sh

# Windows: setup.exe and .msi
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Version 0.1.0
```

Tagging `v0.1.0` builds both platforms on GitHub runners and publishes the
release; a manual run builds the artifacts without publishing.

Every artifact is inspected by [`MahiLabs/tools/verify_bundle.py`](MahiLabs/tools/verify_bundle.py)
before it is uploaded, which fails the build on a missing Qt platform plugin, a
missing stylesheet, or a package the freezer dropped. Freezing locally needs a
Python with a shared `libpython3.11.so` — a distro package built without one
stops with an error that is about the build machine, not the project. See
[`MahiLabs/packaging/README.md`](MahiLabs/packaging/README.md).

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
