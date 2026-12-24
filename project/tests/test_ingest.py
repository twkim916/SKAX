from contextlib import nullcontext
from datetime import UTC, datetime

import pytest

from pitstop import db, ingest
from pitstop.openf1 import OpenF1Error
from pitstop.ingest import TABLES, endpoints_for, prepare, select_sessions, split_gap


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1.5, (1.5, None)),
        (0, (0.0, None)),
        ("+1 LAP", (None, 1)),
        ("+2 LAPS", (None, 2)),
        (None, (None, None)),
        ("???", (None, None)),
        ([0.1, 0.0], (None, None)),
    ],
)
def test_split_gap(value, expected):
    assert split_gap(value) == expected


def session(name, **changes):
    return {
        "session_name": name,
        "is_cancelled": False,
        "date_start": "2026-03-08T04:00:00+00:00",
        "date_end": "2026-03-08T06:00:00+00:00",
    } | changes


def test_select_sessions_drops_testing_cancelled_and_unfinished():
    sessions = [
        session("Race"),
        session("Practice 1", date_start="2026-03-06T01:00:00+00:00"),
        session("Day 1"),
        session("Race", is_cancelled=True),
        session("Race", date_end="2027-03-08T06:00:00+00:00"),
        session("Race", date_end="2026-12-22T23:00:00+00:00"),  # 끝난 지 1시간
    ]
    chosen = select_sessions(sessions, datetime(2026, 12, 23, tzinfo=UTC))
    assert [s["session_name"] for s in chosen] == ["Practice 1", "Race"]


def test_endpoints_depend_on_session_kind():
    race = endpoints_for({"session_type": "Race", "session_name": "Race"})
    sprint = endpoints_for({"session_type": "Race", "session_name": "Sprint"})
    practice = endpoints_for({"session_type": "Practice", "session_name": "Practice 1"})
    qualifying = endpoints_for({"session_type": "Qualifying", "session_name": "Sprint Qualifying"})
    assert set(race) == set(TABLES) - {"starting_grid"}
    assert set(race) - set(sprint) == {"intervals"}
    assert set(race) - set(practice) == {"intervals"} | ingest.RACE_ONLY
    assert set(qualifying) - set(practice) == {"starting_grid"}


def test_prepare_reports_missing_and_duplicate_rows():
    raw = [
        {"driver_number": 1, "lap_number": 1, "lap_duration": None},
        {"driver_number": 1, "lap_number": 2, "lap_duration": 90.0},
        {"driver_number": 1, "lap_number": 2, "lap_duration": 91.0},
    ]
    rows, note = prepare(TABLES["laps"], raw)
    assert [row["lap_duration"] for row in rows] == [None, 91.0]
    assert rows[0]["is_pit_out_lap"] is False
    assert "중복 1행" in note
    assert "lap_duration 결측 1/2" in note


def test_prepare_marks_empty_response_as_missing():
    assert prepare(TABLES["stints"], []) == ([], "결측: 데이터 없음")


def test_race_control_keeps_messages_sent_at_the_same_time():
    raw = [{"date": "t", "message": "A"}, {"date": "t", "message": "A"}]
    rows, note = prepare(TABLES["race_control"], raw)
    assert [row["seq"] for row in rows] == [0, 1]
    assert note is None


def test_results_for_race_qualifying_and_retired_driver():
    raw = [
        {"driver_number": 1, "duration": 4986.8, "gap_to_leader": 0},
        {"driver_number": 2, "duration": [75.7, None, 74], "gap_to_leader": [0.1, None, 0.0]},
        {"driver_number": 3, "duration": None, "gap_to_leader": "+1 LAP", "dnf": True},
        {"driver_number": 4, "duration": "+1 LAP", "gap_to_leader": "+1 LAP", "position": 17},
        {"driver_number": 5, "duration": [None, None, None], "position": "RT"},
    ]
    race, qualifying, retired, lapped, unplaced = prepare(TABLES["session_result"], raw)[0]
    assert race["durations_s"] == [4986.8]
    assert qualifying["durations_s"] == [75.7, None, 74.0]
    assert qualifying["gap_to_leader_s"] is None
    assert (retired["durations_s"], retired["gap_to_leader_laps"], retired["dnf"]) == (None, 1, True)
    assert (lapped["durations_s"], lapped["position"]) == (None, 17)
    assert (unplaced["durations_s"], unplaced["position"]) == (None, None)


class FakeClient:
    """세션 1의 랩은 받지 못하고 나머지는 정상으로 답한다."""

    def get(self, endpoint, **params):
        if endpoint == "sessions":
            return [
                session("Practice 1", session_key=key, session_type="Practice", meeting_key=1, circuit_short_name="X")
                for key in (1, 2, 3)
            ]
        if endpoint == "laps" and params["session_key"] == 1:
            raise OpenF1Error("down")
        return []


def test_run_continues_after_failure_and_skips_finished_sessions(monkeypatch):
    saved = []
    monkeypatch.setattr(db, "connect", lambda: nullcontext())
    monkeypatch.setattr(ingest, "save_calendar", lambda *_: None)
    monkeypatch.setattr(ingest, "find_missing", lambda *_: {1: ["laps"], 2: ["weather"]})
    monkeypatch.setattr(ingest, "save_session", lambda _, key, data: saved.append((key, list(data))) or [])
    assert ingest.run(FakeClient()) == 1
    assert saved == [(2, ["weather"])]  # 빠진 데이터만 받는다
    saved.clear()
    assert ingest.run(FakeClient(), force=True) == 1
    everything = endpoints_for({"session_type": "Practice", "session_name": "Practice 1"})
    assert saved == [(2, everything), (3, everything)]


def test_connection_error_hides_address(monkeypatch):
    monkeypatch.setattr(db.config, "load_env", lambda: None)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:hunter2@localhost:notaport/postgres")
    with pytest.raises(db.DatabaseConnectionError) as caught:
        db.connect()
    assert "hunter2" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    ("message", "hint"),
    [
        ('missing "=" after "hunter2" in connection info string', "postgresql://"),
        ('invalid percent-encoded token: "hunter2%zz"', "%25"),
        ("FATAL: (ENOTFOUND) tenant/user postgres.hunter2 not found", "사용자 이름"),
        ('FATAL: password authentication failed for user "hunter2"', "비밀번호"),
        ("failed to resolve host 'hunter2@host': getaddrinfo failed", "호스트"),
        ("something new hunter2", "특정하지 못했습니다"),
    ],
)
def test_connection_hints_never_repeat_the_original_message(message, hint):
    reason = db._safe_reason(message)
    assert hint in reason
    assert "hunter2" not in reason


def test_password_with_special_characters_is_passed_as_is(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(
        "DATABASE_URL=postgresql://user@host:5432/postgres\nDATABASE_PASSWORD='a@b/c#d %e:$f'\n",
        encoding="utf-8",
    )
    for name in ("DATABASE_URL", "DATABASE_PASSWORD"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    load = db.config.load_env
    monkeypatch.setattr(db.config, "load_env", lambda: load(env))
    seen = {}
    monkeypatch.setattr(db.psycopg, "connect", lambda url, **options: seen.update(options, url=url))
    db.connect()
    assert seen["password"] == "a@b/c#d %e:$f"
    assert seen["url"] == "postgresql://user@host:5432/postgres"
    assert seen["sslmode"] == "verify-full"


def test_placeholder_password_is_explained(monkeypatch):
    monkeypatch.setattr(db.config, "load_env", lambda: None)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:[YOUR-PASSWORD]@host/postgres")
    with pytest.raises(db.DatabaseConnectionError, match="YOUR-PASSWORD"):
        db.connect()
