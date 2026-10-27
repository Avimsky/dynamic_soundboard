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

Use this map to target specific line ranges with `read_file` or `edit_file` instead of inspecting full files (strictly 50–150 lines per read):

### `server.py` (2 906 lines)
* **Lines 1–112:** Imports, system paths, user space constants (`~/Music/DynamicSoundboard`), `LIBRARY_DIR`, `BIN_DIR`, `APP_VERSION`.
* **Lines 113–292:** Dependency discovery (`find_ffmpeg`, `find_ytdlp`, `find_ffprobe`, `find_existing_file_variant`).
* **Lines 293–491:** Health check and SSL security (`run_tools_health_check`, `get_secure_ssl_context`).
* **Lines 492–745:** Tool installer and auto-updater (`run_tools_installer`, `run_ytdlp_update`).
* **Lines 746–1234:** External service integration / Yandex (`get_yandex_cookie_header`, `execute_yandex_download_task`).
* **Lines 1235–1612:** YouTube / yt-dlp download worker (`execute_download_task`).
* **Lines 1613–1930:** Audio library and metadata scanner (`run_duration_scanner`, cover parser `get_embedded_cover`, `get_library_data`).
* **Lines 1931–2860:** `MultiDeckServer` handler (SimpleHTTPRequestHandler):
  * REST API routes (`/api/...`).
  * Audio streaming with mandatory **HTTP 206 Partial Content (Range)**.
* **Lines 2861–end:** Server runner `run_server`, port pool (8000–8024), browser launcher.

### `index.html` (6 568 lines)
* **Lines 1–2144: CSS Styles (`<style>`)** — 4 deck styling, responsive grid (4 cols / 2x2), mixers, faders, modal dialogs.
* **Lines 2145–2721: HTML DOM Markup** — 4 deck containers (A, B, C, D), master section, library panel, download modals.
* **Lines 2722–3032: Web Audio Initialization & Unlock** — `setupGestureAudioUnlock()`, `resumeAutoplayGesture()`.
* **Lines 3033–3520: Audio Engine** — `initAudio()`, `GainNode` volume nodes, crossfader logic, and master channel.
* **Lines 3521–4105: Library UI & Folders** — `renderDropdowns()`, `renderUI()`, folder filtering.
* **Lines 4106–4659: Playback & Cards** — `handleLibrarySearch()`, `renderCards()`, `playCurrentPlaylistTrack()`, `audio.onended` logic.
* **Lines 4660–5468: Drag & Drop** — Track drag-and-drop handlers onto decks (`handleDrop`, `initDeckDragAndDrop`).
* **Lines 5469–5959: System Integration** — MediaSession API, global shortcuts (1–4, Q/W/E, Alt+numbers).
* **Lines 5960–end: Downloads Module** — Background polling (`startDownloadsPolling`), download queue rendering.

---

## 4. Rules for AI Agents Editing This Repository

1. **Token & Context Efficiency (Strict Prohibition on Full File Dumps):**
   - Files `index.html` (6 568 lines) and `server.py` (2 906 lines) total over 420 KB. Never perform a full `read_file` on them.
   - Targeted reads only: strictly 50–150 lines with `StartLine` and `EndLine`.
   - To locate lines before reading, use:
     `python3 -c "import re; [print(i+1, l.strip()) for i, l in enumerate(open('server.py')) if 'keyword' in l]"`
     or `grep -n -C 3 "pattern" server.py`
2. **Minimal Change Discipline & Surgical Edits:** Deliver the smallest viable diff that solves the problem. Use `edit_file` only on isolated functions. Never reformat large blocks of HTML/JS, expand scope silently, refactor unrelated code, or introduce unnecessary abstractions.
3. **Never Split `index.html`:** Keep all CSS and JavaScript inline.
4. **Preserve User Data Path:** Never redirect storage away from `~/Music/DynamicSoundboard/`.
5. **Preserve Audio Invariants:** Always preserve HTTP Range (206) in `server.py` and native `audio.onended` in `index.html`. Never use `setInterval`/`setTimeout` for audio scheduling.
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
