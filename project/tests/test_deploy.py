"""웹 배포용 시작 파일과 읽기 전용 계정."""

import os
import tomllib

import psycopg
import pytest
import streamlit as st
from streamlit import config as streamlit_config
from streamlit.testing.v1 import AppTest

from pitstop import config, data, db, summary
from test_app import run, texts  # noqa: F401  run은 fixture다

ENTRY = config.PROJECT_ROOT / "deploy" / "streamlit_app.py"
READER_URL = "postgresql://pitstop_reader.abc@pooler.example:5432/postgres"

READABLE = [
    "meetings", "sessions", "drivers", "laps", "stints", "pit_stops", "positions", "race_control", "weather",
    "session_results", "overtakes", "starting_grid", "championship_drivers", "championship_teams", "race_summaries",
]


@pytest.fixture(autouse=True)
def no_secrets(monkeypatch):
    monkeypatch.setattr(type(st.secrets), "load_if_toml_exists", lambda self: False)


@pytest.mark.parametrize(
    "url", ["", "not a url", "postgresql://postgres.abc@pooler.example/postgres",
            "postgresql://postgres.pitstop_reader@pooler.example/postgres"]
)
def test_only_the_reader_account_is_accepted(monkeypatch, url):
    def connect():
        raise AssertionError("연결하면 안 된다")

    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(db, "connect", connect)
    app = AppTest.from_file(str(ENTRY), default_timeout=30).run()
    assert not app.exception and len(app.error) == 1 and "읽기 전용" in app.error[0].value
    assert not url or url not in app.error[0].value


def test_reader_account_opens_the_app(run, monkeypatch):  # noqa: F811
    run()
    monkeypatch.setenv("DATABASE_URL", READER_URL)
    app = AppTest.from_file(str(ENTRY), default_timeout=30).run()
    assert not app.exception and not app.error and "핵심 요약" in texts(app)


@pytest.mark.parametrize(("user", "opens"), [("pitstop_reader", True), ("postgres", False)])
def test_connection_is_read_from_secrets(run, monkeypatch, user, opens):  # noqa: F811
    run()
    for name in ("DATABASE_URL", "DATABASE_PASSWORD"):
        monkeypatch.setenv(name, "")  # 끝나면 원래 값으로 돌아간다
    monkeypatch.setattr(type(st.secrets), "load_if_toml_exists", lambda self: True)
    app = AppTest.from_file(str(ENTRY), default_timeout=30)
    app.secrets["DATABASE_URL"] = f"postgresql://{user}.abc@pooler.example:5432/postgres"
    app.secrets["DATABASE_PASSWORD"] = "fake"
    app.run()
    assert not app.exception and bool(app.error) is not opens
    assert os.environ["DATABASE_PASSWORD"] == "fake"


def test_web_settings_open_only_the_web_entry():
    root = tomllib.loads((config.PROJECT_ROOT / ".streamlit" / "config.toml").read_text("utf-8"))
    web = tomllib.loads((ENTRY.parent / ".streamlit" / "config.toml").read_text("utf-8"))
    assert root["server"]["address"] == "localhost" and root["server"]["allowedHosts"]
    assert web["server"] == {"address": "0.0.0.0", "allowedHosts": [], "maxUploadSize": 1}
    known = streamlit_config.get_config_options()
    assert all(f"server.{key}" in known for key in web["server"])


def count(conn, table):
    return conn.execute(f"select count(*) from f1.{table}").fetchone()[0]


@pytest.mark.db
def test_reader_can_load_a_race_but_not_change_anything():
    with db.connect() as conn:
        sessions = data.list_sessions(conn)
        key = int(sessions.loc[sessions["session_name"] == "Race", "session_key"].iloc[0])
        counts = {table: count(conn, table) for table in READABLE}
        conn.execute("set local role pitstop_reader")
        # 권한만 있고 정책이 없으면 오류 없이 0행이 나온다.
        assert all(counts.values()) and {table: count(conn, table) for table in READABLE} == counts
        assert len(data.list_sessions(conn)) == len(sessions)
        race = summary.load_race(conn, key)
        assert race.saved is not None and len(race.laps) and len(race.review.qualifying)
        for query in (
            "delete from f1.race_summaries",
            "update f1.laps set lap_duration = 0",
            "insert into f1.ingest_log (session_key, endpoint, row_count) values (1, 'x', 0)",
            "select * from f1.ingest_log",
            "create table f1.x (a int)",
            "create table public.x (a int)",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege), conn.transaction():
                conn.execute(query)
        conn.rollback()
