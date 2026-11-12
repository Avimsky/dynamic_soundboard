@echo off
chcp 65001 >nul
title Dynamic Soundboard — Принудительное закрытие

echo ========================================================
echo   Dynamic Soundboard — Принудительное завершение
echo ========================================================
echo.

set KILLED=0

:: 1. Принудительное завершение основного процесса приложения и дерева дочерних задач (/T)
echo [*] Поиск процесса Dynamic Soundboard.exe...
tasklist /FI "IMAGENAME eq Dynamic Soundboard.exe" 2>nul | find /I "Dynamic Soundboard.exe" >nul
if %ERRORLEVEL% equ 0 (
    taskkill /F /T /IM "Dynamic Soundboard.exe" >nul 2>&1
    if %ERRORLEVEL% equ 0 (
        echo [+] Процесс "Dynamic Soundboard.exe" и его дочерние задачи принудительно остановлены.
        set KILLED=1
    ) else (
        echo [!] Не удалось завершить "Dynamic Soundboard.exe". Попробуйте запустить от имени Администратора.
    )
) else (
    echo [-] Процесс "Dynamic Soundboard.exe" не запущен.
)

:: 2. Поиск и освобождение локальных сетевых портов приложения (8000-8024)
:: Помогает, если сервер запущен через python server.py или завис сокет
echo.
echo [*] Проверка занятых портов приложения (8000-8024)...
for /f "tokens=5" %%a in ('netstat -aon 2^>nul ^| findstr /r /c:":800[0-9] " /c:":801[0-9] " /c:":802[0-4] " ^| findstr "LISTENING"') do (
    if not "%%a"=="" if not "%%a"=="0" (
        taskkill /F /T /PID %%a >nul 2>&1
        if not errorlevel 1 (
            echo [+] Завершён процесс с PID %%a ^(порт освобождён^).
            set KILLED=1
        )
    )
)

:: 3. Очистка возможных зависших процессов загрузчика yt-dlp и конвертеров
tasklist /FI "IMAGENAME eq yt-dlp.exe" 2>nul | find /I "yt-dlp.exe" >nul
if %ERRORLEVEL% equ 0 (
    taskkill /F /IM "yt-dlp.exe" >nul 2>&1
    if not errorlevel 1 (
        echo [+] Завершён фоновый процесс yt-dlp.exe.
        set KILLED=1
    )
)

tasklist /FI "IMAGENAME eq ffmpeg.exe" 2>nul | find /I "ffmpeg.exe" >nul
if %ERRORLEVEL% equ 0 (
    taskkill /F /IM "ffmpeg.exe" >nul 2>&1
    if not errorlevel 1 (
        echo [+] Завершён фоновый процесс ffmpeg.exe.
        set KILLED=1
    )
)

tasklist /FI "IMAGENAME eq ffprobe.exe" 2>nul | find /I "ffprobe.exe" >nul
if %ERRORLEVEL% equ 0 (
    taskkill /F /IM "ffprobe.exe" >nul 2>&1
    if not errorlevel 1 (
        echo [+] Завершён фоновый процесс ffprobe.exe.
        set KILLED=1
    )
)

echo.
echo ========================================================
if %KILLED% equ 1 (
    echo   Все компоненты Dynamic Soundboard успешно закрыты!
) else (
    echo   Активные процессы Dynamic Soundboard не обнаружены.
)
echo ========================================================
echo.

:: Если передан параметр /q или --quiet, выходим без ожидания нажатия клавиши
if /I "%1"=="/q" goto :eof
if /I "%1"=="--quiet" goto :eof

echo Нажмите любую клавишу для выхода...
pause >nul
