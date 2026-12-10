#!/usr/bin/env bash
# install.sh — 安装 export-api skill（macOS / Linux）
# 用法：在 skills 源仓库任意位置执行
#   bash skills/backend/export-api/scripts/install.sh

set -e

SKILL_NAME="export-api"
SKILL_SRC="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL_DIR="$HOME/.qoder/skills/$SKILL_NAME"

echo "=== 安装 $SKILL_NAME ==="

# 1. 检查 python3（skill 脚本仅使用 Python 标准库，无需 pip/uv/venv）
if ! command -v python3 &>/dev/null; then
    echo "Error: python3 未安装，请先安装 Python 3.x"
    echo "  macOS: brew install python3"
    echo "  Linux: sudo apt install python3"
    exit 1
fi
PY_VERSION="$(python3 --version 2>&1 | awk '{print $2}')"
echo "✓ python3 $PY_VERSION"

# 2. 目标目录已存在时先清空，保证幂等
if [ -d "$INSTALL_DIR" ]; then
    echo "  目标目录已存在，先清空：$INSTALL_DIR"
    rm -rf "$INSTALL_DIR"
fi
mkdir -p "$INSTALL_DIR"

# 3. 拷贝 skill 文件（排除 __pycache__ / *.pyc / .DS_Store 临时产物）
# 注：BSD tar --exclude 用 fnmatch 匹配完整路径，需用通配符才能命中子目录下的 __pycache__
tar -cf - --exclude='*__pycache__*' --exclude='*.pyc' --exclude='.DS_Store' -C "$SKILL_SRC" . \
    | tar -xf - -C "$INSTALL_DIR"
echo "✓ 已安装到 $INSTALL_DIR"

# 4. 冒烟验证：确保核心脚本可导入并展示 --help
# 用 -B 禁止生成 .pyc，避免在安装目录里留下 __pycache__
if ! python3 -B "$INSTALL_DIR/scripts/gen_postman.py" --help >/dev/null 2>&1; then
    echo "Error: 安装后自检失败，gen_postman.py --help 无法执行"
    exit 1
fi
echo "✓ 自检通过：gen_postman.py --help 可正常输出"

echo ""
echo "=== 安装完成 ==="
echo "使用方式："
echo "  1) 重启 Qoder 会话，让 skill 出现在可用列表中"
echo "  2) 在 Java 工程根目录告诉 AI：「扫描当前工程生成 Postman Collection」"
echo "  3) 或直接运行：python3 \"$INSTALL_DIR/scripts/gen_postman.py\" --all"
