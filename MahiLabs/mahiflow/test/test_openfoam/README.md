# OpenFOAM writer tests — currently not run

These tests are excluded from the default test run (`pytest.ini`) and **426 of
them fail**. They are not skipped because the code is broken; they are written
against APIs that the application no longer has:

| The tests call | What exists now |
|---|---|
| `RegionDB.getRegionProperties()` (148) | region data comes from `mahiflow.base.region` |
| `MaterialDB.getDensity()` / `getSpecificHeat()` / `getViscosity()` (83) | `CoreDBReader().getDensity(materials, t, p)` — they need the reader instance |
| `ModelsDB.TURBULENCE_MODELS_XPATH`, other constants (66) | moved or renamed when models became dataclasses |
| `db.addMaterial()` (33) | `MaterialService.addNonMixtures([...])` |
| `Field` enum | `FieldCategory` + a field code name |
| `FileSystem.CASE_DIRECTORY_NAME` (4) | `Directory` enum |

Rewriting them is a real piece of work — every one of the ~430 tests needs its
setup rebuilt around the current API, and several of the writers they exercise
have changed their output in ways worth checking against a real solver run
rather than a golden string.

`conftest.py` here already installs compatibility shims for regions, boundary
conditions and monitors, which is what got these modules collecting at all; the
errors above are what remains.

Until they are ported, the OpenFOAM writers are covered indirectly by
`mahiflow/test/test_coredb` (the configuration they read from) and by the
`flowpilot` suite (case generation through the HTTP API and MCP).
