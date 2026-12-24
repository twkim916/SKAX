# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this folder is

A code-review workspace, not a buildable project. It holds:

- `report.html` — a byte-identical copy of `../notice-report/report.html`, a generated artifact under review.
- `code_review.md` — the review of that page (written in Korean, with findings ranked 높음/중간/낮음).

There is no build, lint, or test setup here. Reviews and write-ups for this folder are written in Korean.

## Where the real code lives

`report.html` is produced by `../notice-report/report.py`. **Fix review findings there, not in the HTML**: any hand edit to `report.html` is overwritten the next time the generator runs.

The pipeline in `../notice-report/` (driven by `run.bat`, which Windows Task Scheduler runs and which logs to `run.log`):

1. `collect.py` scrapes the 대구가톨릭대 학사공지 board (`https://www.cu.ac.kr/plaza/notice/lesson`). It checks robots.txt and waits 1.5s between requests, then writes `notices.csv` (UTF-8 with BOM; columns include `번호`, `제목`, `날짜`, `링크`).
2. `report.py` reads `notices.csv` and writes `report.html` for the Mon–Sun week that contains the base date.
3. `notify.py` posts a weekly summary to Discord. The webhook URL is in `.env` (gitignored), so do not read or print it.

Commands (run from `../notice-report/`; `py` is the Windows Python launcher):

```
py report.py                    # week containing today
py report.py --date 2026-12-14  # week containing that date
py notify.py --dry-run          # print the notification without sending it
run.bat                         # full collect → report → notify pipeline
```

## How report.py builds the page

- It uses only the standard library. Charts are hand-built inline SVG (`line_chart`, `bar_chart`), with coordinates computed in Python. The whole page is one f-string in `build()`, so literal CSS/JS braces must be doubled (`{{ }}`).
- Keywords (`장학`, `취업`, `마감`) are recomputed from each title in `load()`; the CSV's own keyword column is ignored.
- Rows whose `번호` is `공지` are pinned notices and are shown as `고정공지`.
- `build()` asserts that the table row count equals the sum of the per-day counts. Keep that invariant when changing the aggregation logic.
- Text goes through `html.escape` (`esc`). The tooltip JS sets `textContent` from `data-tip` attributes. The chart and tooltip markup depends on the `.hit` and `.crosshair` class names.
