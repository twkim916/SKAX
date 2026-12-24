# 변경 사항 정리 (2026-12-18)

`report_review/` 폴더 작업 내역입니다.

## 요약

| 파일 | 상태 | 내용 |
|---|---|---|
| `report.html` | 변경 없음 | 리뷰 대상 원본. `../notice-report/report.html`과 바이트 단위로 동일함을 확인 |
| `code_review.md` | **신규** | `report.html` 코드 리뷰 문서 |
| `CLAUDE.md` | **신규** | Claude Code용 작업 안내 문서 |
| `CHANGES.md` | **신규** | 이 문서 |

> 기존 코드(`report.html`, `../notice-report/`의 `collect.py`·`report.py`·`notify.py`·`run.bat`)는 **수정하지 않았습니다.** 리뷰에서 제안한 개선 사항은 아직 적용되지 않은 상태입니다.

---

## 1. `code_review.md` (신규)

`report.html`을 읽고 작성한 리뷰입니다.

- **구조 요약**: 스타일, KPI 카드, 선/막대 그래프, 상세 목록, 푸터, 툴팁 스크립트
- **잘된 점 8가지**: 외부 의존성 없음, CSS 변수 기반 다크 모드, `textContent`를 쓴 안전한 툴팁, 올바른 HTML 이스케이프, `rel="noopener"` 등
- **문제점 17개** (우선순위별)
  - 🔴 높음
    - 생성 시각(12/18) 이후의 날짜인 12/19·12/20이 `0건`으로 표시되어 오해의 소지가 있음
    - 고정공지의 중복 집계 여부와 날짜 기준이 불명확함
  - 🟠 중간
    - 툴팁이 마우스에서만 동작함 (모바일·키보드 미지원)
    - 툴팁이 화면 밖으로 잘림
    - 모바일에서 차트 글자가 작아짐
    - hit 영역이 viewBox 밖으로 나감
    - 다크 모드에서 `body`·스크롤바가 밝게 남음
  - 🟢 낮음: 좌표 반올림 불일치, 불필요한 `id`, 속성 따옴표 불일치, 표 접근성 속성 누락 등
- **JavaScript 상세 리뷰**, **우선순위별 조치 목록**, **총평**

## 2. `CLAUDE.md` (신규)

이후 Claude Code 세션이 이 폴더에서 바로 작업할 수 있도록 정리한 안내 문서입니다.

- 이 폴더는 빌드·테스트가 없는 **리뷰용 작업 공간**이라는 점
- `report.html`은 `../notice-report/report.py`가 생성한 결과물이므로 **수정은 생성기에서 해야 한다**는 점
- `run.bat` 파이프라인: `collect.py`가 `notices.csv`를 만들고, `report.py`가 `report.html`을 만들고, `notify.py`가 Discord로 알림을 보냄
- 자주 쓰는 명령: `py report.py`, `py report.py --date YYYY-MM-DD`, `py notify.py --dry-run`, `run.bat`
- `report.py` 구조상 주의할 점
  - HTML 전체가 f-string이라 CSS/JS의 `{}`를 `{{ }}`로 두 번 써야 함
  - 키워드는 CSV 값이 아니라 제목에서 다시 계산함
  - `번호 == "공지"`인 행을 고정공지로 처리함
  - 건수 일치를 확인하는 `assert`가 있음
- `.env`(Discord 웹훅 URL)는 읽거나 출력하지 말 것

---

## 다음 단계 (미적용)

`code_review.md`의 제안을 반영하려면 `../notice-report/report.py`를 수정한 뒤 `py report.py`로 `report.html`을 다시 생성해야 합니다. 우선 적용할 항목은 아래 두 가지입니다.

1. `build()` / `line_chart()`: 오늘 이후 날짜는 `0건` 대신 "집계 전"으로 표시
2. 툴팁 스크립트: `pointer` 이벤트를 쓰고 툴팁 위치를 화면 안으로 제한
