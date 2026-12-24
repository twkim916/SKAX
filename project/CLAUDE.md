# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

2026 시즌 데이터로 그랑프리 하나를 일반 팬에게 쉽게 돌아보게 하는 발표용 리뷰 화면. 사용자와는 한국어로 대화하고, 문서·주석·커밋 메시지도 한국어로 쓴다. 비용이 들지 않게 무료 등급만 쓴다.

## 명령

```
uv sync                                              # 설치 (Python 3.13)
uv run pytest                                        # 단위 테스트. DB 테스트는 기본으로 빠진다
uv run pytest tests/test_ingest.py::test_split_gap   # 테스트 하나
uv run pytest -m db                                  # 실제 Supabase에 연결. 변경은 모두 롤백한다
uv run python -m pitstop.ingest                      # 아직 받지 않은 데이터만 수집
uv run python -m pitstop.ingest --session 11234      # 한 세션만 (--force: 이미 받은 것도 다시)
uv run python -m pitstop.ingest --status             # 미완료 세션과 행 수 대조
uv run python -m pitstop.cli compare Catalunya       # 1스톱과 2스톱 비교 (races, analyze, predict도 있다)
uv run streamlit run app.py                          # 화면. 이 PC에서만 열린다
uv run python -m pitstop.summary                     # 요약이 없거나 오래된 레이스 찾기 (--race와 함께 --facts, --write. 저장된 요약은 --show)
```

- 전체 수집은 50분 정도 걸린다. 호출 제한은 프로세스 안에서만 지켜지므로 수집을 동시에 두 개 실행하지 않는다.
- 린터는 설정되어 있지 않다.

## 구조

```
OpenF1 → openf1.py(호출 제한·재시도) → ingest.py(변환·저장) → Supabase f1 스키마
       → 분석·시뮬레이션(Python) → 화면. 핵심 요약은 Claude Code가 쓰고 DB에 저장
```

질문에 답하는 에이전트와 Gemini 연결은 없앴다. 사용자가 요약을 써 달라고 하면 이 순서로 한다.

1. `uv run python -m pitstop.summary`로 요약이 필요한 레이스를 찾는다.
2. `--race 이름 --facts`로 자료와 쓰는 규칙을 읽고 세 줄을 쓴다. 다른 지식을 섞지 않는다.
3. 사용자에게 보여주고 확인을 받은 뒤 `--race 이름 --write "첫 줄" "둘째 줄" "셋째 줄"`로 저장한다. 사람이 쓴 글이면 `--author person`을 붙인다.

- **`ingest.py`의 `TABLES`가 중심이다.** OpenF1 엔드포인트마다 테이블, 열, 키, 변환 함수를 정한다. 열을 바꾸면 마이그레이션도 함께 바꾼다. 엔드포인트와 테이블 이름이 다른 것이 있다(`pit` → `pit_stops`, `position` → `positions`, `session_result` → `session_results`).
- **세션이 저장 단위다.** 받은 엔드포인트만 한 트랜잭션에서 삭제 후 COPY하고 `f1.ingest_log`에 행 수와 결측을 적는다. 이 기록으로 완료 여부를 판단하고, 빠진 엔드포인트만 이어받는다. 필수 데이터가 비거나 기존 데이터가 빈 응답으로 바뀌면 `IncompleteDataError`로 되돌린다.
- **세션 종류마다 받는 데이터가 다르다**(`endpoints_for`). `intervals`는 결승만, `pit`, `position`, `overtakes`, 챔피언십 순위는 결승과 스프린트만 받는다. 출발 순서(`starting_grid`)는 결승이 아니라 퀄리파잉 세션에 저장된다.
- **분석은 읽기와 계산을 나눈다.** `data.load_session()`이 DB에서 읽고, `analysis.py`는 DB 없이 계산만 한다. 모든 계산은 `annotate_laps()`가 붙인 타이어, 사용 랩 수, `neutral`, `clean` 열에서 시작한다.
- **전략 계산은 `simulate.py`의 `RaceModel` 하나로 한다.** 치른 레이스는 `model_from_race()`, 결승 전 예측은 `predict()`가 만들고 `compare()`가 비교한다. 표본이 부족하면 `NotEnoughDataError`를 내며 메시지를 그대로 사용자에게 보여준다.
- **리뷰 계산은 `review.py`다.** `data.load_review()`가 읽은 추월, 출발 순서, 챔피언십 기록으로 `build()`가 `Review` 하나를 만든다. 드라이버는 번호로만 다루고 이름은 화면에서 붙인다. 순위는 트랙에서 들어온 순서이고, 페널티가 반영된 최종 순위는 `session_results`에서 읽는다.
- **피트스탑 평가는 `review.pit_effects()`다.** 나온 직후의 순위가 아니라, 10랩 안에 함께 타이어를 바꾼 드라이버와 둘 다 피트스탑을 마친 뒤의 순서를 비교한다. 들어간 이유는 데이터에 없으므로 당시 상황(`background`)만 추정으로 보여준다.
- **화면에 보여줄 말은 `labels.py`에 모은다.** 서킷, 드라이버, 팀, 페널티 사유의 한국어 이름이 있다. 표에 없는 이름은 원문이 그대로 나온다. `Names`는 이번 레이스에 나오지 않은 번호를 시즌 전체 명단에서 찾는다.
- **요약은 `summary.py`다.** `load_race()`가 화면과 요약이 함께 쓰는 `Race`를 만든다. 요약 세 줄은 `problems()`로 숫자·단위·이름을 `facts()`와 비교한 뒤 `f1.race_summaries`에 저장한다. `facts()`의 지문을 함께 저장하므로 `facts()`의 항목이나 이름 표기를 바꾸면 저장된 요약이 모두 오래된 것이 된다. 화면은 `lines_for()`만 쓰며, 저장된 요약이 없거나 지금 계산과 맞지 않으면 정해진 문장(`plain()`)을 보여준다. 단위는 항목 이름에서 읽으므로 새 항목은 `시간 차이(초)`, `피트인 랩`처럼 이름에 단위를 넣는다.
- **화면은 `app.py`, 표와 그래프는 `view.py`다.** 읽은 레이스는 모든 세션이 함께 쓴다(12시간 캐시). AI가 쓴 글과 OpenF1의 이름을 마크다운 자리에 넣을 때는 `view.safe_markdown()`을 거친다.
- **웹 배포는 `deploy/`다.** `deploy/streamlit_app.py`가 Streamlit Secrets에서 접속 정보를 읽어 `app.py`를 실행하고, 읽기 전용 계정이 아니면 멈춘다. 루트의 `.streamlit/config.toml`은 이 PC에서만 열리게 하는 설정이라 바꾸지 않는다. 초대한 사람만 볼 수 있게 둔다.
- **DB 연결은 `db.connect()`만 쓴다.** 인증서를 검증하고, 드라이버 오류 원문에 접속 주소가 섞일 수 있어 원인만 추려 보여준다. 원문을 출력하거나 예외로 연결하지 않는다.

## 데이터에서 주의할 점

- 결승은 `session_name = 'Race'`로 고른다. `session_type = 'Race'`에는 스프린트도 들어 있다.
- OpenF1은 결과가 없으면 404와 `No results found`를 준다. 오류가 아니라 0행이다.
- `"+1 LAP"` 같은 차이는 초 열이 아니라 `*_laps` 열에 있다.
- 스틴트의 타이어 교체 랩은 호주와 캐나다 등에서 한 랩씩 어긋난다. `laps.is_pit_out_lap`이 기준이다. 호주는 `pit_stops`도 정확하지 않다.
- 결승 `laps`에는 결승선 뒤의 랩이 섞여 있다. `analysis.within_distance()`로 자른다.
- 카타르(Lusail)는 규정상 타이어 한 세트를 27랩까지만 쓸 수 있었다. 모나코의 2스톱 의무 규정은 2026년에 폐지됐다.
- 적기는 `flag` 열이 아니라 메시지로 찾는다. 결승은 `RED FLAG - RACE SUSPENDED`, 프랙티스와 퀄리파잉은 `RED FLAG`다.
- VSC가 세이프티카로 바뀌거나 적기로 이어지면 종료 메시지가 없다.
- `laps`에는 공식 기록보다 빠른 퀄리파잉 랩도 있다. 퀄리파잉 최고 기록은 `session_results`에서 읽는다.
- `session_results.durations_s`는 배열이다. 퀄리파잉은 Q1·Q2·Q3 기록이다.
- `overtakes`에는 피트스탑, 적기 뒤 재출발(재개 후 약 3랩을 뺀다), 페널티로 바뀐 순위와 한 랩 안에서 주고받은 것이 모두 들어 있다. `review.key_overtakes()`로 거른다.
- `laps.date_start`가 20~60초 틀린 랩이 일부 있다(일본 30번). `review.repair_starts()`가 앞뒤 랩으로 확인되는 것만 고친다.
- 마지막 랩을 마친 시각은 추정값이라 0.2초 정도 틀릴 수 있다. 접전의 순서는 `positions`로 확인한다.
- `starting_grid`는 예정 순서다. 미국(Austin)은 한 명이 맨 뒤에서 출발해 7명이 다르다. 실제 출발 순서는 결승 `positions`의 첫 기록이다.
- `f1` 스키마는 외부 공개 API에서 일부러 막았다. RLS를 켜고 `anon`, `authenticated`에 정책을 두지 않은 것은 의도된 설정이다. 웹 화면용 `pitstop_reader`만 읽을 수 있다. 화면이 읽는 테이블을 늘리면 이 계정의 권한과 정책도 추가한다.

## 설계 결정

- 모든 수치는 Python이 계산하고, 프로그램은 AI를 부르지 않는다. 요약 세 줄만 Claude Code가 미리 쓴다.
- 비가 왔는지는 `analysis.while_running()`으로 달리는 동안의 기록만 본다. 마이애미는 경기가 끝난 뒤에만 비가 왔다.
- 표본이 부족하거나 전략 차이가 오차보다 작으면 "판단 불가"로 답한다. 데이터로 알 수 없는 원인은 추측하지 않는다.
- 타이어 성능 저하는 결승 데이터가 기준이고 프랙티스와 스프린트는 보조다. 퀄리파잉은 한 랩 속도 비교에만 쓴다.
- 결승 전 예측에는 결승 데이터가 섞이면 안 된다. 예외는 레이스 랩 수뿐이다. 맞히려고 결과를 보면서 계수를 조정하지 않는다.
- 2026년은 차량 규정이 크게 바뀌어 이전 시즌 데이터를 섞지 않는다.
- OpenF1 데이터는 비상업적 이용 조건(CC BY-NC-SA 4.0)이 있어 저장소에 올리지 않는다.

## 작업 순서

각 단계는 구현 → `src-reviewer`와 `security-auditor` 검토 → 결과를 사용자에게 보고 → **사용자 확인** → 테스트 → 커밋·푸시 순서로 한다. 확인 전에는 테스트를 실행하지 않는다. 두 에이전트는 읽기 전용이라 테스트 실행과 Git 기록의 비밀 정보 점검은 메인 세션이 맡는다.

`.env` 읽기는 `.claude/settings.json`에서 차단했다. 설정 항목은 `.env.example`로 확인한다.

DB 구조는 Supabase MCP의 `apply_migration`으로 바꾸고, 같은 SQL을 `supabase/migrations/<원격 버전>_<이름>.sql`로 저장한다.
