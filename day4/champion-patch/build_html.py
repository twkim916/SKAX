"""champion_patches.json 을 읽어 데이터가 내장된 단일 파일 championPatch.html 을 만든다.

사용법: py build_html.py
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "champion_patches.json"
OUT = HERE / "championPatch.html"

TEMPLATE = r"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>챔피언 패치 순서도</title>
<style>
  :root{
    --bg:#0f1419; --panel:#161d26; --panel2:#1d2632; --line:#2c3a4b;
    --text:#e6e9ee; --muted:#8c99a8; --accent:#c8aa6e; --accent2:#0ac8b9;
    --before:#3a2a2e; --after:#1f3a33; --badge:#2f6f3a;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--text);
       font-family:"Pretendard","Malgun Gothic","Apple SD Gothic Neo",system-ui,sans-serif;line-height:1.5}
  header{position:sticky;top:0;z-index:10;background:rgba(15,20,25,.95);backdrop-filter:blur(6px);
         border-bottom:1px solid var(--line);padding:14px 24px}
  h1{margin:0 0 10px;font-size:20px;letter-spacing:-.3px}
  h1 small{color:var(--muted);font-weight:400;font-size:13px;margin-left:8px}
  .controls{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
  .seg{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}
  .seg button{background:transparent;color:var(--muted);border:0;padding:7px 14px;cursor:pointer;font:inherit;font-size:14px}
  .seg button.on{background:var(--accent);color:#111;font-weight:700}
  input[type=search],select{background:var(--panel);color:var(--text);border:1px solid var(--line);
        border-radius:8px;padding:7px 10px;font:inherit;font-size:14px}
  input[type=search]{min-width:220px}
  .count{color:var(--muted);font-size:13px}
  main{max-width:1180px;margin:0 auto;padding:28px 24px 60px}

  /* ---------- 순서도 공통 ---------- */
  .flow{position:relative;display:flex;flex-direction:column;align-items:center}
  .node{background:var(--panel2);border:2px solid var(--accent);border-radius:999px;padding:8px 22px;
        font-weight:700;text-align:center;white-space:nowrap}
  .node a{color:inherit;text-decoration:none}
  .node a:hover{text-decoration:underline}
  .node .date{display:block;font-size:12px;font-weight:400;color:var(--muted)}
  .node.term{border-color:var(--accent2);border-radius:12px;display:flex;align-items:center;gap:10px}
  .node.term img{width:44px;height:44px;border-radius:50%;border:2px solid var(--accent)}
  .arrow{width:2px;height:34px;background:var(--line);position:relative;margin:2px 0}
  .arrow::after{content:"";position:absolute;left:50%;bottom:-2px;transform:translateX(-50%);
        border:7px solid transparent;border-top:9px solid var(--line);border-bottom:0}
  .branch{width:100%;border:1px dashed var(--line);border-radius:14px;padding:18px;
          display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:14px}
  .branch.single{grid-template-columns:1fr;max-width:760px}

  /* ---------- 챔피언 카드 ---------- */
  .card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px}
  .card-h{display:flex;align-items:center;gap:10px;margin-bottom:8px}
  .card-h img{width:40px;height:40px;border-radius:8px;border:1px solid var(--line)}
  .card-h .nm{font-weight:700;font-size:16px;cursor:pointer}
  .card-h .nm:hover{color:var(--accent)}
  .card-h a.src{margin-left:auto;font-size:12px;color:var(--muted)}
  .summary{font-size:13px;color:var(--muted);border-left:3px solid var(--accent);padding-left:10px;margin:0 0 10px}
  details.sec{border-top:1px solid var(--line);padding-top:8px;margin-top:8px}
  details.sec>summary{cursor:pointer;font-weight:600;font-size:14px;display:flex;align-items:center;gap:8px;list-style:none}
  details.sec>summary::-webkit-details-marker{display:none}
  details.sec>summary::before{content:"▸";color:var(--accent);transition:transform .15s}
  details.sec[open]>summary::before{transform:rotate(90deg)}
  details.sec>summary img{width:24px;height:24px;border-radius:4px}
  ul.chg{list-style:none;margin:8px 0 0;padding:0;display:flex;flex-direction:column;gap:8px}
  ul.chg ul.chg{margin-left:14px}
  .chg li{font-size:13px}
  .lbl{font-weight:700;font-size:12.5px;color:var(--accent);margin-bottom:3px}
  .ba{display:flex;align-items:stretch;gap:6px}
  .ba .box{flex:1;border-radius:6px;padding:5px 8px;font-size:12.5px}
  .ba .b{background:var(--before);color:#e7c9cd}
  .ba .a{background:var(--after);color:#c9eadf;font-weight:600}
  .ba .to{align-self:center;color:var(--accent);font-weight:700}
  .plain{background:var(--panel2);border-radius:6px;padding:5px 8px}
  .badge{display:inline-block;background:var(--badge);color:#fff;font-size:11px;font-weight:700;
         border-radius:4px;padding:0 6px;margin-right:6px}
  .empty{color:var(--muted);text-align:center;padding:40px}

  /* ---------- 챔피언 목록 칩 ---------- */
  .chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 26px}
  .chip{display:flex;align-items:center;gap:6px;background:var(--panel);border:1px solid var(--line);
        border-radius:999px;padding:3px 10px 3px 3px;font-size:13px;cursor:pointer;color:var(--text)}
  .chip img{width:24px;height:24px;border-radius:50%}
  .chip b{color:var(--accent);font-size:11px}
  .chip.on{border-color:var(--accent);background:var(--panel2)}
  footer{color:var(--muted);font-size:12px;text-align:center;padding:20px;border-top:1px solid var(--line)}
  footer a{color:var(--muted)}
</style>
</head>
<body>
<header>
  <h1>챔피언 패치 순서도 <small id="range"></small></h1>
  <div class="controls">
    <div class="seg" role="tablist">
      <button id="vPatch" class="on">패치 흐름</button>
      <button id="vChamp">챔피언 흐름</button>
    </div>
    <input type="search" id="q" placeholder="챔피언 이름 검색 (예: 아크샨)">
    <select id="patchSel"><option value="">전체 패치</option></select>
    <span class="count" id="count"></span>
  </div>
</header>
<main id="app"></main>
<footer>
  자료 출처: <a id="srcLink" target="_blank" rel="noopener">Riot Games 리그 오브 레전드 패치 노트</a>.
  이미지와 텍스트의 저작권은 Riot Games에 있습니다. 비공식 정리 페이지입니다.
  <br>생성일: <span id="gen"></span>
</footer>

<script id="data" type="application/json">__DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById('data').textContent);
const patches = DATA.patches;               // 과거 → 최신 순
const state = {view:'patch', q:'', patch:'', champ:''};
const $ = s => document.querySelector(s);
const app = $('#app');

// 챔피언별 등장 기록
const champIndex = new Map();
for (const p of patches) for (const c of p.champions) {
  const key = c.name;  // 원문 앵커 id가 중복되는 경우가 있어 이름으로 묶음
  if (!champIndex.has(key)) champIndex.set(key, {key, name:c.name, portrait:c.portrait, items:[]});
  const e = champIndex.get(key);
  e.portrait = c.portrait || e.portrait;
  e.items.push({patch:p, champ:c});
}
const champList = [...champIndex.values()].sort((a,b)=>a.name.localeCompare(b.name,'ko'));

function el(tag, attrs={}, ...kids){
  const n = document.createElement(tag);
  for (const [k,v] of Object.entries(attrs)) {
    if (v == null) continue;
    if (k === 'class') n.className = v;
    else if (k === 'html') n.innerHTML = v;      // 수집 단계에서 정리된 HTML만 사용
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v);
  }
  for (const c of kids.flat()) if (c != null) n.append(c instanceof Node ? c : document.createTextNode(c));
  return n;
}
const img = (src, alt, cls) => src ? el('img', {src, alt, class:cls, loading:'lazy', referrerpolicy:'no-referrer'}) : null;
const arrow = () => el('div', {class:'arrow'});
const fmtDate = iso => new Date(iso).toLocaleDateString('ko-KR', {year:'numeric', month:'long', day:'numeric'});
const match = name => !state.q || name.toLowerCase().includes(state.q.toLowerCase());

function changeList(changes){
  return el('ul', {class:'chg'}, changes.map(ch => {
    const li = el('li');
    if (ch.before && ch.after) {
      if (ch.label) li.append(el('div', {class:'lbl'}, ch.label));
      li.append(el('div', {class:'ba'},
        el('div', {class:'box b'}, ch.before), el('div', {class:'to'}, '➜'), el('div', {class:'box a'}, ch.after)));
    } else {
      li.append(el('div', {class:'plain', html:ch.html}));
    }
    if (ch.children) li.append(changeList(ch.children));
    return li;
  }));
}

function card(c, p, {showPatch=false}={}){
  const key = c.name;  // 원문 앵커 id가 중복되는 경우가 있어 이름으로 묶음
  return el('div', {class:'card'},
    el('div', {class:'card-h'},
      img(c.portrait, c.name),
      el('span', {class:'nm', title:'이 챔피언의 흐름 보기', onclick:()=>openChamp(key)}, c.name),
      el('a', {class:'src', href:p.url + '#patch-' + (c.id||''), target:'_blank', rel:'noopener'},
         showPatch ? `${p.version} 원문 ↗` : '원문 ↗')),
    c.summary ? el('p', {class:'summary'}, c.summary) : null,
    c.sections.map((s, i) => el('details', {class:'sec', open: (i < 3 ? '' : null)},
      el('summary', {}, img(s.icon, ''), s.title || '일반'),
      changeList(s.changes))));
}

// ---------- 패치 흐름: 패치 노드 → 챔피언 분기 → 다음 패치 ----------
function renderPatchFlow(){
  const flow = el('div', {class:'flow'});
  let shown = 0, cards = 0;
  const list = patches.filter(p => !state.patch || p.version === state.patch);
  list.forEach((p, i) => {
    const champs = p.champions.filter(c => match(c.name));
    if (state.q && !champs.length) return;
    if (shown) flow.append(arrow());
    flow.append(el('div', {class:'node'},
      el('a', {href:p.url, target:'_blank', rel:'noopener'}, `${p.version} 패치`),
      el('span', {class:'date'}, `${fmtDate(p.date)} · 챔피언 ${p.champions.length}명`)));
    flow.append(arrow());
    flow.append(el('div', {class:'branch'}, champs.map(c => card(c, p))));
    shown++; cards += champs.length;
  });
  if (!shown) flow.append(el('div', {class:'empty'}, '조건에 맞는 변경사항이 없습니다.'));
  $('#count').textContent = `패치 ${shown}개 · 변경 ${cards}건`;
  return flow;
}

// ---------- 챔피언 흐름: 챔피언 → 패치1 → 변경 → 패치2 → … → 현재 ----------
function renderChampFlow(){
  const wrap = el('div');
  const chips = champList.filter(e => match(e.name));
  wrap.append(el('div', {class:'chips'}, chips.map(e =>
    el('div', {class:'chip' + (e.key === state.champ ? ' on' : ''), onclick:()=>openChamp(e.key)},
      img(e.portrait, ''), e.name, el('b', {}, `×${e.items.length}`)))));

  let e = champIndex.get(state.champ);
  if (!e || !match(e.name)) e = chips[0];
  if (!e) { wrap.append(el('div', {class:'empty'}, '검색 결과가 없습니다.')); $('#count').textContent=''; return wrap; }
  state.champ = e.key;
  wrap.querySelectorAll('.chip').forEach((n, i) => n.classList.toggle('on', chips[i] === e));

  const flow = el('div', {class:'flow'});
  flow.append(el('div', {class:'node term'}, img(e.portrait, e.name), `${e.name}`,
    el('span', {class:'date'}, ` 최근 ${patches.length}개 패치 중 ${e.items.length}회 변경`)));
  for (const {patch:p, champ:c} of e.items) {
    flow.append(arrow());
    flow.append(el('div', {class:'node'},
      el('a', {href:p.url, target:'_blank', rel:'noopener'}, `${p.version} 패치`),
      el('span', {class:'date'}, fmtDate(p.date))));
    flow.append(arrow());
    flow.append(el('div', {class:'branch single'}, card(c, p)));
  }
  flow.append(arrow());
  flow.append(el('div', {class:'node term'}, '현재 (' + patches[patches.length-1].version + ' 기준)'));
  wrap.append(flow);
  $('#count').textContent = `${champList.length}명 중 ${e.name}`;
  return wrap;
}

function openChamp(key){ state.champ = key; state.view = 'champ'; render(); window.scrollTo({top:0}); }

function render(){
  $('#vPatch').classList.toggle('on', state.view === 'patch');
  $('#vChamp').classList.toggle('on', state.view === 'champ');
  $('#patchSel').disabled = state.view !== 'patch';
  app.replaceChildren(state.view === 'patch' ? renderPatchFlow() : renderChampFlow());
}

// 초기화
for (const p of [...patches].reverse()) $('#patchSel').append(el('option', {value:p.version}, `${p.version} (${fmtDate(p.date)})`));
$('#range').textContent = `${patches[0].version} → ${patches[patches.length-1].version} · ${patches.length}개 패치`;
$('#srcLink').href = DATA.source;
$('#gen').textContent = DATA.generated;
$('#vPatch').onclick = () => { state.view = 'patch'; render(); };
$('#vChamp').onclick = () => { state.view = 'champ'; render(); };
$('#q').oninput = e => { state.q = e.target.value.trim(); render(); };
$('#patchSel').onchange = e => { state.patch = e.target.value; render(); };
render();
</script>
</body>
</html>
"""


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    from datetime import datetime
    data["generated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    OUT.write_text(TEMPLATE.replace("__DATA__", payload), encoding="utf-8")
    print(f"생성: {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
