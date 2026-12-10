#!/usr/bin/env bash
# install.sh — 安装 gen-api-doc skill
# 用法：在 hunter-dev-skills 仓库根目录下执行
#   bash skills/backend/gen-api-doc/scripts/install.sh

set -e

SKILL_NAME="gen-api-doc"
SKILL_SRC="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL_DIR="$HOME/.qoder/skills/$SKILL_NAME"

echo "=== 安装 $SKILL_NAME ==="

# 1. 检查 python3
if ! command -v python3 &>/dev/null; then
    echo "Error: python3 未安装，请先安装 Python 3.x"
    echo "  macOS: brew install python3"
    echo "  Linux: sudo apt install python3"
    exit 1
fi
echo "✓ python3 $(python3 --version 2>&1 | awk '{print $2}')"

# 2. 检查 uv
if ! command -v uv &>/dev/null; then
    echo "Error: uv 未安装，请运行以下命令安装后重试："
    echo "  curl -LsSf https://astral.sh/uv/install.sh | sh"
    echo "  安装后重启终端或执行：source \$HOME/.cargo/env"
    exit 1
fi
echo "✓ uv $(uv --version 2>&1)"

# 3. 检查凭证文件
CRED_FILE="$HOME/.zhaopin/credential"
if [ ! -f "$CRED_FILE" ]; then
    echo "Warning: 凭证文件 ~/.zhaopin/credential 不存在"
    echo "  请创建凭证文件后再使用本 skill："
    echo "  mkdir -p ~/.zhaopin"
    echo "  echo 'your_username:your_password' > ~/.zhaopin/credential"
    echo "  chmod 600 ~/.zhaopin/credential"
fi

# 4. 复制 skill 文件
mkdir -p "$INSTALL_DIR"
cp -r "$SKILL_SRC/." "$INSTALL_DIR/"
echo "✓ 已安装到 $INSTALL_DIR"

# 5. 创建 venv 并预装依赖
echo "正在安装 Python 依赖（jinja2、requests）..."
uv venv "$INSTALL_DIR/.venv" --quiet
uv pip install --python "$INSTALL_DIR/.venv/bin/python" -r "$INSTALL_DIR/requirements.txt" --quiet
echo "✓ 依赖安装完成"

echo ""
echo "=== 安装完成 ==="
echo "使用方式：在 Java 工程根目录，告诉 AI：「给方法 <METHOD_NAME> 生成 wiki 文档，父页面 <PAGE_ID 或 URL>」"
