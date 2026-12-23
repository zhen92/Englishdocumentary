@echo off
REM 纪录片听写练习的后台服务：崩了自动拉起
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" exit /b 1
:run
.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 >> server.log 2>&1
echo [%date% %time%] 服务退出了，3 秒后重新启动 >> server.log
ping -n 4 127.0.0.1 >nul
goto run
