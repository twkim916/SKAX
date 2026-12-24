"""웹 배포용 시작 파일. 접속 정보를 Streamlit Secrets에서 읽고 app.py를 실행한다.

이 PC에서는 쓰지 않는다. 화면은 uv run streamlit run app.py로 연다.
"""

import os
import runpy
import sys
from pathlib import Path

import psycopg
import streamlit as st

READER = "pitstop_reader"
ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app.py"

# 웹에서 pitstop 패키지가 설치되지 않아도 찾을 수 있게 한다.
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def uses_reader(url: str) -> bool:
    """읽기 전용 계정의 주소인지 확인한다. Session pooler의 사용자 이름은 계정.프로젝트ID다."""
    try:
        user = psycopg.conninfo.conninfo_to_dict(url).get("user") or ""
    except psycopg.Error:
        return False
    return str(user).split(".")[0] == READER


if st.secrets.load_if_toml_exists():
    for name in ("DATABASE_URL", "DATABASE_PASSWORD"):
        if name in st.secrets:
            os.environ[name] = str(st.secrets[name])

if uses_reader(os.environ.get("DATABASE_URL", "")):
    runpy.run_path(str(APP), run_name="__main__")
else:
    # 데이터를 고칠 수 있는 계정이 웹에 올라가는 실수를 막는다.
    st.error(f"Secrets의 DATABASE_URL에 읽기 전용 계정({READER})의 접속 주소를 넣으세요.")
