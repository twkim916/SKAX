// 사용법: node render.mjs <작업폴더> [--draft]
// cards.html을 검사하고 images/01~08.png와 preview.png로 저장한다.
import { existsSync, mkdirSync, readFileSync, rmSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright-core';

const COUNT = 8, WIDTH = 1080, HEIGHT = 1350, MIN_FONT = 28, MARGIN = 40;

const args = process.argv.slice(2);
const draft = args.includes('--draft');
const target = args.find((a) => !a.startsWith('--'));

function fail(problems) {
  console.error('저장하지 않았습니다. 고칠 점:\n' + problems.map((p) => `- ${p}`).join('\n'));
  process.exit(1);
}
if (!target) fail(['작업폴더를 지정하세요: render.mjs <작업폴더> [--draft]']);

const dir = resolve(target);
const need = ['cards.html', 'cards.json', ...(draft ? [] : ['factcheck.json'])];
const missing = need.filter((f) => !existsSync(join(dir, f)));
if (missing.length) fail(missing.map((f) => `${f} 파일이 없습니다.`));

function readJson(name) {
  try {
    return JSON.parse(readFileSync(join(dir, name), 'utf8'));
  } catch (e) {
    fail([`${name}을 읽을 수 없습니다: ${e.message}`]);
  }
}

const copy = readJson('cards.json');
if (copy.cards?.length !== COUNT) fail([`cards.json의 카드가 ${copy.cards?.length ?? 0}장입니다. ${COUNT}장이어야 합니다.`]);
if (!draft) {
  const fc = readJson('factcheck.json');
  const bad = (fc.claims ?? []).filter((c) => c.verdict !== 'verified');
  if (fc.verdict !== 'pass' || !Array.isArray(fc.claims) || bad.length) {
    fail(['팩트체크를 통과하지 못했습니다.', ...bad.map((c) => `${c.card}번 카드 [${c.verdict}] ${c.claim}`)]);
  }
}

async function launch() {
  const errors = [];
  for (const channel of ['chrome', 'msedge']) {
    try {
      return await chromium.launch({ channel });
    } catch (e) {
      errors.push(`${channel}: ${e.message.split('\n')[0]}`);
    }
  }
  fail(['Chrome 또는 Edge를 실행할 수 없습니다.', ...errors]);
}

const browser = await launch();
try {
  const context = await browser.newContext({ viewport: { width: WIDTH, height: HEIGHT }, javaScriptEnabled: false });
  const page = await context.newPage();
  const problems = [];
  await page.route(/^https?:/, (route) => {
    problems.push(`외부 리소스는 쓸 수 없습니다: ${route.request().url()}`);
    return route.abort();
  });
  await page.goto(pathToFileURL(join(dir, 'cards.html')).href, { waitUntil: 'load' });

  const result = await page.evaluate(async ({ MIN_FONT, MARGIN }) => {
    await document.fonts.ready;
    const cards = [...document.querySelectorAll('.card')].map((card) => {
      const box = card.getBoundingClientRect();
      const issues = new Set();
      const walker = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
      while (walker.nextNode()) {
        const node = walker.currentNode;
        const text = node.textContent.trim();
        if (!text || node.parentElement.closest('style,script,title,desc')) continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        const rects = [...range.getClientRects()].filter((r) => r.width && r.height);
        const label = `"${text.slice(0, 24)}"`;
        if (!rects.length) { issues.add(`${label} 글자가 보이지 않습니다.`); continue; }
        // SVG viewBox로 축소된 글자도 잡도록 실제 배율을 곱한다.
        const svg = node.parentElement.closest('svg');
        const scale = svg ? Math.abs(node.parentElement.getScreenCTM().a) : 1;
        const size = parseFloat(getComputedStyle(node.parentElement).fontSize) * scale;
        if (size < MIN_FONT - 0.1) issues.add(`${label} 글자 크기 ${size.toFixed(1)}px (최소 ${MIN_FONT}px)`);
        if (rects.some((r) => r.left < box.left + MARGIN || r.right > box.right - MARGIN ||
                              r.top < box.top + MARGIN || r.bottom > box.bottom - MARGIN)) {
          issues.add(`${label} 글자가 가장자리 ${MARGIN}px 안으로 들어오거나 넘칩니다.`);
        }
      }
      return { width: box.width, height: box.height, text: card.textContent, issues: [...issues] };
    });
    return { cards, font: [...document.fonts].some((f) => f.family.includes('Pretendard') && f.status === 'loaded') };
  }, { MIN_FONT, MARGIN });

  if (!result.font) problems.push('Pretendard 폰트를 불러오지 못했습니다. npm ci와 폰트 link 경로를 확인하세요.');
  if (result.cards.length !== COUNT) problems.push(`.card가 ${result.cards.length}개입니다. ${COUNT}개여야 합니다.`);
  const squash = (s) => String(s).replace(/\s+/g, '');
  result.cards.slice(0, COUNT).forEach((card, i) => {
    const at = `${i + 1}번 카드:`;
    if (Math.abs(card.width - WIDTH) > 0.5 || Math.abs(card.height - HEIGHT) > 0.5) {
      problems.push(`${at} 크기가 ${card.width}x${card.height}입니다. ${WIDTH}x${HEIGHT}이어야 합니다.`);
    }
    problems.push(...card.issues.map((m) => `${at} ${m}`));
    const { heading, body = [], note } = copy.cards[i];
    for (const line of [heading, ...[body].flat(), note].filter(Boolean)) {
      if (!squash(card.text).includes(squash(line))) problems.push(`${at} 원고와 다릅니다. 빠진 글: "${line}"`);
    }
  });
  if (problems.length) {
    await browser.close();
    fail(problems);
  }

  const out = join(dir, 'images');
  rmSync(out, { recursive: true, force: true });
  mkdirSync(out, { recursive: true });
  const shots = [];
  for (let i = 0; i < COUNT; i++) {
    const path = join(out, `${String(i + 1).padStart(2, '0')}.png`);
    shots.push(await page.locator('.card').nth(i).screenshot({ path }));
  }

  const sheet = await context.newPage();
  await sheet.setViewportSize({ width: 1720, height: 1072 });
  await sheet.setContent(
    `<body style="margin:0;padding:20px;background:#777;display:grid;grid-template-columns:repeat(4,405px);gap:20px">` +
    shots.map((s) => `<img style="width:405px;display:block" src="data:image/png;base64,${s.toString('base64')}">`).join(''),
    { waitUntil: 'load' });
  await sheet.screenshot({ path: join(dir, 'preview.png') });
  console.log(`${COUNT}장을 저장했습니다: ${out}\n미리보기: ${join(dir, 'preview.png')}`);
} finally {
  await browser.close();
}
