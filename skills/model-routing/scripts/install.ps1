# install.ps1 - Install model-routing skill into local Qoder skills directory
# Usage from the skills source repository root:
#   PowerShell -ExecutionPolicy Bypass -File skills\general\model-routing\scripts\install.ps1

$ErrorActionPreference = "Stop"

$SkillName = "model-routing"
$SkillSrc = Split-Path -Parent $PSScriptRoot
$InstallDir = Join-Path $env:USERPROFILE ".qoder\skills\$SkillName"

Write-Host "=== Installing $SkillName ===" -ForegroundColor Cyan

New-Item -ItemType Directory -Force $InstallDir | Out-Null
Get-ChildItem -Path $SkillSrc -Recurse -Force |
    Where-Object {
        $_.FullName -notmatch '\\__pycache__(\\|$)' -and $_.Extension -ne '.pyc' -and $_.Name -ne '.gitkeep'
    } |
    ForEach-Object {
        $rel = $_.FullName.Substring($SkillSrc.Length).TrimStart('\')
        $dest = Join-Path $InstallDir $rel
        if ($_.PSIsContainer) {
            New-Item -ItemType Directory -Force $dest | Out-Null
        } else {
            $destParent = Split-Path -Parent $dest
            if (-not (Test-Path $destParent)) {
                New-Item -ItemType Directory -Force $destParent | Out-Null
            }
            Copy-Item -Force $_.FullName $dest
        }
    }
Write-Host "[OK] Installed to $InstallDir"

$PythonCmd = $null
$PythonArgs = @()
$candidates = @(
    @{ Cmd = "python"; Args = @() },
    @{ Cmd = "py"; Args = @("-3") },
    @{ Cmd = "python3"; Args = @() }
)
foreach ($candidate in $candidates) {
    $cmd = $candidate.Cmd
    $args = $candidate.Args
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        continue
    }
    try {
        $ver = & $cmd @args --version 2>&1
        if ($LASTEXITCODE -eq 0 -and $ver -match "Python 3") {
            $PythonCmd = $cmd
            $PythonArgs = $args
            break
        }
    } catch {
        continue
    }
}

if ($PythonCmd) {
    & $PythonCmd @PythonArgs -B "$InstallDir\scripts\route.py" --list *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Error: post-install check failed: scripts\route.py --list"
        exit 1
    }
    Write-Host "[OK] route.py self-check passed"
} else {
    Write-Host "Warning: Python 3 was not detected. @model-routing can load, but scripts\route.py cannot run."
}

Write-Host ""
Write-Host "=== Install complete ===" -ForegroundColor Green
Write-Host "Usage: restart Qoder session, then type @model-routing with the task to split and route."
Write-Host 'Compatibility: $model-routing remains in agents/openai.yaml for repository validation.'
