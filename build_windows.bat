@echo off
chcp 65001 >nul
title Dynamic Soundboard — Сборка под Windows
echo ========================================================
echo   Dynamic Soundboard — Сборка под Windows
echo ========================================================
echo.

where python >nul 2>nul
if %ERRORLEVEL% neq 0 (
    echo [ОШИБКА] Python не найден в системе!
    echo Установите Python 3.10+ и убедитесь, что при установке отмечена галочка:
    echo "Add python.exe to PATH"
    pause
    exit /b 1
)

echo [1/4] Проверка и установка PyInstaller...
python -m pip install --upgrade pip
python -m pip install pyinstaller

echo.
echo [2/4] Очистка предыдущих сборок...
taskkill /F /IM "Dynamic Soundboard.exe" >nul 2>nul
if exist build rd /s /q build
if exist dist rd /s /q dist
if exist *.spec del /f /q *.spec
if exist DynamicSoundboard_Windows.zip del /f /q DynamicSoundboard_Windows.zip

echo.
echo [3/4] Компиляция через PyInstaller...
pyinstaller --noconfirm --onedir --windowed ^
  --name "Dynamic Soundboard" ^
  --add-data "index.html;." ^
  --icon "icon.ico" ^
  server.py

if %ERRORLEVEL% neq 0 (
    echo.
    echo [ОШИБКА] Сборка завершилась с ошибкой!
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo [4/4] Упаковка в ZIP-архив...
copy /y Start.bat "dist\Dynamic Soundboard\" >nul 2>&1
copy /y stop_soundboard.bat "dist\Dynamic Soundboard\" >nul 2>&1
copy /y stop.bat "dist\Dynamic Soundboard\" >nul 2>&1
powershell -Command "$ver = (Select-String -Path 'server.py' -Pattern 'APP_VERSION\s*=\s*\"([^\"]+)\"').Matches.Groups[1].Value; Compress-Archive -Path 'dist\Dynamic Soundboard\*' -DestinationPath 'DynamicSoundboard_Windows.zip' -Force; if ($ver) { Copy-Item 'DynamicSoundboard_Windows.zip' -Destination \"DynamicSoundboard-$ver-Windows.zip\" -Force; Write-Host \"[ZIP] Создан DynamicSoundboard-$ver-Windows.zip\" }"

echo.
echo ========================================================
echo   Сборка успешно завершена!
echo   Исполняемый файл: dist\Dynamic Soundboard\Dynamic Soundboard.exe
echo   Готовый архив:    DynamicSoundboard_Windows.zip
echo ========================================================
pause
