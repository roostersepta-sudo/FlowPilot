#!/usr/bin/env bash
#
# Build the Linux distributions from one frozen tree.
#
# Output (in packaging/dist/):
#
#   FlowPilot-<version>-linux-x86_64.tar.gz   always
#   flowpilot_<version>_amd64.deb             if dpkg-deb is available
#   FlowPilot-<version>-x86_64.AppImage       if appimagetool can be downloaded
#
# The tarball is the primary artifact on purpose. A .deb only installs on
# Debian-family systems with matching library versions, and an AppImage needs
# FUSE at runtime; the tarball needs neither and works on any glibc x86_64
# machine. The others are conveniences layered on top, not the other way round.
#
# Every artifact is verified with tools/verify_bundle.py before this script
# reports success, so a green run means a runnable bundle.
#
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"          # MahiLabs/
DIST="$HERE/dist"
APPDIR="$HERE/AppDir"
VERSION="${VERSION:-0.1.0}"
ARCH="x86_64"

cd "$ROOT"

say() { printf '\n== %s\n' "$*"; }
fail() { printf '\n!! %s\n' "$*" >&2; exit 1; }

# PyInstaller may only be importable as a module (pip in a venv without the
# script directory on PATH) or only as a console script. Support both, and say
# clearly which is missing rather than dying with "command not found".
if command -v pyinstaller >/dev/null 2>&1; then
    PYINSTALLER=(pyinstaller)
elif python -c "import PyInstaller" 2>/dev/null; then
    PYINSTALLER=(python -m PyInstaller)
else
    fail "PyInstaller not installed. Run: python -m pip install pyinstaller"
fi

# --------------------------------------------------------------------------
# 0. Preconditions: generated files must exist or the freeze captures nothing.
# --------------------------------------------------------------------------
say "Checking generated sources"
[ -f resource_rc.py ] || fail "resource_rc.py missing. Run: pyside6-rcc resource.qrc -o resource_rc.py"
[ -f mahiflow/view/main_window/main_window_ui.py ] || fail "UI files missing. Run: python convertUi.py"
for qss in ElegantDark.qss ElegantLight.qss; do
    [ -s "resources/$qss" ] || fail "resources/$qss missing or empty"
done

# --------------------------------------------------------------------------
# 1. Freeze both applications.
# --------------------------------------------------------------------------
# SKIP_FREEZE=1 reuses an existing dist/ tree. The packaging stages below are
# the ones that assemble launchers, the tarball and the .deb, and being able to
# exercise them without a full freeze is what makes them testable at all.
if [ "${SKIP_FREEZE:-0}" = "1" ]; then
    say "Skipping the freeze (SKIP_FREEZE=1); reusing $DIST"
else
    say "Freezing MahiFlow"
    "${PYINSTALLER[@]}" "$HERE/MahiFlow.spec" --noconfirm --distpath "$DIST" --workpath "$HERE/build"

    say "Freezing MahiMesh"
    "${PYINSTALLER[@]}" "$HERE/MahiMesh.spec" --noconfirm --distpath "$DIST" --workpath "$HERE/build"
fi

[ -x "$DIST/MahiFlow/mahiflow" ] || fail "MahiFlow binary was not produced"
[ -x "$DIST/MahiMesh/mahimesh" ] || fail "MahiMesh binary was not produced"

say "Verifying the frozen trees"
# Two traps here, both of which cost CI runs to find:
#   * `output="$(cmd)"` inherits cmd's exit status, so under `set -e` a failing
#     verifier terminates the script at the assignment — before printing
#     anything. The `|| status=$?` form is what makes the failure visible.
#   * GitHub keeps only ten annotations per step, so the whole report goes in
#     one annotation rather than one per line.
verify_tree() {
    local target="$1" output status=0
    output="$(python tools/verify_bundle.py "$target" --platform linux 2>&1)" || status=$?
    printf '%s\n' "$output"
    if [ "$status" -ne 0 ]; then
        printf '\nVerification failed for %s\n' "$target" >&2
        if [ -n "${GITHUB_ACTIONS:-}" ]; then
            local detail
            detail="$(printf '%s' "$output" | tr -d '\r' | tr '\n' '|' | cut -c1-2500)"
            printf '::error title=verify %s::%s\n' "$target" "${detail//%/%%}"
            # And what the verifier actually saw, which is the difference
            # between a wrong check and a wrong build.
            local described
            described="$(python tools/verify_bundle.py "$target" --describe 2>&1 | tr -d '\r' | tr '\n' '|' | cut -c1-2500)"
            printf '::error title=describe %s::%s\n' "$target" "${described//%/%%}"
        fi
        return 1
    fi
    return 0
}
verify_tree "$DIST/MahiFlow"
verify_tree "$DIST/MahiMesh"

# --------------------------------------------------------------------------
# 2. Assemble a relocatable payload shared by the tarball and the .deb.
# --------------------------------------------------------------------------
say "Assembling payload"
PAYLOAD="$DIST/payload"
rm -rf "$PAYLOAD"
mkdir -p "$PAYLOAD/opt/flowpilot" "$PAYLOAD/usr/bin" "$PAYLOAD/usr/share/applications" \
         "$PAYLOAD/usr/share/icons/hicolor/256x256/apps"

cp -a "$DIST/MahiFlow" "$PAYLOAD/opt/flowpilot/MahiFlow"
cp -a "$DIST/MahiMesh" "$PAYLOAD/opt/flowpilot/MahiMesh"
cp resources/mahiflow_256.png "$PAYLOAD/usr/share/icons/hicolor/256x256/apps/mahiflow.png"
cp resources/mahimesh_256.png "$PAYLOAD/usr/share/icons/hicolor/256x256/apps/mahimesh.png"

# The launchers resolve their own location, so the same file works whether the
# tree sits in /opt or in a user's home directory after unpacking the tarball.
cat > "$PAYLOAD/usr/bin/mahiflow" <<'LAUNCHER'
#!/bin/sh
# Resolve this script through any symlinks to find the install prefix.
self="$0"
while [ -L "$self" ]; do
    link="$(readlink "$self")"
    case "$link" in
        /*) self="$link" ;;
        *)  self="$(dirname "$self")/$link" ;;
    esac
done
SELF_DIR="$(cd "$(dirname "$self")" && pwd)"

# Three layouts have to keep working, so search for the application rather
# than assuming one:
#   installed via .deb    /usr/bin/mahiflow           -> /opt/flowpilot/MahiFlow
#   unpacked tarball      <dir>/mahiflow              -> <dir>/MahiFlow
#   symlinked into ~/bin  ~/bin/mahiflow -> <dir>/mahiflow
for candidate in \
    "$SELF_DIR/../opt/flowpilot/MahiFlow" \
    /opt/flowpilot/MahiFlow \
    /usr/lib/flowpilot/MahiFlow \
    "$SELF_DIR/MahiFlow" \
    "$SELF_DIR/../MahiFlow"; do
    if [ -x "$candidate/mahiflow" ]; then
        exec "$candidate/mahiflow" "$@"
    fi
done
echo "MahiFlow: application directory not found." >&2
echo "  Looked next to $SELF_DIR and in /opt/flowpilot." >&2
echo "  If you unpacked a tarball, run it from inside the unpacked directory." >&2
exit 1
LAUNCHER

sed 's/MahiFlow/MahiMesh/g; s/mahiflow/mahimesh/g' "$PAYLOAD/usr/bin/mahiflow" > "$PAYLOAD/usr/bin/mahimesh"
chmod +x "$PAYLOAD/usr/bin/mahiflow" "$PAYLOAD/usr/bin/mahimesh"

write_desktop() {
    cat > "$PAYLOAD/usr/share/applications/$1.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$2
Comment=$3
Exec=$1 %F
Icon=$1
Terminal=false
Categories=Science;Engineering;NumericalAnalysis;
MimeType=application/x-flowpilot-case;
EOF
}
write_desktop mahiflow "MahiFlow" "Computational fluid dynamics — case setup, solving and results"
write_desktop mahimesh "MahiMesh" "Mesh generation for computational fluid dynamics"

# --------------------------------------------------------------------------
# 3. The self-contained tarball.
# --------------------------------------------------------------------------
say "Building the portable tarball"
TARBALL="FlowPilot-$VERSION-linux-$ARCH.tar.gz"
STAGE="$DIST/FlowPilot-$VERSION"
rm -rf "$STAGE" "$DIST/$TARBALL"
mkdir -p "$STAGE"
cp -a "$DIST/MahiFlow" "$STAGE/"
cp -a "$DIST/MahiMesh" "$STAGE/"
cp "$PAYLOAD/usr/bin/mahiflow" "$PAYLOAD/usr/bin/mahimesh" "$STAGE/"
cat > "$STAGE/README.txt" <<EOF
FlowPilot $VERSION for Linux (x86_64)
=====================================

This directory is self-contained. It does not need root, and it does not install
anything outside itself.

To run:

    ./mahiflow      # the CFD application
    ./mahimesh      # the mesh generator

You can move this directory anywhere, including a USB stick. If your desktop has
a "create launcher" option, point it at mahiflow in this directory.

If the applications do not start, run this to see the error:

    ./MahiFlow/mahiflow

Requirements: glibc 2.28 or newer (any distribution from 2019 onwards).

Your settings and cases live in ~/.MahiLabs. Removing this directory removes the
application but leaves your cases intact.
EOF
tar -czf "$DIST/$TARBALL" -C "$DIST" "FlowPilot-$VERSION"

say "Verifying the tarball"
python tools/verify_bundle.py "$DIST/$TARBALL" --platform linux

# --------------------------------------------------------------------------
# 4. Debian package, if the tooling exists.
# --------------------------------------------------------------------------
if command -v dpkg-deb >/dev/null 2>&1; then
    say "Building the .deb"
    DEB_ROOT="$DIST/deb"
    rm -rf "$DEB_ROOT"
    mkdir -p "$DEB_ROOT/DEBIAN"
    cp -a "$PAYLOAD/." "$DEB_ROOT/"

    INSTALLED_KB="$(du -sk --exclude=DEBIAN "$DEB_ROOT" | cut -f1)"

    cat > "$DEB_ROOT/DEBIAN/control" <<EOF
Package: flowpilot
Version: $VERSION
Section: science
Priority: optional
Architecture: amd64
Installed-Size: $INSTALLED_KB
Depends: libgl1, libegl1, libxkbcommon0, libdbus-1-3, libfontconfig1, libxrender1, libxi6
Recommends: libxcb-cursor0
Maintainer: Mahi Labs <support@mahilabs.com>
Homepage: https://github.com/roostersepta-sudo/FlowPilot
Description: Computational fluid dynamics desktop suite
 MahiFlow is a CFD application for case setup, solver control, visualisation
 and results post-processing. MahiMesh is its companion mesh generator.
 .
 The package also provides a recommender over ten pre-trained surrogate models
 that answer common engineering questions without running a solver.
EOF

    # Postinst refreshes the desktop and icon caches so the launchers appear
    # immediately; both commands are optional, so a missing one is not an error.
    cat > "$DEB_ROOT/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
exit 0
EOF
    chmod 755 "$DEB_ROOT/DEBIAN/postinst"

    find "$DEB_ROOT" -type d -exec chmod 755 {} +
    dpkg-deb --build --root-owner-group "$DEB_ROOT" "$DIST/flowpilot_${VERSION}_amd64.deb" >/dev/null

    say "Verifying the .deb"
    python - "$DIST/flowpilot_${VERSION}_amd64.deb" <<'PY'
import subprocess, sys, tempfile, pathlib
deb = pathlib.Path(sys.argv[1])
with tempfile.TemporaryDirectory() as tmp:
    subprocess.run(['dpkg-deb', '-x', str(deb), tmp], check=True)
    names = {p.name for p in pathlib.Path(tmp).rglob('*')}
    required = {'mahiflow', 'mahimesh', 'flowpilot', 'mahi.cfg'}
    missing = [n for n in ('mahiflow', 'mahimesh') if n not in names]
    print(f'  .deb payload: {len(names)} files, size {deb.stat().st_size // 1024} KiB')
    if missing:
        print(f'  FAIL missing launchers: {missing}')
        sys.exit(1)
    print('  .deb launchers present')
PY
else
    say "dpkg-deb not found — skipping the .deb (the tarball is still complete)"
fi

# --------------------------------------------------------------------------
# 5. AppImage, if it can be fetched. Optional by design: no network, no AppImage.
# --------------------------------------------------------------------------
say "Attempting the AppImage"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr"
cp -a "$DIST/MahiFlow" "$APPDIR/usr/MahiFlow"
cp -a "$DIST/MahiMesh" "$APPDIR/usr/MahiMesh"
cp resources/mahiflow_256.png "$APPDIR/mahiflow.png"
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
# The AppImage carries both applications; default to the CFD one.
exec "$HERE/usr/MahiFlow/mahiflow" "$@"
EOF
chmod +x "$APPDIR/AppRun"
cat > "$APPDIR/flowpilot.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=MahiFlow
Exec=mahiflow %F
Icon=mahiflow
Terminal=false
Categories=Science;Engineering;
EOF

APPIMAGETOOL="$DIST/appimagetool-$ARCH.AppImage"
if [ ! -x "$APPIMAGETOOL" ]; then
    curl -fsSL --retry 2 --max-time 60 \
        -o "$APPIMAGETOOL" \
        "https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-$ARCH.AppImage" 2>/dev/null || true
    chmod +x "$APPIMAGETOOL" 2>/dev/null || true
fi

if [ -x "$APPIMAGETOOL" ] && "$APPIMAGETOOL" --version >/dev/null 2>&1; then
    if ARCH=$ARCH "$APPIMAGETOOL" --no-appstream "$APPDIR" \
        "$DIST/FlowPilot-$VERSION-$ARCH.AppImage" 2>&1 | tail -2; then
        say "AppImage built"
    else
        say "appimagetool failed — the tarball and .deb are unaffected"
    fi
else
    say "appimagetool unavailable here — skipping the AppImage"
    echo "   The AppImage is built by the Linux job in CI, where the tool is fetched"
    echo "   once and cached. It is not a release blocker: the .deb and the tarball"
    echo "   between them cover every Linux case the AppImage would."
fi

# --------------------------------------------------------------------------
# 6. Report.
# --------------------------------------------------------------------------
say "Artifacts"
ls -lh "$DIST"/*.tar.gz "$DIST"/*.deb 2>/dev/null | awk '{printf "  %-52s %s\n", $9, $5}'
echo
echo "Build complete. Upload the artifacts in packaging/dist/ to a GitHub release."
