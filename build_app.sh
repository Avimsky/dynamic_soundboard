#!/usr/bin/env bash
set -e

APP_NAME="Dynamic Soundboard"
VERSION=$(grep 'APP_VERSION = ' server.py | head -n 1 | cut -d '"' -f 2)
if [ -z "$VERSION" ]; then
    VERSION="1.3.3"
fi

echo "🔨 Сборка $APP_NAME v$VERSION (standalone app без DMG)..."

# 1. Завершить запущенные экземпляры и очистить временные файлы
killall "$APP_NAME" 2>/dev/null || true
rm -rf build "Dynamic Soundboard.spec"

# 2. Поиск PyInstaller
PYINSTALLER_BIN=""
if command -v pyinstaller &> /dev/null; then
    PYINSTALLER_BIN="pyinstaller"
elif [ -x "/opt/homebrew/bin/pyinstaller" ]; then
    PYINSTALLER_BIN="/opt/homebrew/bin/pyinstaller"
elif [ -x "/usr/local/bin/pyinstaller" ]; then
    PYINSTALLER_BIN="/usr/local/bin/pyinstaller"
elif python3 -m PyInstaller --version &> /dev/null; then
    PYINSTALLER_BIN="python3 -m PyInstaller"
else
    echo "❌ Ошибка: pyinstaller не найден! Установите: pip install pyinstaller" >&2
    exit 1
fi

# 3. Компиляция standalone бандла
"$PYINSTALLER_BIN" --noconfirm --onedir --windowed \
  --name "$APP_NAME" \
  --add-data "index.html:." \
  --icon "app_icon.icns" \
  server.py

# 4. Внедрение версии и Liquid Glass иконки (Assets.car) в бандл macOS
if [ -f "Assets.car" ] && [ -d "dist/$APP_NAME.app/Contents/Resources" ]; then
    cp "Assets.car" "dist/$APP_NAME.app/Contents/Resources/Assets.car"
fi
if [ -f "dist/$APP_NAME.app/Contents/Info.plist" ]; then
    plutil -replace CFBundleShortVersionString -string "$VERSION" "dist/$APP_NAME.app/Contents/Info.plist" 2>/dev/null || true
    plutil -replace CFBundleVersion -string "$VERSION" "dist/$APP_NAME.app/Contents/Info.plist" 2>/dev/null || true
    if [ -f "dist/$APP_NAME.app/Contents/Resources/Assets.car" ]; then
        plutil -replace CFBundleIconName -string "audio_icon" "dist/$APP_NAME.app/Contents/Info.plist" 2>/dev/null || true
    fi
fi

# 5. Очистка xattr и повторная ad-hoc подпись после изменения Info.plist
echo "🔏 Подпись приложения (ad-hoc codesign)..."
xattr -cr "dist/$APP_NAME.app"
codesign --force --deep --sign - "dist/$APP_NAME.app"
codesign --verify --deep --strict "dist/$APP_NAME.app"

# 6. Очистка временных файлов компиляции
rm -rf build "Dynamic Soundboard.spec"

echo ""
echo "✅ Готово: dist/$APP_NAME.app успешно собран и подписан!"
echo "🚀 Запуск приложения из папки: open \"dist/$APP_NAME.app\""
