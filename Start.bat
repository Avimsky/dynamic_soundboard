@echo off
chcp 65001 >nul
title Dynamic Soundboard

:: 1. Принудительная остановка старых и зависших процессов Dynamic Soundboard
if exist "%~dp0stop_soundboard.bat" (
    call "%~dp0stop_soundboard.bat" --quiet
)

:: 2. Запуск приложения Dynamic Soundboard
if exist "%~dp0Dynamic Soundboard.exe" (
    start "" "%~dp0Dynamic Soundboard.exe"
) else if exist "%~dp0Dynamic Soundboard\Dynamic Soundboard.exe" (
    start "" "%~dp0Dynamic Soundboard\Dynamic Soundboard.exe"
) else (
    echo [ОШИБКА] Файл "Dynamic Soundboard.exe" не найден!
    echo Убедитесь, что запускаете Start.bat из распакованной папки с приложением.
    pause
)
