@echo off
setlocal
chcp 65001 >nul
title Joha

set "ROOT=%~dp0"

echo ============================================================
echo    Joha 启动器
echo    仅启动 Joha（连接已运行的 OneBot 后端）
echo ============================================================

cd /d "%ROOT%"
python run.py

echo.
echo Joha 已退出（代码 %errorlevel%），按任意键关闭窗口。
pause >nul
