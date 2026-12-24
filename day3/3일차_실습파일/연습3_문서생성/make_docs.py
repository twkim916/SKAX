"""참가자 명단으로 사람별 수료증(docx)을 만든다.

사용법:
    py make_docs.py            # 전체 생성
    py make_docs.py --limit 3  # 앞에서 3명만 생성 (미리보기)
"""
import argparse
import re
from pathlib import Path

import docx
import openpyxl

BASE = Path(__file__).resolve().parent
TEMPLATE = BASE / "templates" / "수료증_템플릿.docx"
ROSTER = BASE / "참가자명단_백업.xlsx"
OUT_DIR = BASE / "output" / "수료증"

COURSE_NAME = "AI 부트캠프 교육과정"
ISSUE_DATE = "2026년 12월 17일"

PLACEHOLDER = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def load_roster():
    ws = openpyxl.load_workbook(ROSTER, data_only=True).active
    rows = ws.iter_rows(values_only=True)
    header = [str(h).strip() for h in next(rows)]
    people = []
    for row in rows:
        rec = {h: ("" if v is None else str(v).strip()) for h, v in zip(header, row)}
        if rec.get("이름"):
            people.append(rec)
    return people


def fill_paragraph(paragraph, values):
    text = paragraph.text
    if "{{" not in text:
        return
    # 학년이 비어 있으면(미기재) '{{학년}}학년' 덩어리를 통째로 지운다
    if not values.get("학년"):
        text = re.sub(r"\s*\{\{\s*학년\s*\}\}\s*학년", "", text)

    def repl(m):
        key = m.group(1)
        if key not in values:
            raise KeyError(f"채울 값이 없는 자리표시자: {{{{{key}}}}}")
        return values[key]

    new_text = PLACEHOLDER.sub(repl, text)
    runs = paragraph.runs
    # 첫 run의 서식을 유지하고 나머지 run은 비운다 (자리표시자가 run에 쪼개져 있어도 처리)
    runs[0].text = new_text
    for r in runs[1:]:
        r.text = ""


def iter_paragraphs(doc):
    yield from doc.paragraphs
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs
    for section in doc.sections:
        for part in (section.header, section.footer):
            yield from part.paragraphs


def make_certificate(person, out_path):
    grade = person.get("학년", "")
    values = {
        "이름": person["이름"],
        "학과": person.get("학과", ""),
        "학년": "" if grade in ("", "미기재") else grade,
        "과정명": COURSE_NAME,
        "발급일": ISSUE_DATE,
    }
    doc = docx.Document(TEMPLATE)
    for p in iter_paragraphs(doc):
        fill_paragraph(p, values)
    doc.save(out_path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="앞에서 N명만 생성")
    args = parser.parse_args()

    people = load_roster()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    seen = {}
    made = []
    for person in people:
        name = person["이름"]
        seen[name] = seen.get(name, 0) + 1
        suffix = "" if seen[name] == 1 else f"_{seen[name]}"
        filename = f"수료증_{name}{suffix}.docx"
        if args.limit is not None and len(made) >= args.limit:
            break
        make_certificate(person, OUT_DIR / filename)
        made.append(filename)

    print(f"{len(made)}개 생성 -> {OUT_DIR}")
    for f in made:
        print(" ", f)


if __name__ == "__main__":
    main()
