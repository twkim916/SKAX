// MCP 없이 Playwright 라이브러리를 직접 사용해 공지 1~2페이지를 수집하고 캡처한다.
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');

const URL = 'https://www.cu.ac.kr/plaza/notice/lesson';
const OUT = path.join(__dirname, 'result');

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  const all = [];

  await page.goto(URL, { waitUntil: 'networkidle' });
  for (let p = 1; p <= 2; p++) {
    if (p > 1) {
      await Promise.all([
        page.waitForURL(/mv_data=/),
        page.getByRole('link', { name: String(p), exact: true }).click(),
      ]);
      await page.waitForLoadState('networkidle');
    }
    const rows = await page.$$eval('table tbody tr', trs =>
      trs.map(tr => {
        const td = tr.querySelectorAll('td');
        return {
          no: td[0].innerText.trim(),
          title: td[1].querySelector('a').textContent.replace(/\s+/g, ' ').trim(),
          date: td[4].innerText.trim(),
        };
      })
    );
    rows.forEach(r => all.push({ page: p, ...r }));
    fs.writeFileSync(path.join(OUT, `page${p}.json`), JSON.stringify(rows, null, 2), 'utf8');
    await page.screenshot({ path: path.join(OUT, `page${p}.png`), fullPage: true });
    console.log(`page ${p}: ${rows.length} rows`);
  }

  const md = ['| 페이지 | 번호 | 제목 | 날짜 |', '|---|---|---|---|',
    ...all.map(r => `| ${r.page} | ${r.no} | ${r.title.replace(/\|/g, '\\|')} | ${r.date} |`)].join('\n');
  fs.writeFileSync(path.join(OUT, 'notices.md'), md, 'utf8');
  await browser.close();
})();
