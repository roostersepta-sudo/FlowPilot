"""Static checks on the Windows installer sources.

None of these tools (Inno Setup, WiX, PowerShell) can run on Linux, so the
Windows build is only exercised in CI. The defects below are the ones that have
actually cost a CI run: a PowerShell script that never parsed, a WiX file that
referenced a component group nothing defined, and a preprocessor variable the
build never supplied.
"""
import re
from pathlib import Path

PACKAGING = Path(__file__).resolve().parents[2] / 'packaging'
PS1 = PACKAGING / 'build_windows.ps1'
WXS = PACKAGING / 'FlowPilot.wxs'
ISS = PACKAGING / 'FlowPilot.iss'


def test_powershell_does_not_use_cmd_continuations():
    """`^` continues a line in cmd.exe, not in PowerShell.

    A single stray `^` makes the whole script fail to parse, so no installer is
    produced at all and the only diagnostic is a parse error.
    """
    offenders = [number for number, line in enumerate(PS1.read_text().splitlines(), 1)
                 if line.rstrip().endswith(' ^')]
    assert offenders == [], f'cmd-style continuations at lines {offenders}'


def test_wix_references_only_component_groups_it_defines():
    text = WXS.read_text()
    defined = set(re.findall(r'<ComponentGroup\s+Id="([^"]+)"', text))
    referenced = set(re.findall(r'<ComponentGroupRef\s+Id="([^"]+)"', text))
    assert referenced <= defined, f'referenced but not defined: {referenced - defined}'


def test_wix_variables_are_all_supplied_by_the_build():
    """Every $(var.X) in the WiX source needs a -d X= on the wix command line."""
    used = set(re.findall(r'\$\(var\.([A-Za-z0-9_]+)\)', WXS.read_text()))
    script = PS1.read_text()
    supplied = set(re.findall(r'-d\s+([A-Za-z0-9_]+)=', script))
    # The bind paths are also supplied as a table that -d is generated from.
    table = re.search(r'\$bindPaths = \[ordered\]@\{(.*?)\n\}', script, re.DOTALL)
    if table:
        supplied |= set(re.findall(r'^\s*([A-Za-z0-9_]+)\s*=', table.group(1), re.MULTILINE))
    assert used <= supplied, f'never supplied by build_windows.ps1: {used - supplied}'


def test_inno_setup_inputs_exist():
    """iscc stops at the first missing Source or LicenseFile, so check them here."""
    text = ISS.read_text()
    references = re.findall(r'^\s*(?:Source|LicenseFile|SetupIconFile)\s*:\s*"?([^";]+)"?',
                            text, re.MULTILINE)
    references += re.findall(r'^(?:LicenseFile|SetupIconFile)=(.+)$', text, re.MULTILINE)

    missing = []
    for reference in (ref.strip() for ref in references):
        if '*' in reference:
            # A wildcard refers to the frozen tree, which only exists after a build.
            continue
        # Inno Setup paths are Windows paths; this suite also runs on Linux.
        local = reference.replace(chr(92), '/')
        if not (PACKAGING / local).resolve().exists():
            missing.append(reference)
    assert missing == [], f'FlowPilot.iss refers to missing files: {missing}'


def test_pyinstaller_command_is_not_split_by_slicing():
    """Slicing a command array to separate it from its arguments is a footgun.

    `$cmd[1..($cmd.Length-1)]` on a one-element array returns element 0 again,
    so the invocation became `pyinstaller pyinstaller MahiFlow.spec` and
    PyInstaller reported 'Script file pyinstaller does not exist'.
    """
    text = PS1.read_text()
    assert '$PyInstaller[' not in text
    assert '$PyInstallerExe @PyInstallerArgs' in text


def test_harvested_directories_are_passed_with_a_trailing_separator():
    """`<Files Include="$(var.X)**">` needs X to end with a separator.

    Without it the harvester looks for a file named after the directory and the
    build fails with WIX0103 "Cannot find the input file '<dir>'".
    """
    text = PS1.read_text()
    assert 'DirectorySeparatorChar' in text
    assert 'MahiFlowSource = (Join-Path $Dist "MahiFlow") + [IO.Path]::DirectorySeparatorChar' in text


def test_wix_files_wildcards_are_not_escaped():
    """The wildcard must reach WiX as `**`, directly after the variable."""
    includes = re.findall(r'<Files Include="([^"]+)"', WXS.read_text())
    assert includes, 'no <Files> element to harvest the frozen trees'
    for include in includes:
        assert include.endswith(')**'), include
        assert chr(92) not in include, include
