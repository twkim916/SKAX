// 이슈 양식 본문을 order.json으로 바꾼다. 입력은 환경변수로만 받는다.
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

const FIELDS = {
  '주제': 'topic', '대상 독자': 'audience', '톤': 'tone',
  '꼭 포함할 내용': 'include', '참고 자료': 'references', '디자인 요청': 'design',
};
const { ISSUE_NUMBER, ISSUE_TITLE = '', ISSUE_BODY = '' } = process.env;
if (!/^\d+$/.test(ISSUE_NUMBER ?? '')) throw new Error('ISSUE_NUMBER가 올바르지 않습니다.');

const order = { issue: Number(ISSUE_NUMBER) };
let key = null;
for (const line of ISSUE_BODY.replace(/\r/g, '').split('\n')) {
  const field = FIELDS[line.match(/^### (.+?)\s*$/)?.[1]];
  // 이미 나온 항목 이름이 본문에 다시 나오면 내용으로 본다.
  if (field && !(field in order)) { key = field; order[key] = ''; }
  else if (key) order[key] += line + '\n';
}
for (const f of Object.values(FIELDS)) {
  const value = (order[f] ?? '').trim().slice(0, 4000);
  order[f] = value === '_No response_' ? '' : value;
}
// 양식 없이 쓴 이슈는 제목을 주제로, 본문을 포함할 내용으로 쓴다.
if (key === null) order.include = ISSUE_BODY.trim().slice(0, 4000);
order.topic ||= ISSUE_TITLE.replace(/^\[주문\]\s*/, '').trim();
if (!order.topic) throw new Error('주제가 비어 있습니다.');

const dir = join('output', `issue-${ISSUE_NUMBER}`);
mkdirSync(dir, { recursive: true });
writeFileSync(join(dir, 'order.json'), JSON.stringify(order, null, 2));
console.log(`주문서 저장: ${join(dir, 'order.json')}`);
