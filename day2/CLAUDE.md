# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

This folder is not a git repository. Its one real file is `calculator.html`, a self-contained scientific calculator page with fx-series-style keys. The page is Korean-language. HTML, CSS and JS all live inline in that file. There is no build step, package manager, linter or test suite. `text.txt` is empty.

- **Run:** open `calculator.html` in a browser. The only outside resource it loads is Google Fonts (Archivo, Share Tech Mono).
- **Published copy:** the page is also published as a claude.ai artifact, slug `3739d4b7-9b23-4267-8170-390cf0dcb553`, served as `index.html`. After editing the local file, republish it with `publish_files` (pass that slug and the current version) so the published copy matches.
- **Node.js:** it is not installed on this machine, so the JS engine can't be tested from the shell.

## Architecture of `calculator.html`

The whole script sits in one `{ ... }` block at the end of `<body>`. It runs as a small state machine around one `st` object:

- **Input model:** each expression is an array of **tokens** (`st.t`), not a string. `st.c` is the cursor index into that array. A token like `'sin('` is a single unit, so DEL removes it whole. Internal token names map to the LCD's HTML through `DISP` / `d()`. Some examples:
  - `'neg'` is the unary minus. `'-'` is subtraction.
  - `'x2'`, `'x3'` and `'inv'` are the postfix square, cube and reciprocal.
  - `'^('` is a power. `'xrt('` is the x-th root.
  - `'EXP'` is ×10ˣ.
  - `'P'` and `'C'` are nPr and nCr.
  - Variable `E` and the `EXP` token are different tokens on purpose.
- **Evaluation:** `calc(tokens)` is a hand-written recursive-descent parser. It never uses `eval`. Precedence, from loosest to tightest:
  1. `expr` (+ −)
  2. `term` (× ÷ and implicit multiplication)
  3. `comb` (P/C)
  4. `un` (unary minus)
  5. `pw` (`^(`, `xrt(` and postfix operators)
  6. `prim`

  Missing closing parens are allowed at the end of input. Errors are thrown as `{type:'Math'|'Syntax', pos}`, and `pos` drives the "◀▶ jumps to the error" behaviour. Functions are listed in `FN`. Angle conversion reads `st.drg` (0=D, 1=R, 2=G).
- **Key dispatch:** every key on screen is a data object `{l: label, t: token or command, s: [shift label, shift token], a: alpha variable, c: CSS class}`. The objects live in the arrays `CTL_L`, `CTL_R`, `FNK` and `NUMK`, and `key()` turns them into HTML. `hit(key)` resolves states in this order:
  1. SHIFT / ALPHA toggles
  2. error state
  3. pending STO/RCL
  4. ALPHA
  5. SHIFT
  6. hyp

  After that, it calls `cmd()` if the token is in `CMD`, or else `ins()`. To add a key, add a data entry and handle its token in `FN`/`calc` or `cmd`.
- **Display modes:**
  - Editing: `st.done=0`, and a cursor is shown.
  - Result: `st.done=1`. Pressing an operator from `POST` then continues from `Ans`.
  - `st.shown` overrides the expression line, e.g. `Ans→A`.
  - Result formatting is handled by `num()` (Norm1: scientific notation below 0.01 or at 1e10 and above), `st.eng` (engineering notation) and `st.frac` with `toFrac()` (fraction via continued fractions). `defFrac()` decides whether a result opens as a fraction.
- **Rendering:** `render()` redraws the LCD, the indicators and the history list from `st` after every action. It then saves `ans`, the variables, the history and the angle mode to `localStorage` under the key `sx26-calc-v1`. When stored history is loaded, tokens that aren't in `KNOWN` are filtered out, because tokens are written into innerHTML.

## Constraints

- **No branding:** the page imitates the fx-series layout but must not carry Casio's name, logo or model numbers. It uses the made-up name "SX-26".
- **Artifact rules:** the published page runs in a sandbox. It can't use `alert`/`confirm`, downloads, or network fetches to other hosts. Every script and style stays inline.
