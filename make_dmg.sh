#!/usr/bin/env bash
set -e

APP_NAME="Dynamic Soundboard"
VERSION=$(grep 'APP_VERSION = ' server.py | head -n 1 | cut -d '"' -f 2)
if [ -z "$VERSION" ]; then
    VERSION="1.2.0"
fi
DMG_NAME="DynamicSoundboard.dmg"
VERSIONED_DMG="DynamicSoundboard-${VERSION}.dmg"
STAGING_DIR="dmg_staging"
ICON_PATH="app_icon.icns"

rm -rf "$STAGING_DIR" "$DMG_NAME" "$VERSIONED_DMG"
mkdir -p "$STAGING_DIR"

if [ ! -d "dist/$APP_NAME.app" ]; then
    echo "Ошибка: dist/$APP_NAME.app не найден! Сначала соберите приложение через PyInstaller." >&2
    exit 1
fi

# Внедряем версию в Info.plist бандла macOS
if [ -f "dist/$APP_NAME.app/Contents/Info.plist" ]; then
    plutil -replace CFBundleShortVersionString -string "$VERSION" "dist/$APP_NAME.app/Contents/Info.plist" 2>/dev/null || true
    plutil -replace CFBundleVersion -string "$VERSION" "dist/$APP_NAME.app/Contents/Info.plist" 2>/dev/null || true
fi

# Очистка xattr и повторная ad-hoc подпись бандла после модификации Info.plist
echo "🔏 Проверка и подпись приложения (ad-hoc codesign)..."
xattr -cr "dist/$APP_NAME.app"
codesign --force --deep --sign - "dist/$APP_NAME.app"
codesign --verify --deep --strict "dist/$APP_NAME.app"

cp -R "dist/$APP_NAME.app" "$STAGING_DIR/"
ln -s /Applications "$STAGING_DIR/Applications"

if [ -f "$ICON_PATH" ]; then
    cp "$ICON_PATH" "$STAGING_DIR/.VolumeIcon.icns"
    SetFile -c icnC "$STAGING_DIR/.VolumeIcon.icns" 2>/dev/null || true
    SetFile -a C "$STAGING_DIR" 2>/dev/null || true
fi

find "$STAGING_DIR" -name ".DS_Store" -delete 2>/dev/null || true

hdiutil create \
  -volname "$APP_NAME v$VERSION" \
  -srcfolder "$STAGING_DIR" \
  -ov \
  -format UDZO \
  "$DMG_NAME"

cp "$DMG_NAME" "$VERSIONED_DMG"
rm -rf "$STAGING_DIR"

echo "✅ Готово: $DMG_NAME и $VERSIONED_DMG успешно созданы!"
ls -lh "$DMG_NAME" "$VERSIONED_DMG"
