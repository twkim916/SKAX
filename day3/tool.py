"""업무 자동화 도구: 3일차에 만든 스크립트를 번호만 골라 실행합니다.

각 기능은 원래 스크립트를 그대로 실행합니다(코드를 복사하지 않음).
파일을 옮기거나 만드는 기능은 '미리보기 -> 확인(y) -> 실제 실행' 순서로 동작합니다.

    py -3 tool.py
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DAY3 = HERE
PRACTICE = DAY3 / "3일차_실습파일"

MERGE = PRACTICE / "연습2_신청서취합" / "merge.py"
MAKE_DOCS = PRACTICE / "연습3_문서생성" / "make_docs.py"
ORGANIZE = PRACTICE / "연습1_파일정리" / "organize.py"
RENAME = PRACTICE / "연습1_파일정리" / "rename_photos.py"
PDF_MERGE = PRACTICE / "연습4_PDF처리" / "pdf_merge.py"
SUMMARIZE = PRACTICE / "연습4_PDF처리" / "summarize.py"
MINUTES = DAY3 / "3일차_추가실습파일" / "과제7_회의록정리" / "회의록"  # 6번 기본 폴더


# ---------- 공통 도우미 ----------

def ask(prompt, default=""):
    """입력을 받습니다. 엔터만 치면 default."""
    answer = input(prompt).strip()
    return answer or default


def confirm(prompt):
    """y/yes 일 때만 True (기본은 '아니요')."""
    return ask(f"{prompt} (y/N) > ").lower() in ("y", "yes")


def run(script: Path, *args) -> bool:
    """스크립트를 그 스크립트의 폴더에서 실행합니다. 성공하면 True."""
    if not script.is_file():
        print(f"스크립트를 찾을 수 없습니다: {script}")
        return False
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    print(f"\n--- {script.name} {' '.join(args)}".rstrip(), flush=True)
    code = subprocess.run([sys.executable, str(script), *args],
                          cwd=script.parent, env=env).returncode
    if code != 0:
        print(f"\n[실패] {script.name} 종료 코드 {code}")
        return False
    return True


def preview_then_apply(script: Path, *args):
    """미리보기를 보여 주고, 확인받으면 --apply 로 다시 실행합니다."""
    if not run(script, *args):
        return
    if confirm("\n위 내용대로 실제로 적용할까요?"):
        run(script, *args, "--apply")
    else:
        print("적용하지 않았습니다. 아무것도 바뀌지 않았습니다.")


def folder_arg(default_label):
    """폴더 경로를 묻습니다. 엔터면 스크립트 기본값(빈 목록)."""
    path = ask(f"대상 폴더 (엔터 = {default_label}) > ").strip('"')
    return [path] if path else []


# ---------- 메뉴 기능 ----------

def merge():
    out = MERGE.parent / "참가자명단.xlsx"
    print(f"신청서/ 폴더의 엑셀을 합쳐 {out.name} 를 새로 만듭니다.")
    if out.exists():
        print(f"주의: 기존 {out.name} 를 덮어씁니다.")
    if confirm("진행할까요?"):
        run(MERGE)
    else:
        print("취소했습니다.")


def make_docs():
    print("참가자명단_백업.xlsx 로 수료증(docx)을 output/수료증/ 에 만듭니다.")
    print("주의: 같은 이름의 수료증 파일은 덮어씁니다.")
    if confirm("먼저 3명만 만들어 확인할까요?"):
        if not run(MAKE_DOCS, "--limit", "3"):
            return
        if not confirm("\n전체 인원으로 생성할까요?"):
            print("3명만 만들고 멈췄습니다.")
            return
    elif not confirm("전체 인원으로 바로 생성할까요?"):
        print("취소했습니다.")
        return
    run(MAKE_DOCS)


def organize():
    # organize.py 의 기본값(sample_downloads)은 실습 폴더에 없어서 실제 있는 폴더를 넘김
    preview_then_apply(ORGANIZE, *(folder_arg("sample_downloads(1)") or ["sample_downloads(1)"]))


def rename_photos():
    preview_then_apply(RENAME, *folder_arg("사진"))


def pdf_merge():
    args = folder_arg("연습4 '학과 안내' 폴더")
    name = ask("결과 파일 이름 (엔터 = 병합_날짜.pdf) > ")
    if name:
        args += ["-o", name]
    preview_then_apply(PDF_MERGE, *args)


def summarize():
    target = ask("요약할 파일이나 폴더 (엔터 = 과제7 회의록 폴더) > ").strip('"')
    n = ask("문서당 문장 수 (엔터 = 3) > ", "3")
    if not n.isdigit() or int(n) < 1:
        print("문장 수는 1 이상의 숫자여야 해서 3으로 합니다.")
        n = "3"
    args = [target or str(MINUTES), "-n", n]
    if not run(SUMMARIZE, *args):
        return
    if confirm("\n이 요약을 output/요약_결과.txt 에 저장할까요?"):
        run(SUMMARIZE, *args, "--save")


MENU = {
    "1": ("신청서 취합", merge),
    "2": ("수료증 일괄 생성", make_docs),
    "3": ("다운로드 폴더 정리", organize),
    "4": ("사진 이름 바꾸기", rename_photos),
    "5": ("PDF 병합", pdf_merge),
    "6": ("문서 요약", summarize),
}


def main():
    while True:
        print("\n업무 자동화 도구")
        for key, (name, _) in MENU.items():
            print(f"{key}. {name}")
        print("0. 종료")
        try:
            choice = input("번호를 고르세요 > ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n종료합니다.")
            break
        if choice == "0":
            print("종료합니다.")
            break
        if not choice:
            print("번호를 입력해 주세요.")
            continue
        if choice not in MENU:
            print(f"없는 번호입니다: {choice}")
            continue
        try:
            MENU[choice][1]()
        except (EOFError, KeyboardInterrupt):
            print("\n이 기능을 취소하고 메뉴로 돌아갑니다.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
