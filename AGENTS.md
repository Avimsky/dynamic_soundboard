# AGENTS.md — Dynamic Soundboard Project Instructions

## 1. Project Overview & Philosophy

Dynamic Soundboard is a desktop audio mixing and soundboard utility designed for game masters (TTRPGs / D&D) and live streamers. It runs as a self-hosted local web application launched in the user's default web browser (http://127.0.0.1:8000 or next available port), packaged as a standalone native bundle without third-party frameworks.

### Key Goals & Constraints

- **Ultra-lightweight distribution:** Packaging must remain under 20–30 MB without bundled media.
- **Zero remote dependencies:** No external database, npm, webpack, or frontend frameworks. All UI is native Vanilla JavaScript, HTML5, and CSS3.
- **Strict User Data Isolation:** User music, cached binaries (ffmpeg, yt-dlp), and configurations live strictly in user space:
  - macOS: `~/Music/DynamicSoundboard/` (`library/`, `bin/`, `config.json`, `user_cookies.txt`)
  - Windows: `%USERPROFILE%\Music\DynamicSoundboard\` (`library\`, `bin\`, `config.json`, `user_cookies.txt`)
- **Do not write state inside .app / dist/ bundles:** Read-only Gatekeeper restrictions on macOS prohibit writing runtime logs, media, or configs inside the compiled executable directory.

---

## 2. Technical Stack

- **Backend:** Python 3.10+ using `http.server.ThreadingHTTPServer` (no Flask/FastAPI/Django).
- **Frontend:** Vanilla HTML5, CSS3 (flexbox/grid layout), native Web Audio API (`AudioContext`, `GainNode`, `MediaElementAudioSourceNode`), and `HTMLAudioElement`.
- **Packaging:** PyInstaller (`--onedir --windowed`).
- **External CLI Tools:** `yt-dlp`, `ffmpeg`, `ffprobe` (downloaded on demand or discovered in system PATH).

---

## 3. Core Architecture & Rules

### Backend (`server.py`)

1. **Multi-threaded Server:** Subclasses `ThreadingHTTPServer` and `SimpleHTTPRequestHandler`.
2. **Dynamic Port Binding:** Ports bind starting at 8000 up to 8024 with socket options `SO_REUSEADDR` (and `SO_REUSEPORT` where applicable) to prevent `TIME_WAIT` port lockups.
3. **HTTP 206 Partial Content (HTTP Range):** Must always be handled for audio files to support scrubbing without resetting to byte 0.
4. **Subprocess Execution:**
   - On Windows, always pass `creationflags=subprocess.CREATE_NO_WINDOW` when calling CLI utilities (`yt-dlp`, `ffmpeg`, `open`, etc.) to prevent popping black console windows over the GUI.
   - On macOS, use `subprocess.Popen(["/usr/bin/open", path])` for opening directories.
5. **Headless / Windowed Redirection:** In windowed mode on Windows, `sys.stdout` and `sys.stderr` can be `None`. Ensure safety via redirects to `os.devnull` on startup.

### Frontend (`index.html`)

1. **Single-File Mandate:** All CSS and JavaScript remain inside `index.html`. Do not split into external `.css` or `.js` files.
2. **Audio Pipeline:**
   - Each deck maintains an HTML5 `<audio>` element routed into a dedicated Web Audio `GainNode` for individual channel volume, which then feeds into a `masterGain` node.
   - **Crossfades:** 2.0-second linear ramps between pairs (A ⇄ B, A ⇄ C, B ⇄ C).
   - **Fade In/Out:** Track transitions use `FADE = 1.5s` linear ramps.
3. **Background Tab Preservation:**
   - Track switching and autoplay logic must rely on native `audio.onended` callbacks. Never rely on `setInterval` or `setTimeout` for audio playback scheduling, as modern browsers throttle timers in background tabs.
   - When tearing down an active track, always detach the callback first (`oldAudio.onended = null;`) to avoid double-skip race conditions.

---

## 4. Feature Specifications

### 4-Deck Layout

- **Decks A, B, C, D:** Color-coded:
  - Deck A: Blue (`#3b82f6`)
  - Deck B: Orange (`#f97316`)
  - Deck C: Green (`#10b981`)
  - Deck D: Purple (`#a855f7`)
- **Responsive Grid:** High-res screens display a 4-column row. Below 1300px or in split-window mode, the decks snap into a compact 2x2 grid.

### Cue Mode (Preload)

- **Standard Click:** Immediately routes track to selected deck and triggers playback with fade-in.
- **Cue Click (⌥ Option on macOS / Alt on Windows):**
  - Sends track to the deck.
  - Stops any currently playing audio.
  - Seeks to position 0:00.
  - Sets playback state to paused (`isPaused = true`).
  - Sets the deck button to ▶ (Play) with zero output volume.
  - Audio triggers instantly when ▶ is pressed by the user.

### Playlists & Subfolders

- Any subfolder within a library category is treated as an autonomous playlist.
- Clicking deck buttons (A-D) on a playlist card shuffles the tracks and enables Auto mode.
- Clicking the playlist card body opens a modal track-list inspection dialog with track durations and individual deck buttons.

### YouTube & Authentication Architecture

YouTube downloads support 3 distinct operational modes without silent fallback:

1. **No Cookies (Default):** Direct call to `yt-dlp` for unrestricted public audio.
2. **Browser Cookies:** Passes `--cookies-from-browser <browser>` (`chrome`, `firefox`, `safari`, `edge`, `opera`, `brave`).
3. **File-based Cookies:**
   - User uploads `cookies.txt` via UI button into `~/Music/DynamicSoundboard/user_cookies.txt`.
   - `server.py` passes `--cookies ~/Music/DynamicSoundboard/user_cookies.txt`.
   - If not present when selected, return an explicit error prompt instructing the user to upload it.

---

## 5. Build & Release Runbooks

### macOS Build Runbook (`.dmg`)

Workspace directory: `/Users/edya/separated/epic_audio`

```bash
cd /Users/edya/separated/epic_audio

# 1. Terminate existing instances and purge artifacts
killall Python python3 2>/dev/null || true
rm -rf build dist dmg_staging __pycache__ DynamicSoundboard.dmg "Dynamic Soundboard.spec" *.bak

# 2. Compile standalone bundle via PyInstaller
pyinstaller --noconfirm --onedir --windowed \
  --name "Dynamic Soundboard" \
  --add-data "index.html:." \
  --icon "app_icon.icns" \
  server.py

# 3. Package DMG with Applications symlink & volume icon
./make_dmg.sh

# 4. Clean build caches while retaining DMG
rm -rf build dmg_staging __pycache__ "Dynamic Soundboard.spec"
ls -lh DynamicSoundboard.dmg
```

> **Gatekeeper Notice for Distribution:** Unsigned macOS bundles require users to open the app via Right-click → Open on first run.

### Windows Build Runbook (`.zip`)

Workspace directory: `C:\Projects\DynamicSoundboard`

```powershell
Set-Location "C:\Projects\DynamicSoundboard"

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

## 6. Rules for AI Agents Editing This Repository

1. **Never split `index.html` into separate asset files.** Maintain all JS and CSS inline.
2. **Never change the config location away from `~/Music/DynamicSoundboard/`.**
3. **Always preserve HTTP Range (206) handling in `server.py` during refactors.**
4. **Preserve `onended` event transitions;** do not substitute browser timers for audio loop/transition events.
5. **Always test or run syntax checks (`python3 -m py_compile server.py`) after modifying the backend.**
