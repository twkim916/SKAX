"""문서(.txt, .docx, .pdf)를 읽어 핵심 문장 몇 개로 요약합니다.

인터넷이나 API 키 없이 동작하는 '추출 요약'입니다:
문장마다 자주 나오는 단어와 '결정, 마감, 담당' 같은 키워드로 점수를 매겨
상위 N문장을 원래 순서대로 보여 줍니다. 원본 파일은 읽기만 합니다.

    py -3 summarize.py                      # 기본 폴더(과제7 회의록) 요약
    py -3 summarize.py 보고서.pdf -n 5
    py -3 summarize.py 폴더 --save          # 요약_결과.txt 로도 저장
"""
import argparse
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
DEFAULT_SRC = BASE.parent / "과제7_회의록정리" / "회의록"
OUT_FILE = BASE / "output" / "요약_결과.txt"
EXTS = {".txt", ".docx", ".pdf"}

KEYWORDS = ["결정", "합의", "확정", "마감", "기한", "담당", "결론", "요청",
            "증가", "감소", "결과", "목표", "필요", "개선", "%"]
# 점수 계산에서 빼는 흔한 말
STOPWORDS = {"있다", "있습니다", "한다", "합니다", "했다", "하였다", "그리고", "이번",
             "대한", "위해", "통해", "것으로", "가상", "실습용", "자료입니다", "관계없습니다"}
MIN_LEN = 12  # 이보다 짧은 줄(제목, '참석: 12명' 등)은 요약 후보에서 뺌


def read_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".txt":
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "cp949"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                pass
        return raw.decode("utf-8", "ignore")
    if ext == ".docx":
        import docx
        d = docx.Document(path)
        lines = [p.text for p in d.paragraphs]
        for t in d.tables:
            for row in t.rows[1:]:  # 첫 행은 머리글이라 뺌
                lines.append(" ".join(c.text for c in row.cells))
        return "\n".join(lines)
    if ext == ".pdf":
        from pypdf import PdfReader
        return "\n".join(p.extract_text() or "" for p in PdfReader(path).pages)
    raise ValueError(f"지원하지 않는 형식: {ext}")


def split_sentences(text: str):
    sentences = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # 문장 끝(. ! ? 다.) 뒤에서 나누되, 숫자 사이 소수점은 나누지 않음
        for s in re.split(r"(?<=[.!?。])(?<!\d\.)\s+", line):
            s = s.strip()
            if len(s) >= MIN_LEN and not s.startswith("※"):
                sentences.append(s)
    return sentences


def words(s: str):
    # 한글 2글자 이상 단어, 끝의 흔한 조사는 떼어 냄
    out = []
    for w in re.findall(r"[가-힣A-Za-z]{2,}", s):
        w = re.sub(r"(은|는|이|가|을|를|의|에|에서|으로|로|과|와|도)$", "", w)
        if len(w) >= 2 and w not in STOPWORDS:
            out.append(w)
    return out


def summarize(text: str, n: int):
    sentences = list(dict.fromkeys(split_sentences(text)))  # 같은 문장 중복 제거
    if len(sentences) <= n:
        return sentences
    freq = Counter(w for s in sentences for w in words(s))
    top = max(freq.values()) if freq else 1

    def score(s):
        ws = words(s)
        base = sum(freq[w] / top for w in ws) / (len(ws) ** 0.5 or 1)
        bonus = sum(0.5 for k in KEYWORDS if k in s)
        return base + bonus

    best = sorted(range(len(sentences)), key=lambda i: -score(sentences[i]))[:n]
    return [sentences[i] for i in sorted(best)]


def collect(inputs):
    files = []
    for p in inputs:
        p = Path(p).resolve()
        if p.is_dir():
            files += sorted((f for f in p.iterdir()
                             if f.suffix.lower() in EXTS and not f.name.startswith("~$")),
                            key=lambda f: f.name.lower())
        elif p.is_file():
            files.append(p)
        else:
            print(f"(없는 경로라 건너뜀) {p}")
    return files


def main():
    parser = argparse.ArgumentParser(description="문서 핵심 문장 요약 (txt/docx/pdf)")
    parser.add_argument("inputs", nargs="*", help="파일 또는 폴더 (기본: 과제7 회의록 폴더)")
    parser.add_argument("-n", "--sentences", type=int, default=3, help="문서당 요약 문장 수")
    parser.add_argument("--save", action="store_true", help="output/요약_결과.txt 에도 저장")
    args = parser.parse_args()

    files = collect(args.inputs or [DEFAULT_SRC])
    if not files:
        sys.exit("요약할 문서가 없습니다.")

    report, done, failed = [], 0, 0
    for f in files:
        try:
            text = read_text(f)
        except Exception as e:
            failed += 1
            print(f"\n■ {f.name}\n  (읽지 못함: {e})")
            continue
        summary = summarize(text, max(1, args.sentences))
        done += 1
        block = [f"■ {f.name}  ({len(text):,}자)"]
        block += [f"  - {s}" for s in summary] or ["  (요약할 문장이 없음)"]
        print("\n" + "\n".join(block))
        report.append("\n".join(block))

    print(f"\n요약 {done}개, 실패 {failed}개")
    if args.save and report:
        OUT_FILE.parent.mkdir(exist_ok=True)
        with OUT_FILE.open("a", encoding="utf-8") as fh:
            fh.write(f"# {datetime.now():%Y-%m-%d %H:%M:%S} 요약\n\n")
            fh.write("\n\n".join(report) + "\n\n")
        print(f"저장(이어쓰기): {OUT_FILE}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
