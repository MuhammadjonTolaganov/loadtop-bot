@echo off
chcp 65001 >nul
title LoadTop yuk qidiruvchi
cd /d "%~dp0"

set "PY="
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if defined PY goto havepy
for /f "delims=" %%p in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%p"
if defined PY goto havepy
for /f "delims=" %%p in ('python -c "import sys;print(sys.executable)" 2^>nul') do set "PY=%%p"
if defined PY goto havepy

echo Python topilmadi.
choice /c HY /m "Python 3.12 ni winget orqali o'rnataymi? H=ha, Y=yo'q"
if errorlevel 2 goto end
winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PY%" (
  echo Python o'rnatilmadi. https://www.python.org dan qo'lda o'rnating.
  goto end
)

:havepy
"%PY%" -c "import telethon, tzdata" >nul 2>&1
if errorlevel 1 (
  echo Kutubxonalar o'rnatilmoqda...
  "%PY%" -m pip install --disable-pip-version-check -q telethon tzdata
)

:run
"%PY%" load_bot.py
if errorlevel 3 if not errorlevel 4 (
  timeout /t 5 >nul
  exit
)
echo.
echo Bot to'xtadi. 15 soniyadan keyin qayta ishga tushadi (yopish uchun oynani yoping)...
timeout /t 15 >nul
goto run

:end
pause
