#!/usr/bin/env bash
# 一键启动（macOS / Linux）：自动建虚拟环境、装依赖、启动服务并打开浏览器。
set -e
cd "$(dirname "$0")"

PY=python3
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "需要 Python 3.11 或更高版本，请先安装：https://www.python.org/downloads/"
  exit 1
fi
if ! "$PY" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
  echo "检测到的 Python 版本低于 3.11，请先安装 Python 3.11 或更高版本。"
  exit 1
fi

if [ ! -d venv ]; then
  echo "📦 首次运行：创建虚拟环境..."
  "$PY" -m venv venv
fi
if [ ! -x venv/bin/python ]; then
  echo "虚拟环境不完整，请删除项目中的 venv 文件夹后重新运行。"
  exit 1
fi
if ! venv/bin/python -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
  echo "项目中的 venv 使用了旧版 Python，请删除 venv 文件夹后重新运行。"
  exit 1
fi

echo "📥 安装/检查依赖（首次运行需要联网，时间取决于网速）..."
venv/bin/python -m pip install --quiet --upgrade pip
venv/bin/python -m pip install --quiet -r requirements.txt

echo ""
echo "✅ 启动中... 浏览器将自动打开 http://127.0.0.1:8000"
echo "   （首次调色会自动下载分割模型约 100MB，需联网）"
echo "   关闭：在本窗口按 Ctrl+C"
echo ""
( sleep 3; (open http://127.0.0.1:8000 2>/dev/null || xdg-open http://127.0.0.1:8000 2>/dev/null) ) &
exec venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
