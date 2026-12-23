@echo off
REM 启动纪录片听写练习网站（本地）
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo 没找到虚拟环境 .venv，请先按 README 装好依赖。
  pause
  exit /b 1
)

REM 端口已经在监听就说明服务在跑，别再开第二个，直接打开网页
netstat -ano | findstr ":8000" | findstr "LISTENING" >/dev/null
if not errorlevel 1 (
  start "" http://127.0.0.1:8000
  echo 服务已经在运行，已打开浏览器。
  timeout /t 4 >/dev/null
  exit /b 0
)

start "" http://127.0.0.1:8000
echo 已在浏览器打开 http://127.0.0.1:8000
echo 关掉这个黑窗口就会停掉服务。
echo.

call serve.bat
