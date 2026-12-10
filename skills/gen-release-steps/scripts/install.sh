#!/usr/bin/env bash
# install.sh — 安装 gen-release-steps skill（macOS / Linux）
# 用法：在 hunter-dev-skills 仓库任意位置执行
#   bash skills/backend/gen-release-steps/scripts/install.sh

set -e

SKILL_NAME="gen-release-steps"
SKILL_SRC="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL_DIR="$HOME/.qoder/skills/$SKILL_NAME"

echo "=== 安装 $SKILL_NAME ==="

# 1. python3 是硬依赖：collect_diff / report / db_schema_check 全是纯标准库，
#    故它们的 --help 不需要任何第三方库
if ! command -v python3 &>/dev/null; then
    echo "Error: python3 未安装，请先安装 Python 3.x"
    echo "  macOS: brew install python3"
    echo "  Linux: sudo apt install python3"
    exit 1
fi
echo "✓ python3 $(python3 --version 2>&1 | awk '{print $2}')"

# 2. uv 只影响 render / preview / publish（需要 jinja2、requests）：缺失只告警不中断。
#    硬依赖 uv 会让整份 skill 都装不上，而差异提取、数据库核对与平台核对这些
#    纯标准库步骤照样能用
if command -v uv &>/dev/null; then
    echo "✓ uv $(uv --version 2>&1)"
    HAS_UV=1
else
    HAS_UV=0
    echo "Warning: 未检测到 uv，渲染与发布（render/preview/publish）需要 jinja2 与 requests"
    echo "  推荐装 uv：curl -LsSf https://astral.sh/uv/install.sh | sh"
    echo "  或改用 venv：python3 -m venv ~/.venvs/grs"
    echo "               ~/.venvs/grs/bin/pip install -r \"$SKILL_SRC/requirements.txt\""
    echo "    之后把 SKILL.md 中的「uv run --with jinja2 python3」换成「~/.venvs/grs/bin/python3」"
fi

# 3. 凭证缺失只提示：两者都允许降级，不该挡住安装
for f in "$HOME/.zhaopin/credential" "$HOME/.zhaopin/apollo_secret"; do
    if [ -f "$f" ]; then
        echo "✓ $f"
    else
        echo "Warning: $f 不存在（依赖它的步骤会降级，可稍后补）"
    fi
done
# team-profile.json 是团队约定覆盖，不存在才是常态（走内置默认值），因此不告警
if [ -f "$HOME/.zhaopin/team-profile.json" ]; then
    echo "✓ $HOME/.zhaopin/team-profile.json（团队约定覆盖，键说明见 references/team-profile.md）"
fi

# 3.5 dws 是可选外部 CLI：仅 Step 3.6 用它把 Teambition 人员 ID 解析为姓名，缺失只降级
if command -v dws &>/dev/null; then
    echo "✓ dws（钉钉通讯录 CLI，Step 3.6 解析人员姓名用）"
else
    echo "Warning: 未检测到 dws，Step 3.6 无法把 Teambition 人员 ID 解析为姓名，"
    echo "  需求说明与上线通知里的人员字段会留空（其余步骤不受影响）"
fi

# 3.6 ztc-db-query 是 Step 2.5 的软依赖：db_schema_check.py 经它的 dbserve.py 子进程走
#     DBServe 只读通道查 PRE 库。找不到只告警不中断——Step 2.5 会降级为 tool_missing，
#     DDL 留空交上线负责人在 wiki 补，其余步骤照常
DBSERVE_PY=""
if [ -n "$ZTC_DB_QUERY_SCRIPT" ] && [ -f "$ZTC_DB_QUERY_SCRIPT" ]; then
    DBSERVE_PY="$ZTC_DB_QUERY_SCRIPT"
elif [ -f "$HOME/.qoder/skills/ztc-db-query/scripts/dbserve.py" ]; then
    DBSERVE_PY="$HOME/.qoder/skills/ztc-db-query/scripts/dbserve.py"
elif [ -f "$SKILL_SRC/../../data/ztc-db-query/scripts/dbserve.py" ]; then
    DBSERVE_PY="$SKILL_SRC/../../data/ztc-db-query/scripts/dbserve.py"
fi
if [ -n "$DBSERVE_PY" ]; then
    echo "✓ ztc-db-query 的 dbserve.py（Step 2.5 查 PRE 库表结构用）：$DBSERVE_PY"
else
    echo "Warning: 未找到 ztc-db-query 的 scripts/dbserve.py，Step 2.5 会降级为 tool_missing，"
    echo "  DDL 留空由上线负责人在 wiki 补（其余步骤不受影响）"
    echo "  补法：安装 ztc-db-query skill 并按其 SKILL.md 配好 DBSERVE_API_KEY 或 SSO，"
    echo "       或设环境变量 ZTC_DB_QUERY_SCRIPT 指向 dbserve.py"
fi

# 4. 目标目录已存在时先清空，保证幂等
if [ -d "$INSTALL_DIR" ]; then
    echo "  目标目录已存在，先清空：$INSTALL_DIR"
    rm -rf "$INSTALL_DIR"
fi
mkdir -p "$INSTALL_DIR"

# 5. 拷贝 skill 文件（排除 __pycache__ / *.pyc 临时产物与仓库占位用的 .gitkeep）
# 注：BSD tar --exclude 用 fnmatch 匹配完整路径，需带通配符才能命中子目录下的 __pycache__
# .gitkeep 是仓库占空目录用的，装进 skill 无意义，一并排除
tar -cf - --exclude='*__pycache__*' --exclude='*.pyc' --exclude='.gitkeep' \
    -C "$SKILL_SRC" . | tar -xf - -C "$INSTALL_DIR"
# 源目录可能残留只装着 __pycache__ 的空目录（开发机跑过测试的产物，不入库）：
# tar 会把空目录一并拷过来，装完清掉，免得安装目录里出现无意义的空壳
find "$INSTALL_DIR" -type d -empty -delete
echo "✓ 已安装到 $INSTALL_DIR"

# 6. 冒烟自检：除 render.py 外的脚本全部可跑 + 渲染资产与 references 已就位
# 用 -B 禁止生成 .pyc，避免在安装目录里留下 __pycache__
# 不自检 render.py：它顶层导入 jinja2 与 markupsafe，裸 python3 必然失败，须由 uv 或 venv 运行
# db_schema_check.py 是纯标准库（DBServe 查询经 dbserve.py 子进程），publish.py 的
# requests 是函数内延迟导入，因此没装 ztc-db-query、连不上 DBServe 也必须能出 --help，
# 一并纳入
# wiki_user.py 没有 CLI，它的退出码 0 验证的是导入链完整（含 team_profile 加载）
for s in apollo_check collect_diff db_schema_check preview publish report \
         requirement_fill team_profile wiki_user xxljob_check; do
    if ! python3 -B "$INSTALL_DIR/scripts/$s.py" --help >/dev/null 2>&1; then
        echo "Error: 安装后自检失败，$s.py --help 无法执行"
        exit 1
    fi
done
for a in release-steps-template.xml.j2 release-data.schema.json; do
    if [ ! -f "$INSTALL_DIR/assets/$a" ]; then
        echo "Error: 安装后自检失败，缺少 assets/$a"
        exit 1
    fi
done
# references/ 被 SKILL.md 以相对链接引用，缺了就是死链
for r in team-profile.md; do
    if [ ! -f "$INSTALL_DIR/references/$r" ]; then
        echo "Error: 安装后自检失败，缺少 references/$r"
        exit 1
    fi
done
echo "✓ 自检通过：10 个脚本可执行（render.py 需 jinja2，由 uv 运行），模板、schema 与 references 已就位"

echo ""
echo "=== 安装完成 ==="
echo "使用方式："
echo "  1) 重启 Qoder 会话，让 skill 出现在可用列表中"
echo "  2) 在目标工程根目录告诉 AI：「用 <需求分支> 生成上线步骤文档」"
echo "  3) 或直接运行：python3 \"$INSTALL_DIR/scripts/collect_diff.py\" --source <需求分支>"
echo "  注：Step 3.6 读 Teambition 任务靠 AI 侧的「钉钉Teambition项目管理」MCP，安装脚本无法检测它是否可用"
if [ "$HAS_UV" = "0" ]; then
    echo "  注：本机无 uv，渲染前请先按上面的 venv 方式装好 jinja2"
fi
