# 카드뉴스 제작

주제를 주면 자료조사부터 이미지 저장까지 진행해 1080x1350 PNG 8장을 만드는 Claude Code 스킬입니다.

자료조사(서브에이전트) → 핵심 제목 추출 → 8장 요약 → 팩트체크(서브에이전트) → HTML 디자인 → 이미지 저장

## 내 PC에서 제작

Node.js와 Chrome(또는 Edge)이 필요합니다.

```
npm ci
claude
/cardnews 직장인을 위한 수면 관리
```

주제가 없으면 `/cardnews`만 입력하세요. 최근 소식을 찾아 주제 3개를 추천하고, 고른 주제로 제작합니다. `/cardnews 건강 분야 추천`처럼 분야를 정할 수도 있습니다.

결과는 `output/<날짜-주제>/images/`에 저장됩니다.

## GitHub 이슈로 주문

1. **Issues → New issue → 카드뉴스 주문**에서 양식을 작성해 등록합니다.
2. 접수 댓글이 달리고 GitHub Actions에서 제작이 시작됩니다.
3. 완성되면 이미지, 게시글 문구, 출처가 댓글로 올라옵니다. 원본은 `cardnews/issue-번호` 브랜치에 있습니다.

다시 제작하려면 이슈를 고친 뒤 `cardnews-order` 라벨을 뗐다가 다시 붙입니다. 저장소에 쓰기 권한이 있는 사람의 주문만 제작됩니다.

### 처음 한 번 설정

Claude 인증 정보를 저장소 시크릿으로 등록합니다. 둘 중 하나면 됩니다.

- Claude 구독: `claude setup-token`으로 토큰을 만든 뒤 `gh secret set CLAUDE_CODE_OAUTH_TOKEN`
- API 키: `gh secret set ANTHROPIC_API_KEY`

주문마다 해당 계정의 Claude 사용량과 GitHub Actions 시간이 소모됩니다.

## 구성

| 경로 | 역할 |
|---|---|
| `.claude/skills/cardnews/` | 제작 절차, 디자인 지침, 이미지 저장 스크립트 |
| `.claude/agents/` | 자료조사·팩트체크 서브에이전트 |
| `.github/` | 주문 양식과 처리 워크플로 |
| `examples/order-guide/` | 샘플 카드뉴스 (`npm run sample`로 다시 저장) |
