# Build the Windows distributions: installer (.exe) and MSI (.msi).
#
#   powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Version 0.1.0
#
# Run from MahiLabs\. Requires Python 3.11 on PATH, and either Inno Setup 6
# (iscc.exe) for the .exe or the .NET SDK (dotnet) for the .msi. Missing
# toolchains are skipped, not silently ignored: this script tells you which
# artifacts it produced and which it did not.
#
# Output goes to packaging\dist\.

param(
    [string]$Version = "0.1.0",
    [switch]$SkipFreeze
)

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Here           # MahiLabs\
$Dist = Join-Path $Here "dist"
$Build = Join-Path $Here "build"

function Say($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }
# Annotations are the only channel readable from the API when this runs in CI,
# so every failure names the stage it came from.
function Fail($msg) {
    Write-Host "`n!! $msg" -ForegroundColor Red
    Write-Host "::error title=Windows build::$msg"
    exit 1
}

# PyInstaller may be a console script on PATH or only importable as a module,
# so the command and its leading arguments are kept apart. Slicing a combined
# array to split them is what produced `pyinstaller pyinstaller MahiFlow.spec`:
# on a one-element array the slice returns the element again.
$PyInstallerExe = $null
$PyInstallerArgs = @()
if (Get-Command pyinstaller -ErrorAction SilentlyContinue) {
    $PyInstallerExe = "pyinstaller"
} else {
    python -c "import PyInstaller" 2>$null
    if ($LASTEXITCODE -eq 0) {
        $PyInstallerExe = "python"
        $PyInstallerArgs = @("-m", "PyInstaller")
    } else {
        Fail "PyInstaller not installed. Run: python -m pip install pyinstaller"
    }
}

Set-Location $Root

# --------------------------------------------------------------------------
# 0. Preconditions.
# --------------------------------------------------------------------------
Say "Checking generated sources"
if (-not (Test-Path "resource_rc.py")) { Fail "resource_rc.py missing. Run: pyside6-rcc resource.qrc -o resource_rc.py" }
if (-not (Test-Path "mahiflow\view\main_window\main_window_ui.py")) { Fail "UI files missing. Run: python convertUi.py" }
foreach ($qss in @("ElegantDark.qss", "ElegantLight.qss")) {
    $p = Join-Path "resources" $qss
    if (-not (Test-Path $p) -or (Get-Item $p).Length -eq 0) { Fail "resources\$qss missing or empty" }
}

# --------------------------------------------------------------------------
# 1. Freeze.
# --------------------------------------------------------------------------
if ($SkipFreeze) {
    Say "Skipping the freeze; reusing $Dist"
} else {
    Say "Freezing MahiFlow"
    & $PyInstallerExe @PyInstallerArgs (Join-Path $Here "MahiFlow.spec") --noconfirm --distpath $Dist --workpath $Build
    if ($LASTEXITCODE -ne 0) { Fail "PyInstaller failed for MahiFlow" }

    Say "Freezing MahiMesh"
    & $PyInstallerExe @PyInstallerArgs (Join-Path $Here "MahiMesh.spec") --noconfirm --distpath $Dist --workpath $Build
    if ($LASTEXITCODE -ne 0) { Fail "PyInstaller failed for MahiMesh" }
}

if (-not (Test-Path (Join-Path $Dist "MahiFlow\mahiflow.exe"))) { Fail "MahiFlow.exe was not produced" }
if (-not (Test-Path (Join-Path $Dist "MahiMesh\mahimesh.exe"))) { Fail "MahiMesh.exe was not produced" }

Say "Verifying the frozen trees"
python (Join-Path $Root "tools\verify_bundle.py") (Join-Path $Dist "MahiFlow") --platform windows
if ($LASTEXITCODE -ne 0) { Fail "MahiFlow bundle verification failed" }
python (Join-Path $Root "tools\verify_bundle.py") (Join-Path $Dist "MahiMesh") --platform windows
if ($LASTEXITCODE -ne 0) { Fail "MahiMesh bundle verification failed" }

$produced = @()

# --------------------------------------------------------------------------
# 2. The installer (.exe) via Inno Setup.
# --------------------------------------------------------------------------
Say "Building the setup executable"
$iscc = $null
foreach ($candidate in @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "iscc.exe")) {
    if ($candidate -eq "iscc.exe") {
        $cmd = Get-Command iscc.exe -ErrorAction SilentlyContinue
        if ($cmd) { $iscc = $cmd.Source }
    } elseif (Test-Path $candidate) {
        $iscc = $candidate
    }
}

if ($iscc) {
    & $iscc (Join-Path $Here "FlowPilot.iss") "/DAppVersion=$Version"
    if ($LASTEXITCODE -ne 0) { Fail "Inno Setup failed" }
    $setup = Join-Path $Dist "FlowPilot-$Version-windows-x64-setup.exe"
    if (Test-Path $setup) {
        $produced += $setup
        Say "Installer built: $setup"
    } else {
        Fail "Inno Setup reported success but produced no installer"
    }
} else {
    Fail "Inno Setup (iscc.exe) not found; install it with: choco install innosetup -y"
}

# --------------------------------------------------------------------------
# 3. The MSI via WiX 5.
# --------------------------------------------------------------------------
Say "Building the MSI"
$dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
if ($dotnet) {
    # WiX 5 is a dotnet tool. v5 rather than v4 because v5's <Files> element
    # harvests the frozen trees directly: v4 has no such element, and its Heat
    # tool is a separate NuGet package with a different command line. Using v5
    # removes both a tool and a code-generation step from the build.
    $wix = Get-Command wix -ErrorAction SilentlyContinue
    if (-not $wix) {
        Say "Installing wix as a dotnet tool"
        dotnet tool install --global wix --version 5.* 2>&1 | Out-Null
        $env:PATH = "$env:USERPROFILE\.dotnet\tools;$env:PATH"
        $wix = Get-Command wix -ErrorAction SilentlyContinue
    }
    if (-not $wix) {
        # The MSI is a required artifact, so this is a failure and not a note.
        Fail "wix could not be installed; the MSI cannot be built without it"
    }

    # These directories are bind paths: FlowPilot.wxs refers to them as
    # $(var.MahiFlowSource) and $(var.MahiMeshSource). They must be absolute and
    # must end with a separator, because the WiX source appends the ** wildcard
    # directly to the variable. A path without the trailing separator makes the
    # harvester look for a file named after the directory itself.
    $wxs = Join-Path $Here "FlowPilot.wxs"
    $msi = Join-Path $Dist "FlowPilot-$Version-windows-x64.msi"
    if (Test-Path $msi) { Remove-Item $msi -Force }

    $bindPaths = [ordered]@{
        MahiFlowSource = (Join-Path $Dist "MahiFlow") + [IO.Path]::DirectorySeparatorChar
        MahiMeshSource = (Join-Path $Dist "MahiMesh") + [IO.Path]::DirectorySeparatorChar
        IconSource     = (Join-Path $Root "resources\mahiflow.ico")
        Version        = $Version
    }
    foreach ($name in @("MahiFlowSource", "MahiMeshSource")) {
        $directory = $bindPaths[$name]
        if (-not (Test-Path $directory)) { Fail "$name points at a missing directory: $directory" }
        if (-not (Get-ChildItem $directory -Recurse -File | Select-Object -First 1)) {
            Fail "$name is empty: $directory"
        }
    }

    # Built as explicit strings. A bare token like -d Name=(Join-Path $a $b) is
    # not an expression in PowerShell argument mode, so the parentheses and the
    # path can reach wix as separate, literal words.
    $wixArgs = @("build", $wxs)
    foreach ($name in $bindPaths.Keys) { $wixArgs += @("-d", "$name=$($bindPaths[$name])") }
    $wixArgs += @("-o", $msi)

    Say "Running: wix $($wixArgs -join ' ')"
    & wix @wixArgs
    if ($LASTEXITCODE -ne 0) { Fail "wix build failed; no MSI was produced" }
    if (-not (Test-Path $msi)) { Fail "wix reported success but produced no MSI" }

    $produced += $msi
    Say "MSI built: $msi"
} else {
    # Not a warning: CI has the SDK, and a release without the MSI does not
    # meet the requirement that both installers ship.
    Fail ".NET SDK not found, so the MSI cannot be built"
}

# --------------------------------------------------------------------------
# 4. Report.
# --------------------------------------------------------------------------
Say "Artifacts"
if ($produced.Count -eq 0) {
    Fail "no release artifacts were produced"
}
foreach ($f in $produced) {
    $size = [math]::Round((Get-Item $f).Length / 1MB, 1)
    Write-Host ("  {0,-56} {1} MB" -f (Split-Path -Leaf $f), $size)
}
Write-Host "`nUpload the artifacts in packaging\dist\ to a GitHub release."
