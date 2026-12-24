# 텔레그램 봇 설정 안내

처음 한 번만 하면 됩니다. 사용자에게 아래 단계를 그대로 안내하세요.

## 1. 봇 만들기 (토큰 받기)
1. 텔레그램에서 **@BotFather** 검색 → 대화 시작
2. `/newbot` 입력
3. 봇 이름(예: `My IT News`)과 사용자명(반드시 `bot`으로 끝남, 예: `my_itnews_bot`) 입력
4. BotFather가 주는 토큰(`123456789:ABC-...` 형태)을 복사

## 2. 토큰 저장
스킬 폴더(`.claude/skills/it-news-telegram/`)에 `.env` 파일을 만들고:

```
TELEGRAM_BOT_TOKEN=123456789:ABC-여기에_토큰
TELEGRAM_CHAT_ID=
```

(또는 Windows 환경변수로 `setx TELEGRAM_BOT_TOKEN "..."` — 새 터미널부터 적용)

토큰은 비밀번호와 같으니 git에 커밋하거나 남에게 공유하지 마세요.

## 3. chat_id 확인
1. 텔레그램에서 방금 만든 봇을 찾아 **아무 메시지나 보냄** (예: `hi`) — 이걸 해야 봇이 사용자를 알 수 있음
2. 실행:
   ```
   py -3 .claude/skills/it-news-telegram/scripts/send_telegram.py --get-chat-id
   ```
3. 출력된 `chat_id=숫자`를 `.env`의 `TELEGRAM_CHAT_ID=`에 입력

## 4. 연결 테스트
```
py -3 .claude/skills/it-news-telegram/scripts/send_telegram.py --test
```
텔레그램에 "✅ IT 뉴스 봇 연결 테스트 성공!"이 오면 완료.

## 자주 나는 오류
- `401 Unauthorized` → 토큰 오타
- `400 chat not found` → chat_id 오타, 또는 봇에게 먼저 메시지를 보내지 않음
- `--get-chat-id`가 아무것도 안 나옴 → 봇에게 메시지를 보낸 뒤 다시 실행
