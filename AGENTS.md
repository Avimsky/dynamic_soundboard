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
- **Audio Pipeline:** Each deck routes an HTML5 `<audio>` element through Web Audio `GainNode` stages (`trackGain -> deckGain/slotGain -> masterGain -> audioCtx.destination`). Crossfades and fade-in/out use linear gain ramps; preserve smooth clickless transitions.
- **Background Tab Preservation:** Track switching and autoplay must use native `audio.onended` callbacks (and `audio.loop` for single-track repeat). **Never** use `setInterval` or `setTimeout` for audio scheduling (browsers throttle timers in background tabs).
- **Teardown Safety:** Always detach callbacks first (`oldAudio.onended = null;`) before stopping or switching tracks to prevent race conditions.
- **Visual Design & 4 Decks:** Matte grey industrial hardware palette (see local `DESIGN.md` if present; canvas `#17181c`, surface `#1f2127`, recessed `#0f1013`). Deck accents in `:root`: Deck 1/A (`#2da8c8`), Deck 2/B (`#d45d2a`), Deck 3/C (`#2fa36b`), Deck 4/D (`#966fd6`). Responsive grid: 4 columns desktop, snaps to 2x2 (`1 | 3` over `2 | 4`) at `<= 1260px` (`<= 1120px` in compact mode).
- **Cue Mode (`Option` / `Alt` + Click):** Loads track to deck, stops active playback, seeks to 0:00, sets paused state with zero volume; plays immediately on Play.
- **FX Layers & Staging Rack:** Two collapsible ambient FX channels (`FX-1`/`FX-2`, key `F`) backed by `fx_library/`, plus the collapsible `queueDrawer` Staging Rack for live track routing.

---

## 3. Codebase Navigation Map

Use this map to target specific line ranges with `read_file` or `edit_file` instead of inspecting full files (strictly 50–150 lines per read):

### `server.py` (6 012 lines)
* **Lines 1–233:** Imports, Windows windowed/subprocess guards, `APP_VERSION`, `DATA_DIR` (`DS_DATA_DIR` override, default `~/Music/DynamicSoundboard`), `LIBRARY_DIR`, `FX_LIBRARY_DIR`, `TOOLS_DIR`, `BACKUPS_DIR`, `is_safe_library_path`, `resolve_library_subpath`.
* **Lines 234–466:** Dependency discovery (`resolve_binary`, `find_ffmpeg`, `find_ytdlp`, `find_ffprobe`), process cleanup helpers, tool version inspection.
* **Lines 467–798:** Health check (`run_tools_health_check`), SSL security (`get_secure_ssl_context`), app/tool update checks.
* **Lines 799–1107:** Tool installer and auto-updater (`run_tools_installer`, `run_ytdlp_update`).
* **Lines 1108–1847:** Yandex Music integration (`find_yandex_browser_profile`, cookie/OAuth extraction, playlist metadata helpers, `execute_yandex_download_task`).
* **Lines 1848–2511:** Spotify integration (`is_spotify_url`, Embed API parsing, `execute_spotify_download_task`).
* **Lines 2512–2818:** YouTube / SoundCloud / `yt-dlp` download worker (`execute_download_task`).
* **Lines 2819–3165:** Config loader/saver (`load_config`, `save_config`), duration probe, FX batch optimization (`run_fx_batch_optimization`).
* **Lines 3166–3971:** Duration scanner (`run_duration_scanner`), embedded cover parser, genre migration (`migrate_library_to_genres`), FX scanner (`scan_fx_library`), library aggregator (`get_library_data`).
* **Lines 3972–4168:** Backup manifest, snapshots, and restore manager (`generate_backup_manifest`, `create_backup_snapshot`, `restore_backup_data`).
* **Lines 4169–5698:** `MultiDeckServer` handler (`SimpleHTTPRequestHandler`): HTTP 206 Partial Content Range streaming, `/hardware` legacy route, SSE `/api/remote_stream`, and REST endpoints (`/api/...`).
* **Lines 5699–6012:** Instance PID cleanup (`cleanup_previous_instances`, `DS_NO_PID_CLEANUP`), macOS Carbon global hotkeys (`DS_SKIP_HOTKEYS`), `run_server` (`DS_PORT` override, default 8000–8024), CLI flags (`--no-browser`, `--headless`, `-n`).

### `index.html` (~15 916 lines)
* **Lines 1–5340:** `<head>` and inline `<style>` — CSS tokens (`:root`), matte hardware chassis, 4 deck themes, compact mode, FX strip, modals, Staging Rack drawer.
* **Lines 5341–6543:** `<body>` HTML markup — top console bar, `#sceneStatusStrip`, 4 deck containers, `#toolsModal`, `#guideModal`, `#whatsNewModal`, `#queueDrawer`.
* **Lines 6544–7461:** Web Audio unlock (`setupGestureAudioUnlock`), `initAudio()`, gain graph, scene audio engine.
* **Lines 7462–10124:** Scene exit (`exitScenePreset`), library fetch/render (`fetchLibrary`, `renderCards`), folder views, search, favorites, drag-and-drop entry points (`handleDrop`).
* **Lines 10125–12114:** Drag-and-drop, deck audio teardown/events (`onended`), Staging Rack (`initTrackQueue`, `initDeckDragAndDrop`), modals (`openWhatsNewModal`).
* **Lines 12115–14765:** Presets (`applyDeckPreset`), backup/structure modals, downloads queue, tools modal (`openToolsModal`).
* **Lines 14766–15916:** FX layers (`initFxLayers`), compact mode toggle (`toggleCompactDecks`), audio output selector (`setSinkId` + Firefox `MediaStreamDestination` bridge).

---

## 4. Rules for AI Agents Editing This Repository

1. **Token & Context Efficiency (Strict Prohibition on Full File Dumps):**
   - Files `index.html` (~15 916 lines, ~737 KB) and `server.py` (6 012 lines, ~270 KB) exceed 1 MB combined. Never perform a full `read_file` on them.
   - Targeted reads only: strictly 50–150 lines with `StartLine` and `EndLine`.
   - To locate lines before reading, use:
     `grep -n -C 3 "pattern" server.py`
     or `python3 -c "import re; [print(i+1, l.strip()) for i, l in enumerate(open('server.py')) if 'keyword' in l]"`
2. **Minimal Change Discipline & Surgical Edits:** Deliver the smallest viable diff that solves the problem. Use `edit_file` only on isolated functions. Never reformat large blocks of HTML/JS, expand scope silently, refactor unrelated code, or introduce unnecessary abstractions.
3. **Never Split `index.html`:** Keep all CSS and JavaScript inline.
4. **Preserve User Data Path:** Never redirect default storage away from `~/Music/DynamicSoundboard/`. Use `DS_DATA_DIR` only for isolated testing.
5. **Preserve Audio Invariants:** Always preserve HTTP Range (206) in `server.py` and native `audio.onended` in `index.html`. Never use `setInterval`/`setTimeout` for audio scheduling.
6. **Syntax & Integrity Verification:** Always verify project health using `./verify.sh` (or `python3 -m py_compile server.py`) after making modifications. Note: `verify.sh` checks only the first `<script>` tag and creates `__pycache__`.
7. **Testing & Isolated Development Runs:**
   - Default dev launch: `python3 server.py --no-browser` (or `DS_NO_BROWSER=1`).
   - For isolated or parallel agent smoke tests, always pass all isolation flags so agents do not kill each other, hijack macOS global hotkeys, or touch real user data:
     `DS_DATA_DIR=$(mktemp -d) DS_PORT=8015 DS_NO_PID_CLEANUP=1 DS_SKIP_HOTKEYS=1 DS_NO_BROWSER=1 python3 server.py --no-browser`
   - Never run release installers (`.dmg`/`.zip`) unless explicitly requested. For macOS standalone app test builds only when asked: `./build_app.sh`.
8. **Packaging & Releases (.dmg / .zip):** When explicitly asked to package a release installer, follow `.agents/skills/release-and-build/SKILL.md`, bump SemVer (+0.0.1), update `APP_VERSION` in `server.py`, version badges/titles in `index.html`, and add an entry to `CHANGELOG.md`. `make_dmg.sh` reads `APP_VERSION` dynamically from `server.py` and does not require manual editing.

---

## 5. Multi-Agent Collaboration Protocol (Gemini + OpenAI Codex)

1. **Git Worktree Isolation:** Never have two agents edit the same working tree or commit directly to `main`. Use dedicated worktrees and short branches (`gemini/<task>`, `codex/<task>`). Note: `.github/workflows/build-release.yml` triggers cross-platform builds on every push to `main`/`master`.
2. **Single File Owner per Task:** Do not assign parallel edits to the same monolith (`index.html` or `server.py`). Split work strictly along boundaries (e.g., Agent A owns `server.py` API contract, Agent B owns `index.html` UI or docs/scripts).
3. **Sequential Integration:** Merge branches into `main` one at a time after running `./verify.sh` and checking `git diff --stat`.
4. **Release & Version Bump Ownership:** Only one agent may bump `APP_VERSION`, edit `CHANGELOG.md`, or create release tags/builds, and only on explicit user request.
5. **Skill Parity for Codex:** Codex does not auto-load `.agents/skills/`. Treat the summary in Section 6 below as mandatory, and read the corresponding `.agents/skills/<name>/SKILL.md` file whenever working in that area.

---

## 6. Specialized Project Skills (`.agents/skills/`)

- **`minimal-change`** (`.agents/skills/minimal-change/SKILL.md`): Surgical diffs only; zero drive-by refactoring, scope creep, or extra abstractions.
- **`game-audio`** (`.agents/skills/game-audio/SKILL.md`): Web Audio pipeline, clickless linear ramps, background tab `audio.onended`/`audio.loop`, teardown safety (`oldAudio.onended = null`).
- **`ux-architect`** (`.agents/skills/ux-architect/SKILL.md`): Rapid 1-click live-session ergonomics, clear deck state visibility, low cognitive load, hotkey ergonomics.
- **`ui-finish-gate`** (`.agents/skills/ui-finish-gate/SKILL.md`): Matte industrial hardware aesthetics, crisp contrast, restrained deck accents, tactile micro-interactions.
- **`reality-checker`** (`.agents/skills/reality-checker/SKILL.md`): Evidence-based verification (syntax check, HTTP 206 Range check, process cleanup, no speculative "should work" claims).
- **`release-and-build`** (`.agents/skills/release-and-build/SKILL.md`): Standalone PyInstaller compilation, SemVer sync, macOS `.dmg` and Windows `.zip` packaging.
