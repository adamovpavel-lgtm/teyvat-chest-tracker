@echo off
chcp 65001 >nul
setlocal

echo ============================================
echo   Teyvat Chest Tracker — Запуск на Windows
echo ============================================

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [ОШИБКА] Python не найден. Установите Python 3.10+ с https://www.python.org/downloads/
    echo При установке обязательно поставьте галочку "Add Python to PATH".
    pause
    exit /b 1
)

if not exist ".venv" (
    echo Создание виртуального окружения...
    python -m venv .venv
)

call .venv\Scripts\activate.bat

echo Проверка и установка зависимостей...
pip install --upgrade pip >nul
pip install -r requirements.txt

echo Запуск Teyvat Chest Tracker...
python desktop\main.py

pause
