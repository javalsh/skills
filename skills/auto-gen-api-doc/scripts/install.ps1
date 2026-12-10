# Install auto-gen-api-doc skill for Windows PowerShell.
# Run from hunter-dev-skills repository root:
#   PowerShell -ExecutionPolicy Bypass -File skills\backend\auto-gen-api-doc\scripts\install.ps1

$ErrorActionPreference = "Stop"

$SkillName = "auto-gen-api-doc"
$SkillSrc = Split-Path -Parent $PSScriptRoot
$InstallDir = Join-Path $env:USERPROFILE ".qoder\skills\$SkillName"
$GenApiDocDir = Join-Path $env:USERPROFILE ".qoder\skills\gen-api-doc"

Write-Host "=== Installing $SkillName ===" -ForegroundColor Cyan

$PythonCmd = $null
foreach ($cmd in @("py -3", "python", "python3")) {
    try {
        if ($cmd -eq "py -3") {
            $ver = & py -3 --version 2>&1
        } else {
            $found = Get-Command $cmd -ErrorAction SilentlyContinue
            if (-not $found) { continue }
            $ver = & $cmd --version 2>&1
        }
        if ($LASTEXITCODE -eq 0 -and $ver -match "Python 3") {
            $PythonCmd = $cmd
            break
        }
    } catch {
        continue
    }
}
if (-not $PythonCmd) {
    Write-Error "Error: Python 3.x is required. Install it from https://www.python.org/downloads/."
    exit 1
}
Write-Host "OK: $PythonCmd"

New-Item -ItemType Directory -Force $InstallDir | Out-Null
Copy-Item -Recurse -Force "$SkillSrc\*" $InstallDir
Write-Host "OK: installed to $InstallDir"

if (-not (Test-Path $GenApiDocDir)) {
    Write-Warning "gen-api-doc was not found at $GenApiDocDir. Install it or set GEN_API_DOC_SKILL_DIR before rendering or publishing."
}

Write-Host ""
Write-Host "=== Install complete ===" -ForegroundColor Green
Write-Host "Usage: in a Java project root, ask the agent to auto-generate API docs from the current branch."
