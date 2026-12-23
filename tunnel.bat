@echo off
REM Cloudflare 公网隧道：双击就把本地服务开到公网
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" exit /b 1

.venv\Scripts\python.exe tunnel.py
pause
