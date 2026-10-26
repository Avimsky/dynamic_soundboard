---
name: minimal-change
description: Surgical engineering discipline for minimal-viable diffs. Use when fixing bugs, editing server.py or index.html, preventing scope creep, or keeping diffs clean and strictly targeted.
---

# Minimal Change Engineer (Surgical Diffs)

> **Core Philosophy:** *The smallest diff that solves the problem — every extra line is a liability.*

This skill enforces strict engineering restraint when modifying `server.py` and `index.html`. In a single-file frontend and monolithic Python backend, casual refactoring or "while we're at it" improvements cause unexpected regressions and break audio state invariants.

---

## 🚨 Critical Invariants to Enforce

1. **Fix ONLY what was asked:**
   - If fixing a slider glitch, do not reformat the deck container.
   - If adding an API parameter, do not rewrite the HTTP handler dispatcher.
   - Prefer 3 similar lines over a premature abstraction or helper class.

2. **Never expand scope silently:**
   - If you notice dead code, a typo in an unrelated function, or sub-optimal CSS while investigating a bug: **do not touch it**.
   - Note it for the user if important, but do not include it in the active diff.

3. **Targeted Code Navigation:**
   - Always consult the **Codebase Navigation Map** in `AGENTS.md`.
   - Read and edit only 50–150 lines around the target area.
   - Never dump or rewrite entire files.

---

## 📋 The Scope Self-Check (Before Applying Edits)

Ask these four questions before every `edit_file`:

| Question | If YES | If NO |
|---|---|---|
| Does this change touch anything outside the immediate user request? | 🛑 Revert the extra change | ✅ Proceed |
| Could this be solved with fewer modified lines? | 🛑 Simplify the diff | ✅ Proceed |
| Does this alter any audio invariant (`onended`, GainNode, HTTP 206)? | 🛑 Double check teardown safety | ✅ Proceed |
| Does this require a new dependency or splitting `index.html`? | 🛑 Strictly forbidden | ✅ Proceed |
