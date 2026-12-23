﻿@echo off
REM 一键把 docdict 源码发到 GitHub
REM
REM 仓库不用是空的：如果建仓库时勾过 README，第一次推送会被拒，
REM 脚本会自动把远端那个提交接上来再推一次，不用手动 force。
REM
REM 用法：双击本文件，按提示填三项。
cd /d "%~dp0"

echo.
echo === docdict 源码发布到 GitHub ===
echo.
set /p GHUSER=GitHub 用户名（例如 zhen92）:
if "%GHUSER%"=="" goto :bad
set /p GHMAIL=提交用的邮箱（不想暴露真邮箱就填 用户名@users.noreply.github.com）:
if "%GHMAIL%"=="" goto :bad
set /p REPO=仓库名（例如 Englishdocumentary）:
if "%REPO%"=="" goto :bad

echo.
echo [1/5] 写提交身份（只写在这个仓库里，不动全局配置）
git config user.name "%GHUSER%"
git config user.email "%GHMAIL%"

echo [2/5] 暂存源码
git add -A

echo [3/5] 提交
git commit -q -m "docdict: 纪录片听写练习工具源码" 2>nul
if errorlevel 1 (
  git commit -q -m "docdict: source" 2>nul
)

echo [4/5] 推送
git remote remove origin 2>nul
git remote add origin https://github.com/%GHUSER%/%REPO%.git
git branch -M main
git push -u origin main
if errorlevel 1 goto :retry

echo [5/5] 完成
goto :done

:retry
echo.
echo     远端已经有提交了（建仓库时勾过 README 之类），接上再推一次...
git fetch origin
if errorlevel 1 goto :pushfail
git rev-parse --verify origin/main >nul 2>nul
if errorlevel 1 (
  git rev-parse --verify origin/master >nul 2>nul
  if errorlevel 1 goto :pushfail
  git reset --soft origin/master
) else (
  git reset --soft origin/main
)
git add -A
git commit -q -m "docdict: 纪录片听写练习工具源码" 2>nul
git push -u origin main
if errorlevel 1 goto :pushfail

:done
echo.
echo 搞定，源码已经推上去了：https://github.com/%GHUSER%/%REPO%
echo.
echo 没上传的东西（都在 .gitignore 里，本机还在）：
echo   data\   数据库、字幕、生词本、口令文件、密钥
echo   media\  视频原片        subtitles\  SRT 字幕
echo   exports\ 导出视频        .venv\    Python 环境
echo   bin\    cloudflared.exe  *.log    运行日志
echo.
echo Pages 首页：仓库里的 index.html，推上去后开
echo https://%GHUSER%/%REPO%/ 就能看到介绍页。
echo.
pause
exit /b 0

:pushfail
echo.
echo 推送失败，常见原因：
echo   1) 用户名或仓库名拼错了
echo   2) GitHub 要你登录：会弹浏览器让你授权，授权完再双击一次本文件
echo   3) 网络不通或者代理挡住了 GitHub
echo.
pause
exit /b 1

:bad
echo.
echo 三项都要填，不能空着。
pause
exit /b 1
