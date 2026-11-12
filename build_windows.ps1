# Dynamic Soundboard — Сборка под Windows (PowerShell)
$ErrorActionPreference = "Stop"

Write-Host "========================================================" -ForegroundColor Cyan
Write-Host "  Dynamic Soundboard — Сборка под Windows" -ForegroundColor Cyan
Write-Host "========================================================" -ForegroundColor Cyan
Write-Host ""

# 1. Проверка Python
try {
    $pyVer = python --version
    Write-Host "[1/4] Найден $pyVer" -ForegroundColor Green
} catch {
    Write-Host "[ОШИБКА] Python не найден в системе!" -ForegroundColor Red
    Write-Host "Установите Python 3.10+ и убедитесь, что при установке отмечена галочка 'Add python.exe to PATH'." -ForegroundColor Yellow
    Exit 1
}

# 2. Установка PyInstaller
Write-Host "[2/4] Проверка PyInstaller..." -ForegroundColor Cyan
python -m pip install --upgrade pip
python -m pip install pyinstaller

# 3. Очистка старых сборок
Write-Host "[3/4] Очистка предыдущих сборок..." -ForegroundColor Cyan
Stop-Process -Name "Dynamic Soundboard" -Force -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force build, dist, *.spec, *.bak, DynamicSoundboard_Windows.zip -ErrorAction SilentlyContinue

# 4. Компиляция
Write-Host "[4/4] Компиляция через PyInstaller..." -ForegroundColor Cyan
pyinstaller --noconfirm --onedir --windowed `
  --name "Dynamic Soundboard" `
  --add-data "index.html;." `
  --icon "icon.ico" `
  server.py

# 5. Упаковка в ZIP
Copy-Item "Start.bat", "stop_soundboard.bat", "stop.bat" -Destination "dist\Dynamic Soundboard\" -Force -ErrorAction SilentlyContinue
$verMatch = Select-String -Path "server.py" -Pattern 'APP_VERSION\s*=\s*"([^"]+)"'
$ver = if ($verMatch) { $verMatch.Matches.Groups[1].Value } else { "1.1.1" }

Compress-Archive -Path "dist\Dynamic Soundboard\*" -DestinationPath "DynamicSoundboard_Windows.zip" -Force
Copy-Item "DynamicSoundboard_Windows.zip" -Destination "DynamicSoundboard-$ver-Windows.zip" -Force

Write-Host ""
Write-Host "========================================================" -ForegroundColor Green
Write-Host "  Сборка успешно завершена!" -ForegroundColor Green
Write-Host "  Исполняемый файл: dist\Dynamic Soundboard\Dynamic Soundboard.exe" -ForegroundColor Green
Write-Host "  Готовый архив:    DynamicSoundboard-$ver-Windows.zip" -ForegroundColor Green
Write-Host "========================================================" -ForegroundColor Green
