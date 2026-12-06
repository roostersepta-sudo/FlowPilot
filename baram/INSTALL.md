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
    python -m pytest flowpilot/ -q             # tests

ML predictions — ten pre-trained surrogate models under Results →
ML Predictions in the GUI, `/ml/...` over HTTP and `predict` over MCP — need no
extra dependency beyond NumPy. See `flowpilot/ml/README.md` for the model list,
accuracy figures, Anaconda and Google Colab usage.
