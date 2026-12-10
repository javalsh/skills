# install.ps1 — 安装 export-api skill（Windows PowerShell）
# 用法：在 skills 源仓库任意位置执行
#   PowerShell -ExecutionPolicy Bypass -File skills\backend\export-api\scripts\install.ps1

$ErrorActionPreference = "Stop"

$SkillName  = "export-api"
$SkillSrc   = Split-Path -Parent $PSScriptRoot
$InstallDir = "$env:USERPROFILE\.qoder\skills\$SkillName"

Write-Host "=== 安装 $SkillName ===" -ForegroundColor Cyan

# 1. 检查 python（skill 脚本仅使用 Python 标准库，无需 pip/uv/venv）
$PythonCmd = $null
foreach ($cmd in @("python3", "python")) {
    if (Get-Command $cmd -ErrorAction SilentlyContinue) {
        $ver = & $cmd --version 2>&1
        if ($ver -match "Python 3") { $PythonCmd = $cmd; break }
    }
}
if (-not $PythonCmd) {
    Write-Error "Error: Python 3.x 未安装，请先安装：https://www.python.org/downloads/"
    exit 1
}
Write-Host "✓ $PythonCmd $(& $PythonCmd --version 2>&1)"

# 2. 目标目录已存在时先清空，保证幂等
if (Test-Path $InstallDir) {
    Write-Host "  目标目录已存在，先清空：$InstallDir"
    Remove-Item -Recurse -Force $InstallDir
}
New-Item -ItemType Directory -Force $InstallDir | Out-Null

# 3. 拷贝 skill 文件（排除 __pycache__ / *.pyc / .DS_Store 临时产物）
Get-ChildItem -Path $SkillSrc -Recurse -Force |
    Where-Object {
        $_.FullName -notmatch '\\__pycache__(\\|$)' -and $_.Extension -ne '.pyc' -and $_.Name -ne '.DS_Store'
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
Write-Host "✓ 已安装到 $InstallDir"

# 4. 冒烟验证：确保核心脚本可导入并展示 --help
# 用 -B 禁止生成 .pyc，避免在安装目录里留下 __pycache__
& $PythonCmd -B "$InstallDir\scripts\gen_postman.py" --help *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Error "Error: 安装后自检失败，gen_postman.py --help 无法执行"
    exit 1
}
Write-Host "✓ 自检通过：gen_postman.py --help 可正常输出"

Write-Host ""
Write-Host "=== 安装完成 ===" -ForegroundColor Green
Write-Host "使用方式："
Write-Host "  1) 重启 Qoder 会话，让 skill 出现在可用列表中"
Write-Host "  2) 在 Java 工程根目录告诉 AI：「扫描当前工程生成 Postman Collection」"
Write-Host "  3) 或直接运行：$PythonCmd `"$InstallDir\scripts\gen_postman.py`" --all"
