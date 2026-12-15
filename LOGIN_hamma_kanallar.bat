@echo off
chcp 65001 >nul
title LoadTop - Telegram akkauntga kirish
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" login.py
echo.
pause
