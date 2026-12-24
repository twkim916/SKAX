"""리포트 완료 알림 -> Discord 웹훅

사용법:
    py notify.py              # 이번 주 공지 건수를 세서 전송
    py notify.py --dry-run    # 보내지 않고 메시지만 출력

웹훅 주소는 같은 폴더의 .env 파일 DISCORD_WEBHOOK_URL 에서 읽습니다.
표준 라이브러리만 사용합니다.
"""
import argparse
import json
import os
import sys
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from report import CSV_FILE, load

HERE = Path(__file__).resolve().parent


def read_env(path):
    env = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def count_this_week(rows, base):
    # report.py 의 build() 와 같은 기준: 기준일이 속한 주 월~일
    mon = base - timedelta(days=base.weekday())
    sun = mon + timedelta(days=6)
    return sum(1 for r in rows if mon <= r["_date"] <= sun)


def send(url, content):
    data = json.dumps({"content": content}).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json",
                 # 기본 Python-urllib UA 는 Discord 에서 차단될 수 있음
                 "User-Agent": "weekly-report-notifier/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="전송하지 않고 출력만")
    args = ap.parse_args()

    n = count_this_week(load(HERE / CSV_FILE), date.today())
    msg = f"주간 리포트 완료, 새 공지 {n}건"

    if args.dry_run:
        print(f"[dry-run] {msg}")
        return

    url = os.environ.get("DISCORD_WEBHOOK_URL") or read_env(HERE / ".env").get("DISCORD_WEBHOOK_URL")
    if not url:
        sys.exit("DISCORD_WEBHOOK_URL 이 .env 에 없습니다.")

    status = send(url, msg)
    print(f"Discord 전송 완료 (HTTP {status}): {msg}")


if __name__ == "__main__":
    main()
