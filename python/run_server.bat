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

".venv\Scripts\python.exe" gesture_server.py %*

echo.
echo 服务已退出。
pause
