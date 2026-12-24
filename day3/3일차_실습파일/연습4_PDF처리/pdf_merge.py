"""폴더(또는 여러 파일)의 PDF를 파일 이름순으로 하나로 합칩니다.

기본은 미리보기로, 합칠 순서와 쪽수만 보여 줍니다. 저장하려면 --apply.

- 원본 PDF는 바꾸지 않고, 결과는 output/ 폴더에 새 파일로 만듭니다.
- 같은 이름이 있으면 '이름 (1).pdf'로 저장합니다 (덮어쓰기 금지).
- 암호가 걸렸거나 읽을 수 없는 PDF는 건너뛰고 이유를 알려 줍니다.

    py -3 pdf_merge.py                         # 기본 폴더(학과 안내) 미리보기
    py -3 pdf_merge.py "폴더경로" --apply
    py -3 pdf_merge.py a.pdf b.pdf -o 합본.pdf --apply
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

from pypdf import PdfReader, PdfWriter

BASE = Path(__file__).resolve().parent
DEFAULT_SRC = BASE.parent.parent / "3일차_실습파일" / "연습4_PDF처리" / "학과 안내"
OUT_DIR = BASE / "output"


def collect(inputs):
    files = []
    for p in inputs:
        p = Path(p).resolve()
        if p.is_dir():
            files += sorted((f for f in p.iterdir() if f.suffix.lower() == ".pdf"),
                            key=lambda f: f.name.lower())
        elif p.is_file() and p.suffix.lower() == ".pdf":
            files.append(p)
        else:
            print(f"  (건너뜀: PDF 파일이나 폴더가 아님) {p}")
    return files


def open_pdf(path):
    """(reader, None) 또는 (None, 건너뛴 이유)."""
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            return None, "암호가 걸린 PDF"
        len(reader.pages)
        return reader, None
    except Exception as e:  # 깨진 PDF는 여러 종류의 예외를 냄
        return None, f"읽을 수 없음: {e}"


def unique_path(path):
    candidate, n = path, 1
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def main():
    parser = argparse.ArgumentParser(description="PDF 여러 개를 이름순으로 병합")
    parser.add_argument("inputs", nargs="*", help="PDF 폴더 또는 파일들 (기본: 학과 안내 폴더)")
    parser.add_argument("-o", "--output", help="결과 파일 이름 (기본: 병합_날짜.pdf)")
    parser.add_argument("--apply", action="store_true", help="실제로 병합 파일을 저장")
    args = parser.parse_args()

    files = collect(args.inputs or [DEFAULT_SRC])
    if not files:
        sys.exit("합칠 PDF가 없습니다.")

    print(f"{'[병합 저장]' if args.apply else '[미리보기 - 저장하지 않음]'}\n")
    readers, skipped, total = [], 0, 0
    width = max(len(f.name) for f in files)
    for i, f in enumerate(files, 1):
        reader, reason = open_pdf(f)
        if reader is None:
            skipped += 1
            print(f"  --  {f.name:<{width}}  건너뜀 ({reason})")
            continue
        n = len(reader.pages)
        total += n
        readers.append(reader)
        print(f"  {len(readers):>2}. {f.name:<{width}}  {n}쪽")

    print(f"\n합칠 파일 {len(readers)}개, 합계 {total}쪽, 건너뜀 {skipped}개")
    if not readers:
        sys.exit("합칠 수 있는 PDF가 없습니다.")
    if not args.apply:
        print("(저장하려면 --apply)")
        return

    name = args.output or f"병합_{datetime.now():%Y%m%d}.pdf"
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    OUT_DIR.mkdir(exist_ok=True)
    out = unique_path(OUT_DIR / name)

    writer = PdfWriter()
    for reader in readers:
        for page in reader.pages:
            writer.add_page(page)
    with out.open("wb") as fh:
        writer.write(fh)

    result_pages = len(PdfReader(out).pages)
    ok = "일치" if result_pages == total else "불일치!"
    print(f"저장: {out}")
    print(f"검증: 원본 합계 {total}쪽 / 결과 {result_pages}쪽 ({ok})")
    if result_pages != total:
        sys.exit(1)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
