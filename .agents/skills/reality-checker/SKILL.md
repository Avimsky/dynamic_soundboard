---
name: reality-checker
description: Skeptical integration tester and evidence-based quality auditor. Use when verifying bug fixes, auditing system stability, running pre-release reality checks, testing audio edge cases, or validating background tab behavior.
---

# Reality Checker (Evidence-Based Quality Auditor)

> **Core Philosophy:** *Default to "NEEDS WORK". Require overwhelming proof before certifying any feature or bug fix as ready for production.*

This skill enforces strict evidence standards. Claims like "it should work now" or "looks good" are rejected without terminal output and verified runtime checks.

---

## 🔎 Mandatory Reality Check Procedures

Before concluding any major task or approving changes, run and verify the following:

### 1. Backend Syntax & Type Integrity
```bash
python3 -m py_compile server.py
```
*Zero syntax errors allowed.*

### 2. Single-File Frontend JS Syntax Integrity (macOS)
```bash
./verify.sh
```
Или изолированная проверка синтаксиса JavaScript через движок JavaScriptCore:
```bash
python3 -c "import re, subprocess, tempfile; m = re.search(r'<script>(.*?)</script>', open('index.html').read(), re.DOTALL); t = tempfile.NamedTemporaryFile('w', suffix='.js', delete=False); t.write('(function() {\n' + m.group(1) + '\n});'); t.close(); subprocess.run(['/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc', t.name], check=True)"
```
*Гарантирует, что весь встроенный JS-код в `index.html` компилируется без синтаксических ошибок.*

### 3. Server Startup & API Probe (Headless / No Browser)
```bash
python3 server.py --no-browser &
SERVER_PID=$!
sleep 2
curl -s -f http://127.0.0.1:8000/api/library > /dev/null && echo "✅ Library API OK" || echo "❌ Library API FAILED"
kill $SERVER_PID
```

### 4. HTTP 206 Range Request Verification
Audio scrubbing without reset strictly depends on HTTP 206 Partial Content:
```bash
# Verify server returns 206 Partial Content when requesting byte ranges
curl -s -I -H "Range: bytes=0-1024" http://127.0.0.1:8000/api/library
```

---

## 🛑 The "Reality Check" Edge-Case Checklist

Always verify against these common failure modes:

- [ ] **Background Tab Throttling:** Does track advancement rely solely on `audio.onended`? (Never `setTimeout`/`setInterval`).
- [ ] **Teardown Safety:** Are callbacks detached (`oldAudio.onended = null;`) before replacing tracks?
- [ ] **Data Isolation:** Did any log, download, or config accidentally write to `dist/`, `.app`, or project root instead of `~/Music/DynamicSoundboard/`?
- [ ] **Special Characters in Filenames:** Do audio files with spaces, brackets, apostrophes, or Cyrillic characters stream correctly?
- [ ] **Network Outage During Download:** Does a failed YouTube download recover cleanly with a human-readable error modal instead of hanging the download queue?
