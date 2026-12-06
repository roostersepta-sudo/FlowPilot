# FlowPilot automation layer

Exposes BARAM cases over an **HTTP API** and an **MCP server**, so an assistant
or another program can open a case, read it, edit it, and be guided through
making it runnable.

```
flowpilot/
├── casekit.py        the only code that touches the case database
├── session.py        one open case: open/edit/save, read-only safety
├── connections.py    default + custom server connections
├── api.py            HTTP API      (thin wrapper over casekit)
├── mcp_server.py     MCP server    (thin wrapper over casekit)
├── client.py         python client + CLI for either
└── test/             28 case tests + 14 server tests
```

Both front ends call the same functions, so they cannot disagree about what a
case contains, and a guard rail added in `casekit` applies to both at once.

## Quick start

```bash
pip install -r requirements.txt -r requirements-automation.txt

# HTTP API on this machine
python -m flowpilot.api --port 8734

# MCP server over stdio (for a desktop MCP client)
python -m flowpilot.mcp_server
```

Then, from anywhere:

```bash
python -m flowpilot.client health
python -m flowpilot.client open ~/cases/wing
python -m flowpilot.client describe general/solverType
python -m flowpilot.client set /general/solverType densityBased
python -m flowpilot.client guide
```

## Connections

A **default** connection (`http://127.0.0.1:8734`) always exists, so nothing
needs configuring to talk to your own machine. Add **custom** connections for
other machines:

```bash
python -m flowpilot.client --list
```

They live in `~/.FlowPilot/connections.yaml` (created `0600`, since it can hold
API keys):

```yaml
connections:
- name: default
  url: http://127.0.0.1:8734
  description: Local FlowPilot server on this machine
- name: workshop
  url: http://192.168.1.50:8734
  description: Lab machine
  apiKey: ...        # never returned by the API; only reported as hasApiKey: true
```

Precedence, lowest to highest: the file, then `FLOWPILOT_API_URL` /
`FLOWPILOT_API_KEY` for the default entry, then `FLOWPILOT_CONNECTIONS` to point
at a different registry file entirely.

## Safety model

The point of the layer is that an assistant can change a case **without being
able to break it** in a way you cannot see or undo.

| Guarantee | How |
|---|---|
| Edits are all-or-nothing | `CaseSession.edit()` validates and restores the whole block; a bad value leaves nothing applied |
| Every value is checked | coredb validates against `baram.cfg.xsd` on write — enums, bounds, types |
| Errors are actionable | rejections name the path *and* the allowed values, so a client can retry correctly |
| Nothing is written silently | `save` is explicit; a save takes `configuration.h5.bak` first |
| Read-only means read-only | the case is copied to a temp dir; edits raise, and the original is byte-identical afterwards |
| The server is local by default | binds `127.0.0.1`; set `FLOWPILOT_API_KEY` before binding wider |

## Discoverability

`tools/settings_catalog.json` is generated from the XSD and the default case:

```bash
python tools/generate_settings_catalog.py
```

It describes all 241 settings — type, allowed values, numeric range, default —
so `describe_setting` and `search_settings` answer "what can I set this to?"
from the schema rather than from a hardcoded list.

## What is *not* available

Being explicit about this is better than a tool that fails oddly:

* **Exporting the OpenFOAM case** and **running the solver** are GUI-bound —
  they need the open project, the console view and an MPI environment. Use
  BaramFlow itself for those. `GET /capabilities` says so, and the MCP
  `capabilities` tool reports it too.

## Tools

| MCP tool | HTTP | Purpose |
|---|---|---|
| `open_case` | `POST /case/open` | open a case directory |
| `new_case` | `POST /case/new` | create from defaults |
| `read_case` | `GET /case` | solver, models, regions, mesh |
| `list_regions` | `GET /case/regions` | cell zones and boundaries |
| `get_settings` | `GET /case/settings` | read one or more paths |
| `get_tree` | `GET /case/tree` | whole config or a subtree |
| `search_settings` | `GET /catalog?q=` | find settings |
| `describe_setting` | `GET /catalog/{path}` | type, enum, range, current value |
| `edit_settings` | `PATCH /case/settings` | atomic batch edit |
| `diagnose_case` | `GET /case/diagnose` | what would stop a run |
| `guide_case` | `GET /case/guide` | ordered next steps |
| `capabilities` | `GET /capabilities` | what this build can do |

## Tests

```bash
pytest flowpilot/test/ -q
```

These run against the real case database — no display, no OpenGL, no OpenFOAM
install — and include the atomicity, read-only and error-shape guarantees above.
