@echo off
chcp 65001 >nul
cd /d %~dp0

if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
)

set "PY=.venv\Scripts\python.exe"
echo 正在安装截图 OCR 组件，体积较大，请耐心等待...
"%PY%" -m pip install -r requirements-ocr.txt

echo.
pause
