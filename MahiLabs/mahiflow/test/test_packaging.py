# -*- coding: utf-8 -*-
"""
Guards for the release packaging.

These do not build anything — a full freeze takes minutes and needs a shared
libpython. They check the things that break a release *silently*: a spec that
forgets a package, a version that two files disagree about, an artifact name the
workflow uploads but the build script never writes.
"""

import re
import sys
import tarfile
from pathlib import Path

import pytest

MAHI = Path(__file__).parent.parent.parent
PACKAGING = MAHI / 'packaging'
WORKFLOW = MAHI.parent / '.github' / 'workflows' / 'release.yml'

sys.path.insert(0, str(MAHI / 'tools'))


# --------------------------------------------------------------------------- #
# The version must come from one place
# --------------------------------------------------------------------------- #

def test_app_version_is_the_single_source():
    """The workflow reads APP_VERSION; the app must actually define it."""
    props = (MAHI / 'app_properties.py').read_text(encoding='utf-8')
    match = re.search(r"APP_VERSION\s*=\s*'([^']+)'", props)
    assert match, 'app_properties.py no longer defines APP_VERSION'
    assert re.fullmatch(r'\d+\.\d+\.\d+', match.group(1)), (
        f'APP_VERSION {match.group(1)!r} is not a release version')


def test_workflow_reads_the_version_from_app_properties():
    """A hard-coded version in the workflow would drift from the app."""
    text = WORKFLOW.read_text(encoding='utf-8')
    assert 'app_properties.py' in text, (
        'the release workflow does not read APP_VERSION, so the installer '
        'version can disagree with the application')
    assert 'APP_VERSION' in text, (
        'the workflow reads app_properties.py but never parses APP_VERSION')


# --------------------------------------------------------------------------- #
# Specs must collect what the application imports
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize('spec, packages', [
    # mahimesh is not here on purpose: it is a separate application with its own
    # installer, and nothing in mahiflow imports it.
    ('MahiFlow.spec', ['mahiflow', 'widgets', 'libmahi', 'flowpilot']),
    ('MahiMesh.spec', ['mahimesh', 'widgets', 'libmahi']),
])
def test_spec_collects_every_package(spec, packages):
    """Generated *_ui.py modules are imported dynamically, so a spec that
    relies on static analysis alone ships an application that cannot import
    its own windows."""
    text = (PACKAGING / spec).read_text(encoding='utf-8')
    for package in packages:
        assert f"'{package}'" in text, f'{spec} does not collect the {package} package'
    assert 'collect_submodules' in text, f'{spec} has no collect_submodules call'


@pytest.mark.parametrize('spec', ['MahiFlow.spec', 'MahiMesh.spec'])
def test_spec_excludes_nothing_that_is_used(spec):
    """Excluding a package that is imported produces a crash at first use, not
    at build time — exactly the failure a release must not ship."""
    text = (PACKAGING / spec).read_text(encoding='utf-8')
    match = re.search(r'excludes=\[([^\]]*)\]', text)
    assert match, f'{spec} has no excludes list'
    excluded = re.findall(r"'([^']+)'", match.group(1))

    forbidden = {'numpy', 'vtkmodules', 'PySide6', 'thermo', 'scipy', 'tables', 'matplotlib'}
    overlap = forbidden & set(excluded)
    assert not overlap, f'{spec} excludes packages the application needs: {overlap}'


@pytest.mark.parametrize('spec', ['MahiFlow.spec', 'MahiMesh.spec'])
def test_spec_reproduces_the_oneline_error(spec):
    """SPECPATH is what PyInstaller injects. A wrong name fails at build time
    with a NameError, which is how this was found the first time."""
    text = (PACKAGING / spec).read_text(encoding='utf-8')
    assert 'SPECPATH' in text, f'{spec} does not use SPECPATH'
    assert 'SPEC_ABSPATH' not in text, (
        f'{spec} uses SPEC_ABSPATH, which PyInstaller does not define')


# --------------------------------------------------------------------------- #
# Both themes must be in every bundle
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize('qss', ['ElegantDark.qss', 'ElegantLight.qss'])
def test_both_stylesheets_exist_and_are_registered(qss):
    """The frozen app reads them through QFile(":/..."), which only works if
    the .qrc listed them and resource_rc.py was regenerated before the freeze."""
    assert (MAHI / 'resources' / qss).stat().st_size > 0
    assert qss in (MAHI / 'resource.qrc').read_text(encoding='utf-8')


def test_verifier_requires_the_compiled_resources():
    """The stylesheets are never loose files in a frozen tree — they are inside
    resource_rc. Checking for the .qss file would fail every correct build, which
    is how this was found: the freeze succeeded and the verifier rejected it."""
    text = (MAHI / 'tools' / 'verify_bundle.py').read_text(encoding='utf-8')
    assert 'resource_rc' in text, (
        'verify_bundle.py does not check for the compiled resource module, so a '
        'build made before the light theme existed would pass')
    assert 'ElegantDark.qss' not in text, (
        'verify_bundle.py checks for a loose stylesheet file, which a frozen '
        'build never contains')

    qrc = (MAHI / 'resource.qrc').read_text(encoding='utf-8')
    for qss in ('ElegantDark.qss', 'ElegantLight.qss'):
        assert qss in qrc, f'{qss} is not in the .qrc, so it cannot be compiled in'


def test_verifier_expects_the_right_packages_per_application():
    """MahiMesh does not ship MahiFlow; requiring it would fail a correct build."""
    import verify_bundle

    assert 'mahiflow' in verify_bundle.REQUIRED_MODULES_BY_APP['MahiFlow']
    assert 'mahiflow' not in verify_bundle.REQUIRED_MODULES_BY_APP['MahiMesh']
    # Packages with shared libraries are checked separately, and both need them.
    assert 'vtkmodules' in verify_bundle.REQUIRED_BINARY_PACKAGES
    assert 'PySide6QtAds' in verify_bundle.REQUIRED_BINARY_PACKAGES


# --------------------------------------------------------------------------- #
# Artifact names must match between the scripts and the workflow
# --------------------------------------------------------------------------- #

def test_linux_artifact_names_match_the_workflow():
    script = (PACKAGING / 'build_linux.sh').read_text(encoding='utf-8')
    workflow = WORKFLOW.read_text(encoding='utf-8')

    # The build must write these, and the workflow must upload them.
    assert 'FlowPilot-$VERSION-linux-$ARCH.tar.gz' in script
    assert 'flowpilot_${VERSION}_amd64.deb' in script
    for pattern in ('*.tar.gz', '*.deb'):
        assert pattern in workflow, f'the workflow does not upload {pattern}'


def test_windows_artifact_names_match_the_workflow():
    iss = (PACKAGING / 'FlowPilot.iss').read_text(encoding='utf-8')
    workflow = WORKFLOW.read_text(encoding='utf-8')

    assert 'windows-x64-setup' in iss
    assert 'windows-x64-setup.exe' in workflow, (
        'the workflow looks for a differently named installer than Inno Setup writes')
    assert 'windows-x64.msi' in workflow


def test_every_build_script_verifies_its_output():
    """A build that does not verify is a build that ships whatever it produced."""
    assert 'verify_bundle.py' in (PACKAGING / 'build_linux.sh').read_text(encoding='utf-8')
    assert 'verify_bundle.py' in (PACKAGING / 'build_windows.ps1').read_text(encoding='utf-8')


def test_installer_references_files_that_exist():
    """Inno Setup fails on a missing Source, and it fails late — after the freeze."""
    iss = (PACKAGING / 'FlowPilot.iss').read_text(encoding='utf-8')
    for relative in re.findall(r'Source: "([^"]+)"', iss):
        if '*' in relative or relative.startswith('dist\\'):
            continue                    # produced by the build, checked above
        path = (PACKAGING / relative.replace('\\', '/')).resolve()
        assert path.exists(), f'FlowPilot.iss references a missing file: {relative}'


def test_installer_license_path_is_right():
    """The License page is shown before installation; a wrong path aborts the
    build with no useful message."""
    iss = (PACKAGING / 'FlowPilot.iss').read_text(encoding='utf-8')
    match = re.search(r'LicenseFile=([^\r\n]+)', iss)
    assert match, 'the installer has no license file'
    relative = match.group(1).strip().replace('\\', '/')
    assert (PACKAGING / relative).resolve().exists(), (
        f'the installer licence path {match.group(1)!r} does not resolve')


# --------------------------------------------------------------------------- #
# The verifier itself must actually fail on a broken bundle
# --------------------------------------------------------------------------- #

def test_verifier_rejects_a_bundle_without_stylesheets(tmp_path):
    import verify_bundle

    bundle = tmp_path / 'MahiFlow'
    bundle.mkdir()
    (bundle / 'mahiflow').write_text('binary')

    code = verify_bundle.verify(bundle, 'linux')
    assert code == 1, 'the verifier passed a bundle with no stylesheets'


def test_verifier_accepts_a_complete_bundle(tmp_path):
    import verify_bundle

    bundle = tmp_path / 'MahiFlow'
    internal = bundle / '_internal'
    internal.mkdir(parents=True)
    _write_frozen_executable(bundle / 'mahiflow',
                    ['resource_rc', 'libmahi.__init__', 'mahiflow.main',
                     'mahimesh.main', 'widgets.x', 'flowpilot.api'])
    # Packages that ship shared libraries appear as directories.
    for module in verify_bundle.REQUIRED_BINARY_PACKAGES:
        (internal / module).mkdir()
    plugins = internal / 'PySide6' / 'plugins' / 'platforms'
    plugins.mkdir(parents=True)
    (plugins / 'libqxcb.so').write_text('plugin')

    assert verify_bundle.verify(bundle, 'linux') == 0


def test_verifier_detects_a_missing_platform_plugin(tmp_path):
    """This is the failure that produces "could not load the Qt platform
    plugin" on the user's machine and nothing useful in the build log."""
    import verify_bundle

    bundle = tmp_path / 'MahiFlow'
    internal = bundle / '_internal'
    internal.mkdir(parents=True)
    (bundle / 'mahiflow').write_text('binary')
    (internal / 'resource_rc.py').write_text('# compiled resources')
    _write_frozen_executable(bundle / 'mahiflow',
                    ['resource_rc', 'libmahi.__init__', 'mahiflow.main',
                     'mahimesh.main', 'widgets.x', 'flowpilot.api'])
    (internal / 'ionicons_stub').write_text('icon')

    assert verify_bundle.verify(bundle, 'linux') == 1


# --------------------------------------------------------------------------- #
# The workflow's shell must parse
# --------------------------------------------------------------------------- #

def test_every_workflow_shell_script_parses():
    """A syntax error in a `run:` block fails the whole release in about nine
    seconds, which is exactly how this was found: a heredoc inside $( ) whose
    closing delimiter YAML had indented."""
    import subprocess
    import tempfile

    try:
        import yaml
    except ImportError:
        pytest.skip('PyYAML not installed')

    workflow = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))
    failures = []
    for job, config in workflow['jobs'].items():
        for index, step in enumerate(config.get('steps', [])):
            script = step.get('run')
            if not script or step.get('shell', 'bash') not in ('bash', None):
                continue
            with tempfile.NamedTemporaryFile('w', suffix='.sh', delete=False) as handle:
                handle.write(script)
                path = handle.name
            result = subprocess.run(['bash', '-n', path], capture_output=True, text=True)
            if result.returncode != 0:
                failures.append(f'{job}[{index}]: {result.stderr.strip()}')

    assert not failures, 'workflow shell syntax errors:\n' + '\n'.join(failures)


def test_workflow_version_step_actually_outputs_a_version():
    """Parsing cleanly is not the same as working: this runs the step and checks
    that it writes a plausible version to GITHUB_OUTPUT."""
    import os
    import subprocess
    import tempfile

    try:
        import yaml
    except ImportError:
        pytest.skip('PyYAML not installed')

    workflow = yaml.safe_load(WORKFLOW.read_text(encoding='utf-8'))
    step = next(s for s in workflow['jobs']['version']['steps'] if s.get('id') == 'v')

    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / 'step.sh'
        script.write_text(step['run'], encoding='utf-8')
        output = Path(tmp) / 'out.txt'
        output.write_text('', encoding='utf-8')

        env = dict(os.environ, GITHUB_OUTPUT=str(output), GITHUB_REF_TYPE='')
        result = subprocess.run(['bash', str(script)], capture_output=True,
                                text=True, env=env, cwd=MAHI.parent)

        assert result.returncode == 0, f'the version step failed: {result.stderr}'
        written = output.read_text(encoding='utf-8')
        match = re.search(r'version=(\S+)', written)
        assert match, f'no version was written to GITHUB_OUTPUT: {written!r}'
        assert re.fullmatch(r'\d+\.\d+\.\d+', match.group(1)), (
            f'the version step produced {match.group(1)!r}, which is not a release version')


# --------------------------------------------------------------------------- #
# Everything the build needs must be committed
# --------------------------------------------------------------------------- #

def test_build_inputs_are_not_gitignored():
    """Every file the release build reads has to be in the repository.

    A spec that exists on the developer's disk but not in git produces a CI
    failure reading "Spec file not found", which looks like a path bug. It cost
    three CI runs to find, because *.spec is gitignored by default and the tests
    read from disk rather than from the index.
    """
    import subprocess

    root = MAHI.parent
    inputs = [
        'MahiLabs/packaging/MahiFlow.spec',
        'MahiLabs/packaging/MahiMesh.spec',
        'MahiLabs/packaging/build_linux.sh',
        'MahiLabs/packaging/build_windows.ps1',
        'MahiLabs/packaging/FlowPilot.iss',
        'MahiLabs/packaging/FlowPilot.wxs',
        'MahiLabs/tools/verify_bundle.py',
        'MahiLabs/__main_mahiflow__.py',
        'MahiLabs/__main_mahimesh__.py',
        '.github/workflows/release.yml',
    ]

    result = subprocess.run(['git', 'check-ignore', '--stdin'],
                            input='\n'.join(inputs), capture_output=True,
                            text=True, cwd=root)
    if result.returncode not in (0, 1):
        pytest.skip('not a git checkout')

    ignored = [line for line in result.stdout.splitlines() if line.strip()]
    assert not ignored, (
        'these build inputs are gitignored and would be missing in CI: '
        + ', '.join(ignored))


def test_build_inputs_are_tracked_by_git():
    """Being present is not enough — a new file must also be added."""
    import subprocess

    root = MAHI.parent
    inputs = [
        'MahiLabs/packaging/MahiFlow.spec',
        'MahiLabs/packaging/MahiMesh.spec',
        'MahiLabs/packaging/build_linux.sh',
        'MahiLabs/packaging/build_windows.ps1',
        'MahiLabs/packaging/FlowPilot.iss',
        'MahiLabs/packaging/FlowPilot.wxs',
        'MahiLabs/tools/verify_bundle.py',
        '.github/workflows/release.yml',
    ]

    result = subprocess.run(['git', 'ls-files', '--error-unmatch'] + inputs,
                            capture_output=True, text=True, cwd=root)
    if 'not a git repository' in result.stderr:
        pytest.skip('not a git checkout')

    assert result.returncode == 0, (
        'these build inputs are not tracked by git and would be absent in CI: '
        + result.stderr.strip())


# --------------------------------------------------------------------------- #
# The verifier must read a real PyInstaller archive, not a diagram of one
# --------------------------------------------------------------------------- #

def _write_frozen_executable(path, module_names, bootloader_bytes=0):
    """Write a genuine PyInstaller 6 layout with PyInstaller's own writers.

    PyInstaller 6 keeps pure-Python modules in a nested ``PYZ-00.pyz`` inside the
    executable's CArchive. Synthetic directories, and even a CArchive holding the
    modules directly, both hid the bug this guards: the verifier read the wrong
    layer and reported every package as missing.
    """
    import importlib.util
    import marshal
    import pathlib
    import struct

    from PyInstaller.archive.writers import CArchiveWriter, ZlibArchiveWriter

    import tempfile

    # Scratch space outside the bundle: a loose .pyz inside it would be found by
    # the verifier's standalone-PYZ path and quietly bypass the CArchive logic
    # under test. That is exactly why an earlier version of this test passed
    # while CI, which has no loose PYZ, failed.
    work = pathlib.Path(tempfile.mkdtemp(prefix='carchive-'))
    entries = []
    code_dict = {}
    for name in module_names:
        stub = work / f'{name.replace(".", "_")}.pyc'
        code = compile(f'{name} = 1\n', name, 'exec')
        with open(stub, 'wb') as handle:
            handle.write(importlib.util.MAGIC_NUMBER)
            for chunk in (0, 0, 0):
                handle.write(struct.pack('<I', chunk))
            marshal.dump(code, handle)
        code_dict[name] = code
        entries.append((name, str(stub), 'PYMODULE'))

    # CI's build produced a PYZ named 'PYZ.pyz' with runtime hooks ahead of it in
    # the CArchive, which is why the entry offset is relative to the archive
    # start and not to the file start. Reproduce that here: a PYZ-only archive
    # at offset 0 hides the bug, because the two offsets coincide.
    pyz = work / 'PYZ.pyz'
    ZlibArchiveWriter(str(pyz), entries, code_dict=code_dict)

    # The stub must be large enough that the PYZ's offset within the CArchive
    # differs from its offset within the file. With a tiny stub the two are
    # nearly equal and a bug that confuses them still passes.
    hook = work / 'pyi_rth_stub'
    with open(hook, 'wb') as handle:
        handle.write(importlib.util.MAGIC_NUMBER)
        for chunk in (0, 0, 0):
            handle.write(struct.pack('<I', chunk))
        marshal.dump(compile('hook = True\n' * 400, 'pyi_rth_stub', 'exec'), handle)

    # Write the archive on its own, then prepend a stand-in bootloader. A real
    # executable is bootloader + archive, so the archive does not begin at file
    # offset 0. Reading the PYZ at its bare TOC offset rather than at
    # archive_start + offset works only when that prefix is empty — which is why
    # every earlier version of this test passed while the CI build failed with
    # "PYZ magic pattern mismatch".
    staged = work / '_archive_only'
    CArchiveWriter(
        str(staged),
        [('pyi_rth_stub', str(hook), False, 'm'),
         ('PYZ.pyz', str(pyz), False, 'z')],
        'libpython3.11.so.1.0')
    path.write_bytes(b'\x7fELF' + b'\x00' * bootloader_bytes + staged.read_bytes())


@pytest.mark.parametrize('names', [
    ['resource_rc', 'libmahi.__init__', 'mahiflow.main', 'mahimesh.main',
     'widgets.x', 'flowpilot.api'],
    ['libmahi.__init__', 'mahimesh.main'],
])
def test_verifier_reads_modules_out_of_a_real_archive(tmp_path, names):
    import verify_bundle

    bundle = tmp_path / 'MahiFlow'
    bundle.mkdir()
    _write_frozen_executable(bundle / 'mahiflow', names, bootloader_bytes=60000)

    found = verify_bundle._module_names_in_archive(bundle)
    expected = {n.split('.')[0] for n in names}
    assert found == expected, f'read {sorted(found)}, expected {sorted(expected)}'


def test_verifier_accepts_a_bundle_whose_modules_live_in_the_archive(tmp_path):
    """Directories are not the only valid layout, and for pure-Python packages
    they are not the layout PyInstaller produces at all."""
    import verify_bundle

    bundle = tmp_path / 'MahiFlow'
    internal = bundle / '_internal'
    internal.mkdir(parents=True)

    _write_frozen_executable(bundle / 'mahiflow',
                    ['resource_rc', 'libmahi.__init__', 'mahiflow.main',
                     'mahimesh.main', 'widgets.x', 'flowpilot.api'])

    # Only the packages that genuinely ship shared libraries appear as folders.
    for module in verify_bundle.REQUIRED_BINARY_PACKAGES:
        (internal / module).mkdir()
    plugins = internal / 'PySide6' / 'plugins' / 'platforms'
    plugins.mkdir(parents=True)
    (plugins / 'libqxcb.so').write_text('plugin')

    assert verify_bundle.verify(bundle, 'linux') == 0


def test_verifier_still_rejects_a_bundle_missing_a_module_in_the_archive(tmp_path):
    import verify_bundle

    bundle = tmp_path / 'MahiFlow'
    internal = bundle / '_internal'
    internal.mkdir(parents=True)
    _write_frozen_executable(bundle / 'mahiflow', ['resource_rc', 'libmahi.__init__'])
    for module in verify_bundle.REQUIRED_BINARY_PACKAGES:
        (internal / module).mkdir()
    plugins = internal / 'PySide6' / 'plugins' / 'platforms'
    plugins.mkdir(parents=True)
    (plugins / 'libqxcb.so').write_text('plugin')

    assert verify_bundle.verify(bundle, 'linux') == 1


def test_verifier_reads_the_payload_inside_a_tarball(tmp_path):
    """A release tarball must be judged by what is inside it, not by its file list.

    The modules live inside the executable inside the archive, so a verifier
    that only lists tar members rejects every correct Linux artifact. Extract
    and check, the same way a directory is checked.
    """
    import verify_bundle

    root = tmp_path / 'FlowPilot-0.1.0'
    app = root / 'MahiFlow'
    (app / '_internal').mkdir(parents=True)
    _write_frozen_executable(
        app / 'mahiflow',
        ['resource_rc', 'libmahi', 'mahiflow', 'widgets', 'flowpilot'],
        bootloader_bytes=4000)
    for binary_package in verify_bundle.REQUIRED_BINARY_PACKAGES:
        (app / '_internal' / binary_package).mkdir()
    plugins = app / '_internal' / 'PySide6' / 'plugins' / 'platforms'
    plugins.mkdir(parents=True)
    (plugins / 'libqxcb.so').write_text('plugin')

    tarball = tmp_path / 'FlowPilot-0.1.0-linux-x86_64.tar.gz'
    with tarfile.open(tarball, 'w:gz') as archive:
        archive.add(root, arcname=root.name)

    report = verify_bundle.Report()
    verify_bundle._check_tree(
        report, 'MahiFlow', verify_bundle._names_in(app),
        verify_bundle._module_names_in_archive(app), 'linux')
    assert not report.failures, report.failures

    assert verify_bundle.verify(tarball, 'linux') == 0


def test_the_executable_filename_does_not_satisfy_a_module_check(tmp_path):
    """A frozen executable must not prove a package is present by its own name.

    The MahiMesh executable is called `mahimesh`, so a bundle built without the
    mahimesh package passes any check that only looks at file names.
    """
    import verify_bundle

    app = tmp_path / 'MahiMesh' / '_internal'
    app.mkdir(parents=True)
    _write_frozen_executable(
        tmp_path / 'MahiMesh' / 'mahimesh', ['libmahi', 'widgets'],
        bootloader_bytes=4000)
    for binary_package in verify_bundle.REQUIRED_BINARY_PACKAGES:
        (app / binary_package).mkdir()

    report = verify_bundle.Report()
    verify_bundle._check_tree(
        report, 'MahiMesh', verify_bundle._names_in(tmp_path / 'MahiMesh'),
        verify_bundle._module_names_in_archive(tmp_path / 'MahiMesh'), 'linux')

    messages = ' '.join(message for message, _ in report.failures)
    assert 'module mahimesh is missing' in messages


def test_archive_wrapper_scripts_are_not_mistaken_for_application_trees(tmp_path):
    """The Linux tarball has `mahiflow` and `mahimesh` wrappers at its root.

    Detection by "this directory contains a file called mahiflow" therefore
    picked the archive root, which has no payload, and reported every module as
    missing — rejecting the real release artifact.
    """
    import tarfile
    import verify_bundle

    root = tmp_path / 'FlowPilot-0.1.0'
    for app, exe in (('MahiFlow', 'mahiflow'), ('MahiMesh', 'mahimesh')):
        bundle = root / app
        (bundle / '_internal').mkdir(parents=True)
        _write_frozen_executable(
            bundle / exe, verify_bundle.REQUIRED_MODULES_BY_APP[app],
            bootloader_bytes=4000)
        for binary_package in verify_bundle.REQUIRED_BINARY_PACKAGES:
            (bundle / '_internal' / binary_package).mkdir()
        plugins = bundle / '_internal' / 'PySide6' / 'plugins' / 'platforms'
        plugins.mkdir(parents=True)
        (plugins / 'libqxcb.so').write_text('plugin')

    # The wrappers that made the archive root look like a bundle.
    for wrapper in ('mahiflow', 'mahimesh'):
        path = root / wrapper
        path.write_text('#!/bin/sh\nexec "$(dirname "$0")/%s/%s" "$@"\n'
                        % ('MahiFlow' if wrapper == 'mahiflow' else 'MahiMesh', wrapper))
        path.chmod(0o755)

    tarball = tmp_path / 'FlowPilot-0.1.0-linux-x86_64.tar.gz'
    with tarfile.open(tarball, 'w:gz') as archive:
        archive.add(root, arcname=root.name)

    assert verify_bundle.verify(tarball, 'linux') == 0


def test_verifier_says_so_when_pyinstaller_is_missing(tmp_path, monkeypatch):
    """Reading the nested PYZ needs PyInstaller.

    Without it the verifier cannot see any pure-Python package, which looks
    identical to an empty bundle: the release job rejected a good artifact for
    exactly this reason, because it never installed PyInstaller. The cause has
    to be reported as such instead of as five missing modules.
    """
    import verify_bundle

    app = tmp_path / 'MahiFlow'
    (app / '_internal').mkdir(parents=True)
    _write_frozen_executable(
        app / 'mahiflow', verify_bundle.REQUIRED_MODULES_BY_APP['MahiFlow'],
        bootloader_bytes=4000)
    for binary_package in verify_bundle.REQUIRED_BINARY_PACKAGES:
        (app / '_internal' / binary_package).mkdir()

    monkeypatch.setattr(verify_bundle, '_carchive_reader', lambda: None)

    report = verify_bundle.Report()
    verify_bundle._check_tree(
        report, 'MahiFlow', verify_bundle._names_in(app),
        verify_bundle._module_names_in_archive(app), 'linux')

    messages = ' '.join(message for message, _ in report.failures)
    assert 'PyInstaller is not installed' in messages
