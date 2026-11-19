---
name: release-and-build
description: Use when building standalone packages (macOS .dmg, Windows .zip) or preparing a new release with version bump and changelog.
---

# Release and Packaging Runbook

This skill defines the complete packaging, verification, and release workflow for **Dynamic Soundboard** on macOS and Windows.

> **CRITICAL RULE:** Do NOT trigger standalone packaging or builds (`pyinstaller`, `make_dmg.sh`, `.zip`) during normal feature development or debugging. Only invoke this procedure when explicitly instructed by the user to build or release.

---

## 1. Pre-Release Verification Checklist

Before compiling or bumping versions, perform the following integrity checks:

```bash
# 1. Python syntax check
python3 -m py_compile server.py

# 2. HTML/JS syntax validation (macOS)
python3 -c "import re, subprocess; m = re.search(r'<script>(.*?)</script>', open('index.html').read(), re.DOTALL); subprocess.run(['/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc', '-e', f'new Function(String.raw\`{m.group(1)}\`)'], check=True)"

# 3. Verify server starts and responds (Headless / No Browser)
python3 server.py --no-browser &
SERVER_PID=$!
sleep 2
curl -I http://127.0.0.1:8000/api/library || curl -I http://127.0.0.1:8001/api/library
kill $SERVER_PID
```

---

## 2. Version Synchronization (SemVer 2.0.0)

When incrementing the version (e.g. `1.0.1` -> `1.0.2`):

1. **`server.py`**: Update `APP_VERSION = "X.Y.Z"` (near line 50).
2. **`index.html`**:
   - `<title>Dynamic Soundboard vX.Y.Z</title>`
   - Toolbar badge in Tools section: `<span>vX.Y.Z</span>`
   - Help modal header: `guideModal` `<h2>... vX.Y.Z ...</h2>`
3. **`make_dmg.sh`**: Update `VERSION="X.Y.Z"`.
4. **`CHANGELOG.md`**: Add section `## [X.Y.Z] — YYYY-MM-DD` following [Keep a Changelog](https://keepachangelog.com/).

---

## 3. macOS Development Build (Standalone App without DMG)

When testing intermediate changes or asked to build the app for local execution without a release DMG:

```bash
# Сборка standalone бандла в dist/Dynamic Soundboard.app (~3-4 сек)
./build_app.sh

# Запуск прямо из папки
open "dist/Dynamic Soundboard.app"
```

---

## 4. macOS Release Packaging (`.dmg`)

Only trigger full DMG packaging after development is verified and when the user explicitly requests an installer or release image:

```bash
# 1. Собрать актуальный standalone бандл
./build_app.sh

# 2. Упаковать DMG с симлинком Applications и иконкой тома
./make_dmg.sh

# 3. Проверить результат
ls -lh DynamicSoundboard.dmg DynamicSoundboard-*.dmg
```

> **Gatekeeper Notice:** Unsigned macOS bundles require users to open via Right-click -> Open on first run.

---

## 5. Windows Build Workflow (`.zip`)

On Windows PowerShell or Command Prompt (`build_windows.bat` can also be run directly):

```powershell
# 1. Terminate running processes and clean build tree
Stop-Process -Name "Dynamic Soundboard", "python" -Force -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force build, dist, *.spec, *.bak, DynamicSoundboard_Windows.zip -ErrorAction SilentlyContinue

# 2. Compile .exe with PyInstaller
pyinstaller --noconfirm --onedir --windowed `
  --name "Dynamic Soundboard" `
  --add-data "index.html;." `
  --icon "icon.ico" `
  server.py

# 3. Compress portable release folder
Compress-Archive -Path "dist\Dynamic Soundboard\*" -DestinationPath "DynamicSoundboard_Windows.zip" -Force

# 4. Clean temporary build objects
Remove-Item -Recurse -Force build, *.spec -ErrorAction SilentlyContinue
Get-Item DynamicSoundboard_Windows.zip
```

---

## 6. Git Tagging and Commit

```bash
git add server.py index.html make_dmg.sh CHANGELOG.md RELEASING.md AGENTS.md
git commit -m "chore(release): bump version to vX.Y.Z"
git tag -a "vX.Y.Z" -m "Release vX.Y.Z"
# git push origin main --tags
```
