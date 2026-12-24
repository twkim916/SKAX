"""notices.csv -> report.html (이번 주 공지 리포트)

사용법:
    py report.py                  # 오늘이 속한 주(월~일)
    py report.py --date 2026-12-14  # 해당 날짜가 속한 주

외부 라이브러리 없이 SVG 차트를 직접 그리므로 인터넷 없이 브라우저에서 열립니다.
"""
import argparse
import csv
import html
from datetime import date, datetime, timedelta

CSV_FILE = "notices.csv"
OUT_FILE = "report.html"
SOURCE_URL = "https://www.cu.ac.kr/plaza/notice/lesson"
SOURCE_NAME = "대구가톨릭대학교 학사공지(수업/학적)"
KEYWORDS = ["장학", "취업", "마감"]
WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]

esc = html.escape


def load(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["_date"] = datetime.strptime(r["날짜"], "%Y-%m-%d").date()
        # 키워드는 CSV 값에 의존하지 않고 제목에서 다시 계산
        r["_kw"] = [k for k in KEYWORDS if k in r["제목"]]
    return rows


def nice_max(v):
    """y축 최대값: 정수 눈금이 깔끔하게 떨어지도록."""
    v = max(v, 1)
    for step in (1, 2, 5, 10, 20, 50, 100):
        if v <= step * 4:
            return step * ((v + step - 1) // step), step
    return v, max(1, v // 4)


def bar_path(x, y, w, h, r=4):
    """윗면만 둥근 막대(기준선에 붙은 쪽은 직각)."""
    r = min(r, w / 2, h)
    return (f"M{x},{y + h} V{y + r} Q{x},{y} {x + r},{y} H{x + w - r} "
            f"Q{x + w},{y} {x + w},{y + r} V{y + h} Z")


def line_chart(days, counts):
    W, H, L, R, T, B = 440, 240, 30, 18, 22, 34
    pw, ph = W - L - R, H - T - B
    ymax, step = nice_max(max(counts))
    xs = [L + pw * i / (len(days) - 1) for i in range(len(days))]
    ys = [T + ph - ph * c / ymax for c in counts]
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="요일별 공지 수 선 그래프">']
    for v in range(0, ymax + 1, step):
        y = T + ph - ph * v / ymax
        out.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{y}" y2="{y}"/>'
                   f'<text class="tick" x="{L - 8}" y="{y + 4}" text-anchor="end">{v}</text>')
    for (lbl, d), x in zip(days, xs):
        out.append(f'<text class="tick" x="{x}" y="{H - 12}" text-anchor="middle">'
                   f'{lbl} {d.month}/{d.day}</text>')
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    out.append(f'<polyline class="series-line" points="{pts}"/>')
    out.append('<line id="crosshair" class="crosshair" y1="%d" y2="%d" x1="0" x2="0"/>' % (T, T + ph))
    for x, y, c in zip(xs, ys, counts):
        out.append(f'<circle class="series-dot" cx="{x}" cy="{y}" r="4.5"/>')
        if c == max(counts) and c > 0:   # 최댓값만 직접 라벨
            out.append(f'<text class="val" x="{x}" y="{y - 10}" text-anchor="middle">{c}건</text>')
    colw = pw / (len(days) - 1)
    for (lbl, d), x, c in zip(days, xs, counts):
        out.append(f'<rect class="hit" x="{x - colw / 2}" y="{T}" width="{colw}" height="{ph}" '
                   f'data-x="{x}" data-tip="{lbl}요일 {d:%m/%d} · {c}건"/>')
    out.append("</svg>")
    return "".join(out)


def bar_chart(kw_counts):
    W, H, L, R, T, B = 440, 240, 30, 12, 24, 34
    pw, ph = W - L - R, H - T - B
    ymax, step = nice_max(max(kw_counts.values()))
    n = len(kw_counts)
    slot = pw / n
    bw = min(72, slot * 0.5)
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="키워드별 공지 수 막대 그래프">']
    for v in range(0, ymax + 1, step):
        y = T + ph - ph * v / ymax
        out.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{y}" y2="{y}"/>'
                   f'<text class="tick" x="{L - 8}" y="{y + 4}" text-anchor="end">{v}</text>')
    for i, (k, c) in enumerate(kw_counts.items()):
        cx = L + slot * (i + 0.5)
        x = cx - bw / 2
        h = ph * c / ymax
        if h > 0:
            out.append(f'<path class="series-bar" d="{bar_path(x, T + ph - h, bw, h)}"/>')
        out.append(f'<text class="val" x="{cx}" y="{T + ph - h - 8}" text-anchor="middle">{c}건</text>')
        out.append(f'<text class="tick" x="{cx}" y="{H - 12}" text-anchor="middle">{esc(k)}</text>')
        out.append(f'<rect class="hit" x="{cx - slot / 2}" y="{T}" width="{slot}" height="{ph}" '
                   f'data-tip="&#39;{esc(k)}&#39; 포함 · {c}건"/>')
    out.append("</svg>")
    return "".join(out)


def build(rows, base):
    mon = base - timedelta(days=base.weekday())
    sun = mon + timedelta(days=6)
    week = sorted((r for r in rows if mon <= r["_date"] <= sun),
                  key=lambda r: (r["_date"], r["제목"]), reverse=True)

    days = [(WEEKDAYS[i], mon + timedelta(days=i)) for i in range(7)]
    by_day = [sum(1 for r in week if r["_date"] == d) for _, d in days]
    kw_counts = {k: sum(1 for r in week if k in r["_kw"]) for k in KEYWORDS}
    flagged = sum(1 for r in week if r["_kw"])

    # 숫자 일치 검증: 표 건수 = 핵심 숫자 = 요일 합계
    assert len(week) == sum(by_day), "요일별 합계와 표 건수 불일치"
    assert flagged == sum(1 for r in week if r["_kw"])

    peak = max(by_day)
    peak_days = [lbl for (lbl, _), c in zip(days, by_day) if c == peak and c > 0]
    peak_txt = "·".join(peak_days) + "요일" if peak_days else "–"

    trs = []
    for i, r in enumerate(week, 1):
        kw = ", ".join(r["_kw"])
        badge = f'<span class="badge">★ {esc(kw)}</span>' if kw else ""
        kind = "고정공지" if r["번호"] == "공지" else esc(r["번호"])
        trs.append(
            f'<tr class="row" data-title="{esc(r["제목"])}" data-kw="{esc(" ".join(r["_kw"]))}">'
            f"<td class=num>{i}</td><td>{kind}</td>"
            f"<td class=nowrap>{r['_date']:%Y-%m-%d} ({WEEKDAYS[r['_date'].weekday()]})</td>"
            f'<td><a href="{esc(r["링크"])}" target="_blank" rel="noopener">{esc(r["제목"])}</a> {badge}</td></tr>')
    if not trs:
        trs.append('<tr><td colspan="4" class="empty">이번 주에 등록된 공지가 없습니다.</td></tr>')
    else:
        trs.append('<tr id="no-match" hidden><td colspan="4" class="empty">'
                   '조건에 맞는 공지가 없습니다.</td></tr>')

    chips = [f'<button type="button" class="chip" data-kw="" aria-pressed="true">'
             f'전체 <span class="n">{len(week)}</span></button>']
    chips += [f'<button type="button" class="chip" data-kw="{esc(k)}" aria-pressed="false">'
              f'{esc(k)} <span class="n">{c}</span></button>' for k, c in kw_counts.items()]

    generated = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    period = f"{mon:%Y-%m-%d} (월) ~ {sun:%Y-%m-%d} (일)"

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>이번 주 학사공지 리포트 · {mon:%m/%d}~{sun:%m/%d}</title>
<style>
.viz-root {{
  color-scheme: light;
  --surface-0: #f6f6f4; --surface-1: #ffffff; --border: #e4e4e0;
  --text-primary: #191919; --text-secondary: #666666;
  --grid: #ececea; --series-1: #257de0; --accent-bg: #fff4d6; --accent-ink: #6b4a00;
}}
@media (prefers-color-scheme: dark) {{
  :root:where(:not([data-theme="light"])) .viz-root {{
    color-scheme: dark;
    --surface-0: #111111; --surface-1: #191919; --border: #2e2e2e;
    --text-primary: #efefef; --text-secondary: #9c9c9c;
    --grid: #2a2a2a; --series-1: #338ced; --accent-bg: #3a2f12; --accent-ink: #f4d68a;
  }}
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; }}
.viz-root {{ background: var(--surface-0); color: var(--text-primary); min-height: 100vh;
  font: 15px/1.55 "Pretendard", "Malgun Gothic", "Apple SD Gothic Neo", system-ui, sans-serif; }}
main {{ max-width: 960px; margin: 0 auto; padding: 40px 24px 24px; }}
h1 {{ font-size: 26px; margin: 0 0 4px; letter-spacing: -0.01em; }}
h2 {{ font-size: 17px; margin: 0 0 12px; }}
.sub {{ color: var(--text-secondary); margin: 0 0 28px; }}
.card {{ background: var(--surface-1); border: 1px solid var(--border); border-radius: 12px; padding: 20px 22px; }}
.kpis {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin-bottom: 14px; }}
.kpi .label {{ color: var(--text-secondary); font-size: 13px; }}
.kpi .value {{ font-size: 34px; font-weight: 700; font-variant-numeric: tabular-nums; margin-top: 2px; }}
.kpi .value small {{ font-size: 16px; font-weight: 500; color: var(--text-secondary); margin-left: 2px; }}
.kpi .note {{ color: var(--text-secondary); font-size: 12.5px; }}
.charts {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 14px; }}
svg {{ width: 100%; height: auto; display: block; overflow: visible; }}
.grid {{ stroke: var(--grid); stroke-width: 1; }}
.tick {{ fill: var(--text-secondary); font-size: 12px; }}
.val {{ fill: var(--text-primary); font-size: 12.5px; font-weight: 600; }}
.series-line {{ fill: none; stroke: var(--series-1); stroke-width: 2; stroke-linejoin: round; }}
.series-dot {{ fill: var(--series-1); stroke: var(--surface-1); stroke-width: 2; }}
.series-bar {{ fill: var(--series-1); }}
.crosshair {{ stroke: var(--text-secondary); stroke-width: 1; stroke-dasharray: 3 3; visibility: hidden; }}
.hit {{ fill: transparent; cursor: default; }}
#tip {{ position: fixed; pointer-events: none; background: var(--text-primary); color: var(--surface-1);
  padding: 5px 9px; border-radius: 6px; font-size: 12.5px; white-space: nowrap; display: none; z-index: 10; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ text-align: left; padding: 9px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }}
th {{ color: var(--text-secondary); font-weight: 600; font-size: 13px; }}
td.num {{ font-variant-numeric: tabular-nums; color: var(--text-secondary); width: 36px; }}
td.nowrap {{ white-space: nowrap; }}
td.empty {{ color: var(--text-secondary); text-align: center; padding: 24px; }}
a {{ color: var(--text-primary); text-decoration-color: var(--series-1); text-underline-offset: 3px; }}
.badge {{ background: var(--accent-bg); color: var(--accent-ink); font-size: 12px; border-radius: 4px; padding: 1px 6px; white-space: nowrap; }}
.count {{ color: var(--text-secondary); font-weight: 500; font-size: 14px; }}
.filters {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 12px; }}
.filters input {{ flex: 1 1 220px; min-width: 0; font: inherit; color: var(--text-primary);
  background: var(--surface-0); border: 1px solid var(--border); border-radius: 8px; padding: 7px 11px; }}
.filters input:focus {{ outline: 2px solid var(--series-1); outline-offset: -1px; }}
.chip {{ font: inherit; font-size: 13.5px; color: var(--text-primary); background: var(--surface-1);
  border: 1px solid var(--border); border-radius: 999px; padding: 5px 12px; cursor: pointer; }}
.chip .n {{ color: var(--text-secondary); font-variant-numeric: tabular-nums; margin-left: 2px; }}
.chip[aria-pressed="true"] {{ background: var(--series-1); border-color: var(--series-1); color: #fff; }}
.chip[aria-pressed="true"] .n {{ color: #fff; }}
.chip:focus-visible {{ outline: 2px solid var(--series-1); outline-offset: 2px; }}
footer {{ max-width: 960px; margin: 0 auto; padding: 8px 24px 40px; color: var(--text-secondary); font-size: 13px; }}
footer a {{ color: var(--text-secondary); }}
@media screen and (max-width: 720px) {{ .kpis, .charts {{ grid-template-columns: 1fr; }} }}

/* ── 인쇄(A4) ── */
@page {{ size: A4 portrait; margin: 12mm 12mm 14mm; }}
@media print {{
  /* 다크 모드여도 종이에는 라이트 색으로 */
  :root .viz-root {{
    color-scheme: light;
    --surface-0: #ffffff; --surface-1: #ffffff; --border: #d6d6d2;
    --text-primary: #111111; --text-secondary: #555555;
    --grid: #e2e2de; --series-1: #257de0; --accent-bg: #fff4d6; --accent-ink: #6b4a00;
  }}
  html, body {{ background: #fff; }}
  .viz-root {{ min-height: 0; font-size: 12.5px; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
  main {{ max-width: none; padding: 0; }}
  footer {{ max-width: none; padding: 10px 0 0; font-size: 11px; }}
  h1 {{ font-size: 21px; }}
  h2 {{ font-size: 14.5px; margin-bottom: 8px; }}
  .sub {{ margin-bottom: 14px; }}
  .card {{ padding: 12px 14px; border-radius: 8px; box-shadow: none;
    -webkit-box-decoration-break: clone; box-decoration-break: clone; }}  /* 페이지가 나뉘어도 테두리 닫기 */
  /* A4 폭(약 703px)에서도 화면과 같은 3열·2열 유지 */
  .kpis {{ grid-template-columns: repeat(3, 1fr); gap: 8px; margin-bottom: 8px; }}
  .charts {{ grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 8px; }}
  .kpi .value {{ font-size: 26px; }}
  /* 화면 전용 요소 숨김 */
  .filters, #tip, .crosshair {{ display: none !important; }}
  /* 페이지 경계에서 잘리지 않게 */
  .kpis, .charts > .card, .kpi, svg, tr, h2 {{ break-inside: avoid; }}
  h2 {{ break-after: avoid; }}
  thead {{ display: table-header-group; }}   /* 표가 넘어가면 머리글 반복 */
  th, td {{ padding: 6px 6px; }}
  td {{ overflow-wrap: anywhere; }}
  a {{ color: inherit; text-decoration: none; }}
}}
</style>
</head>
<body>
<div class="viz-root">
<main>
  <h1>이번 주 학사공지 리포트</h1>
  <p class="sub">{period} · {esc(SOURCE_NAME)}</p>

  <section class="kpis">
    <div class="card kpi"><div class="label">이번 주 공지</div>
      <div class="value" id="kpi-total">{len(week)}<small>건</small></div>
      <div class="note">수집된 전체 {len(rows)}건 중</div></div>
    <div class="card kpi"><div class="label">키워드(장학·취업·마감) 포함</div>
      <div class="value" id="kpi-flagged">{flagged}<small>건</small></div>
      <div class="note">{" · ".join(f"{k} {v}" for k, v in kw_counts.items())}</div></div>
    <div class="card kpi"><div class="label">공지가 가장 많은 요일</div>
      <div class="value">{peak_txt}</div>
      <div class="note">{peak}건 등록</div></div>
  </section>

  <section class="charts">
    <div class="card"><h2>요일별 공지 수</h2>{line_chart(days, by_day)}</div>
    <div class="card"><h2>키워드별 공지 수</h2>{bar_chart(kw_counts)}</div>
  </section>

  <section class="card">
    <h2>상세 목록 <span class="count" id="table-count">{len(week)}건</span></h2>
    <div class="filters">
      <input type="search" id="q" placeholder="제목 검색" aria-label="제목 검색" autocomplete="off">
      {"".join(chips)}
    </div>
    <table>
      <thead><tr><th>#</th><th>구분</th><th>날짜</th><th>제목</th></tr></thead>
      <tbody>{"".join(trs)}</tbody>
    </table>
  </section>
</main>
<footer>
  생성 시각: {generated} · 출처: <a href="{SOURCE_URL}" target="_blank" rel="noopener">{esc(SOURCE_NAME)}</a>
  ({SOURCE_URL}) · 데이터: {CSV_FILE}
</footer>
<div id="tip"></div>
</div>
<script>
const tip = document.getElementById('tip');
document.querySelectorAll('.hit').forEach(el => {{
  const svg = el.ownerSVGElement, ch = svg.querySelector('.crosshair');
  el.addEventListener('mousemove', e => {{
    tip.textContent = el.dataset.tip; tip.style.display = 'block';
    tip.style.left = (e.clientX + 12) + 'px'; tip.style.top = (e.clientY - 32) + 'px';
    if (ch) {{ ch.setAttribute('x1', el.dataset.x); ch.setAttribute('x2', el.dataset.x); ch.style.visibility = 'visible'; }}
  }});
  el.addEventListener('mouseleave', () => {{ tip.style.display = 'none'; if (ch) ch.style.visibility = 'hidden'; }});
}});

// 상세 목록 필터: 제목 검색 + 키워드 버튼(AND 조건)
const q = document.getElementById('q');
const chips = [...document.querySelectorAll('.chip')];
const rows = [...document.querySelectorAll('tr.row')];
const noMatch = document.getElementById('no-match');
const countEl = document.getElementById('table-count');
let activeKw = '';
const hasKw = (r, k) => !k || r.dataset.kw.split(' ').includes(k);

function applyFilter() {{
  const term = q.value.trim().toLowerCase();
  const textHit = rows.filter(r => r.dataset.title.toLowerCase().includes(term));
  let shown = 0;
  rows.forEach(r => {{
    const ok = textHit.includes(r) && hasKw(r, activeKw);
    r.hidden = !ok; if (ok) shown++;
  }});
  // 버튼 건수는 현재 검색어 기준으로 갱신
  chips.forEach(c => {{ c.querySelector('.n').textContent = textHit.filter(r => hasKw(r, c.dataset.kw)).length; }});
  if (noMatch) noMatch.hidden = shown > 0;
  countEl.textContent = (term || activeKw) ? `${{shown}}건 / 전체 ${{rows.length}}건` : `${{rows.length}}건`;
}}
q.addEventListener('input', applyFilter);
// 인쇄할 때는 필터와 상관없이 전체 목록을 출력하고, 끝나면 화면 상태로 복원
window.addEventListener('beforeprint', () => {{
  rows.forEach(r => r.hidden = false); if (noMatch) noMatch.hidden = true;
  countEl.textContent = `${{rows.length}}건`;
}});
window.addEventListener('afterprint', applyFilter);
chips.forEach(c => c.addEventListener('click', () => {{
  activeKw = (activeKw === c.dataset.kw) ? '' : c.dataset.kw;   // 같은 버튼 다시 누르면 전체로
  chips.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.kw === activeKw)));
  applyFilter();
}}));
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="기준 날짜 YYYY-MM-DD (기본: 오늘)")
    args = ap.parse_args()
    base = date.fromisoformat(args.date) if args.date else date.today()

    rows = load(CSV_FILE)
    page = build(rows, base)
    with open(OUT_FILE, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"저장 완료: {OUT_FILE} (기준일 {base})")


if __name__ == "__main__":
    main()
