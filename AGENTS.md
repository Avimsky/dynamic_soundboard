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
- **4 Decks:** Color-coded: Deck 1/A (Electric Cyan `#00e5ff`), Deck 2/B (Safety Orange `#ff5500`), Deck 3/C (Acid Mint `#00e676`), Deck 4/D (UV Violet `#c084fc`). Responsive grid: 4 columns on large screens, snaps to 2x2 grid below 1300px.
- **Cue Mode (⌥ Option / Alt + Click):** Loads track to deck, stops active playback, seeks to 0:00, sets paused state with zero volume; plays immediately on ▶.
- **Staging Rack (Queue Drawer):** Collapsible bottom rack for live track staging and instant routing to any deck.

---

## 3. Codebase Navigation Map

Use this map to target specific line ranges with `read_file` or `edit_file` instead of inspecting full files (strictly 50–150 lines per read):

### `server.py` (4 182 lines)
* **Lines 1–196:** Imports, system paths, user space constants (`~/Music/DynamicSoundboard`), `LIBRARY_DIR`, `BIN_DIR`, `BACKUPS_DIR`, `APP_VERSION`, port freeing.
* **Lines 197–393:** Dependency discovery (`find_ffmpeg`, `find_ytdlp`, `find_ffprobe`, `find_existing_file_variant`).
* **Lines 394–621:** Health check and SSL security (`run_tools_health_check`, `get_secure_ssl_context`, `check_tools_updates`).
* **Lines 622–1027:** Tool installer and auto-updater (`run_tools_installer`, `run_ytdlp_update`).
* **Lines 1028–1447:** External service integration / Yandex Music (`get_yandex_cookie_header`, `execute_yandex_download_task`).
* **Lines 1448–1980:** Spotify integration / metadata extraction & audio download (`is_spotify_url`, `get_spotify_embed_data`, `execute_spotify_download_task`).
* **Lines 1981–2270:** YouTube / yt-dlp download worker (`execute_download_task`).
* **Lines 2271–2680:** Audio library scanner, duration scanner (`run_duration_scanner`), embedded cover parser (`get_embedded_cover`), config loader/saver, metadata aggregator (`get_library_data`).
* **Lines 2681–2860:** Backup snapshots and restore manager (`generate_backup_manifest`, `create_backup_snapshot`, `restore_backup_data`).
* **Lines 2861–4130:** `MultiDeckServer` handler (SimpleHTTPRequestHandler):
  * REST API routes (`/api/...`, `/api/backup/...`, `/api/copy_track`).
  * Audio streaming with mandatory **HTTP 206 Partial Content (Range)**.
* **Lines 4131–end:** Server runner `run_server`, port pool (8000–8024), CLI flags (`--no-browser`, `--headless`), browser launcher, signal handlers.

### `index.html` (11 270 lines)
* **Lines 1–4020: CSS Styles (`<style>`)** — Hardware Obsidian synth design (Teenage Engineering OP-XY), 4 deck themes, OLED cassette animators, VU meters, tactile ghost-mode keys, responsive 4-col / 2x2 grid, modals, Presets & Scene strips, Staging Rack drawer.
* **Lines 4021–4990: HTML DOM Markup (`<body>`)** — 4 deck containers (1, 2, 3, 4), master transport, Presets console section, Scene Status Strip, Staging Rack drawer, library panel, modal dialogs (tools, guide, tactical pop-up folder, backup & presets modal).
* **Lines 4991–5300: Web Audio Initialization & Unlock** — `setupGestureAudioUnlock()`, `resumeAutoplayGesture()`, toast notifications, state restoration.
* **Lines 5301–6400: Audio Engine & Mixer** — `initAudio()`, `GainNode` hardware routing, Scene Audio & UX engine (`playScenePreset`, `exitScenePreset`), crossfader logic, and master channel.
* **Lines 6401–8500: Library UI & Folders** — `fetchLibrary()`, `renderCards()`, `renderFolder()`, tactical modal folders, presets integration (`copyTrackToPreset`), folder sorting/filtering, favorites, search.
* **Lines 8501–9550: Staging Rack / Queue Drawer & Drag-and-Drop** — `initTrackQueue()`, drawer toggling, track staging and rapid assignment to decks, drag-and-drop handlers (`handleDrop`, `initDeckDragAndDrop`).
* **Lines 9551–10180: System Integration** — MediaSession API, global shortcuts (1–4, Q/W/E, Alt+numbers, Space scene exit).
* **Lines 10181–end: Backup, Presets & Structure Modal logic, Spotify / YouTube / Yandex Music download queue, external tools installer / health check modals.**

---

## 4. Rules for AI Agents Editing This Repository

1. **Token & Context Efficiency (Strict Prohibition on Full File Dumps):**
   - Files `index.html` (9 225 lines) and `server.py` (3 258 lines) total over 550 KB. Never perform a full `read_file` on them.
   - Targeted reads only: strictly 50–150 lines with `StartLine` and `EndLine`.
   - To locate lines before reading, use:
     `python3 -c "import re; [print(i+1, l.strip()) for i, l in enumerate(open('server.py')) if 'keyword' in l]"`
     or `grep -n -C 3 "pattern" server.py`
2. **Minimal Change Discipline & Surgical Edits:** Deliver the smallest viable diff that solves the problem. Use `edit_file` only on isolated functions. Never reformat large blocks of HTML/JS, expand scope silently, refactor unrelated code, or introduce unnecessary abstractions.
3. **Never Split `index.html`:** Keep all CSS and JavaScript inline.
4. **Preserve User Data Path:** Never redirect storage away from `~/Music/DynamicSoundboard/`.
5. **Preserve Audio Invariants:** Always preserve HTTP Range (206) in `server.py` and native `audio.onended` in `index.html`. Never use `setInterval`/`setTimeout` for audio scheduling.
6. **Syntax & Integrity Verification:** Always verify project health using `./verify.sh` (or `python3 -m py_compile server.py`) after making modifications.
7. **Testing & Development Builds (Like local-vtt):**
   - Active development is tested via `python3 server.py`. When testing server startup or APIs via automated scripts or background tasks, ALWAYS pass `--no-browser` (e.g. `python3 server.py --no-browser &` or set `DS_NO_BROWSER=1`) to prevent popping open a browser window and stealing user focus.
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
