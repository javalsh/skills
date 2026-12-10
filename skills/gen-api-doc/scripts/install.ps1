# install.ps1 — 安装 gen-api-doc skill（Windows PowerShell）
# 用法：在 hunter-dev-skills 仓库根目录下执行
#   PowerShell -ExecutionPolicy Bypass -File skills\backend\gen-api-doc\scripts\install.ps1

$ErrorActionPreference = "Stop"

$SkillName = "gen-api-doc"
$SkillSrc  = Split-Path -Parent $PSScriptRoot
$InstallDir = "$env:USERPROFILE\.qoder\skills\$SkillName"

Write-Host "=== 安装 $SkillName ===" -ForegroundColor Cyan

# 1. 检查 python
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

# 2. 检查 uv
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Error @"
Error: uv 未安装，请运行以下命令安装后重试：
  powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
  安装后重启 PowerShell
"@
    exit 1
}
Write-Host "✓ uv $(uv --version 2>&1)"

# 3. 检查凭证文件
$CredFile = "$env:USERPROFILE\.zhaopin\credential"
if (-not (Test-Path $CredFile)) {
    Write-Warning @"
Warning: 凭证文件 ~/.zhaopin/credential 不存在
  请创建凭证文件后再使用本 skill：
    New-Item -ItemType Directory -Force "$env:USERPROFILE\.zhaopin"
    Set-Content "$env:USERPROFILE\.zhaopin\credential" "your_username:your_password"
"@
}

# 4. 复制 skill 文件
New-Item -ItemType Directory -Force $InstallDir | Out-Null
Copy-Item -Recurse -Force "$SkillSrc\*" $InstallDir
Write-Host "✓ 已安装到 $InstallDir"

# 5. 创建 venv 并预装依赖
Write-Host "正在安装 Python 依赖（jinja2、requests）..."
uv venv "$InstallDir\.venv" --quiet
uv pip install --python "$InstallDir\.venv\Scripts\python.exe" -r "$InstallDir\requirements.txt" --quiet
Write-Host "✓ 依赖安装完成"

Write-Host ""
Write-Host "=== 安装完成 ===" -ForegroundColor Green
Write-Host "使用方式：在 Java 工程根目录，告诉 AI：「给方法 <METHOD_NAME> 生成 wiki 文档，父页面 <PAGE_ID 或 URL>」"
