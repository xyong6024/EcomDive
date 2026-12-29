@echo off
chcp 65001 >nul
echo ============================================================
echo   StoreCopilot 运营端独立 EXE 打包脚本 (PyQt6 单窗口真透明版)
echo ============================================================
pip install pyinstaller pillow httpx -q
if not exist "_qt\PyQt6" (
  echo 正在安装 PyQt6 到短目录 _qt（避免 Windows 长路径限制）...
  pip install --no-input --target "_qt" PyQt6
)
pyinstaller --noconfirm --onedir --windowed ^
  --name "StoreCopilot" ^
  --paths "_qt" ^
  --add-data "config.template.json;." ^
  --add-data "..\..\physical_agent.py;." ^
  --hidden-import "hud_qt" ^
  --hidden-import "cot_panel_qt" ^
  --hidden-import "orb_thread" ^
  --hidden-import "inspector_engine" ^
  --hidden-import "physical_agent" ^
  --hidden-import "openpyxl" ^
  --hidden-import "PIL.Image" ^
  --hidden-import "PIL.ImageChops" ^
  --hidden-import "PIL.ImageDraw" ^
  --hidden-import "PIL.ImageFilter" ^
  --hidden-import "PIL.ImageFont" ^
  --hidden-import "PIL.ImageGrab" ^
  --hidden-import "PIL.ImageStat" ^
  --hidden-import "httpx" ^
  main.py
echo.
echo ✅ 打包完成！输出目录：dist\StoreCopilot\StoreCopilot.exe
echo    本包已剔除开发机个人配置（device_id / 姓名 / 本机地址）。
echo    分发给任意运营：整文件夹发过去双击运行，首次启动会弹出配置向导
echo    （只需填 NAS 地址 + 接入码 + 姓名，店铺名巡检时自动从后台识别）。
pause
