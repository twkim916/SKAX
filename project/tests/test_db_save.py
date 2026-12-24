"""실제 DB에서 저장 동작을 확인한다. 모든 변경은 되돌린다."""

from contextlib import nullcontext

import psycopg
import pytest

from pitstop import data, db, summary
from pitstop.ingest import IncompleteDataError, find_missing, print_status, save_calendar, save_session

pytestmark = pytest.mark.db
KEY = -1
TIMES = {"date_start": "2026-01-01T00:00:00+00:00", "date_end": "2026-01-01T02:00:00+00:00"}
SESSION = {
    "session_key": KEY, "meeting_key": KEY, "session_type": "Practice",
    "session_name": "Practice 1", "is_cancelled": False,
} | TIMES
MEETING = {
    "meeting_key": KEY, "year": 2026, "meeting_name": "t", "location": "t",
    "country_name": "t", "circuit_key": 1, "circuit_short_name": "t", "is_cancelled": False,
} | TIMES
DRIVERS = [{"driver_number": 1}]
RESULTS = [{"driver_number": 1, "duration": [75.7, None, 74], "gap_to_leader": [0.1, None, 0]}]


def laps(*durations):
    return [
        {"driver_number": 1, "lap_number": number, "lap_duration": duration}
        for number, duration in enumerate(durations, 1)
    ]


@pytest.fixture
def conn():
    with db.connect() as connection, connection.transaction(force_rollback=True):
        save_calendar(connection, [MEETING], [SESSION])
        yield connection


def stored(conn):
    query = "select lap_duration from f1.laps where session_key = %s order by lap_number"
    return [value for (value,) in conn.execute(query, (KEY,)).fetchall()]


def test_saving_again_replaces_rows(conn):
    save_calendar(conn, [MEETING], [SESSION])
    save_session(conn, KEY, {"drivers": DRIVERS, "laps": laps(90.0, None)})
    save_session(conn, KEY, {"drivers": DRIVERS, "laps": laps(91.5, None)})
    assert stored(conn) == [91.5, None]
    count = conn.execute(
        "select row_count, note from f1.ingest_log where session_key = %s and endpoint = 'laps'", (KEY,)
    ).fetchall()
    assert count == [(2, "lap_duration 결측 1/2")]


@pytest.mark.parametrize(
    ("bad", "error"),
    [([], IncompleteDataError), ([{"driver_number": 1, "lap_number": None}], Exception)],
)
def test_failed_save_keeps_previous_rows(conn, bad, error):
    save_session(conn, KEY, {"drivers": DRIVERS, "laps": laps(90.0)})
    with pytest.raises(error):
        save_session(conn, KEY, {"drivers": DRIVERS, "laps": bad})
    assert stored(conn) == [90.0]


def test_array_results_and_completion_check(conn):
    save_session(conn, KEY, {"drivers": DRIVERS, "laps": laps(90.0), "session_result": RESULTS})
    durations = conn.execute(
        "select durations_s from f1.session_results where session_key = %s", (KEY,)
    ).fetchone()[0]
    assert durations == [75.7, None, 74.0]
    assert find_missing(conn, [SESSION]) == {KEY: ["stints", "race_control", "weather"]}
    save_session(conn, KEY, {"stints": [], "race_control": [], "weather": []})
    assert find_missing(conn, [SESSION]) == {}
    assert stored(conn) == [90.0]  # 빠진 것만 저장해도 기존 행은 남는다


def test_status_names_sessions_without_data(conn, monkeypatch, capsys):
    save_session(conn, KEY, {"drivers": DRIVERS, "laps": laps(90.0), "stints": []})
    monkeypatch.setattr(db, "connect", lambda: nullcontext(conn))
    print_status()
    assert "데이터 없음: t Practice 1 (-1) stints" in capsys.readouterr().out


def test_review_tables_can_be_saved(conn):
    standing = {"position_start": 2, "position_current": 1, "points_start": 0.0, "points_current": 25.0}
    pass_ = {"overtaking_driver_number": 1, "overtaken_driver_number": 2, "position": 1}
    save_session(conn, KEY, {
        "overtakes": [pass_ | {"date": "2026-01-01T00:10:00+00:00"}],
        "starting_grid": [{"driver_number": 1, "position": 1, "lap_duration": None}],
        "championship_drivers": [standing | {"driver_number": 1}],
        "championship_teams": [standing | {"team_name": "t"}],
    })
    log = conn.execute("select row_count, note from f1.ingest_log where session_key = %s", (KEY,)).fetchall()
    assert log == [(1, None)] * 4


def test_summary_is_replaced_and_must_have_three_lines(conn, monkeypatch):
    monkeypatch.setattr(conn, "commit", lambda: None)  # 시험 내용이 남지 않게 한다
    assert data.load_summary(conn, KEY) is None
    summary.save(conn, KEY, ["가", "나", "다"], "claude", {"랩": 1})
    summary.save(conn, KEY, ["라", "마", "바"], "person", {"랩": 2})
    assert data.load_summary(conn, KEY) == (("라", "마", "바"), "person", summary.fingerprint({"랩": 2}))
    with pytest.raises(psycopg.errors.CheckViolation), conn.transaction():
        summary.save(conn, KEY, ["가"], "claude", {})
