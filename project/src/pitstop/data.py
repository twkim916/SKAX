"""DB에 저장된 세션을 분석용 표로 읽는다."""

from dataclasses import dataclass
from typing import NamedTuple

import pandas as pd
import psycopg
from psycopg import sql

# 테이블마다 읽을 열과 정렬 기준
_TABLES = {
    "laps": (
        ("driver_number", "lap_number", "date_start", "lap_duration", "is_pit_out_lap"),
        ("driver_number", "lap_number"),
    ),
    "stints": (
        ("driver_number", "stint_number", "lap_start", "lap_end", "compound", "tyre_age_at_start"),
        ("driver_number", "stint_number"),
    ),
    "pit_stops": (
        ("driver_number", "lap_number", "lane_duration"), ("driver_number", "lap_number"),
    ),
    "race_control": (("seq", "date", "message"), ("seq",)),
    "weather": (("date", "rainfall"), ("date",)),
    "session_results": (
        ("driver_number", "position", "number_of_laps", "dnf", "dns", "dsq", "durations_s"),
        ("position", "driver_number"),
    ),
}


@dataclass(frozen=True)
class SessionData:
    session_key: int
    circuit: str
    name: str
    laps: pd.DataFrame
    stints: pd.DataFrame
    pit_stops: pd.DataFrame
    race_control: pd.DataFrame
    weather: pd.DataFrame
    session_results: pd.DataFrame


def load_sessions(conn: psycopg.Connection, session_keys: list[int]) -> dict[int, SessionData]:
    """여러 세션을 테이블당 한 번의 조회로 읽는다."""
    found = conn.execute(
        """
        select s.session_key, m.circuit_short_name, s.session_name
        from f1.sessions s join f1.meetings m using (meeting_key) where s.session_key = any(%s)
        """,
        (session_keys,),
    ).fetchall()
    missing = set(session_keys) - {key for key, *_ in found}
    if missing:
        raise ValueError(f"저장되지 않은 세션입니다: {sorted(missing)}")
    frames: dict[int, dict[str, pd.DataFrame]] = {key: {} for key in session_keys}
    for name, (columns, order) in _TABLES.items():
        query = sql.SQL("select {} from {} where session_key = any(%s) order by {}").format(
            sql.SQL(", ").join(map(sql.Identifier, ("session_key", *columns))),
            sql.Identifier("f1", name),
            sql.SQL(", ").join(map(sql.Identifier, ("session_key", *order))),
        )
        rows: dict[int, list[tuple]] = {key: [] for key in session_keys}
        for key, *values in conn.execute(query, (session_keys,)):
            rows[key].append(values)
        for key, values in rows.items():
            frames[key][name] = pd.DataFrame(values, columns=list(columns))
    return {key: SessionData(key, circuit, name, **frames[key]) for key, circuit, name in found}


def load_session(conn: psycopg.Connection, session_key: int) -> SessionData:
    return load_sessions(conn, [session_key])[session_key]


@dataclass(frozen=True)
class RaceDetails:
    """이름, 순위, 심판 기록처럼 화면에 보여주는 기록. 전략 계산에는 쓰지 않는다."""

    drivers: pd.DataFrame
    positions: pd.DataFrame
    results: pd.DataFrame
    race_control: pd.DataFrame
    pit_stops: pd.DataFrame


_DETAILS = {
    "drivers": "select driver_number, name_acronym, full_name, team_name from f1.drivers"
    " where session_key = %s order by driver_number",
    "positions": "select driver_number, date, position from f1.positions"
    " where session_key = %s order by date, driver_number",
    "results": "select driver_number, position, number_of_laps, dnf, dns, dsq, gap_to_leader_s,"
    " gap_to_leader_laps from f1.session_results where session_key = %s order by position, driver_number",
    "race_control": "select seq, date, lap_number, category, flag, message from f1.race_control"
    " where session_key = %s order by seq",
    "pit_stops": "select driver_number, lap_number, lane_duration, stop_duration from f1.pit_stops"
    " where session_key = %s order by driver_number, lap_number",
}


def _frame(cursor: psycopg.Cursor) -> pd.DataFrame:
    return pd.DataFrame(cursor.fetchall(), columns=[column.name for column in cursor.description])


def load_details(conn: psycopg.Connection, session_key: int) -> RaceDetails:
    return RaceDetails(
        **{name: _frame(conn.execute(query, (session_key,))) for name, query in _DETAILS.items()}
    )


@dataclass(frozen=True)
class ReviewRecords:
    """그랑프리 리뷰에만 쓰는 기록. grid와 qualifying은 같은 그랑프리의 퀄리파잉에서 읽는다."""

    overtakes: pd.DataFrame
    grid: pd.DataFrame
    qualifying: pd.DataFrame
    points: pd.DataFrame
    championship_drivers: pd.DataFrame
    championship_teams: pd.DataFrame
    weather: pd.DataFrame


_QUALIFYING = (
    "(select q.session_key from f1.sessions q join f1.sessions r using (meeting_key)"
    " where r.session_key = %s and q.session_name = 'Qualifying')"
)
_REVIEW = {
    "overtakes": "select date, overtaking_driver_number, overtaken_driver_number, position"
    " from f1.overtakes where session_key = %s order by date, position",
    "grid": f"select driver_number, position from f1.starting_grid where session_key = {_QUALIFYING}"
    " order by position",
    "qualifying": "select driver_number, position, durations_s from f1.session_results"
    f" where session_key = {_QUALIFYING} order by position, driver_number",
    "points": "select driver_number, points from f1.session_results where session_key = %s",
    "championship_drivers": "select driver_number, position_start, position_current, points_start,"
    " points_current from f1.championship_drivers where session_key = %s order by position_current",
    "championship_teams": "select team_name, position_start, position_current, points_start,"
    " points_current from f1.championship_teams where session_key = %s order by position_current",
    "weather": "select date, air_temperature, track_temperature, rainfall from f1.weather"
    " where session_key = %s order by date",
}


def load_review(conn: psycopg.Connection, session_key: int) -> ReviewRecords:
    return ReviewRecords(
        **{name: _frame(conn.execute(query, (session_key,))) for name, query in _REVIEW.items()}
    )


def list_drivers(conn: psycopg.Connection) -> pd.DataFrame:
    """시즌에 한 번이라도 결승에 나온 드라이버. 이름과 팀은 가장 최근 레이스 기준이다."""
    return _frame(
        conn.execute(
            """
            select distinct on (d.driver_number) d.driver_number, d.name_acronym, d.full_name, d.team_name
            from f1.drivers d join f1.sessions s using (session_key)
            where s.session_name = 'Race' order by d.driver_number, s.date_start desc
            """
        )
    )


def list_sessions(conn: psycopg.Connection) -> pd.DataFrame:
    cursor = conn.execute(
        """
        select s.session_key, s.meeting_key, m.circuit_short_name as circuit, m.meeting_name,
               s.session_name, s.date_start
        from f1.sessions s join f1.meetings m using (meeting_key) order by s.date_start
        """
    )
    return pd.DataFrame(cursor.fetchall(), columns=[column.name for column in cursor.description])


class Summary(NamedTuple):
    lines: tuple[str, ...]
    author: str  # claude, person
    facts_hash: str  # 요약을 쓸 때 본 자료의 지문


def load_summary(conn: psycopg.Connection, session_key: int) -> Summary | None:
    """미리 만들어 둔 핵심 요약. 없으면 None이다."""
    row = conn.execute(
        "select lines, author, facts_hash from f1.race_summaries where session_key = %s", (session_key,)
    ).fetchone()
    return Summary(tuple(row[0]), row[1], row[2]) if row else None


def find_race(sessions: pd.DataFrame, text: str) -> pd.Series:
    """서킷 이름이나 그랑프리 이름의 일부로 결승 하나를 찾는다."""
    races = sessions[sessions["session_name"] == "Race"]
    wanted = text.strip().casefold()
    names = races["circuit"].str.casefold() + "\n" + races["meeting_name"].str.casefold()
    exact = races[races["circuit"].str.casefold() == wanted]
    found = exact if len(exact) == 1 else races[names.str.contains(wanted, regex=False)]
    if not wanted or len(found) != 1:
        options = ", ".join((found if len(found) and wanted else races)["circuit"])
        raise ValueError(f"레이스를 하나로 정할 수 없습니다. 다음 중에서 고르세요: {options}")
    return found.iloc[0]
