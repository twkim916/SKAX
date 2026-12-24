"""분석 결과를 출력한다.

    uv run python -m pitstop.cli races
    uv run python -m pitstop.cli analyze Catalunya
    uv run python -m pitstop.cli compare Catalunya
    uv run python -m pitstop.cli predict Catalunya
"""

import argparse
import sys

import pandas as pd
import psycopg

from pitstop import analysis, data, db, simulate
from pitstop.config import MissingSettingError
from pitstop.labels import TYRES, describe


def build_history(
    sessions: pd.DataFrame, loaded: dict[int, data.SessionData], before: pd.Timestamp
) -> list[simulate.Experience]:
    history = []
    for race in sessions[(sessions["session_name"] == "Race") & (sessions["date_start"] < before)].itertuples():
        weekend = sessions[sessions["meeting_key"] == race.meeting_key]
        practices = weekend[weekend["session_name"].str.startswith("Practice")]["session_key"]
        learned = simulate.learn(
            loaded[race.session_key], [loaded[key] for key in practices], race.date_start
        )
        if learned:
            history.append(learned)
    return history


def prediction(
    sessions: pd.DataFrame, loaded: dict[int, data.SessionData], race: pd.Series, race_laps: int
) -> simulate.RaceModel:
    weekend = sessions[
        (sessions["meeting_key"] == race["meeting_key"]) & (sessions["date_start"] < race["date_start"])
    ].set_index("session_name")["session_key"]
    practices = [loaded[key] for name, key in weekend.items() if name.startswith("Practice")]
    sprint = loaded[weekend["Sprint"]] if "Sprint" in weekend else None
    history = build_history(sessions, loaded, race["date_start"])
    return simulate.predict(
        race["circuit"], race_laps, race["date_start"], practices, sprint, history
    )


def load_prediction(
    conn: psycopg.Connection, sessions: pd.DataFrame, race: pd.Series
) -> tuple[simulate.RaceModel, data.SessionData]:
    """결승 전 예측 모델과, 비교에 쓸 이번 결승 기록.

    이번 결승은 예정된 레이스 거리와, 예측을 마친 뒤의 비교에만 쓴다.
    """
    names = sessions["session_name"]
    needed = sessions[
        (sessions["date_start"] < race["date_start"])
        & (names.str.startswith("Practice") | names.isin(["Race", "Sprint"]))
    ]["session_key"].tolist()
    loaded = data.load_sessions(conn, needed)
    final = data.load_session(conn, int(race["session_key"]))
    return prediction(sessions, loaded, race, simulate.race_distance(final)), final


def _number(value: float | None, digits: int = 1) -> str:
    return "표본 부족" if value is None else f"{value:.{digits}f}초"


def analyze_lines(session: data.SessionData) -> list[str]:
    laps = analysis.within_distance(session, analysis.annotate_laps(session))
    if analysis.is_wet(session):
        return ["비가 오거나 젖은 노면용 타이어를 쓴 레이스라 타이어 분석을 하지 않습니다."]
    stops = analysis.find_stops(laps)
    loss = analysis.pit_loss(stops, session.pit_stops)
    lines = [f"피트 손실: {_number(loss.median_s)} (정상 속도에서 한 스톱 {loss.green_stops}개)"]
    model = analysis.fit_race(laps)
    if model is None:
        lines.append("타이어 성능 저하: 표본 부족")
    else:
        lines += [
            f"{TYRES[name]}: 랩당 {value.per_lap_s:+.3f}초 ±{value.ci95_s:.3f}, "
            f"스틴트 {value.stints}개, {value.verdict}"
            for name, value in model.degradation.items()
        ]
    moves = analysis.undercuts(laps, stops)
    for kind in ("언더컷", "오버컷"):
        chosen = moves[moves["kind"] == kind]
        lines.append(f"{kind}: {len(chosen)}번 중 {int(chosen['passed'].sum())}번 앞지름")
    return lines


def comparison_lines(result: simulate.Comparison) -> list[str]:
    lines = []
    for name, plan in (("1스톱", result.one_stop), ("2스톱", result.two_stop)):
        if plan is None:
            lines.append(f"{name}: 가능한 조합 없음")
            continue
        windows = ", ".join(f"{low}~{high}랩" for low, high in plan.windows)
        lines.append(f"{name} 최적: {describe(plan.compounds, plan.in_laps)}, 1초 이내 구간 {windows}")
    if result.difference_s is not None:
        faster = "1스톱" if result.difference_s > 0 else "2스톱"
        lines.append(f"차이: {faster}이 {abs(result.difference_s):.1f}초 빠름 (오차 ±{result.ci95_s:.1f}초)")
    return [*lines, f"판정: {result.verdict} - {result.reason}"]


def compare_lines(session: data.SessionData) -> list[str]:
    laps = analysis.annotate_laps(session)
    model = simulate.model_from_race(session, laps)
    actual = simulate.actual_strategies(session, laps)
    start = actual["compounds"].str[0].mode()
    result = simulate.compare(model, start.iloc[0] if len(start) else None)
    lines = ["세이프티카와 트래픽이 없다고 가정한 계산입니다."]
    if limit := simulate.TYRE_LAP_LIMIT.get(session.circuit):
        lines.append(f"이 레이스는 규정상 타이어 한 세트를 {limit}랩까지만 쓸 수 있었습니다.")
    lines += comparison_lines(result)
    stops = analysis.find_stops(analysis.within_distance(session, laps))
    slowed = set(stops.loc[~stops["green"].astype(bool), "driver_number"])
    best = min(
        simulate.plan_time(model, plan.compounds, plan.stint_laps)
        for plan in (result.one_stop, result.two_stop) if plan
    ) if result.one_stop or result.two_stop else None
    lines.append(f"상위 10명이 가장 많이 쓴 전략: {simulate.usual_stops(actual)}스톱")
    for _, row in actual.head(3).iterrows():
        text = f"{row['position']}위 {row['driver_number']}번: {describe(row['compounds'], row['in_laps'])}"
        blocked = simulate.not_comparable(model, row, row["driver_number"] in slowed)
        if best is not None and not blocked:
            extra = simulate.plan_time(model, row["compounds"], row["stint_laps"]) - best
            text += f", 같은 조건의 최적 전략보다 {extra:+.1f}초"
        lines.append(text)
    return lines


def predict_lines(conn: psycopg.Connection, sessions: pd.DataFrame, race: pd.Series) -> list[str]:
    model, final = load_prediction(conn, sessions, race)
    result = simulate.compare(model, "MEDIUM")
    lines = ["결승 전 자료로만 한 예측입니다. 레이스 랩 수만 결승 결과표에서 읽었습니다.", *comparison_lines(result)]
    if result.one_stop_chance is not None:
        lines.append(f"1스톱이 더 빠를 확률: {result.one_stop_chance:.0%}")
    actual = simulate.actual_strategies(final, analysis.annotate_laps(final))
    return [*lines, f"실제 결승에서 상위 10명이 가장 많이 쓴 전략: {simulate.usual_stops(actual)}스톱"]


def main() -> int:
    parser = argparse.ArgumentParser(description="피트스탑 전략 분석")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("races", help="저장된 레이스 목록")
    for name, text in (
        ("analyze", "피트 손실, 타이어 성능 저하, 언더컷"),
        ("compare", "1스톱과 2스톱 비교"),
        ("predict", "결승 전 자료만으로 예측"),
    ):
        commands.add_parser(name, help=text).add_argument("race", help="서킷이나 그랑프리 이름")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        with db.connect() as conn:
            sessions = data.list_sessions(conn)
            if args.command == "races":
                races = sessions[sessions["session_name"] == "Race"]
                lines = [f"{row.circuit}: {row.meeting_name}" for row in races.itertuples()]
            else:
                race = data.find_race(sessions, args.race)
                print(f"[{race['meeting_name']}]")
                if args.command == "predict":
                    lines = predict_lines(conn, sessions, race)
                else:
                    session = data.load_session(conn, int(race["session_key"]))
                    lines = (analyze_lines if args.command == "analyze" else compare_lines)(session)
    except simulate.NotEnoughDataError as error:
        print(f"판단 불가: {error}")
        return 0
    except (ValueError, MissingSettingError, db.DatabaseConnectionError) as error:
        print(error, file=sys.stderr)
        return 1
    except psycopg.Error as error:
        print(f"DB 조회 실패. {db.describe_error(error)}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
