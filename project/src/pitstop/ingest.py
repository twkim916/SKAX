"""OpenF1의 2026 시즌 데이터를 Supabase에 저장한다.

uv run python -m pitstop.ingest               아직 저장하지 않은 데이터만 수집
uv run python -m pitstop.ingest --session N   한 세션만 수집
uv run python -m pitstop.ingest --force       이미 저장한 세션도 다시 수집
uv run python -m pitstop.ingest --status      저장된 내용 확인
"""

import argparse
import re
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from pitstop import config, db
from pitstop.openf1 import OpenF1Client, OpenF1Error, Row

YEAR = 2026
SESSION_NAMES = {
    "Practice 1",
    "Practice 2",
    "Practice 3",
    "Qualifying",
    "Sprint Qualifying",
    "Sprint",
    "Race",
}
# 이 데이터가 비면 아직 올라오지 않은 것으로 보고 저장하지 않는다.
ESSENTIAL = {"drivers", "laps"}
SETTLE_TIME = timedelta(hours=6)  # 세션이 끝난 뒤 데이터가 모두 올라올 때까지의 여유
LAPS_DOWN = re.compile(r"\+?(\d+) LAPS?")


class IncompleteDataError(RuntimeError):
    """받은 데이터가 덜 채워져 저장하면 안 될 때 발생한다."""


@dataclass(frozen=True)
class Table:
    """OpenF1 엔드포인트 하나를 DB 테이블 하나로 옮기는 규칙."""

    name: str
    columns: tuple[str, ...]
    key: tuple[str, ...]
    convert: Callable[[int, Row], Row] = lambda index, row: row
    required: tuple[str, ...] = ()  # 비어 있으면 결측으로 기록할 열


def split_gap(value: Any) -> tuple[float | None, int | None]:
    """차이를 (초, 랩)으로 나눈다. '+1 LAP'은 (None, 1)이 된다."""
    if isinstance(value, (int, float)):
        return float(value), None
    if isinstance(value, str) and (match := LAPS_DOWN.fullmatch(value.strip())):
        return None, int(match[1])
    return None, None


def _interval(_: int, row: Row) -> Row:
    interval_s, interval_laps = split_gap(row.get("interval"))
    gap_s, gap_laps = split_gap(row.get("gap_to_leader"))
    return row | {
        "interval_s": interval_s,
        "interval_laps": interval_laps,
        "gap_to_leader_s": gap_s,
        "gap_to_leader_laps": gap_laps,
    }


def _result(_: int, row: Row) -> Row:
    duration = row.get("duration")
    values = duration if isinstance(duration, list) else [duration]
    durations = [split_gap(value)[0] for value in values]  # 숫자가 아니면 None
    gap_s, gap_laps = split_gap(row.get("gap_to_leader"))
    position = row.get("position")
    return row | {
        # 순위가 없는 드라이버는 null이나 "RT" 같은 글자로 온다.
        "position": position if isinstance(position, int) else None,
        "durations_s": durations if any(d is not None for d in durations) else None,
        "gap_to_leader_s": gap_s,
        "gap_to_leader_laps": gap_laps,
        "dnf": bool(row.get("dnf")),
        "dns": bool(row.get("dns")),
        "dsq": bool(row.get("dsq")),
    }


TABLES: dict[str, Table] = {
    "drivers": Table(
        "drivers",
        ("driver_number", "name_acronym", "full_name", "broadcast_name", "team_name", "team_colour"),
        ("driver_number",),
    ),
    "laps": Table(
        "laps",
        (
            "driver_number", "lap_number", "date_start", "lap_duration",
            "duration_sector_1", "duration_sector_2", "duration_sector_3",
            "i1_speed", "i2_speed", "st_speed", "is_pit_out_lap",
        ),
        ("driver_number", "lap_number"),
        lambda _, row: row | {"is_pit_out_lap": bool(row.get("is_pit_out_lap"))},
        required=("lap_duration",),
    ),
    "stints": Table(
        "stints",
        ("driver_number", "stint_number", "lap_start", "lap_end", "compound", "tyre_age_at_start"),
        ("driver_number", "stint_number"),
        required=("lap_start", "lap_end", "compound", "tyre_age_at_start"),
    ),
    "pit": Table(
        "pit_stops",
        ("driver_number", "lap_number", "date", "lane_duration", "stop_duration"),
        ("driver_number", "lap_number"),
        required=("lane_duration", "stop_duration"),
    ),
    "position": Table(
        "positions", ("driver_number", "date", "position"), ("driver_number", "date")
    ),
    "intervals": Table(
        "intervals",
        (
            "driver_number", "date", "interval_s", "interval_laps",
            "gap_to_leader_s", "gap_to_leader_laps",
        ),
        ("driver_number", "date"),
        _interval,
    ),
    "race_control": Table(
        "race_control",
        (
            "seq", "date", "driver_number", "lap_number", "category", "flag",
            "scope", "sector", "qualifying_phase", "message",
        ),
        ("seq",),
        lambda index, row: row | {"seq": index},
    ),
    "weather": Table(
        "weather",
        (
            "date", "air_temperature", "track_temperature", "humidity",
            "pressure", "rainfall", "wind_speed", "wind_direction",
        ),
        ("date",),
    ),
    "session_result": Table(
        "session_results",
        (
            "driver_number", "position", "number_of_laps", "points", "dnf", "dns",
            "dsq", "durations_s", "gap_to_leader_s", "gap_to_leader_laps",
        ),
        ("driver_number",),
        _result,
    ),
    "overtakes": Table(
        "overtakes",
        ("date", "overtaking_driver_number", "overtaken_driver_number", "position"),
        ("date", "overtaking_driver_number", "overtaken_driver_number"),
    ),
    "starting_grid": Table(
        "starting_grid",
        ("driver_number", "position", "lap_duration"),
        ("driver_number",),
        required=("position",),
    ),
    "championship_drivers": Table(
        "championship_drivers",
        ("driver_number", "position_start", "position_current", "points_start", "points_current"),
        ("driver_number",),
        required=("position_current", "points_current"),
    ),
    "championship_teams": Table(
        "championship_teams",
        ("team_name", "position_start", "position_current", "points_start", "points_current"),
        ("team_name",),
        required=("position_current", "points_current"),
    ),
}
# 결승과 스프린트에만 있는 데이터
RACE_ONLY = {"pit", "position", "overtakes", "championship_drivers", "championship_teams"}


def endpoints_for(session: Row) -> list[str]:
    """세션 종류에 맞는 엔드포인트를 고른다. 용량이 큰 차간 간격은 결승에만 받는다."""
    skipped = set()
    if session["session_type"] != "Race":
        skipped |= RACE_ONLY
    if session["session_name"] != "Race":
        skipped.add("intervals")
    # 출발 순서는 결승이 아니라 그 순서를 정한 퀄리파잉 세션에 들어 있다.
    if session["session_name"] not in {"Qualifying", "Sprint Qualifying"}:
        skipped.add("starting_grid")
    return [endpoint for endpoint in TABLES if endpoint not in skipped]


def select_sessions(sessions: list[Row], now: datetime) -> list[Row]:
    """테스트, 취소된 세션, 끝난 지 얼마 안 된 세션을 뺀다."""
    chosen = [
        session
        for session in sessions
        if session["session_name"] in SESSION_NAMES
        and not session["is_cancelled"]
        and datetime.fromisoformat(session["date_end"]) + SETTLE_TIME < now
    ]
    return sorted(chosen, key=lambda session: session["date_start"])


def prepare(table: Table, raw: list[Row]) -> tuple[list[Row], str | None]:
    """DB에 넣을 행과 결측·중복 메모를 만든다. 키가 겹치면 마지막 행을 쓴다."""
    if not raw:
        return [], "결측: 데이터 없음"
    converted = [table.convert(index, row) for index, row in enumerate(raw)]
    unique = {tuple(row[column] for column in table.key): row for row in converted}
    rows = list(unique.values())
    notes = []
    if len(rows) < len(raw):
        notes.append(f"중복 {len(raw) - len(rows)}행 제외")
    for column in table.required:
        missing = sum(row.get(column) is None for row in rows)
        if missing:
            notes.append(f"{column} 결측 {missing}/{len(rows)}")
    return rows, ", ".join(notes) or None


def save_calendar(conn: psycopg.Connection, meetings: list[Row], sessions: list[Row]) -> None:
    keys = {session["meeting_key"] for session in sessions}
    _upsert(
        conn,
        "meetings",
        (
            "meeting_key", "year", "meeting_name", "location", "country_name", "circuit_key",
            "circuit_short_name", "circuit_type", "gmt_offset", "date_start", "date_end",
            "is_cancelled",
        ),
        [meeting for meeting in meetings if meeting["meeting_key"] in keys],
    )
    _upsert(
        conn,
        "sessions",
        (
            "session_key", "meeting_key", "session_type", "session_name",
            "date_start", "date_end", "is_cancelled",
        ),
        sessions,
    )


def _upsert(conn: psycopg.Connection, name: str, columns: tuple[str, ...], rows: list[Row]) -> None:
    key, *others = columns
    query = sql.SQL(
        "insert into {table} ({columns}) values ({values}) on conflict ({key}) do update set {updates}"
    ).format(
        table=sql.Identifier("f1", name),
        columns=sql.SQL(", ").join(map(sql.Identifier, columns)),
        values=sql.SQL(", ").join(map(sql.Placeholder, columns)),
        key=sql.Identifier(key),
        updates=sql.SQL(", ").join(
            sql.SQL("{0} = excluded.{0}").format(sql.Identifier(column)) for column in others
        ),
    )
    with conn.cursor() as cur:
        cur.executemany(query, [{column: row.get(column) for column in columns} for row in rows])


def save_session(conn: psycopg.Connection, session_key: int, data: dict[str, list[Row]]) -> list[str]:
    """받은 엔드포인트만 한 트랜잭션에서 바꿔 넣는다. 도중에 실패하면 이전 데이터가 그대로 남는다."""
    summary = []
    with conn.transaction(), conn.cursor() as cur:
        for endpoint, raw in data.items():
            table = TABLES[endpoint]
            rows, note = prepare(table, raw)
            target = sql.Identifier("f1", table.name)
            deleted = cur.execute(
                sql.SQL("delete from {} where session_key = %s").format(target), (session_key,)
            ).rowcount
            if not rows and (deleted or endpoint in ESSENTIAL):
                raise IncompleteDataError(f"{endpoint} 데이터가 비어 있어 저장하지 않았습니다.")
            copy = sql.SQL("copy {} (session_key, {}) from stdin").format(
                target, sql.SQL(", ").join(map(sql.Identifier, table.columns))
            )
            with cur.copy(copy) as writer:
                for row in rows:
                    writer.write_row([session_key, *(row.get(column) for column in table.columns)])
            cur.execute(
                """
                insert into f1.ingest_log (session_key, endpoint, row_count, note)
                values (%s, %s, %s, %s)
                on conflict (session_key, endpoint) do update
                set row_count = excluded.row_count, note = excluded.note, fetched_at = now()
                """,
                (session_key, endpoint, len(rows), note),
            )
            summary.append(f"{endpoint}={len(rows)}")
    return summary


def find_missing(conn: psycopg.Connection, sessions: list[Row]) -> dict[int, list[str]]:
    """세션마다 아직 받지 않은 엔드포인트를 찾는다. 모두 받은 세션은 넣지 않는다."""
    logged: dict[int, set[str]] = {}
    for key, endpoint in conn.execute("select session_key, endpoint from f1.ingest_log").fetchall():
        logged.setdefault(key, set()).add(endpoint)
    missing = {}
    for session in sessions:
        key = session["session_key"]
        if left := [e for e in endpoints_for(session) if e not in logged.get(key, set())]:
            missing[key] = left
    return missing


def run(client: OpenF1Client, only: int | None = None, force: bool = False) -> int:
    """수집하고 실패한 세션 수를 돌려준다."""
    sessions = select_sessions(client.get("sessions", year=YEAR), datetime.now(UTC))
    if only is not None:
        sessions = [session for session in sessions if session["session_key"] == only]
        if not sessions:
            raise ValueError(f"수집 대상이 아닌 세션입니다: {only}")
    meetings = client.get("meetings", year=YEAR)
    with db.connect() as conn:
        save_calendar(conn, meetings, sessions)
        if force:
            wanted = {session["session_key"]: endpoints_for(session) for session in sessions}
        else:
            wanted = find_missing(conn, sessions)
    pending = [session for session in sessions if session["session_key"] in wanted]
    print(f"대상 {len(sessions)}개 중 {len(pending)}개를 수집합니다.", flush=True)

    failed = 0
    for number, session in enumerate(pending, 1):
        key = session["session_key"]
        label = f"[{number}/{len(pending)}] {session['circuit_short_name']} {session['session_name']} ({key})"
        try:
            data = {e: client.get(e, session_key=key) for e in wanted[key]}
            # 수집이 오래 걸려 연결이 끊길 수 있으므로 세션마다 새로 연결한다.
            with db.connect() as conn:
                summary = save_session(conn, key, data)
        except (
            OpenF1Error, IncompleteDataError, db.DatabaseConnectionError, psycopg.Error,
            KeyError, TypeError, ValueError,
        ) as error:
            failed += 1
            is_db = isinstance(error, psycopg.Error)
            reason = db.describe_error(error) if is_db else f"{type(error).__name__}: {error}"
            print(f"{label} 실패: {reason}", flush=True)
        else:
            print(f"{label} {' '.join(summary)}", flush=True)
    return failed


def print_status() -> int:
    """미완료 세션과 행 수가 기록과 다른 테이블을 보여주고, 그 개수를 돌려준다."""
    problems = 0
    with db.connect() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            sessions = cur.execute(
                """
                select s.session_key, s.session_type, s.session_name, m.circuit_short_name
                from f1.sessions s join f1.meetings m using (meeting_key) order by s.date_start
                """
            ).fetchall()
        for name, count in sorted(Counter(s["session_name"] for s in sessions).items()):
            print(f"{name}: {count}개")
        missing = find_missing(conn, sessions)
        incomplete = [s for s in sessions if s["session_key"] in missing]
        problems += len(incomplete) or not sessions
        print(f"수집 완료 {len(sessions) - len(incomplete)}/{len(sessions)}개 세션")
        for s in incomplete:
            left = ", ".join(missing[s["session_key"]])
            print(f"  미완료: {s['circuit_short_name']} {s['session_name']} ({s['session_key']}) {left}")
        for endpoint, table in TABLES.items():
            actual = conn.execute(
                sql.SQL("select count(*) from {}").format(sql.Identifier("f1", table.name))
            ).fetchone()[0]
            expected, empty = conn.execute(
                """
                select coalesce(sum(row_count), 0), count(*) filter (where row_count = 0)
                from f1.ingest_log where endpoint = %s
                """,
                (endpoint,),
            ).fetchone()
            matched = actual == expected
            problems += not matched
            print(
                f"{table.name}: {actual}행, 기록과 {'일치' if matched else f'불일치({expected})'}, "
                f"데이터 없는 세션 {empty}개"
            )
        empty_rows = conn.execute(
            """
            select m.circuit_short_name, s.session_name, s.session_key,
                   string_agg(l.endpoint, ', ' order by l.endpoint)
            from f1.ingest_log l join f1.sessions s using (session_key) join f1.meetings m using (meeting_key)
            where l.row_count = 0
            group by 1, 2, 3, s.date_start order by s.date_start
            """
        ).fetchall()
        for circuit, name, key, endpoints in empty_rows:
            print(f"  데이터 없음: {circuit} {name} ({key}) {endpoints}")
        size = conn.execute("select pg_size_pretty(pg_database_size(current_database()))").fetchone()[0]
        print(f"DB 크기: {size}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="OpenF1 2026 시즌 데이터 수집")
    parser.add_argument("--session", type=int, help="이 session_key만 수집")
    parser.add_argument("--force", action="store_true", help="이미 저장한 세션도 다시 수집")
    parser.add_argument("--status", action="store_true", help="저장된 내용만 확인")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.status:
            return 1 if print_status() else 0
        with OpenF1Client() as client:
            return 1 if run(client, args.session, args.force) else 0
    except (config.MissingSettingError, db.DatabaseConnectionError, OpenF1Error, ValueError) as error:
        print(f"오류: {error}", file=sys.stderr)
        return 1
    except (psycopg.errors.InvalidSchemaName, psycopg.errors.UndefinedTable):
        print("오류: DB에 테이블이 없습니다. supabase/migrations/를 먼저 적용하세요.", file=sys.stderr)
        return 1
    except psycopg.Error as error:
        print(f"오류: DB 작업 실패. {db.describe_error(error)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
