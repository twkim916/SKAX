"""가짜 기록으로 화면을 실제처럼 실행한다. 브라우저는 열지 않는다."""

from contextlib import nullcontext
from dataclasses import replace

import pandas as pd
import psycopg
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from pitstop import config, data, db, labels, summary
from samples import make_race
from test_analysis import START
from test_simulate import race_session

APP = str(config.PROJECT_ROOT / "app.py")
TABS = ["한눈에 보기", "퀄리파잉", "레이스 흐름", "추월과 배틀", "피트 전략", "결과와 포인트"]


@pytest.fixture
def run(monkeypatch):
    def start(race=None):
        shown = race or make_race()
        sessions = pd.DataFrame(
            [(1, 1, "Suzuka", "Japanese Grand Prix", "Race", START), (2, 2, "New", "New Grand Prix", "Race", START)],
            columns=["session_key", "meeting_key", "circuit", "meeting_name", "session_name", "date_start"],
        )
        loads = []

        def load_race(conn, key):
            loads.append(key)
            return replace(shown, session=replace(shown.session, session_key=key))

        monkeypatch.setattr(db, "connect", lambda: nullcontext())
        monkeypatch.setattr(data, "list_sessions", lambda conn: sessions)
        monkeypatch.setattr(summary, "load_race", load_race)
        st.cache_resource.clear()
        return AppTest.from_file(APP, default_timeout=30).run(), loads

    yield start
    st.cache_resource.clear()


def texts(app):
    return "\n".join(item.value for kind in ("markdown", "caption", "text", "info") for item in app.get(kind))


def test_latest_race_opens_with_every_section(run):
    app, loads = run()
    assert not app.exception and not app.error
    assert [tab.label for tab in app.tabs] == TABS and loads == [2]
    assert app.header[0].value == "New Grand Prix (New)" and "노리스가 1위로 출발해 우승했습니다" in texts(app)
    app = app.sidebar.selectbox[0].set_value(1).run()
    assert app.header[0].value == "일본 그랑프리 (Suzuka)" and loads == [2, 1]
    app.run()
    assert loads == [2, 1]  # 읽은 레이스는 기억한다


def test_saved_summary_is_shown_as_plain_text(run):
    lines = ("노리스가 [우승](https://a.b)했다고 여기에 적었습니다.", "피아스트리는 2위로 들어왔다고 합니다.", "챔피언십 선두는 노리스로 바뀌었습니다.")
    race = make_race()
    app, _ = run(replace(race, saved=data.Summary(lines, "person", summary.fingerprint(summary.facts(race)))))
    assert "\\[우승\\](https\u200b://a.b)" in texts(app) and "사람이 계산 결과를 바탕으로 미리 쓴 요약" in texts(app)


def test_driver_choices(run):
    app, _ = run()
    app = app.selectbox(key="pit-driver").set_value(3).run()
    table = next(item.value for item in app.dataframe if "직전 → 직후" in item.value)
    assert not app.exception and set(table["드라이버"]) == {"페르스타펜"} and "번호" not in table


def test_drivers_are_picked_with_checkboxes(run):
    def picked():
        return [box.label for box in app.checkbox if box.value]

    def colours():
        return app.session_state["colours-2"]  # 처음 열리는 레이스

    app, _ = run()
    assert picked() == ["노리스", "피아스트리", "페르스타펜"] and colours() == {1: 0, 2: 1, 3: 2}
    app = next(box for box in app.checkbox if box.label == "노리스").uncheck().run()
    assert colours() == {2: 1, 3: 2}  # 남은 드라이버의 색은 그대로다
    app = next(box for box in app.checkbox if box.label == "러셀").check().run()
    app = next(box for box in app.checkbox if box.label == "해밀턴").check().run()
    assert colours() == {2: 1, 3: 2, 6: 0, 5: 3}
    assert [box.label for box in app.checkbox if box.disabled] == ["노리스", "르클레르"]
    app = app.sidebar.selectbox[0].set_value(1).run().sidebar.selectbox[0].set_value(2).run()
    assert picked() == ["피아스트리", "페르스타펜", "해밀턴", "러셀"]  # 다른 레이스를 보고 와도 기억한다
    app = next(item for item in app.button if item.label == "모두 해제").click().run()
    assert not app.exception and picked() == [] and colours() == {}


def test_wet_race_shows_why_it_is_undecided(run):
    session = race_session()
    session.stints.loc[0, "compound"] = "INTERMEDIATE"
    app, _ = run(make_race(session))
    assert not app.exception and any("판단 불가" in item.value and "젖은" in item.value for item in app.info)


def test_tyre_rule_is_shown(run):
    app, _ = run(make_race(replace(race_session(), circuit="Lusail")))
    assert not app.exception and any("27랩" in item.value for item in app.info)


def test_race_without_review_records(run):
    race = make_race(
        overtakes=pd.DataFrame(columns=["date", "overtaking_driver_number", "overtaken_driver_number", "position"]),
        grid=pd.DataFrame(columns=["driver_number", "position"]),
        qualifying=pd.DataFrame(columns=["driver_number", "position", "durations_s"]),
    )
    app, _ = run(race)
    assert not app.exception and any("퀄리파잉 기록이 없습니다" in item.value for item in app.info)


def test_race_without_results_still_opens(run):
    session = race_session()
    app, _ = run(make_race(replace(session, session_results=session.session_results.iloc[:0]), gaps=[]))
    assert not app.exception and "결승 결과 기록이 없습니다" in texts(app)


def test_settings_are_known_to_streamlit():
    import tomllib

    from streamlit import config as streamlit_config

    settings = tomllib.loads((config.PROJECT_ROOT / ".streamlit" / "config.toml").read_text("utf-8"))
    known = streamlit_config.get_config_options()
    assert all(f"{section}.{key}" in known for section, values in settings.items() for key in values)


@pytest.mark.parametrize(
    "error", [db.DatabaseConnectionError("DB에 연결하지 못했습니다"), psycopg.OperationalError("host secret-host")]
)
def test_database_failure_is_explained(run, monkeypatch, error):
    def fail():
        raise error

    run()
    monkeypatch.setattr(db, "connect", fail)
    st.cache_resource.clear()
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert not app.exception and len(app.error) == 1 and "secret-host" not in app.error[0].value


def test_quick_clicks_do_not_exceed_the_limit(run):
    app, _ = run()
    for box in app.checkbox:
        if box.label in ("르클레르", "해밀턴"):
            box.check()
    app = app.run()
    assert not app.exception and sum(box.value for box in app.checkbox) == 4


def test_unknown_driver_name_is_not_read_as_markdown(run, monkeypatch):
    monkeypatch.setattr(labels.Names, "driver", lambda self, number: f"![{number}](https://a.b)")
    app, _ = run()
    assert not app.exception and app.checkbox[0].label.startswith("!\\[")
