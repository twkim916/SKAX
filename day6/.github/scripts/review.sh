#!/usr/bin/env bash
# 변경된 스킬/서브에이전트를 Claude Code로 검토한다. "심각" 문제가 있으면 종료 코드 1.
# BEFORE_SHA가 없거나 찾을 수 없는 커밋이면 전체를 검토한다.
set -euo pipefail

SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/stdout}"
BEFORE_SHA="${BEFORE_SHA:-}"

# 등록하지 않은 시크릿은 빈 문자열로 들어오므로 제거한다.
[ -n "${ANTHROPIC_API_KEY:-}" ] || unset ANTHROPIC_API_KEY
[ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] || unset CLAUDE_CODE_OAUTH_TOKEN
if [ -n "${GITHUB_ACTIONS:-}" ] && [ -z "${ANTHROPIC_API_KEY:-}${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then
  echo "::error::ANTHROPIC_API_KEY 또는 CLAUDE_CODE_OAUTH_TOKEN 시크릿을 등록하세요."
  exit 1
fi

if [ -n "$BEFORE_SHA" ] && git cat-file -e "$BEFORE_SHA^{commit}" 2>/dev/null; then
  files=$(git -c core.quotePath=false diff --name-only "$BEFORE_SHA" HEAD -- .claude/skills .claude/agents)
else
  files=$(git -c core.quotePath=false ls-files .claude/skills .claude/agents)
fi

# 파일 목록을 검토 단위(스킬 폴더 / 에이전트 파일)로 묶고, 삭제된 것은 제외한다.
targets=$(printf '%s\n' "$files" \
  | sed -nE 's#^(\.claude/skills/[^/]+)/.*#\1#p; /^\.claude\/agents\/.*\.md$/p' \
  | sort -u \
  | while IFS= read -r t; do if [ -e "$t" ]; then printf '%s\n' "- $t"; fi; done)

if [ -z "$targets" ]; then
  echo "검토할 스킬/서브에이전트가 없습니다." | tee -a "$SUMMARY"
  exit 0
fi
printf '검토 대상:\n%s\n' "$targets"

schema='{"type":"object","properties":{"report":{"type":"string","description":"한국어 마크다운 보고서 전문"},"critical_count":{"type":"integer","minimum":0,"description":"심각 등급 발견 사항의 개수"}},"required":["report","critical_count"],"additionalProperties":false}'

# 읽기 도구만 허용한다. 검토 대상 코드는 실행하거나 수정할 수 없다.
status=0
result=$({ cat .github/scripts/review-prompt.md; printf '\n## 검토 대상\n%s\n' "$targets"; } \
  | claude -p --model sonnet --tools "Read,Glob,Grep" --strict-mcp-config \
      --output-format json --json-schema "$schema") || status=$?

if [ "$status" -ne 0 ] || ! jq -e '.is_error == false and (.structured_output.report | type == "string")' <<<"$result" >/dev/null; then
  echo "::error::Claude 검토 실행에 실패했습니다."
  jq -r '.result // .' <<<"$result" 2>/dev/null || printf '%s\n' "$result"
  exit 1
fi

jq -r '.structured_output.report' <<<"$result" >> "$SUMMARY"
critical=$(jq -r '.structured_output.critical_count' <<<"$result" | tr -d '\r')
if [ "$critical" -gt 0 ]; then
  echo "::error::심각한 문제 ${critical}건이 발견되었습니다. 실행 요약(Summary)을 확인하세요."
  exit 1
fi
echo "검토 완료: 심각한 문제 없음"
