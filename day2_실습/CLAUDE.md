# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

공부일지(study log) single-page web app: to-do list, daily review, Pomodoro timer that tracks net study time, 7-day study-time chart, and Markdown export. Plain HTML/CSS/JS — no build step, no dependencies, no package.json, no tests. UI text is Korean.

## Running

Open `index.html` directly in a browser (`Start-Process index.html`). Node is not installed on this machine, so `node --check` is unavailable.

Headless smoke check (verifies the script runs and renders the chart):

```powershell
$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
Start-Process $edge -ArgumentList "--headless=new","--disable-gpu","--virtual-time-budget=3000","--dump-dom","file:///<abs path>/index.html" -RedirectStandardOutput out.html -Wait -NoNewWindow
```

To test logic with data, make a copy of `index.html` in a scratch folder that seeds `localStorage` in a `<script>` before `script.js`, then appends a `<script>` that writes a result (e.g. `buildMarkdown(viewDate)`) into the DOM, and dump-dom it. `script.js` uses top-level `const`/functions, so those globals are reachable from later scripts.

## Architecture (`script.js`)

**Storage is the source of truth.** Every render function re-reads `localStorage` via `loadDay(date)`; there is no in-memory model of day data. Mutations follow load → mutate → `saveDay` → re-render (see `updateTodos`).

localStorage keys:
- `studylog:day:YYYY-MM-DD` → `{ todos:[{id,text,done}], review:{rating,good,bad,next}, studySeconds, pomodoros }` — `loadDay` merges with `emptyDay()` so missing fields are safe.
- `studylog:settings` → timer minutes, `longEvery`, `sound`, `notify`.
- `studylog:timer` → persisted timer state so a running timer survives reload.

**Dates** are local-time `YYYY-MM-DD` strings built with `fmtDate`/`parseDate` — never use `toISOString()` (UTC shift). `viewDate` is the date being displayed; changing it goes through `setViewDate` → `renderAll`.

**Timer model** (`timer` object): wall-clock based — `endAt` and `lastTick` are `Date.now()` timestamps, `tick()` runs every 250 ms. Key invariants:
- Study time is accumulated in `tick()` only in `focus` mode, as `min(now, endAt) - lastTick`, buffered in `studyCarryMs` and written in whole seconds by `addStudyMs`. Paused/break time is never counted; reset/skip keep already-counted time.
- Study time and pomodoro counts always go to **today's** record (`todayStr()`), not `viewDate`.
- Any operation that stops or changes a running timer must call `tick()` first to bank elapsed time. `completeSession` sets `running = false` before `switchMode` to avoid recursing through `tick()`.
- `completeSession(natural)`: only natural completion of a focus session increments `pomodoros` and `cycle` (long break every `settings.longEvery`). After completion the next mode is selected but not auto-started.
- Audio is generated with Web Audio (`beep`); the `AudioContext` is created in `startTimer` because browsers require a user gesture.

**Review** textareas autosave with a 400 ms debounce (`reviewTimer`); `flushReview()` forces a pending save — call it before anything that reads the review from storage (e.g. `exportMarkdown`).

**Theming**: `body.mode-break` swaps the `--accent` CSS variables (red for focus, green for breaks) in `style.css`.
