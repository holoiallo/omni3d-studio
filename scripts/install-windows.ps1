<#
.SYNOPSIS
    Omni3D Studio Windows Bootstrap Installer (PowerShell 5.1 & 7+ compatible).
.DESCRIPTION
    Installs Omni3D Studio into an isolated O3D_HOME virtual environment (default: %USERPROFILE%\.omni3d),
    optionally provisions on-demand 3D software (Blender, FFmpeg, gltfpack, Godot,
    Rhubarb Lip Sync, Brush 3DGS, Python physics/CAD/mesh engines) and curated CC0 starter asset packs,
    registers detected AI Agent Harnesses, and safely adds `o3d` to Windows User PATH.
.EXAMPLE
    # Interactive wizard (recommended for first-time Windows users)
    .\scripts\install-windows.ps1

.EXAMPLE
    # Non-interactive standard install + core 3D software (Blender + FFmpeg + gltfpack) + starter HDRI/PBR
    .\scripts\install-windows.ps1 -NonInteractive -Profile standard -Software "core" -Assets "studio-hdri,pbr-essentials"

.EXAMPLE
    # One-liner from GitHub (clones into %USERPROFILE%\omni3d-studio)
    irm https://raw.githubusercontent.com/holoiallo/omni3d-studio/main/scripts/install-windows.ps1 | iex
#>

[CmdletBinding()]
param(
    [ValidateSet("lite", "standard", "studio", "cloud")]
    [string]$Profile = "standard",

    [string]$RepoUrl = "https://github.com/holoiallo/omni3d-studio.git",

    [string]$InstallDir = "",

    [string]$HomeDir = "",

    [string]$Software = "",

    [string]$Assets = "",

    [ValidateSet("1k", "2k")]
    [string]$AssetRes = "1k",

    [string]$Harnesses = "detected",

    [switch]$SkipPath,

    [switch]$NonInteractive,

    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

function Write-Banner {
    Write-Host ""
    Write-Host "==============================================================" -ForegroundColor Cyan
    Write-Host "  Omni3D Studio - Windows Installer (MIT / Hardware-Decoupled)" -ForegroundColor Cyan
    Write-Host "==============================================================" -ForegroundColor Cyan
    Write-Host ""
}

function Find-Python312Plus {
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($ver in @("-3.12", "-3.13", "-3")) {
            try {
                $out = & py $ver -c "import sys; print(sys.executable); print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
                if ($LASTEXITCODE -eq 0 -and $out.Count -ge 2) {
                    $exe = $out[0].Trim()
                    $vparts = $out[1].Trim().Split(".")
                    if ([int]$vparts[0] -gt 3 -or ([int]$vparts[0] -eq 3 -and [int]$vparts[1] -ge 12)) {
                        return $exe
                    }
                }
            } catch {}
        }
    }
    foreach ($cmdName in @("python", "python3")) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmd) {
            try {
                $out = & $cmd.Source -c "import sys; print(sys.executable); print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
                if ($LASTEXITCODE -eq 0 -and $out.Count -ge 2) {
                    $exe = $out[0].Trim()
                    $vparts = $out[1].Trim().Split(".")
                    if ([int]$vparts[0] -gt 3 -or ([int]$vparts[0] -eq 3 -and [int]$vparts[1] -ge 12)) {
                        return $exe
                    }
                }
            } catch {}
        }
    }
    return $null
}

function Ensure-RepoRoot {
    param([string]$RequestedDir, [string]$Url, [bool]$IsDryRun)

    # Check if script is running from inside an existing clone
    if ($PSScriptRoot) {
        $parentDir = Split-Path -Parent $PSScriptRoot
        if ((Test-Path (Join-Path $parentDir "pyproject.toml")) -and (Test-Path (Join-Path $parentDir "o3d\cli.py"))) {
            return $parentDir
        }
    }
    if ((Test-Path (Join-Path (Get-Location).Path "pyproject.toml")) -and (Test-Path (Join-Path (Get-Location).Path "o3d\cli.py"))) {
        return (Get-Location).Path
    }

    $target = if ($RequestedDir) { $RequestedDir } else { Join-Path $env:USERPROFILE "omni3d-studio" }
    if ((Test-Path (Join-Path $target "pyproject.toml")) -and (Test-Path (Join-Path $target "o3d\cli.py"))) {
        Write-Host "[OK] Found existing Omni3D Studio repo at $target" -ForegroundColor Green
        return $target
    }

    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        throw "Git is not installed. Install Git first ('winget install --id Git.Git -e') and re-run."
    }

    if ($IsDryRun) {
        Write-Host "[DRY-RUN] Would clone $Url -> $target" -ForegroundColor Yellow
        return $target
    }

    Write-Host "[STEP] Cloning Omni3D Studio into $target ..." -ForegroundColor Cyan
    & git clone --depth 1 $Url $target
    if ($LASTEXITCODE -ne 0) {
        throw "git clone failed with exit code $LASTEXITCODE"
    }
    return $target
}

function Prompt-InteractiveChoices {
    Write-Host "Select installation profile:" -ForegroundColor Yellow
    Write-Host "  [1] standard (Recommended) - Full Python 3D/CAD/USD/EXR/Audio toolchain (~1-2 min)"
    Write-Host "  [2] lite                   - Minimal core CLI + MCP + Hub (fastest)"
    Write-Host "  [3] studio                 - Standard + HuggingFace Hub for local AI-3D"
    $pChoice = Read-Host "Profile [1/2/3, default=1]"
    switch ($pChoice.Trim()) {
        "2" { $script:Profile = "lite" }
        "3" { $script:Profile = "studio" }
        default { $script:Profile = "standard" }
    }

    Write-Host ""
    Write-Host "Optional 3D Software & Engines (comma-separated numbers, Enter to skip):" -ForegroundColor Yellow
    Write-Host "  [1] core           - Blender (>=4.2) + FFmpeg + gltfpack (winget / portable)"
    Write-Host "  [2] cad            - Build123d / Manifold3D / CoACD (parametric STEP/STL/USD)"
    Write-Host "  [3] mesh           - PyMeshLab / Open3D / xatlas / gltfpack"
    Write-Host "  [4] lookdev        - Photo-to-PBR + Mitsuba 3 + Blender GPU EXR Compositor"
    Write-Host "  [5] vfx            - MuJoCo + Houdini Apprentice guide (+ optional Genesis/PyChrono)"
    Write-Host "  [6] realtime       - Godot 4 + Brush (3DGS) + gltfpack"
    Write-Host "  [7] character      - Rhubarb Lip Sync + PyMeshLab (+ optional FlowHMR/HY-Motion/libuipc)"
    Write-Host "  [8] photogrammetry - pycolmap + Brush (3DGS)"
    $sChoice = Read-Host "Software presets (e.g. 1 or 1,2,4 | Enter=skip)"
    if ($sChoice.Trim()) {
        $map = @{
            "1" = "core"; "2" = "cad"; "3" = "mesh"; "4" = "lookdev";
            "5" = "vfx"; "6" = "realtime"; "7" = "character"; "8" = "photogrammetry"
        }
        $picked = @()
        foreach ($tok in ($sChoice -split ",")) {
            $k = $tok.Trim()
            if ($map.ContainsKey($k)) { $picked += $map[$k] }
            elseif ($k) { $picked += $k }
        }
        $script:Software = ($picked -join ",")
    }

    Write-Host ""
    Write-Host "Optional CC0 Starter Asset Packs (stored in O3D_HOME\hub-cache, never bloats repo):" -ForegroundColor Yellow
    Write-Host "  [1] studio-hdri    - 3 CC0 studio/outdoor/night HDRIs (Poly Haven, ~15-40 MB)"
    Write-Host "  [2] pbr-essentials - 4 CC0 PBR materials (concrete/metal/wood/rock, ~25-60 MB)"
    Write-Host "  [3] sfx-starter    - 4 CC0 Foley & ambience audio stems (~2-15 MB)"
    Write-Host "  [4] vdb-starter    - CC0 OpenVDB smoke/cloud reference volume (~10-35 MB)"
    Write-Host "  [A] all            - Download all 4 CC0 starter packs"
    $aChoice = Read-Host "Asset packs (e.g. 1,2 or A | Enter=skip)"
    if ($aChoice.Trim()) {
        $amap = @{
            "1" = "studio-hdri"; "2" = "pbr-essentials"; "3" = "sfx-starter"; "4" = "vdb-starter"; "a" = "all"
        }
        $apicked = @()
        foreach ($tok in ($aChoice -split ",")) {
            $k = $tok.Trim()
            if ($amap.ContainsKey($k)) { $apicked += $amap[$k] }
            elseif ($k) { $apicked += $k }
        }
        $script:Assets = ($apicked -join ",")
    }

    Write-Host ""
    Write-Host "AI Agent Harness Registration:" -ForegroundColor Yellow
    Write-Host "  [1] detected (Recommended) - Auto-register only harnesses already installed on this PC"
    Write-Host "  [2] all                    - Register all 8 harnesses (Antigravity/Claude/Codex/Cursor/Windsurf/Cline/OpenCode/WorkBuddy)"
    Write-Host "  [3] skip                   - Skip harness registration for now"
    $hChoice = Read-Host "Harnesses [1/2/3, default=1]"
    switch ($hChoice.Trim()) {
        "2" { $script:Harnesses = "all" }
        "3" { $script:Harnesses = "skip" }
        default { $script:Harnesses = "detected" }
    }
}

Write-Banner

# 1. Verify or install Python 3.12+
$pyExe = Find-Python312Plus
if (-not $pyExe) {
    Write-Host "[WARN] Python 3.12+ not found on PATH." -ForegroundColor Yellow
    if ($DryRun) {
        Write-Host "[DRY-RUN] Would install Python 3.12 via winget ('winget install --id Python.Python.3.12 -e')" -ForegroundColor Yellow
        $pyExe = "python"
    } elseif (Get-Command winget -ErrorAction SilentlyContinue) {
        $doInstall = $NonInteractive
        if (-not $NonInteractive) {
            $ans = Read-Host "Install Python 3.12 via winget now? [Y/n]"
            $doInstall = ($ans.Trim() -eq "" -or $ans.Trim().ToLower() -eq "y")
        }
        if ($doInstall) {
            & winget install --id Python.Python.3.12 -e --accept-package-agreements --accept-source-agreements
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
            $pyExe = Find-Python312Plus
        }
    }
    if (-not $pyExe) {
        throw "Python >= 3.12 is required. Install from https://www.python.org/downloads/ (check 'Add python.exe to PATH') and re-run."
    }
}
Write-Host "[OK] Using Python: $pyExe" -ForegroundColor Green

# 2. Resolve or clone repo
$repoRoot = Ensure-RepoRoot -RequestedDir $InstallDir -Url $RepoUrl -IsDryRun ([bool]$DryRun)
Write-Host "[OK] Repo root: $repoRoot" -ForegroundColor Green

# 3. Interactive choices (if not NonInteractive and no explicit software/assets flags provided)
if (-not $NonInteractive -and -not $Software -and -not $Assets) {
    Prompt-InteractiveChoices
}

# 4. Run `o3d setup` via repository module (works before o3d is installed!)
$setupArgs = @("-X", "utf8", "-m", "o3d", "setup", "--profile", $Profile)
if ($HomeDir) { $setupArgs += @("--home", $HomeDir) }
if ($Software) { $setupArgs += @("--software", $Software) }
if ($Assets) { $setupArgs += @("--assets", $Assets, "--asset-res", $AssetRes) }
if (-not $SkipPath) { $setupArgs += "--add-to-path" }
if ($DryRun) { $setupArgs += "--dry-run" }

Write-Host ""
Write-Host "[STEP] Running Omni3D Studio setup ($Profile)..." -ForegroundColor Cyan
$env:PYTHONPATH = $repoRoot
& $pyExe @setupArgs
if ($LASTEXITCODE -ne 0) {
    throw "o3d setup failed with exit code $LASTEXITCODE"
}

# Resolve venv python for harness install & doctor
$resolvedHome = if ($HomeDir) { $HomeDir } elseif ($env:O3D_HOME) { $env:O3D_HOME } else { Join-Path $env:USERPROFILE ".omni3d" }
$venvPy = Join-Path $resolvedHome "venv\Scripts\python.exe"
$runnerPy = if ((Test-Path $venvPy) -and (-not $DryRun)) { $venvPy } else { $pyExe }

# 5. Register AI Agent Harnesses
if ($Harnesses -and $Harnesses.ToLower() -ne "skip") {
    Write-Host ""
    Write-Host "[STEP] Registering AI Agent Harnesses ($Harnesses)..." -ForegroundColor Cyan
    $instArgs = @("-X", "utf8", (Join-Path $repoRoot "install.py"))
    if ($Harnesses.ToLower() -eq "detected") {
        $instArgs += @("--target", "all", "--detected-only", "--force")
    } else {
        $instArgs += @("--target", $Harnesses, "--force")
    }
    if ($DryRun) { $instArgs += "--dry-run" }
    & $runnerPy @instArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Harness registration failed with exit code $LASTEXITCODE"
    }
}

# 6. Run environment doctor check
if (-not $DryRun) {
    Write-Host ""
    Write-Host "[STEP] Running environment health check (o3d doctor)..." -ForegroundColor Cyan
    & $runnerPy -X utf8 -m o3d doctor
}

Write-Host ""
Write-Host "==============================================================" -ForegroundColor Green
Write-Host "  Omni3D Studio installation finished!" -ForegroundColor Green
Write-Host "  O3D_HOME : $resolvedHome" -ForegroundColor Green
Write-Host "  CLI      : Open a NEW terminal and run 'o3d doctor'" -ForegroundColor Green
Write-Host "  Software : o3d setup --list-software" -ForegroundColor Green
Write-Host "  Assets   : o3d hub bootstrap --list  |  o3d hub mount <dir>" -ForegroundColor Green
Write-Host "==============================================================" -ForegroundColor Green
