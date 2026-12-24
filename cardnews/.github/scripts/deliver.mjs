// 제작 결과를 검사하고 이슈에 달 댓글을 만든다.
// 사용법: node deliver.mjs check <결과폴더>
//         node deliver.mjs comment <결과폴더> <커밋 SHA>   (GITHUB_REPOSITORY, ISSUE_NUMBER 필요)
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const [mode, dir, sha] = process.argv.slice(2);
const names = Array.from({ length: 8 }, (_, i) => `${String(i + 1).padStart(2, '0')}.png`);
const json = (f) => JSON.parse(readFileSync(join(dir, f), 'utf8'));

if (mode === 'check') {
  const steps = [
    ['research.md', '자료조사'], ['cards.json', '원고 작성'], ['factcheck.json', '팩트체크'],
    ['cards.html', 'HTML 디자인'], ['images/08.png', '이미지 저장'],
  ];
  const stopped = steps.find(([file]) => !existsSync(join(dir, file)));
  if (stopped) {
    console.log(`::error::${stopped[1]} 단계에서 제작이 끝났습니다. ${stopped[0]} 파일이 없습니다.`);
    process.exit(1);
  }
  for (const name of names) {
    const b = readFileSync(join(dir, 'images', name));
    const png = b.subarray(0, 8).toString('hex') === '89504e470d0a1a0a';
    if (!png || b.readUInt32BE(16) !== 1080 || b.readUInt32BE(20) !== 1350) throw new Error(`${name}: 1080x1350 PNG가 아닙니다.`);
  }
  const fc = json('factcheck.json');
  if (fc.verdict !== 'pass' || !fc.claims.every((c) => c.verdict === 'verified')) throw new Error('팩트체크를 통과하지 못했습니다.');
  if (json('cards.json').cards.length !== 8) throw new Error('원고가 8장이 아닙니다.');
  console.log('검사 통과');
} else if (mode === 'comment') {
  const { GITHUB_REPOSITORY: repo, ISSUE_NUMBER: issue } = process.env;
  const base = `https://github.com/${repo}`;
  const path = `output/issue-${issue}`;
  const copy = json('cards.json');
  const plain = (s) => String(s ?? '').replace(/`{3,}/g, "'''").trim().slice(0, 5000);
  const sources = (copy.sources ?? []).map((s) => `${s.title}\n${s.url}`).join('\n');
  console.log(`카드뉴스 8장이 완성됐습니다. 팩트체크에서 주장 ${json('factcheck.json').claims.length}건을 확인했습니다.

${names.map((n, i) => `<img src="${base}/blob/${sha}/${path}/images/${n}?raw=true" width="24%" alt="${i + 1}번 카드">`).join('\n')}

[이미지와 원본 파일 보기](${base}/tree/${sha}/${path}) · [팩트체크 결과](${base}/blob/${sha}/${path}/factcheck.json)

게시글 문구
\`\`\`\`text
${plain(copy.caption)}
\`\`\`\`

출처
\`\`\`\`text
${plain(sources)}
\`\`\`\`

다시 제작하려면 이슈 내용을 고친 뒤 \`cardnews-order\` 라벨을 뗐다가 다시 붙여 주세요.`);
} else {
  throw new Error('check 또는 comment를 지정하세요.');
}
