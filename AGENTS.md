# AGENTS.md — Dynamic Soundboard Development Guidelines

## 1. Project Overview & Architecture

Dynamic Soundboard is a local desktop audio mixer for tabletop RPGs and streaming. It runs as a self-hosted local server (`http://127.0.0.1:8000` or next available port), packaged as a standalone native bundle via PyInstaller (`--onedir --windowed`).

### Core Constraints & Invariants
- **Zero Remote Dependencies:** Pure Vanilla JavaScript, HTML5, CSS3, and Python 3.10+ standard library. No frameworks, npm, webpack, or databases.
- **Single-File Frontend Mandate:** All HTML, CSS, and JS live strictly inside `index.html`. Never split into external asset files.
- **Strict User Data Isolation:** User music, cached binaries (`ffmpeg`, `yt-dlp`), and settings live strictly in user space:
  - macOS: `~/Music/DynamicSoundboard/` (`library/`, `bin/`, `config.json`, `user_cookies.txt`)
  - Windows: `%USERPROFILE%\Music\DynamicSoundboard\` (`library\`, `bin\`, `config.json`, `user_cookies.txt`)
  - **Never** write runtime logs, media, or configs inside `.app` or `dist/` bundles (Gatekeeper read-only restriction).
- **Lightweight Distribution:** Bundled executable must remain under 20–30 MB without user audio.

---

## 2. Technical Invariants

### Backend (`server.py`)
- **Server:** Subclasses `ThreadingHTTPServer` and `SimpleHTTPRequestHandler`.
- **Port Binding:** Dynamically binds ports 8000–8024 with `SO_REUSEADDR` (and `SO_REUSEPORT` where applicable) to prevent `TIME_WAIT` lockups.
- **HTTP 206 Partial Content (Range Requests):** Must always be handled for audio files to support scrubbing without resetting playback to 0:00.
- **Subprocesses:** On Windows, pass `creationflags=subprocess.CREATE_NO_WINDOW` to prevent terminal popups. On macOS, use `/usr/bin/open` to open folders.
- **Headless Safety:** When windowed on Windows, redirect `sys.stdout` and `sys.stderr` to `os.devnull`.

### Frontend & Audio Engine (`index.html`)
- **Audio Pipeline:** Each deck routes an HTML5 `<audio>` element through a dedicated Web Audio `GainNode` into `masterGain` and `audioCtx.destination`. Crossfades: 2.0s linear ramps; track fade-in/out: 1.5s linear ramps.
- **Background Tab Preservation:** Track switching and autoplay must use native `audio.onended` callbacks. **Never** use `setInterval` or `setTimeout` for audio scheduling (browsers throttle timers in background tabs).
- **Teardown Safety:** Always detach callbacks first (`oldAudio.onended = null;`) before stopping or switching tracks to prevent race conditions.
- **4 Decks:** Color-coded: Deck 1/A (Blue `#3b82f6`), Deck 2/B (Orange `#f97316`), Deck 3/C (Green `#10b981`), Deck 4/D (Purple `#a855f7`). Responsive grid: 4 columns on large screens, snaps to 2x2 grid below 1300px.
- **Cue Mode (⌥ Option / Alt + Click):** Loads track to deck, stops active playback, seeks to 0:00, sets paused state with zero volume; plays immediately on ▶.

---

## 3. Codebase Navigation Map

Use this map to target specific line ranges with `view_file` or `replace_file_content` instead of inspecting full files:

### `server.py` (~2,160 lines)
- **Lines 1–95:** Imports, system paths, user space constants (`LIBRARY_DIR`, `BIN_DIR`, `CONFIG_PATH`), `APP_VERSION`.
- **Lines 96–265:** Path security (`is_safe_library_path`), binary discovery (`find_ffmpeg`, `find_ytdlp`, `find_ffprobe`).
- **Lines 266–744:** Tool installer/updater (`run_tools_installer`, `check_tools_updates`, error humanizer).
- **Lines 745–955:** YouTube download worker (`execute_download_task`), cookie handling.
- **Lines 956–1057:** Config management (`load_config`, `save_config`).
- **Lines 1058–1398:** Audio duration probe (`ffprobe`), library and playlist scanning (`get_library_data`).
- **Lines 1399–2115:** `MultiDeckServer` handler: API endpoints (`/api/...`), HTTP 206 Range streaming.
- **Lines 2116–end:** Dynamic port binding (`run_server`) and browser launcher (`open_browser`).

### `index.html` (~5,640 lines)
- **Lines 1–1855:** `<style>`: Deck styling, dark D&D theme, responsive grid, modal dialogs, faders, crests.
- **Lines 1856–2357:** HTML Structure: 4 Deck boxes, Master controls, Library panel, Playlist modals, Download modal.
- **Lines 2358–3000:** `<script>`: Web Audio initialization, GainNodes, Volume sliders, Crossfader logic.
- **Lines 3001–4100:** Library UI rendering, Playlist inspection modal, Search, Favorites, Drag-and-drop.
- **Lines 4101–4600:** Core playback engine: Track loading, Cue mode, Auto-advance (`onended`), Deck swapping.
- **Lines 4601–4950:** Keyboard shortcuts (1-4 for play/pause, Q/W/E crossfades, Alt+1..4 mute) and Server shutdown.
- **Lines 4951–end:** YouTube download modal controller, Cookie upload handler, Background task polling.

---

## 4. Rules for AI Agents Editing This Repository

1. **Minimal Change Discipline:** Deliver the smallest viable diff that solves the problem. Never expand scope silently, refactor unrelated code, or introduce unnecessary abstractions.
2. **Token Efficiency:** Never dump or read entire `index.html` or `server.py` files. Use the Codebase Navigation Map to view and edit targeted line ranges (50–150 lines).
3. **Never Split `index.html`:** Keep all CSS and JavaScript inline.
4. **Preserve User Data Path:** Never redirect storage away from `~/Music/DynamicSoundboard/`.
5. **Preserve Audio Invariants:** Always preserve HTTP Range (206) in `server.py` and native `audio.onended` in `index.html`.
6. **Syntax Verification:** Always verify backend syntax (`python3 -m py_compile server.py`) after making modifications.
7. **Testing & Development Builds (Like local-vtt):**
   - Active development is tested via `python3 server.py`.
   - When asked to compile/build the app for testing without DMG, run `./build_app.sh`. It compiles the standalone app into `dist/Dynamic Soundboard.app` in ~3–4 seconds, runnable directly from the folder (`open "dist/Dynamic Soundboard.app"`).
   - Do NOT package release disk images (`.dmg` / `.zip`) unless explicitly asked to create a release installer.
8. **Packaging & Releases (.dmg / .zip):** When explicitly asked to package a release installer, follow `.agents/skills/release-and-build/SKILL.md` (`./make_dmg.sh`), bump SemVer (+0.0.1), and synchronize `APP_VERSION` across `server.py`, `index.html`, and `make_dmg.sh`.

---

## 5. Specialized Project Skills (`.agents/skills/`)

- **`minimal-change`**: Enforces minimal-viable diffs, scope checks, and surgical code modifications.
- **`game-audio`**: Web Audio pipeline, clickless gain scheduling, background tab playback, and TTRPG acoustics.
- **`ux-architect`**: Rapid 1-click ergonomics for live sessions, clear deck state visibility, and low cognitive load.
- **`ui-finish-gate`**: Anti-generic UI gate, tactile faders, dark fantasy studio hardware aesthetics, and micro-interactions.
- **`reality-checker`**: Evidence-based verification, edge-case testing, and production readiness checks.
- **`release-and-build`**: Standalone PyInstaller compilation, macOS `.dmg` packaging, and Windows `.zip` releases.
