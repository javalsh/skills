#!/usr/bin/env bash
# install.sh - 安装 model-routing skill 到本地 Qoder skills 目录
# 用法: 在 skills 源仓库根目录执行
#   bash skills/general/model-routing/scripts/install.sh

set -euo pipefail

SKILL_NAME="model-routing"
SKILL_SRC="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL_DIR="$HOME/.qoder/skills/$SKILL_NAME"

echo "=== 安装 $SKILL_NAME ==="

mkdir -p "$INSTALL_DIR"
tar -cf - --exclude='*__pycache__*' --exclude='*.pyc' --exclude='.gitkeep' \
    -C "$SKILL_SRC" . | tar -xf - -C "$INSTALL_DIR"
echo "✓ 已安装到 $INSTALL_DIR"

PYTHON_CMD=""
if command -v python3 >/dev/null 2>&1; then
    PYTHON_CMD="python3"
elif command -v python >/dev/null 2>&1 && python --version 2>&1 | grep -q "Python 3"; then
    PYTHON_CMD="python"
fi

if [ -n "$PYTHON_CMD" ]; then
    "$PYTHON_CMD" -B "$INSTALL_DIR/scripts/route.py" --list >/dev/null
    echo "✓ route.py 自检通过"
else
    echo "Warning: 未检测到 Python 3，@model-routing 可加载，但 scripts/route.py 无法运行"
fi

echo ""
echo "=== 安装完成 ==="
echo "使用方式: 重启 Qoder 会话后输入 @model-routing，并描述要拆分和调度的任务"
echo '兼容方式: $model-routing 仍保留在 agents/openai.yaml 中用于仓库校验'
