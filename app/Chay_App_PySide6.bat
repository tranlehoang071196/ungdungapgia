@echo off
chcp 65001 > nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
cd /d "%~dp0"
echo ================================================================
echo  HE THONG AP GIA BOI THUONG GPMB (QD 46/2025/QD-UBND HA TINH)
echo  Giao dien cong nghe moi: PySide6 + Qt Model/View
echo ================================================================
python main_pyside6.py
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Co loi xay ra khi chay ung dung. Vui long kiem tra lai.
    pause
)
