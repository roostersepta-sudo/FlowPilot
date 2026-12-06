# Packaging

Builds the release artifacts. Two platforms, five artifact types:

| Platform | Artifact | Built by | Needs |
|---|---|---|---|
| Windows | `FlowPilot-<v>-windows-x64-setup.exe` | `build_windows.ps1` | Inno Setup 6 |
| Windows | `FlowPilot-<v>-windows-x64.msi` | `build_windows.ps1` | .NET SDK (WiX 4 as a dotnet tool) |
| Linux | `FlowPilot-<v>-linux-x86_64.tar.gz` | `build_linux.sh` | PyInstaller only |
| Linux | `flowpilot_<v>_amd64.deb` | `build_linux.sh` | `dpkg-deb` |
| Linux | `FlowPilot-<v>-x86_64.AppImage` | `build_linux.sh` | `appimagetool` (downloaded) |

All five come from **one** frozen tree per application, produced by
`MahiFlow.spec` and `MahiMesh.spec`. The installers only decide *where the files
go* and *how they are registered*; they never decide what is inside.

## Why the tarball is the primary Linux artifact

A `.deb` installs only on Debian-family systems with compatible library versions,
and an AppImage needs FUSE at runtime. The tarball needs neither: unpack it
anywhere, including a USB stick, and run `./mahiflow`. The `.deb` and AppImage
are conveniences layered on top. If `dpkg-deb` or `appimagetool` is missing the
build says so and continues rather than failing — those are not the artifacts
that make Linux support real.

## Building

Both applications, both themes, both icons:

```bash
# Linux
pip install -r requirements.txt pyinstaller
bash packaging/build_linux.sh

# Windows (PowerShell, from MahiLabs\)
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Version 0.1.0
```

Artifacts land in `packaging/dist/`.

## The freeze cannot be built here

PyInstaller needs `libpython3.11.so`, and a frozen app never links against a
static Python. On a distribution whose `libpython3.11` package was stripped, the
build stops with:

```
ERROR: Python shared library ('libpython3.11.so.1.0') was not found!
```

This is a property of the build machine, not of the project. The release
workflow runs on `ubuntu-22.04` and `windows-2022`, where the shared library is
present. Locally, use a Python from python.org or `uv python install`, not a
stripped distro package.

## Every artifact is verified before it ships

`tools/verify_bundle.py` inspects the built tree or archive and fails on:

- a missing stylesheet (both themes must be in the bundle)
- a missing Qt platform plugin for the target OS
- a missing Python package (`vtkmodules`, `PySide6QtAds`, …)
- missing icon sets, which nothing imports directly and so are easy to drop

The CI workflow runs it on every artifact, and so do both build scripts.

## Known limitations of the frozen build

- **No solver.** MahiFlow drives OpenFOAM; a frozen bundle does not include a
  solver and cannot. Users still need `openfoam` on PATH. The app detects a
  missing solver and says so.
- **No VTK rendering without OpenGL.** On a machine with no GL stack the 3D
  viewport is unavailable; the rest of the application is not.
- **The automation layer is not in the desktop bundle.** `flowpilot.api` and the
  MCP server are installed from `requirements-automation.txt` — they are a
  server component, not part of a desktop installer.
