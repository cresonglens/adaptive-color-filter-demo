#!/usr/bin/env bash
# 一键启动（macOS / Linux）：自动建虚拟环境、装依赖、启动服务并打开浏览器。
set -e
cd "$(dirname "$0")"

PY=python3
command -v $PY >/dev/null 2>&1 || { echo "❌ 需要 Python 3.9+，请先安装：https://www.python.org/downloads/"; exit 1; }

if [ ! -d venv ]; then
  echo "📦 首次运行：创建虚拟环境..."
  $PY -m venv venv
fi
source venv/bin/activate

echo "📥 安装/检查依赖（首次较慢，需联网下载约 1GB，请耐心等待）..."
pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt

echo ""
echo "✅ 启动中... 浏览器将自动打开 http://127.0.0.1:8000"
echo "   （首次调色会自动下载分割模型约 100MB，需联网）"
echo "   关闭：在本窗口按 Ctrl+C"
echo ""
( sleep 5; (open http://127.0.0.1:8000 2>/dev/null || xdg-open http://127.0.0.1:8000 2>/dev/null) ) &
exec uvicorn backend.app:app --port 8000
