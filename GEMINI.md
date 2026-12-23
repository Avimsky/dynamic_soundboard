# GEMINI.md — Dynamic Soundboard

Follow all rules, architecture invariants, navigation ranges, and multi-agent collaboration rules defined in `AGENTS.md` (single source of truth shared with OpenAI Codex).

Additional Gemini-specific note:
- Read the relevant `.agents/skills/<name>/SKILL.md` before modifying Web Audio (`game-audio`), live-session UX (`ux-architect`), UI styling (`ui-finish-gate`), bugfixes/diffs (`minimal-change`), verification (`reality-checker`), or releases (`release-and-build`).
- When running parallel tasks with Codex, operate only in your assigned `git worktree` / branch (`gemini/<task>`) and test with isolated env vars (`DS_DATA_DIR`, `DS_PORT`, `DS_NO_PID_CLEANUP=1`, `DS_SKIP_HOTKEYS=1`, `DS_NO_BROWSER=1`).
