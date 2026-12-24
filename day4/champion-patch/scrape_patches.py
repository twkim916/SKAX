"""리그 오브 레전드 패치노트에서 챔피언 변경사항만 수집해 champion_patches.json 으로 저장한다.

사용법: py scrape_patches.py [--limit 10]
"""
import argparse
import html
import json
import re
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup, NavigableString, Tag

BASE = "https://www.leagueoflegends.com"
LIST_URL = f"{BASE}/ko-kr/news/tags/patch-notes/"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"}
DELAY = 1.5
HERE = Path(__file__).resolve().parent
CACHE = HERE / "cache"
OUT = HERE / "champion_patches.json"

_last_request = 0.0


def fetch(url: str, cache_name: str, use_cache: bool = True) -> str:
    """URL 을 받아오되 cache/ 에 저장된 것이 있으면 재사용한다. 요청 간 DELAY 초 간격."""
    global _last_request
    CACHE.mkdir(exist_ok=True)
    path = CACHE / cache_name
    if use_cache and path.exists():
        return path.read_text(encoding="utf-8")
    wait = DELAY - (time.time() - _last_request)
    if wait > 0:
        time.sleep(wait)
    r = requests.get(url, headers=HEADERS, timeout=30)
    _last_request = time.time()
    r.raise_for_status()
    r.encoding = "utf-8"
    path.write_text(r.text, encoding="utf-8")
    return r.text


def next_data(page: str) -> dict:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    return json.loads(m.group(1)) if m else {}


def list_patches(limit: int) -> list[dict]:
    """목록 페이지의 __NEXT_DATA__ 에서 패치노트 글(제목·URL·날짜)을 최신순으로 뽑는다."""
    data = next_data(fetch(LIST_URL, "list.html", use_cache=False))
    found: dict[str, dict] = {}

    def walk(o):
        if isinstance(o, dict):
            url = (((o.get("action") or {}).get("payload") or {}).get("url")) if isinstance(o.get("action"), dict) else None
            if o.get("publishedAt") and url and "patch" in url and "notes" in url:
                url = url if url.startswith("http") else BASE + url
                url = url.rstrip("/") + "/"
                found.setdefault(url, {"title": o.get("title", ""), "url": url, "date": o["publishedAt"]})
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(data)
    items = sorted(found.values(), key=lambda x: x["date"], reverse=True)
    return items[:limit]


def patch_version(title: str, url: str) -> str:
    m = re.search(r"(\d+\.\d+[a-z]?)", title) or re.search(r"patch-(\d+)-(\d+[a-z]?)", url)
    if not m:
        return title
    return m.group(1) if m.lastindex == 1 else f"{m.group(1)}.{m.group(2)}"


# ---- 리스트 항목 정리: 허용한 태그만 남기고 나머지는 텍스트로 이스케이프 ----
BADGE_WORDS = {"신규", "삭제", "제거", "변경", "버그 수정", "새로운 효과"}


def clean_inline(node) -> str:
    out = []
    for child in node.children:
        if isinstance(child, NavigableString):
            out.append(html.escape(str(child)))
        elif isinstance(child, Tag):
            if child.name in ("ul", "ol"):
                continue  # 하위 목록은 따로 처리
            inner = clean_inline(child)
            text = child.get_text(strip=True)
            if child.name == "span" and "background-color" in (child.get("style") or "") and text:
                out.append(f'<span class="badge">{html.escape(text)}</span>')
            elif child.name in ("strong", "b"):
                out.append(f"<strong>{inner}</strong>")
            elif child.name in ("em", "i"):
                out.append(f"<em>{inner}</em>")
            elif child.name == "br":
                out.append("<br>")
            else:
                out.append(inner)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def parse_li(li: Tag) -> dict:
    item = {"html": clean_inline(li)}
    # "속성: 이전 ⇒ 이후" 형태면 분해해서 순서도 화살표로 그릴 수 있게 한다.
    text = re.sub(r"\s+", " ", "".join(
        str(c) if isinstance(c, NavigableString) else c.get_text(" ")
        for c in li.children if not (isinstance(c, Tag) and c.name in ("ul", "ol"))
    )).strip()
    if "⇒" in text:
        label, _, rest = text.partition(":") if ":" in text.split("⇒")[0] else ("", "", text)
        before, _, after = rest.partition("⇒")
        item.update(label=label.strip(), before=before.strip(), after=after.strip())
    subs = [parse_li(s) for sub in li.find_all(["ul", "ol"], recursive=False) for s in sub.find_all("li", recursive=False)]
    if subs:
        item["children"] = subs
    return item


def parse_block(block: Tag) -> dict | None:
    title = block.select_one(".change-title")
    if not title:
        return None
    portrait = None
    first_img = block.find("img")
    if first_img and (not first_img.find_parent("h4")):
        portrait = first_img.get("src")
    context = block.select_one("blockquote")
    champ = {
        "name": title.get_text(strip=True),
        "id": title.get("id", "").removeprefix("patch-"),
        "portrait": portrait,
        "summary": context.get_text(" ", strip=True) if context else "",
        "sections": [],
    }
    current = None
    for el in block.find_all(["h4", "ul"]):
        if el.name == "h4":
            img = el.find("img")
            current = {"title": el.get_text(" ", strip=True), "icon": img.get("src") if img else None, "changes": []}
            champ["sections"].append(current)
        elif el.name == "ul" and el.find_parent("li") is None:
            if current is None:
                current = {"title": "", "icon": None, "changes": []}
                champ["sections"].append(current)
            current["changes"].extend(parse_li(li) for li in el.find_all("li", recursive=False))
    return champ


def parse_patch(page: str) -> list[dict]:
    soup = BeautifulSoup(page, "html.parser")
    start = soup.find("h2", id="patch-champions")
    if not start:
        return []
    champs = []
    for el in start.find_all_next():
        if el.name == "h2" and el is not start:
            break  # 다음 대분류(아이템 등)에 도달
        if el.name == "div" and "patch-change-block" in (el.get("class") or []):
            c = parse_block(el)
            if c:
                champs.append(c)
    return champs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=10)
    args = ap.parse_args()

    patches = []
    for p in list_patches(args.limit):
        slug = p["url"].rstrip("/").rsplit("/", 1)[-1]
        champs = parse_patch(fetch(p["url"], f"{slug}.html"))
        version = patch_version(p["title"], p["url"])
        print(f"{version:>8}  {p['date'][:10]}  챔피언 {len(champs):>3}개  {p['url']}")
        if not champs:
            print("          ↳ 챔피언 섹션을 찾지 못해 건너뜀")
            continue
        patches.append({**p, "version": version, "champions": champs})

    patches.sort(key=lambda x: x["date"])  # 순서도는 과거 → 최신
    OUT.write_text(json.dumps({"source": LIST_URL, "patches": patches}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"저장: {OUT}")


if __name__ == "__main__":
    main()
