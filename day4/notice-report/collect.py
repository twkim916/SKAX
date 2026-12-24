"""대구가톨릭대 학사공지(수업/학적) 목록 수집 -> notices.csv

- robots.txt 를 먼저 확인하고, 허용될 때만 수집
- 요청 사이 1초 이상 대기
- 첫 페이지만 수집
- 제목에 키워드(장학, 취업, 마감)가 있으면 표시
표준 라이브러리만 사용합니다.
"""
import csv
import html
import re
import sys
import time
import urllib.request
import urllib.robotparser
from html.parser import HTMLParser
from urllib.parse import urljoin

BASE = "https://www.cu.ac.kr"
LIST_URL = BASE + "/plaza/notice/lesson"
ROBOTS_URL = BASE + "/robots.txt"
USER_AGENT = "Mozilla/5.0 (compatible; notice-collector/1.0)"
DELAY_SEC = 1.5          # 요청 사이 대기 (1초 이상)
KEYWORDS = ["장학", "취업", "마감"]
OUT_FILE = "notices.csv"

_last_request = 0.0


def fetch(url: str) -> str:
    """요청 사이 최소 DELAY_SEC 간격을 보장하며 GET."""
    global _last_request
    wait = DELAY_SEC - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            charset = resp.headers.get_content_charset() or "utf-8"
            return resp.read().decode(charset, errors="replace")
    finally:
        _last_request = time.monotonic()


def robots_allows(url: str) -> bool:
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(fetch(ROBOTS_URL).splitlines())
    return rp.can_fetch(USER_AGENT, url)


class NoticeTableParser(HTMLParser):
    """div.board_list > table > tbody 의 각 행에서 제목/링크/날짜 추출."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_board = False
        self.in_tbody = False
        self.row = None          # 현재 행의 td 텍스트 목록
        self.cell = None         # 현재 td 텍스트 조각
        self.link = None
        self.in_title_a = False
        self.title_parts = []
        self.rows = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "div" and "board_list" in (a.get("class") or "").split():
            self.in_board = True
        elif self.in_board and tag == "tbody":
            self.in_tbody = True
        elif self.in_tbody and tag == "tr":
            self.row, self.link, self.title_parts = [], None, []
        elif self.row is not None and tag == "td":
            self.cell = []
        elif self.row is not None and tag == "a":
            href = a.get("href") or ""
            if "mode=view" in href and self.link is None:
                self.link = urljoin(LIST_URL, html.unescape(href))
                self.in_title_a = True

    def handle_endtag(self, tag):
        if tag == "a":
            self.in_title_a = False
        elif tag == "td" and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            title = " ".join("".join(self.title_parts).split())
            date = next((c for c in self.row
                         if re.fullmatch(r"\d{4}[/.-]\d{2}[/.-]\d{2}", c)), "")
            if title and self.link:
                self.rows.append({
                    "번호": self.row[0] if self.row else "",
                    "제목": title,
                    "날짜": date.replace("/", "-"),
                    "링크": self.link,
                })
            self.row = None
        elif tag == "tbody" and self.in_tbody:
            self.in_tbody = self.in_board = False

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)
        if self.in_title_a:
            self.title_parts.append(data)


def main():
    print(f"[1] robots.txt 확인: {ROBOTS_URL}")
    if not robots_allows(LIST_URL):
        print("robots.txt 가 이 경로의 수집을 허용하지 않습니다. 중단합니다.")
        sys.exit(1)
    print("    -> 허용됨")

    print(f"[2] 첫 페이지 수집: {LIST_URL}")
    parser = NoticeTableParser()
    parser.feed(fetch(LIST_URL))
    notices = parser.rows

    counts = {k: 0 for k in KEYWORDS}
    for n in notices:
        hits = [k for k in KEYWORDS if k in n["제목"]]
        for k in hits:
            counts[k] += 1
        n["키워드"] = ",".join(hits)
        n["표시"] = "★" if hits else ""

    fields = ["번호", "제목", "날짜", "링크", "키워드", "표시"]
    # utf-8-sig: 엑셀에서 한글이 깨지지 않도록 BOM 포함
    with open(OUT_FILE, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(notices)

    print(f"[3] 저장 완료: {OUT_FILE}")
    print(f"    수집 건수: {len(notices)}")
    for k in KEYWORDS:
        print(f"    '{k}' 포함: {counts[k]}건")
    marked = [n for n in notices if n["표시"]]
    print(f"    키워드 표시된 공지: {len(marked)}건")
    for n in marked:
        print(f"      ★ [{n['키워드']}] {n['날짜']} {n['제목']}")


if __name__ == "__main__":
    main()
