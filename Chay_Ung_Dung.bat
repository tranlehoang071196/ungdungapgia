@echo off
chcp 65001 > nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    set "PY_CMD=.venv\Scripts\python.exe"
) else (
    set "PY_CMD=python"
)
echo ================================================================
echo  UNG DUNG AP GIA BOI THUONG GPMB HA TINH
echo ================================================================
"%PY_CMD%" app\main_webview.py %*
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Co loi xay ra khi chay ung dung. Vui long kiem tra lai moi truong Python.
    pause
)
