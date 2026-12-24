# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 개요

실습용 가상 공지 목록 페이지입니다. 빌드 도구, 패키지 매니저, 테스트, 린터가 없는 순수 HTML/CSS/JS 정적 페이지이며 git 저장소도 아닙니다.

## 실행

`index.html`을 브라우저에서 직접 열면 됩니다. 서버가 필요하면 아무 정적 서버나 사용합니다(예: `python -m http.server`).

## 구조

- `index.html`: 공지 카드를 `#notice-list` 안의 `<li class="card" data-cat="분류">`로 직접 작성합니다. 필터 버튼은 `.filters` 안의 `<button data-cat="분류">`입니다.
- `app.js`: 버튼의 `data-cat`과 카드의 `data-cat`을 비교해 카드를 숨기거나 보이고, `#count`에 보이는 카드 수(`공지 N건`)를 표시합니다. `"전체"`는 모든 카드를 보여 주는 특수 값입니다. 페이지 로드 시 `showCategory("전체")`로 건수를 계산하므로 HTML의 `#count` 초기 문구는 덮어쓰입니다.
- `style.css`: 카드, 태그, 날짜 스타일.

## 작업 시 유의점

- 카드를 추가할 때 `data-cat` 값과 `.tag` 텍스트를 같은 분류명으로 맞춥니다. 필터는 `data-cat`(한글 문자열)의 정확한 일치로 동작합니다.
- 새 분류를 필터로 보이게 하려면 `.filters`에 같은 `data-cat`을 가진 버튼도 추가해야 합니다. 현재 `수업` 카드는 대응 버튼이 없어 '전체'에서만 보입니다.
- 페이지 문구와 주석은 한국어로 작성합니다.
