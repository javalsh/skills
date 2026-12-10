#!/usr/bin/env bash
# 安装 auto-gen-api-doc skill。该 skill 的检测脚本只依赖 Python 标准库。

set -e

SKILL_NAME="auto-gen-api-doc"
SKILL_SRC="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL_DIR="$HOME/.qoder/skills/$SKILL_NAME"
GEN_API_DOC_DIR="$HOME/.qoder/skills/gen-api-doc"

echo "=== 安装 $SKILL_NAME ==="

if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: python3 未安装，请先安装 Python 3.x"
    exit 1
fi
echo "✓ python3 $(python3 --version 2>&1 | awk '{print $2}')"

mkdir -p "$INSTALL_DIR"
cp -r "$SKILL_SRC/." "$INSTALL_DIR/"
echo "✓ 已安装到 $INSTALL_DIR"

if [ ! -d "$GEN_API_DOC_DIR" ]; then
    echo "Warning: 未发现 $GEN_API_DOC_DIR"
    echo "  生成、渲染和发布阶段需要安装 gen-api-doc，或设置 GEN_API_DOC_SKILL_DIR。"
fi

echo ""
echo "=== 安装完成 ==="
echo "使用方式：在 Java 工程根目录，告诉 AI：根据当前分支自动生成接口文档。"
