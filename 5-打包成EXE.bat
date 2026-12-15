@echo off
chcp 65001 >nul
cd /d %~dp0

if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
)

set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install pyinstaller
"%PY%" -m PyInstaller --noconfirm --clean --windowed --onefile --name TaskPilot ^
  --add-data "extension;extension" ^
  --hidden-import=pystray._win32 ^
  --hidden-import=win32gui ^
  --hidden-import=win32process ^
  --hidden-import=win32com.client ^
  app.py

copy /Y config.json "dist\config.json" >nul
if exist "dist\extension" rmdir /S /Q "dist\extension"
xcopy /E /I /Y "extension" "dist\extension" >nul
echo.
echo 打包完成：dist\TaskPilot.exe
echo 分发时请让 config.json 和 extension 文件夹与 TaskPilot.exe 位于同一目录。
pause
