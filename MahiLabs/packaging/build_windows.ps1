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

# PyInstaller may be a console script on PATH or only importable as a module.
$PyInstaller = $null
if (Get-Command pyinstaller -ErrorAction SilentlyContinue) {
    $PyInstaller = @("pyinstaller")
} else {
    python -c "import PyInstaller" 2>$null
    if ($LASTEXITCODE -eq 0) { $PyInstaller = @("python", "-m", "PyInstaller") }
    else { Fail "PyInstaller not installed. Run: python -m pip install pyinstaller" }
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
    & $PyInstaller[0] $PyInstaller[1..($PyInstaller.Length-1)] (Join-Path $Here "MahiFlow.spec") --noconfirm --distpath $Dist --workpath $Build
    if ($LASTEXITCODE -ne 0) { Fail "PyInstaller failed for MahiFlow" }

    Say "Freezing MahiMesh"
    & $PyInstaller[0] $PyInstaller[1..($PyInstaller.Length-1)] (Join-Path $Here "MahiMesh.spec") --noconfirm --distpath $Dist --workpath $Build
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
    Say "Inno Setup not found — skipping the .exe installer"
    Write-Host "   Install it with: choco install innosetup -y"
}

# --------------------------------------------------------------------------
# 3. The MSI via WiX 4.
# --------------------------------------------------------------------------
Say "Building the MSI"
$dotnet = Get-Command dotnet -ErrorAction SilentlyContinue
if ($dotnet) {
    # WiX 4 is a dotnet tool; restoring it here rather than assuming the runner
    # pre-installed it keeps the script usable on a developer machine too.
    $wix = Get-Command wix -ErrorAction SilentlyContinue
    if (-not $wix) {
        Say "Installing wix as a dotnet tool"
        dotnet tool install --global wix --version 4.* 2>&1 | Out-Null
        $env:PATH = "$env:USERPROFILE\.dotnet\tools;$env:PATH"
        $wix = Get-Command wix -ErrorAction SilentlyContinue
    }

    if ($wix) {
        $wxs = Join-Path $Here "FlowPilot.wxs"
        # Harvest the frozen trees into WiX components. -cg names the component
        # group so the .wxs can reference it; -srd keeps files under the install
        # root instead of absolute build paths.
        $harvest = Join-Path $Here "harvest.wxs"
        wix extension add WixToolset.Heat 2>&1 | Out-Null
        heat dir (Join-Path $Dist "MahiFlow") -cg MahiFlowFiles -dr INSTALLFOLDER ^
             -gg -g1 -sfrag -srd -sreg -var var.MahiFlowSource -out $harvest
        if ($LASTEXITCODE -ne 0) { Fail "WiX heat failed" }

        wix build $wxs -d MahiFlowSource=(Join-Path $Dist "MahiFlow") ^
            -d MahiMeshSource=(Join-Path $Dist "MahiMesh") ^
            -d Version=$Version ^
            -o (Join-Path $Dist "FlowPilot-$Version-windows-x64.msi")
        if ($LASTEXITCODE -ne 0) { Fail "WiX build failed" }
        $msi = Join-Path $Dist "FlowPilot-$Version-windows-x64.msi"
        if (Test-Path $msi) {
            $produced += $msi
            Say "MSI built: $msi"
        } else {
            Fail "WiX reported success but produced no MSI"
        }
    } else {
        Say "WiX could not be installed — skipping the .msi"
    }
} else {
    Say ".NET SDK not found — skipping the .msi"
    Write-Host "   The MSI is built by the Windows job in CI, which has the SDK."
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
