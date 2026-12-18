@echo off
chcp 65001 >nul
setlocal

echo ==========================================================
echo   Сборка TeyvatChestTracker.exe для Windows (PyInstaller)
echo ==========================================================

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [ОШИБКА] Python не найден. Установите Python 3.10+ и добавьте его в PATH.
    pause
    exit /b 1
)

if not exist ".venv" (
    python -m venv .venv
)

call .venv\Scripts\activate.bat
pip install --upgrade pip >nul
pip install -r requirements.txt

echo Сборка .exe файла...
pyinstaller --noconfirm --windowed --onefile --uac-admin ^
    --name "TeyvatChestTracker" ^
    --collect-all customtkinter ^
    --collect-all rapidocr_onnxruntime ^
    --collect-all winrt ^
    desktop\main.py

if %errorlevel% equ 0 (
    echo.
    echo [ГОТОВО] Файл собран: dist\TeyvatChestTracker.exe
) else (
    echo [ОШИБКА] Не удалось собрать .exe
)

pause
