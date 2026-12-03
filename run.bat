@echo off
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul || (echo 需要 Python 3.9+，请先安装：https://www.python.org/downloads/ & pause & exit /b)

if not exist venv (
  echo 首次运行：创建虚拟环境...
  python -m venv venv
)
call venv\Scripts\activate

echo 安装/检查依赖（首次较慢，需联网下载约 1GB，请耐心等待）...
python -m pip install --quiet --upgrade pip
pip install --quiet -r requirements.txt

echo.
echo 启动中... 浏览器将打开 http://127.0.0.1:8000
echo （首次调色会自动下载分割模型约 100MB，需联网。关闭：本窗口按 Ctrl+C）
echo.
start "" http://127.0.0.1:8000
uvicorn backend.app:app --port 8000
