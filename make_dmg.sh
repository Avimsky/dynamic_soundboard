#!/usr/bin/env bash
set -e

APP_NAME="Dynamic Soundboard"
DMG_NAME="DynamicSoundboard.dmg"
STAGING_DIR="dmg_staging"
ICON_PATH="app_icon.icns"

rm -rf "$STAGING_DIR" "$DMG_NAME"
mkdir -p "$STAGING_DIR"

cp -R "dist/$APP_NAME.app" "$STAGING_DIR/"
ln -s /Applications "$STAGING_DIR/Applications"

if [ -f "$ICON_PATH" ]; then
    cp "$ICON_PATH" "$STAGING_DIR/.VolumeIcon.icns"
    SetFile -c icnC "$STAGING_DIR/.VolumeIcon.icns" 2>/dev/null || true
    SetFile -a C "$STAGING_DIR" 2>/dev/null || true
fi

find "$STAGING_DIR" -name ".DS_Store" -delete 2>/dev/null || true

hdiutil create \
  -volname "$APP_NAME" \
  -srcfolder "$STAGING_DIR" \
  -ov \
  -format UDZO \
  "$DMG_NAME"

rm -rf "$STAGING_DIR"
echo "Готово: $DMG_NAME успешно создан!"
