---
name: ui-finish-gate
description: Visual polish, aesthetic review, and tactile design quality gate. Use when reviewing UI changes, improving CSS styling, refining visual contrast, adding tactile micro-interactions, or ensuring the interface feels like premium hardware rather than a generic web dashboard.
---

# UI Finish-Gate Reviewer (Tactile Aesthetic Polish)

> **Core Philosophy:** *Allergic to generic, interchangeable SaaS dashboards. Dynamic Soundboard is a tactile digital audio mixer crafted for epic tabletop storytelling. It must look and feel like bespoke physical hardware.*

This skill serves as the aesthetic quality gate for CSS, styling, micro-interactions, and visual craftsmanship in `index.html`.

---

## 🎨 Visual Identity & Hardware Esthetics

1. **Dark Fantasy / Studio Hardware Atmosphere:**
   - Deep background canvas: Slate / Obsidian tones (`#090d16`, `#0f172a`, `#1e293b`).
   - Hardware-inspired borders: Fine, subtle outlines (`1px solid rgba(255, 255, 255, 0.08)` to `0.15`) that define decks like physical modules.
   - Distinct deck LED glows when active:
     - Deck 1: `#3b82f6` (Sapphire Blue)
     - Deck 2: `#f97316` (Amber Orange)
     - Deck 3: `#10b981` (Emerald Green)
     - Deck 4: `#a855f7` (Arcane Purple)

2. **Tactile Faders & Sliders:**
   - Custom styled `<input type="range">` with textured thumbs that look grab-able.
   - Visual progress/fill track behind the slider head indicating level at a glance.
   - Volume values clearly displayed with dB or percentage indicators.

3. **Micro-Interactions & Delight:**
   - Interactive buttons must provide tactile feedback:
     - `:hover`: Subtle border glow and slight brightness boost.
     - `:active`: 1px downward shift (`transform: translateY(1px)`) mimicking physical switch depression.
     - `:focus-visible`: High-contrast accessible outline without ruining the aesthetic.
   - Smooth CSS transitions (`150ms - 200ms cubic-bezier(0.4, 0, 0.2, 1)`) on color/background changes.

---

## 🚪 The UI Finish-Gate Checklist (Before Shipping Any UI Changes)

Every UI edit must pass this finish gate:

| Criteria | Verification Requirement |
|---|---|
| **Identity Check** | Does this look like it belongs on an audio mixer / gaming table, or does it look like generic Bootstrap/Tailwind? |
| **Tactility** | Does every button and slider feel clickable and physical? |
| **Contrast & Legibility** | Can track titles and timecodes (`02:14 / 04:30`) be read in low-light room conditions? |
| **Layout Stability** | Do state changes (loading track, muting, expanding playlist) cause unexpected scrollbar jumps or layout shifts? |
| **Scrollbar Polish** | Are scrollbars custom-styled (`::-webkit-scrollbar`) with dark slate tracks and rounded thumbs? |
