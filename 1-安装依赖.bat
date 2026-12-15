@echo off
chcp 65001 >nul
cd /d %~dp0

if not exist ".venv\Scripts\python.exe" (
  echo 正在创建独立 Python 环境...
  python -m venv .venv
)

set "PY=.venv\Scripts\python.exe"
echo 正在安装 TaskPilot 基础依赖...
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -r requirements.txt

echo.
echo 安装完成。如果上方没有红色错误，请运行“3-调试运行.bat”。
pause
