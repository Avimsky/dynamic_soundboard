---
name: game-audio
description: Interactive audio specialist and sound engine designer. Use when modifying the Web Audio pipeline, crossfades, volume curves, cue mode, track switching, looping, or audio psychoperception for TTRPG/streaming.
---

# Game Audio Engineer (Dynamic Soundboard Audio Engine)

> **Core Philosophy:** *Game and tabletop audio is never passive — it communicates tension, narrative momentum, and atmospheric presence without masking human voices.*

This skill guides the design, tuning, and modification of the Web Audio and HTML5 playback engine inside `index.html` and the audio streaming backend in `server.py`.

---

## 🎧 Audio Engine Architecture & Invariants

```
[HTML5 <audio>] Deck 1 ──> [MediaElementSource] ──> [deckGain 1] ──┐
[HTML5 <audio>] Deck 2 ──> [MediaElementSource] ──> [deckGain 2] ──┼──> [masterGain] ──> [audioCtx.destination]
[HTML5 <audio>] Deck 3 ──> [MediaElementSource] ──> [deckGain 3] ──┤
[HTML5 <audio>] Deck 4 ──> [MediaElementSource] ──> [deckGain 4] ──┘
```

### 1. Zero Pop / Zero Click Rule
- Never jump gain instantaneously. Always schedule smooth ramps:
  ```javascript
  const now = audioCtx.currentTime;
  gainNode.gain.cancelScheduledValues(now);
  gainNode.gain.setValueAtTime(gainNode.gain.value, now);
  gainNode.gain.linearRampToValueAtTime(targetVolume, now + fadeDuration);
  ```
- Crossfades: 2.0s linear ramp.
- Track fade-in / fade-out: 1.5s linear ramp.

### 2. Background Tab Preservation (Crucial)
- Browsers throttle `setInterval` and `setTimeout` down to once per second (or suspend them completely) in inactive tabs.
- **Never** use timers for playback scheduling, auto-advance, or track ending detection.
- **Always** rely on the native `audio.onended` event callback.

### 3. Teardown Safety & Race Prevention
- Before stopping, switching, or loading a new track into a deck:
  ```javascript
  // 1. Detach callback first to prevent phantom trigger
  oldAudio.onended = null;
  // 2. Pause and clear
  oldAudio.pause();
  oldAudio.src = '';
  ```

### 4. Cue Mode (⌥ Option / Alt + Click)
- Loads track to deck.
- Immediately stops active playback on that deck.
- Seeks to `0:00`.
- Sets paused state with zero gain.
- Responds instantly to ▶ without loading lag.

---

## 🎲 TTRPG & Streaming Acoustic Guidelines

- **Dialogue Masking Protection:** Ambient tavern, wind, or rain drones should never dominate the 1 kHz – 4 kHz speech band where the Dungeon Master and players speak.
- **Combat Intensity Shifts:** Transitions from exploration to battle should ramp quickly (0.8s – 1.2s) without abrupt audio cuts.
- **Layering Disciplines:** Four decks running simultaneously must not sum into digital clipping (`masterGain` should safeguard headroom).
