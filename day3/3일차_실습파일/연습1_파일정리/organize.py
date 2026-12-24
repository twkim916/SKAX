"""다운로드 폴더를 확장자별 하위 폴더로 정리합니다.

기본은 미리보기(dry-run)로, 어디로 옮길지 목록만 보여 줍니다.
실제로 옮기려면 --apply 를 붙이세요.

- 덮어쓰기 금지: 같은 이름이 있으면 '이름 (1).확장자'로 바꿔 옮기고,
  옮기는 순간에도 대상이 이미 있으면 옮기지 않고 건너뜁니다.
- 로그: --apply 로 실제로 옮길 때마다 organize.py 옆의 log.txt 에 변경사항을
  이어서 기록합니다. (미리보기는 아무것도 바꾸지 않으므로 기록하지 않습니다.)
- 다운로드 중인 파일(.crdownload, .part, .tmp)과 하위 폴더는 건드리지 않습니다.

    py -3 organize.py                          # sample_downloads 미리보기
    py -3 organize.py "sample_downloads(1)"    # 다른 폴더 미리보기
    py -3 organize.py "sample_downloads(1)" --apply
"""
import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

RULES = {
    "Images": {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".heic"},
    "Documents": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
                  ".hwp", ".txt", ".md", ".csv"},
    "Archives": {".zip", ".7z", ".rar", ".tar", ".gz"},
    "Installers": {".exe", ".msi", ".dmg"},
}
OTHERS = "Others"
SKIP_EXTS = {".crdownload", ".part", ".tmp"}  # 아직 다운로드 중인 파일
LOG_FILE = Path(__file__).resolve().parent / "log.txt"


def category_for(path: Path) -> str:
    ext = path.suffix.lower()
    for category, exts in RULES.items():
        if ext in exts:
            return category
    return OTHERS


def unique_target(target: Path, taken: set) -> Path:
    """같은 이름이 있으면 '이름 (1).확장자' 식으로 바꿉니다."""
    candidate = target
    n = 1
    while candidate.exists() or candidate in taken:
        candidate = target.with_name(f"{target.stem} ({n}){target.suffix}")
        n += 1
    return candidate


def plan_moves(folder: Path):
    taken = set()
    moves, skipped = [], []
    for item in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if not item.is_file():
            skipped.append((item, "폴더"))
            continue
        if item.suffix.lower() in SKIP_EXTS:
            skipped.append((item, "다운로드 중인 파일"))
            continue
        target = unique_target(folder / category_for(item) / item.name, taken)
        taken.add(target)
        moves.append((item, target))
    return moves, skipped


def main():
    parser = argparse.ArgumentParser(description="다운로드 폴더를 확장자별로 정리")
    parser.add_argument("folder", nargs="?", default="sample_downloads")
    parser.add_argument("--apply", action="store_true", help="실제로 파일을 옮김")
    args = parser.parse_args()

    folder = Path(args.folder).resolve()
    if not folder.is_dir():
        sys.exit(f"폴더가 없습니다: {folder}")

    moves, skipped = plan_moves(folder)
    started = datetime.now()
    mode = "APPLY" if args.apply else "PREVIEW"
    log_lines = [f"# {started:%Y-%m-%d %H:%M:%S} {mode} {folder}"]

    print(f"{'[실제 이동]' if args.apply else '[미리보기 - 옮기지 않음]'} {folder}\n")
    width = max([len(src.name) for src, _ in moves] + [1])
    counts = {"moved": 0, "renamed": 0, "failed": 0}
    for src, dst in moves:
        rel = dst.relative_to(folder)
        renamed = dst.name != src.name
        note = "  (이름 겹침 → 새 이름)" if renamed else ""
        status = "PLAN"
        if args.apply:
            try:
                dst.parent.mkdir(exist_ok=True)
                if dst.exists():  # 덮어쓰기 금지: 마지막 순간에도 다시 확인
                    raise FileExistsError("대상 파일이 이미 있음")
                shutil.move(str(src), str(dst))
                status = "MOVED"
                counts["moved"] += 1
                counts["renamed"] += renamed
            except OSError as e:
                status = "FAILED"
                note = f"  (실패: {e})"
                counts["failed"] += 1
        print(f"  {src.name:<{width}}  ->  {rel}{note}")
        log_lines.append(f"{status}\t{src.name}\t{rel}")

    for item, reason in skipped:
        print(f"  {item.name:<{width}}  --  건너뜀 ({reason})")
        log_lines.append(f"SKIPPED\t{item.name}\t{reason}")

    if args.apply:
        summary = (f"이동 {counts['moved']}개 (이름 바꿔 옮김 {counts['renamed']}개), "
                   f"실패 {counts['failed']}개, 건너뜀 {len(skipped)}개")
    else:
        summary = f"옮길 파일 {len(moves)}개, 건너뜀 {len(skipped)}개 (옮기려면 --apply)"
    log_lines.append(f"# {summary}")

    print(f"\n{summary}")
    if args.apply:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write("\n".join(log_lines) + "\n\n")
        print(f"로그: {LOG_FILE}")
    if counts["failed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
