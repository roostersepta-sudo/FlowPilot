Please see the installation instructions in the project documentation.

Requirements are listed in `requirements.txt` (application),
`requirements-automation.txt` (HTTP API / MCP server / ML predictions / tests).

    python -m venv venv
    source venv/bin/activate
    pip install -r requirements.txt

The sources import generated files that are not in version control
(`*_ui.py`, `resource_rc.py`). Generate them once after checkout, before the
first run — the application will not start without them:

    python convertUi.py
    pyside6-rcc resource.qrc -o resource_rc.py

Run the application:

    python -m mahiflow.main
    python -m mahimesh.main

The automation layer is optional and independent of the GUI:

    pip install -r requirements-automation.txt
    python -m flowpilot.api --port 8734        # HTTP
    python -m flowpilot.mcp_server             # MCP (stdio)

Run the whole test suite from this directory, with both requirement files
installed. That combination is verified: a clean virtualenv created from the two
files alone passes all 207 tests on Python 3.11.

    pip install -r requirements.txt -r requirements-automation.txt
    python -m pytest -q

`requirements.txt` pins lxml 4.9.4 and xmlschema 1.10.0. Do not upgrade them
casually: lxml 5 and later change how a leading '/' in an ElementPath is
resolved (the reason `coredb._relative()` exists), and xmlschema 1.x and 4.x
resolve schema paths differently from each other. Re-run the suite if you move
either one.

PySide6-QtAds is a hard requirement, not an optional extra: the main window
imports `PySide6QtAds` directly and the application will not start without it.
It is pinned to 4.4.1 because the 5.x releases install their own newer PySide6
and conflict with the Qt 6.9.2 pin.

On a headless machine (no X display, no GPU) the GUI needs system libraries that
are not Python packages: libGL, libEGL, libxkbcommon, libXrender, libdbus and an
X server or Xvfb. The application's VTK viewport needs a working OpenGL stack;
without one it aborts while building the main window. Everything outside that
viewport — the configuration database, the automation layer and the ML pages —
runs headless.

ML predictions — ten pre-trained surrogate models under Results →
ML Predictions in the GUI, `/ml/...` over HTTP and `predict` over MCP — need no
extra dependency beyond NumPy. See `flowpilot/ml/README.md` for the model list,
accuracy figures, Anaconda and Google Colab usage.
