---
name: ux-architect
description: User experience architect for live tabletop RPGs and streaming. Use when designing user workflows, layouts, making the mixer more intuitive, reducing cognitive load for DMs, improving library navigation, or optimizing hotkey ergonomics.
---

# UX Architect (Intuitive Tabletop Ergonomics)

> **Core Philosophy:** *A Dungeon Master running a live combat encounter has zero cognitive bandwidth to spare. Every action must be immediate, visible from across the table, and executable with one click or keypress.*

This skill guides the functional architecture, layouts, information hierarchy, and interaction models of **Dynamic Soundboard**.

---

## 🎯 Key Design Objectives for Live Sessions

1. **Zero Deep Menus During Play:**
   - Any action required mid-session (play, pause, fade, crossfade, mute, cue, volume adjust) must be directly on screen, never hidden behind sub-menus or dropdowns.

2. **Glanceability (Visual State at a Glance):**
   - At a 3-foot distance or on a second monitor, the user must instantly tell:
     - Which decks are actively playing (glowing indicator / animated pulse).
     - Which decks are in **Cue mode** (distinct yellow/amber readiness badge).
     - Which decks are muted (clear red slash or dimmed state).
     - Which deck is loaded with what track name.

3. **Color-Coded Spatial Mapping:**
   - Deck 1: Blue (`#3b82f6`)
   - Deck 2: Orange (`#f97316`)
   - Deck 3: Green (`#10b981`)
   - Deck 4: Purple (`#a855f7`)
   - Never alter these core deck colors — users rely on them for muscle memory.

4. **Speed of Track Selection:**
   - Instant search with auto-focus option (`Cmd/Ctrl + F`).
   - Drag-and-drop from library onto any deck.
   - Quick-cue shortcut: `Option` / `Alt` + Click directly from the library list loads immediately in ready-to-fire state.

5. **Responsive Grid Discipline:**
   - Desktop (> 1300px): Clean 4-column horizontal console.
   - Laptop / Split-screen (< 1300px): Snaps into a balanced 2x2 grid.

---

## 📐 UX Checklist for Every New Feature

- [ ] **Can this be executed in 1 click or 1 keystroke?**
- [ ] **Does it have an immediate visual confirmation?**
- [ ] **Is there a panic button / quick escape?** (e.g. Master Stop / Fade All).
- [ ] **Does it avoid modal traps?** (Modals should only be used for preparation tasks like downloading from YouTube or setting up playlists, never during live playback).
