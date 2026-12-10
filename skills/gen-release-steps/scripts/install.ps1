# install.ps1 — 安装 gen-release-steps skill（Windows PowerShell）
# 用法：在 hunter-dev-skills 仓库任意位置执行
#   PowerShell -ExecutionPolicy Bypass -File skills\backend\gen-release-steps\scripts\install.ps1

$ErrorActionPreference = "Stop"

$SkillName  = "gen-release-steps"
$SkillSrc   = Split-Path -Parent $PSScriptRoot
$InstallDir = "$env:USERPROFILE\.qoder\skills\$SkillName"

Write-Host "=== 安装 $SkillName ===" -ForegroundColor Cyan

# 1. python 是硬依赖：collect_diff / report / db_schema_check 全是纯标准库，
#    故它们的 --help 不需要任何第三方库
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

# 2. uv 只影响 render / preview / publish（需要 jinja2、requests）：缺失只告警不中断。
#    硬依赖 uv 会让整份 skill 都装不上，而差异提取、数据库核对与平台核对这些
#    纯标准库步骤照样能用
$HasUv = $false
if (Get-Command "uv" -ErrorAction SilentlyContinue) {
    $HasUv = $true
    Write-Host "✓ uv $(uv --version 2>&1)"
} else {
    Write-Host "Warning: 未检测到 uv，渲染与发布（render/preview/publish）需要 jinja2 与 requests"
    Write-Host "  推荐装 uv：powershell -c `"irm https://astral.sh/uv/install.ps1 | iex`""
    Write-Host "  或改用 venv：$PythonCmd -m venv `$env:USERPROFILE\.venvs\grs"
    Write-Host "               `$env:USERPROFILE\.venvs\grs\Scripts\pip install -r `"$SkillSrc\requirements.txt`""
    Write-Host "    之后把 SKILL.md 中的「uv run --with jinja2 python3」换成该 venv 的 python"
}

# 3. 凭证缺失只提示：两者都允许降级，不该挡住安装
foreach ($f in @("$env:USERPROFILE\.zhaopin\credential", "$env:USERPROFILE\.zhaopin\apollo_secret")) {
    if (Test-Path $f) {
        Write-Host "✓ $f"
    } else {
        Write-Host "Warning: $f 不存在（依赖它的步骤会降级，可稍后补）"
    }
}
# team-profile.json 是团队约定覆盖，不存在才是常态（走内置默认值），因此不告警
if (Test-Path "$env:USERPROFILE\.zhaopin\team-profile.json") {
    Write-Host "✓ $env:USERPROFILE\.zhaopin\team-profile.json（团队约定覆盖，键说明见 references\team-profile.md）"
}

# 3.5 dws 是可选外部 CLI：仅 Step 3.6 用它把 Teambition 人员 ID 解析为姓名，缺失只降级
if (Get-Command dws -ErrorAction SilentlyContinue) {
    Write-Host "✓ dws（钉钉通讯录 CLI，Step 3.6 解析人员姓名用）"
} else {
    Write-Host "Warning: 未检测到 dws，Step 3.6 无法把 Teambition 人员 ID 解析为姓名，"
    Write-Host "  需求说明与上线通知里的人员字段会留空（其余步骤不受影响）"
}

# 3.6 ztc-db-query 是 Step 2.5 的软依赖：db_schema_check.py 经它的 dbserve.py 子进程走
#     DBServe 只读通道查 PRE 库。找不到只告警不中断——Step 2.5 会降级为 tool_missing，
#     DDL 留空交上线负责人在 wiki 补，其余步骤照常
$DbservePy = ""
if ($env:ZTC_DB_QUERY_SCRIPT -and (Test-Path $env:ZTC_DB_QUERY_SCRIPT)) {
    $DbservePy = $env:ZTC_DB_QUERY_SCRIPT
} elseif (Test-Path "$env:USERPROFILE\.qoder\skills\ztc-db-query\scripts\dbserve.py") {
    $DbservePy = "$env:USERPROFILE\.qoder\skills\ztc-db-query\scripts\dbserve.py"
} elseif (Test-Path "$SkillSrc\..\..\data\ztc-db-query\scripts\dbserve.py") {
    $DbservePy = "$SkillSrc\..\..\data\ztc-db-query\scripts\dbserve.py"
}
if ($DbservePy) {
    Write-Host "✓ ztc-db-query 的 dbserve.py（Step 2.5 查 PRE 库表结构用）：$DbservePy"
} else {
    Write-Host "Warning: 未找到 ztc-db-query 的 scripts\dbserve.py，Step 2.5 会降级为 tool_missing，"
    Write-Host "  DDL 留空由上线负责人在 wiki 补（其余步骤不受影响）"
    Write-Host "  补法：安装 ztc-db-query skill 并按其 SKILL.md 配好 DBSERVE_API_KEY 或 SSO，"
    Write-Host "       或设环境变量 ZTC_DB_QUERY_SCRIPT 指向 dbserve.py"
}

# 4. 目标目录已存在时先清空，保证幂等
if (Test-Path $InstallDir) {
    Write-Host "  目标目录已存在，先清空：$InstallDir"
    Remove-Item -Recurse -Force $InstallDir
}
New-Item -ItemType Directory -Force $InstallDir | Out-Null

# 5. 拷贝 skill 文件（排除 __pycache__ / *.pyc 临时产物与仓库占位用的 .gitkeep）
Get-ChildItem -Path $SkillSrc -Recurse -Force |
    Where-Object {
        $_.FullName -notmatch '\\__pycache__(\\|$)' -and $_.Extension -ne '.pyc' `
            -and $_.Name -ne '.gitkeep'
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
# 源目录可能残留只装着 __pycache__ 的空目录（开发机跑过测试的产物，不入库）：
# 拷贝会把空目录一并带过来，装完按路径由深到浅清掉
Get-ChildItem -Path $InstallDir -Recurse -Force -Directory |
    Sort-Object { $_.FullName.Length } -Descending |
    Where-Object { -not (Get-ChildItem $_.FullName -Force) } |
    Remove-Item -Recurse -Force
Write-Host "✓ 已安装到 $InstallDir"

# 6. 冒烟自检：除 render.py 外的脚本全部可跑 + 渲染资产与 references 已就位
# 用 -B 禁止生成 .pyc，避免在安装目录里留下 __pycache__
# 不自检 render.py：它顶层导入 jinja2 与 markupsafe，裸 python 必然失败，须由 uv 或 venv 运行
# db_schema_check.py 是纯标准库（DBServe 查询经 dbserve.py 子进程），publish.py 的
# requests 是函数内延迟导入，因此没装 ztc-db-query、连不上 DBServe 也必须能出 --help，
# 一并纳入
# wiki_user.py 没有 CLI，它的退出码 0 验证的是导入链完整（含 team_profile 加载）
foreach ($s in @("apollo_check", "collect_diff", "db_schema_check", "preview", "publish",
                 "report", "requirement_fill", "team_profile", "wiki_user", "xxljob_check")) {
    & $PythonCmd -B "$InstallDir\scripts\$s.py" --help *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Error: 安装后自检失败，$s.py --help 无法执行"
        exit 1
    }
}
foreach ($a in @("release-steps-template.xml.j2", "release-data.schema.json")) {
    if (-not (Test-Path "$InstallDir\assets\$a")) {
        Write-Error "Error: 安装后自检失败，缺少 assets\$a"
        exit 1
    }
}
# references\ 被 SKILL.md 以相对链接引用，缺了就是死链
foreach ($r in @("team-profile.md")) {
    if (-not (Test-Path "$InstallDir\references\$r")) {
        Write-Error "Error: 安装后自检失败，缺少 references\$r"
        exit 1
    }
}
Write-Host "✓ 自检通过：10 个脚本可执行（render.py 需 jinja2，由 uv 运行），模板、schema 与 references 已就位"

Write-Host ""
Write-Host "=== 安装完成 ===" -ForegroundColor Green
Write-Host "使用方式："
Write-Host "  1) 重启 Qoder 会话，让 skill 出现在可用列表中"
Write-Host "  2) 在目标工程根目录告诉 AI：「用 <需求分支> 生成上线步骤文档」"
Write-Host "  3) 或直接运行：$PythonCmd `"$InstallDir\scripts\collect_diff.py`" --source <需求分支>"
Write-Host "  注：Step 3.6 读 Teambition 任务靠 AI 侧的「钉钉Teambition项目管理」MCP，安装脚本无法检测它是否可用"
if (-not $HasUv) {
    Write-Host "  注：本机无 uv，渲染前请先按上面的 venv 方式装好 jinja2"
}
