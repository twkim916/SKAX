"""신청서/ 폴더의 엑셀 파일을 하나로 합쳐 참가자명단.xlsx 를 만듭니다.

- '전화번호' 열은 '연락처'로 통일
- 제목 행이 있어도 '이름'이 있는 행을 헤더로 찾아 읽음
- 빈 행은 버림
- 이름 + 연락처(숫자만 비교)가 같으면 중복으로 보고 처음 나온 행만 남김
- 지운 중복 행은 '중복제거' 시트에 기록
- 머리글은 굵은 흰 글자에 남색 배경, 열 너비는 내용에 맞춤, 첫 행 고정
- '학과별인원' 시트에 학과별 인원 표와 막대 차트 추가
"""
import re
import sys
import unicodedata
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

BASE = Path(__file__).resolve().parent
SRC_DIR = BASE / "신청서"
OUT = BASE / "참가자명단.xlsx"

COLUMNS = ["이름", "학과", "학년", "연락처", "신청일"]
ALIASES = {"전화번호": "연락처"}


def clean(v):
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def phone_digits(v):
    return re.sub(r"\D", "", str(v or ""))


def format_phone(v):
    d = phone_digits(v)
    if len(d) == 11:
        return f"{d[:3]}-{d[3:7]}-{d[7:]}"
    if len(d) == 10:
        return f"{d[:3]}-{d[3:6]}-{d[6:]}"
    return clean(v)


def to_date(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    try:
        return datetime.strptime(str(v), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return v


def to_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return v


def read_file(path):
    """(원본행번호, {열이름: 값}) 목록과 버린 빈 행 수를 돌려줍니다."""
    ws = load_workbook(path, data_only=True).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))

    header_idx = next(
        i for i, r in enumerate(rows) if any(clean(c) == "이름" for c in r)
    )
    header = [ALIASES.get(clean(c), clean(c)) for c in rows[header_idx]]

    records, blanks = [], 0
    for i, r in enumerate(rows[header_idx + 1:], start=header_idx + 2):
        values = [clean(c) for c in r]
        if all(v is None for v in values):
            blanks += 1
            continue
        rec = {h: v for h, v in zip(header, values) if h}
        rec["학과"] = re.sub(r"\s+", "", rec["학과"]) if rec.get("학과") else None
        rec["학년"] = to_int(rec.get("학년"))
        rec["연락처"] = format_phone(rec.get("연락처"))
        rec["신청일"] = to_date(rec.get("신청일"))
        records.append((i, rec))
    return records, blanks


HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="1F3864")  # 남색


def display_width(v):
    """엑셀에서 보이는 폭: 한글 등 전각 문자는 2칸으로 계산."""
    if isinstance(v, date):
        return 10
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1
               for ch in str(v if v is not None else ""))


def write_sheet(ws, header, rows):
    ws.append(header)
    for c in ws[1]:
        c.font = HEADER_FONT
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")
    for r in rows:
        ws.append(r)
    for col_idx in range(1, len(header) + 1):
        letter = get_column_letter(col_idx)
        for cell in ws[letter][1:]:
            if isinstance(cell.value, date):
                cell.number_format = "yyyy-mm-dd"
        width = max(display_width(c.value) for c in ws[letter])
        ws.column_dimensions[letter].width = width + 3
    ws.freeze_panes = "A2"


def add_dept_chart(wb, kept):
    counts = Counter(r[COLUMNS.index("학과")] or "(미입력)" for r in kept)
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))

    ws = wb.create_sheet("학과별인원")
    write_sheet(ws, ["학과", "인원"], ordered)
    ws.append(["합계", f"=SUM(B2:B{len(ordered) + 1})"])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.cell(ws.max_row, 2).font = Font(bold=True)

    chart = BarChart()
    chart.type = "bar"  # 가로 막대: 긴 학과명이 잘리지 않게
    chart.title = "학과별 참가 인원"
    chart.legend = None
    chart.varyColors = False
    data = Reference(ws, min_col=2, min_row=1, max_row=len(ordered) + 1)
    cats = Reference(ws, min_col=1, min_row=2, max_row=len(ordered) + 1)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    chart.series[0].graphicalProperties.solidFill = "1F3864"
    chart.series[0].graphicalProperties.line.solidFill = "1F3864"
    chart.dataLabels = DataLabelList()
    chart.dataLabels.showVal = True
    chart.x_axis.scaling.orientation = "maxMin"  # 많은 학과가 위로
    chart.x_axis.delete = False
    chart.y_axis.delete = False
    chart.y_axis.majorUnit = 1
    chart.y_axis.title = "인원(명)"
    chart.gapWidth = 60
    chart.width, chart.height = 18, 10
    ws.add_chart(chart, "D2")


def main():
    files = sorted(SRC_DIR.glob("*.xlsx"))
    files = [f for f in files if not f.name.startswith("~$")]

    total, blank_total = 0, 0
    kept, dupes = [], []
    seen = {}  # (이름, 연락처숫자) -> (파일, 행)

    for f in files:
        records, blanks = read_file(f)
        blank_total += blanks
        for row_no, rec in records:
            total += 1
            key = (rec.get("이름"), phone_digits(rec.get("연락처")))
            if key in seen:
                first_file, first_row = seen[key]
                dupes.append([f.name, row_no] + [rec.get(c) for c in COLUMNS]
                             + [f"{first_file} {first_row}행"])
            else:
                seen[key] = (f.name, row_no)
                kept.append([rec.get(c) for c in COLUMNS] + [f.name])

    wb = Workbook()
    ws = wb.active
    ws.title = "참가자명단"
    write_sheet(ws, ["번호"] + COLUMNS + ["원본파일"],
                [[i] + r for i, r in enumerate(kept, start=1)])
    write_sheet(wb.create_sheet("중복제거"),
                ["원본파일", "원본행"] + COLUMNS + ["남긴 행"], dupes)
    add_dept_chart(wb, kept)
    wb.save(OUT)

    print(f"파일 수     : {len(files)}개")
    print(f"원본 총 행 수: {total}행 (빈 행 {blank_total}개 제외)")
    print(f"중복 수     : {len(dupes)}행")
    print(f"최종 인원   : {len(kept)}명")
    print(f"저장 위치   : {OUT}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
