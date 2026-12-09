@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [错误] 没找到 .venv\Scripts\python.exe
    echo        请先按 README 第二节安装依赖：
    echo            python -m venv .venv
    echo            .venv\Scripts\python.exe -m pip install -r requirements.txt
    pause
    exit /b 1
)

:: --view-steer：每帧把手心坐标也发出去，游戏里按 H 才有"手控视角"可玩。
:: 不想开也可以在命令行里自己传参数覆盖（后面的参数优先）。
".venv\Scripts\python.exe" gesture_server.py --view-steer %*

echo.
echo 服务已退出。
pause
