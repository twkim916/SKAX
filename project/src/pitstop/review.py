"""그랑프리 리뷰에 쓰는 순위 변화, 추월, 결정적 순간, 드라이버별 전략을 계산한다.

DB를 읽지 않는 순수 계산만 둔다. 드라이버는 번호로만 다루고 이름은 화면에서 붙인다.
"""

import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

from pitstop import analysis, simulate
from pitstop.analysis import _t95
from pitstop.data import RaceDetails, ReviewRecords, SessionData

KEPT_LAPS = 3  # 추월한 뒤 이만큼 자리를 지켜야 주요 추월로 본다
TOP = 10  # 포인트를 받는 순위
CLOSE_S = 1.0  # 앞차와 이 안쪽이면 추월을 노릴 수 있는 거리로 본다
PRESSURE_LAPS = 5  # 이만큼 이어서 붙어 있어야 추월 압박으로 본다
MIN_PACE_LAPS = 10
PACE_BLOCK = 5  # 이어진 랩은 서로 비슷하므로 이만큼 묶어 오차를 구한다
CYCLE_LAPS = 10  # 피트인 시점이 이보다 멀면 같은 피트스탑 경쟁으로 보지 않는다
RIVAL_GAP_S = analysis.UNDERCUT_MAX_GAP
WORN_S = 1.0  # 새 타이어보다 랩당 이만큼 느려졌으면 성능 저하를 배경으로 본다
SLOW_STOP_S = 1.0  # 정차 시간이 레이스 중앙값보다 이만큼 길면 늦은 작업으로 본다
TRAFFIC_S = 2.0
START_ERROR_S = 2.0  # 랩 시작 시각이 랩 기록과 이만큼 어긋나면 잘못된 값으로 본다
SERVED_DELAY_LAPS = 8  # 페널티를 이행했다는 기록이 피트스탑보다 늦게 오는 정도
FINISH_ERROR_S = 0.25  # 마지막 랩을 마친 시각의 오차
FEED_DELAY_S = 5.0  # 순위 기록이 결승선 통과보다 늦게 오는 정도

_PENALTY = re.compile(
    r"FIA STEWARDS: (?P<kind>[^:]*?PENALTY) FOR CAR (?P<number>\d+) \(\w+\)"
    r"(?: - (?P<reason>.+?))?(?: \([\d:]+\))?"
)
_SERVED = re.compile(r"PENALTY SERVED - (?:(?P<seconds>\d+) SECOND TIME|DRIVE THROUGH|STOP-AND-GO) PENALTY FOR CAR (?P<number>\d+) ")


# --- 랩별 순위 ----------------------------------------------------------------


def repair_starts(laps: pd.DataFrame) -> pd.DataFrame:
    """앞뒤 랩과 맞지 않는 랩 시작 시각을 앞 랩의 시작 시각과 랩 기록으로 바로잡는다.

    일본의 30번은 시작 시각 네 개가 20~60초 늦다. 한 랩이 길어진 만큼 다음 랩이 짧아진
    경우만 고친다. 그렇지 않으면 어느 값이 틀렸는지 알 수 없어 그대로 둔다.
    """
    laps = laps.sort_values(["driver_number", "lap_number"]).reset_index(drop=True)
    starts = pd.to_datetime(laps["date_start"], utc=True)
    by_driver = laps["driver_number"]
    follows = laps["lap_number"].groupby(by_driver).shift(-1) == laps["lap_number"] + 1
    excess = (starts.groupby(by_driver).shift(-1) - starts).dt.total_seconds() - laps["lap_duration"]
    excess = excess.where(follows)
    before = excess.groupby(by_driver).shift()
    before, excess = before.to_numpy(copy=True), excess.to_numpy(copy=True)
    shift = np.zeros(len(laps))
    # 앞 랩을 고치면 다음 랩의 어긋남도 바뀌므로 랩 순서대로 다시 판단한다.
    for index in range(len(laps)):
        if abs(before[index]) > START_ERROR_S and abs(before[index] + excess[index]) < START_ERROR_S / 2:
            shift[index] = before[index]
            excess[index] += before[index]
            before[index] = 0.0
            before[index + 1] = excess[index]
    return laps.assign(date_start=starts - pd.to_timedelta(shift, unit="s"))


def lap_order(session: SessionData, laps: pd.DataFrame, positions: pd.DataFrame) -> pd.DataFrame:
    """랩을 마친 시각과 그때의 순위. 같은 랩을 먼저 마친 드라이버가 앞선다.

    드라이버의 마지막 랩은 끝난 시각이 추정값이라 접전에서 순서가 뒤바뀔 수 있어, 그때만 순위 기록을
    쓴다. 트랙에서 들어온 순서라 페널티 시간을 더한 공식 결과와 다를 수 있다.
    """
    ordered = laps.sort_values(["driver_number", "lap_number"]).copy()
    start = pd.to_datetime(ordered["date_start"], utc=True)
    following = ordered.assign(start=start).groupby("driver_number")[["lap_number", "start"]].shift(-1)
    # 결승선 뒤의 랩도 앞 랩을 마친 시각을 알려 주므로 자르기 전에 계산한다.
    end = following["start"].where(following["lap_number"] == ordered["lap_number"] + 1)
    ordered["estimated"] = end.isna()
    ordered["end"] = end.fillna(start + pd.to_timedelta(ordered["lap_duration"], unit="s"))
    ordered = analysis.within_distance(session, ordered)
    ordered = ordered[ordered["end"].notna()].copy()
    ordered["place"] = ordered.groupby("lap_number")["end"].rank(method="first").astype(int)
    feed = positions.assign(date=pd.to_datetime(positions["date"], utc=True)).sort_values("date")
    for lap in ordered.loc[ordered["estimated"], "lap_number"].unique():
        rows = ordered[ordered["lap_number"] == lap].sort_values("place")
        gap = rows["end"].diff().dt.total_seconds()
        joined = (rows["estimated"] | rows["estimated"].shift(fill_value=False)) & (gap <= FINISH_ERROR_S)
        for _, group in rows.groupby((~joined).cumsum()):
            if len(group) < 2:
                continue
            until = feed[feed["date"] <= group["end"].max() + pd.Timedelta(seconds=FEED_DELAY_S)]
            seen = group["driver_number"].map(until.groupby("driver_number")["position"].last())
            if seen.notna().all():
                ordered.loc[seen.sort_values(kind="stable").index, "place"] = group["place"].to_numpy()
    columns = ["driver_number", "lap_number", "end", "place", "in_lap", "out_lap", "neutral"]
    return ordered[columns].sort_values(["lap_number", "place"], ignore_index=True)


def start_positions(details: RaceDetails, records: ReviewRecords) -> pd.Series:
    """실제로 출발한 순서. 피트레인 출발처럼 출발표와 다를 때가 있어 결승 첫 기록을 먼저 쓴다."""
    first = details.positions.sort_values("date").groupby("driver_number")["position"].first()
    planned = records.grid.set_index("driver_number")["position"]
    return first.combine_first(planned).dropna().astype(int).sort_values()


def position_changes(details: RaceDetails, records: ReviewRecords) -> pd.DataFrame:
    """출발 순위와 최종 순위. gained가 양수면 올라간 것이고, 순위가 없으면 비어 있다."""
    table = details.results[["driver_number", "position", "dnf", "dns", "dsq"]].copy()
    table["start"] = table["driver_number"].map(start_positions(details, records)).astype("Int64")
    table["planned_start"] = (
        table["driver_number"].map(records.grid.set_index("driver_number")["position"]).astype("Int64")
    )
    table["position"] = table["position"].astype("Int64")
    out = table[["dnf", "dns", "dsq"]].astype("boolean").fillna(False).any(axis=1)
    table["gained"] = (table["start"] - table["position"]).mask(out)
    return table


# --- 추월과 추월 압박 ------------------------------------------------------------


def _slowed_spans(session: SessionData, laps: pd.DataFrame) -> list[tuple[pd.Timestamp, pd.Timestamp, bool]]:
    """추월로 볼 수 없는 시간대와, 끝나는 랩까지 통째로 뺄지 여부.

    세이프티카가 들어간 뒤의 재출발은 추월이 많은 때라 살린다. 적기는 재개한 뒤 약 3랩과
    그 끝이 걸린 랩까지 뺀다. 재출발은 첫 랩처럼 모두가 붙어 있다.
    """
    typical = laps["lap_duration"].median()
    starts = pd.to_datetime(laps["date_start"], utc=True)
    control = session.race_control
    dates, texts = pd.to_datetime(control["date"], utc=True), control["message"].fillna("")
    reds = dates[texts.str.startswith("RED FLAG").astype(bool)]
    leaving = dates[texts == "SAFETY CAR IN THIS LAP"]
    spans = []
    for begin, finish in analysis.neutral_windows(control, typical):
        red = bool(((reds >= begin) & (reds <= finish)).any())
        ended = leaving[(leaving >= begin) & (leaving <= finish)]
        if len(ended) and not red:
            # 선두가 다음 랩을 시작할 때 재출발한다. 뒤차의 랩 시작과 헷갈리지 않게 랩 번호로 찾는다.
            current = laps.loc[starts <= ended.max(), "lap_number"].max()
            restart = starts[laps["lap_number"] == current + 1].min()
            finish = finish if pd.isna(restart) else min(finish, restart)
        spans.append((begin, finish, red))
    return spans


def _ahead(places: dict, driver: int, rival: int, lap: int) -> bool:
    """이 랩을 driver가 rival보다 먼저 마쳤는지 본다. 기록이 없으면 False다."""
    mine, other = places.get((driver, lap)), places.get((rival, lap))
    return mine is not None and other is not None and mine < other


def key_overtakes(
    session: SessionData, laps: pd.DataFrame, order: pd.DataFrame, overtakes: pd.DataFrame
) -> pd.DataFrame:
    """10위 안에서 일어나 3랩 이상 지킨 추월.

    앞 랩을 마칠 때 뒤에 있다가 앞으로 나온 경우만 센다. 한 랩 안에서 앞섰다가 되찾은
    것은 넣지 않는다. 첫 랩, 세이프티카·VSC·적기 구간, 적기에서 재개한 뒤 약 3랩, 둘 중 한
    명이 피트에 드나든 랩은 뺀다. 추월한 뒤
    3랩 안에 둘 중 한 명이 피트에 들어가거나 멈추면 지켰는지 알 수 없어 뺀다. 레이스가
    3랩 안에 끝나면 끝까지 지킨 것만 넣는다. 한 바퀴 뒤진 드라이버는 자기가 마친 마지막
    랩이 끝이다. held_laps는 그 뒤로 앞선 채 마친 랩 수다.
    """
    columns = ["lap", "driver", "rival", "place", "held_laps", "to_finish", "tyre", "tyre_age", "rival_tyre", "rival_tyre_age"]
    if overtakes.empty or order.empty:
        return pd.DataFrame(columns=columns)
    spans = _slowed_spans(session, laps)
    chosen = overtakes[overtakes["position"] <= TOP]
    begun = laps.assign(start=pd.to_datetime(laps["date_start"], utc=True))
    ended = begun["start"] + pd.to_timedelta(begun["lap_duration"], unit="s")
    begun["start"] = begun["start"].fillna(ended.groupby(begun["driver_number"]).shift())
    begun = begun.dropna(subset=["start"])
    began = begun.set_index(["driver_number", "lap_number"])["start"].to_dict()
    by_driver = {driver: group.sort_values("lap_number") for driver, group in begun.groupby("driver_number")}
    lap_of = {key: row for key, row in zip(zip(laps["driver_number"], laps["lap_number"]), laps.itertuples())}
    places = order.set_index(["driver_number", "lap_number"])["place"].to_dict()
    pitted = {
        (row.driver_number, row.lap_number) for row in laps.itertuples() if row.in_lap or row.out_lap
    }
    ends = order.set_index(["driver_number", "lap_number"])["end"].to_dict()
    finals = order.groupby("driver_number")["lap_number"].max()
    results = session.session_results
    stopped = set(results.loc[results["dnf"].astype("boolean").fillna(False).astype(bool), "driver_number"])
    found: dict[tuple, dict] = {}
    for row in chosen.itertuples():
        date = pd.Timestamp(row.date)
        current = []
        for driver in (row.overtaking_driver_number, row.overtaken_driver_number):
            group = by_driver.get(driver)
            count = 0 if group is None else int((group["start"] <= date).sum())
            current.append(int(group["lap_number"].iloc[count - 1]) if count else None)
        driver, rival = row.overtaking_driver_number, row.overtaken_driver_number
        lap, rival_lap = current
        if lap is None or rival_lap is None or lap == 1 or abs(lap - rival_lap) > 1:
            continue
        # 순위 기록은 결승선 통과보다 조금 늦게 올 수 있다. 앞 랩에서 이미 앞섰으면 그 랩으로 본다.
        late = (date - began[(driver, lap)]).total_seconds() <= FEED_DELAY_S
        if late and _ahead(places, driver, rival, lap - 1):
            lap = rival_lap = lap - 1
            date = ends[(driver, lap)]
        if lap <= 1 or not _ahead(places, rival, driver, lap - 1):
            continue
        entered = began.get((driver, lap), date)
        if any(begin <= date and (entered if whole else date) < finish for begin, finish, whole in spans):
            continue
        if (driver, lap) in pitted or (rival, rival_lap) in pitted:
            continue
        held, final = 0, int(min(finals.get(driver, 0), finals.get(rival, 0)))
        for number in range(lap, final + 1):
            if not _ahead(places, driver, rival, number):
                break
            if lap_of[(driver, number)].in_lap or lap_of[(rival, number)].in_lap:
                break
            held += 1
        to_finish = lap + held > final and not {driver, rival} & stopped
        if held < KEPT_LAPS and not (held and to_finish):
            continue
        tyres, others = lap_of[(driver, lap)], lap_of[(rival, rival_lap)]
        # 순위 기록이 오락가락하면 같은 추월이 두 번 남는다. 마지막 것만 쓴다.
        found[(driver, rival, lap)] = {
            "lap": lap, "driver": int(driver), "rival": int(rival), "place": int(row.position),
            "held_laps": held, "to_finish": to_finish,
            "tyre": tyres.compound, "tyre_age": tyres.tyre_age,
            "rival_tyre": others.compound, "rival_tyre_age": others.tyre_age,
        }
    table = pd.DataFrame(list(found.values()), columns=columns)
    return table.sort_values(["lap", "place"], ignore_index=True)


def pressure(order: pd.DataFrame) -> pd.DataFrame:
    """앞차와 1초 안으로 여러 랩 붙었지만 지나가지 못한 구간.

    랩을 마칠 때의 간격으로 본다. 피트스탑이나 세이프티카로 순서가 바뀌며 끝난 구간은
    트랙에서 지나간 것이 아니므로 넣는다. 추월을 실제로 시도했는지는 데이터로 알 수 없다.
    """
    columns = ["first_lap", "last_lap", "laps", "driver", "rival", "place", "closest_s"]
    close = order.sort_values(["lap_number", "place"]).copy()
    ahead = close.groupby("lap_number")[["driver_number", "end", "in_lap", "out_lap", "neutral"]].shift(1)
    close["rival"] = ahead["driver_number"]
    close["gap_s"] = (close["end"] - ahead["end"]).dt.total_seconds()
    stopped = close[["in_lap", "out_lap", "neutral"]].astype(bool).any(axis=1)
    stopped |= (ahead[["in_lap", "out_lap", "neutral"]] == True).any(axis=1)  # noqa: E712
    # 첫 랩은 모두가 붙어 있어 뺀다.
    close = close[(close["gap_s"] <= CLOSE_S) & ~stopped & (close["lap_number"] > 1)]
    close = close.sort_values(["driver_number", "lap_number"])
    previous = close.groupby("driver_number")[["lap_number", "rival"]].shift()
    broken = (close["lap_number"] - previous["lap_number"] != 1) | (close["rival"] != previous["rival"])
    places = order.set_index(["driver_number", "lap_number"])["place"].to_dict()
    disturbed = order[order[["in_lap", "out_lap", "neutral"]].astype(bool).any(axis=1)]
    off_track = set(zip(disturbed["driver_number"], disturbed["lap_number"]))
    found = []
    for _, run in close.groupby(broken.cumsum()):
        last = run.iloc[-1]
        driver, rival, lap = int(last["driver_number"]), int(last["rival"]), int(last["lap_number"])
        if len(run) < PRESSURE_LAPS or last["place"] - 1 > TOP:
            continue
        on_track = not {(driver, lap + 1), (rival, lap + 1)} & off_track
        if on_track and _ahead(places, driver, rival, lap + 1):
            continue  # 다음 랩에 앞섰으면 압박이 아니라 순위가 바뀐 것이다
        found.append(
            (int(run["lap_number"].iloc[0]), lap, len(run), driver, rival, int(last["place"]) - 1,
             float(run["gap_s"].min()))
        )
    table = pd.DataFrame(found, columns=columns)
    return table.sort_values(["laps", "place"], ascending=[False, True], ignore_index=True)


# --- 결정적 순간 ---------------------------------------------------------------


def lead_changes(order: pd.DataFrame, starts: pd.Series) -> pd.DataFrame:
    """랩을 마쳤을 때 선두가 바뀐 기록과 그 계기."""
    columns = ["lap", "driver", "previous", "cause"]
    if starts.empty:
        return pd.DataFrame(columns=columns)
    rows = order.set_index(["driver_number", "lap_number"])
    leader, found = int(starts.index[0]), []
    finals = order.groupby("driver_number")["lap_number"].max()
    for current in order[order["place"] == 1].itertuples():
        driver, lap = int(current.driver_number), int(current.lap_number)
        if driver == leader:
            continue
        before = rows.loc[(leader, lap)] if (leader, lap) in rows.index else None
        if before is None and finals.get(leader, 0) > lap:
            continue  # 멈춘 것이 아니라 그 랩의 기록만 없다
        if lap == 1:
            cause = "첫 랩"
        elif before is None:
            cause = "앞선 선두가 멈춤"
        elif before["in_lap"] or before["out_lap"]:
            cause = "앞선 선두의 피트스탑"
        elif before["neutral"]:
            cause = "세이프티카나 적기 구간"
        else:
            cause = "트랙에서 순위 변화"
        found.append((lap, driver, leader, cause))
        leader = driver
    return pd.DataFrame(found, columns=columns)


def penalties(race_control: pd.DataFrame) -> pd.DataFrame:
    """심판이 내린 페널티. 이행했다는 기록과 조사만 한 기록은 넣지 않는다."""
    found = []
    for row in race_control.itertuples():
        match = _PENALTY.fullmatch(row.message) if isinstance(row.message, str) else None
        if match and "SERVED" not in match["kind"]:
            lap = None if pd.isna(row.lap_number) else int(row.lap_number)
            found.append((lap, int(match["number"]), match["kind"], match["reason"]))
    table = pd.DataFrame(found, columns=["lap", "driver", "kind", "reason"])
    table["reason"] = pd.Series([reason for *_, reason in found], dtype=object)
    return table


def interruptions(race_control: pd.DataFrame) -> pd.DataFrame:
    """세이프티카, VSC, 적기가 나온 랩과 끝난 랩. 끝난 기록이 없으면 비어 있다."""
    opening = {"SAFETY CAR DEPLOYED": "세이프티카", "VSC DEPLOYED": "VSC"}
    closing = {"SAFETY CAR IN THIS LAP": "세이프티카", "VSC ENDING": "VSC"}
    found: list[dict] = []
    active: dict[str, dict] = {}
    for row in race_control.sort_values("seq").itertuples():
        message = row.message if isinstance(row.message, str) else ""
        lap = None if pd.isna(row.lap_number) else int(row.lap_number)
        kind = opening.get(message) or ("적기" if message.startswith("RED FLAG") else None)
        if kind and kind not in active:
            if kind != "VSC":  # VSC가 세이프티카나 적기로 바뀌면 종료 메시지가 없다
                active.pop("VSC", None)
            if kind == "적기":
                active.pop("세이프티카", None)
            active[kind] = {"kind": kind, "first_lap": lap, "last_lap": None}
            found.append(active[kind])
        elif message in closing and closing[message] in active:
            active.pop(closing[message])["last_lap"] = lap
        elif "WILL RESUME AT" in message and "적기" in active:
            active.pop("적기")["last_lap"] = lap
    return pd.DataFrame(found, columns=["kind", "first_lap", "last_lap"])


def retirements(details: RaceDetails) -> pd.DataFrame:
    """중도 포기한 드라이버와 마친 랩 수. 원인은 데이터에 없다."""
    out = details.results[details.results["dnf"].astype("boolean").fillna(False).astype(bool)]
    table = pd.DataFrame(
        {"driver": out["driver_number"], "laps": out["number_of_laps"].astype("Int64")}
    )
    return table.sort_values("laps", ignore_index=True)


# --- 드라이버별 타이어 전략 --------------------------------------------------------


def tyre_stints(session: SessionData, laps: pd.DataFrame) -> pd.DataFrame:
    """드라이버가 쓴 타이어를 순서대로 정리한다. fresh는 새 타이어로 시작했는지다."""
    used = analysis.within_distance(session, laps)
    table = used.groupby(["driver_number", "stint"], as_index=False).agg(
        compound=("compound", "first"), first_lap=("lap_number", "min"),
        last_lap=("lap_number", "max"), laps=("lap_number", "size"), start_age=("tyre_age", "first"),
    )
    table["fresh"] = (table["start_age"] == 0).astype("boolean").mask(table["start_age"].isna())
    return table


def pit_visits(session: SessionData, details: RaceDetails, laps: pd.DataFrame, order: pd.DataFrame) -> pd.DataFrame:
    """피트에 들어간 랩, 정차 시간, 전후 순위. 타이어를 바꾸지 않은 통과도 넣는다."""
    used = analysis.within_distance(session, laps).set_index(["driver_number", "lap_number"])
    places = order.set_index(["driver_number", "lap_number"])["place"].to_dict()
    recorded = details.pit_stops.set_index(["driver_number", "lap_number"])
    found = []
    for driver, out_lap in used.index[used["out_lap"].astype(bool)]:
        in_lap = out_lap - 1
        if (driver, in_lap) not in used.index:
            continue
        before, after = used.loc[(driver, in_lap)], used.loc[(driver, out_lap)]
        record = recorded.loc[(driver, in_lap)] if (driver, in_lap) in recorded.index else None
        found.append(
            {
                "driver_number": int(driver), "in_lap": int(in_lap),
                "changed": before["stint"] != after["stint"],
                "stop_s": None if record is None else record["stop_duration"],
                "place_before": places.get((driver, in_lap - 1)),
                "place_after": places.get((driver, out_lap)),
                "slowed": bool(before["neutral"] or after["neutral"]),
            }
        )
    columns = ["driver_number", "in_lap", "changed", "stop_s", "place_before", "place_after", "slowed"]
    table = pd.DataFrame(found, columns=columns)
    return table.astype({"stop_s": float, "place_before": "Int64", "place_after": "Int64"})


def served_penalties(race_control: pd.DataFrame, visits: pd.DataFrame) -> dict[tuple[int, int], float | None]:
    """페널티를 채운 피트스탑과 더 서 있던 시간. 피트 통과와 잠깐 정지는 시간이 None이다.

    이행 기록은 피트스탑보다 몇 랩 늦게 온다. 시간 페널티는 그만큼 오래 서 있던 피트스탑에,
    나머지는 정차 시간이 없는 피트 통과에 연결한다. 한 번에 여러 개를 채웠으면 더한다.
    """
    usual = visits["stop_s"].median()
    served = {}
    for row in race_control.itertuples():
        match = _SERVED.search(row.message) if isinstance(row.message, str) else None
        if match is None or pd.isna(row.lap_number):
            continue
        near = visits[
            (visits["driver_number"] == int(match["number"]))
            & (visits["in_lap"] < row.lap_number) & (visits["in_lap"] >= row.lap_number - SERVED_DELAY_LAPS)
        ]
        seconds = float(match["seconds"]) if match["seconds"] else None
        for stop in near.sort_values("in_lap", ascending=False).itertuples():
            key = int(match["number"]), int(stop.in_lap)
            if seconds is None and pd.isna(stop.stop_s):
                served[key] = None
                break
            total = (served.get(key) or 0.0) + (seconds or 0.0)
            if seconds is not None and stop.stop_s - usual >= 0.7 * total:
                served[key] = total
                break
    return served


def _pit_background(
    stop, laps: dict, gaps: pd.DataFrame, changes: dict, worn: dict, limit: int | None, red: bool, slow: bool
) -> list[str]:
    """피트인할 때의 상황. 팀의 실제 의도는 데이터에 없으므로 배경으로만 쓴다.

    changes는 드라이버별로 타이어를 바꾼 랩, slow는 세이프티카나 VSC 때 들어갔는지다.
    """
    driver, lap = stop.driver_number, stop.in_lap
    before, after = laps[(driver, lap)], laps[(driver, lap + 1)]
    if not stop.changed:
        return ["타이어를 바꾸지 않음"]
    found = []
    if red:
        found.append("적기로 레이스가 멈춤")
    elif slow:
        found.append("세이프티카나 VSC로 손실이 줄어든 때")
    wet = [tyre in {"INTERMEDIATE", "WET"} for tyre in (before.compound, after.compound)]
    if before.compound and after.compound and wet[0] != wet[1]:
        found.append("노면 변화에 맞춘 타이어 교체")
    if limit and before.tyre_age + 1 >= limit - 1:
        found.append("타이어 사용 한도")
    if before.tyre_age * worn.get(before.compound, 0.0) >= WORN_S:
        found.append("타이어 성능 저하")
    if red or slow:
        return found
    near = gaps[(gaps["driver_number"] == driver) & (gaps["lap_number"] == lap - 1)]
    for other in near.itertuples():
        # 앞차가 이미 더 많이 바꿨으면 먼저 들어가 앞지르려는 상황이 아니다.
        theirs = sum(n <= lap for n in changes.get(other.rival, ()))
        if other.ahead and theirs <= sum(n < lap for n in changes[driver]):
            found.append("앞차를 노린 언더컷")
    # 경쟁자가 먼저 들어간 직후인지는 그 경쟁자가 들어가기 전의 간격으로 본다.
    for early in (lap - 2, lap - 1):
        close = gaps[(gaps["driver_number"] == driver) & (gaps["lap_number"] == early - 1)]
        if any(early in changes.get(other, ()) for other in close["rival"]):
            found.append("먼저 들어간 경쟁자에 대응")
            break
    return found


def pit_effects(
    session: SessionData, laps: pd.DataFrame, order: pd.DataFrame, visits: pd.DataFrame,
    served: dict[tuple[int, int], float | None],
) -> pd.DataFrame:
    """피트스탑마다 들어간 배경(추정)과 순위에 준 효과.

    나온 직후의 순위는 아직 들어가지 않은 차 때문에 늘 나빠 보인다. 그래서 10랩 안에 함께
    타이어를 바꾼 드라이버끼리, 둘 중 먼저 들어가기 전 랩과 둘 다 나와 한 랩을 더 달린
    랩의 순서를 비교한다. passed는 이 사이에 앞지른 드라이버, lost_to는 앞을 내준
    드라이버다. 두 번 멈춘 경쟁자는 가장 가까운 피트스탑으로 한 번만 센다. gained_s는
    들어가기 전 10초 안에 있던 경쟁자와의 간격을 얼마나 줄였는지의 중앙값이다. 트랙에서 추월한 효과도 조금 섞일 수 있다. unlucky는 자기는 정상 속도에서
    들어갔는데 앞을 내준 상대가 세이프티카나 VSC 때 들어갔는지다. stop_extra_s는 페널티
    시간을 뺀 값이다. halted는 적기로 레이스가 멈춘 동안 피트에 있었는지다.
    """
    columns = [
        "driver_number", "in_lap", "background", "compared", "passed", "lost_to", "gained_s",
        "unlucky", "penalty_s", "stop_extra_s", "traffic_s", "halted", "verdict", "reason",
    ]
    if visits.empty:
        return pd.DataFrame(columns=columns)
    by_lap = {(row.driver_number, row.lap_number): row for row in laps.itertuples()}
    ends = order.set_index(["driver_number", "lap_number"])["end"].to_dict()
    places = order.set_index(["driver_number", "lap_number"])["place"].to_dict()
    control = session.race_control
    called = control["message"].fillna("").str.startswith("RED FLAG").astype(bool)
    reds = pd.to_datetime(control.loc[called, "date"], utc=True)
    entries = visits.groupby("driver_number")["in_lap"].apply(set).to_dict()
    tyres = None if analysis.is_wet(session) else analysis.fit_race(analysis.within_distance(session, laps))
    worn = {} if tyres is None else {
        name: estimate.per_lap_s for name, estimate in tyres.degradation.items() if estimate.verdict == "저하 확인"
    }
    # 랩마다 바로 앞뒤 드라이버와의 간격
    ordered = order.sort_values(["lap_number", "place"])
    pairs = []
    for step in (1, -1):
        other = ordered.groupby("lap_number")[["driver_number", "end"]].shift(step)
        gap = (ordered["end"] - other["end"]).dt.total_seconds().abs()
        pairs.append(ordered[["driver_number", "lap_number"]].assign(rival=other["driver_number"], gap_s=gap, ahead=step == 1))
    gaps = pd.concat(pairs)
    gaps = gaps[gaps["gap_s"] <= RIVAL_GAP_S]
    usual = visits.loc[visits["changed"].astype(bool), "stop_s"].median()
    limit = simulate.TYRE_LAP_LIMIT.get(session.circuit)
    through = {key for key, seconds in served.items() if seconds is None}
    typical = laps["lap_duration"].median()
    spans = _slowed_spans(session, laps)
    dates, texts = pd.to_datetime(control["date"], utc=True), control["message"].fillna("")
    slowing = dates[texts.isin(["SAFETY CAR DEPLOYED", "VSC DEPLOYED"])]

    def entered_slow(driver: int, lap: int) -> bool:
        """피트에 들어간 때가 세이프티카나 VSC 중인지. 적기 구간은 중단되기 전까지만 본다."""
        entered = ends.get((driver, lap))
        if entered is None:
            return False
        for begin, end, red in spans:
            if red:
                end = reds[reds >= begin].min()
                begin = slowing[slowing >= begin].min()
            if pd.notna(begin) and begin <= entered < end:
                return True
        return False

    def halted(driver: int, lap: int) -> bool:
        """적기로 멈춘 동안 바꿨는지. 바꾸고 나온 뒤에 나온 적기는 해당하지 않는다."""
        begin, out = pd.to_datetime(by_lap[(driver, lap)].date_start, utc=True), ends.get((driver, lap))
        end = ends.get((driver, lap + 1))
        if pd.isna(begin) or out is None:
            return False
        if ((reds >= begin) & (reds <= out)).any():
            return True
        # 앞 랩에 적기가 나오고 이 랩이나 다음 랩에 오래 서 있던 경우
        earlier = (reds >= begin - pd.Timedelta(seconds=1.2 * typical)) & (reds < begin)
        return bool(earlier.any()) and end is not None and (end - begin).total_seconds() > 4 * typical

    changes = [stop for stop in visits.itertuples() if stop.changed and (stop.driver_number, stop.in_lap) not in through]
    halts = {(stop.driver_number, stop.in_lap) for stop in visits.itertuples() if halted(stop.driver_number, stop.in_lap)}
    stopped = halts & {(stop.driver_number, stop.in_lap) for stop in changes}
    slow = {(stop.driver_number, stop.in_lap) for stop in changes if entered_slow(stop.driver_number, stop.in_lap)} - stopped
    changed: dict[int, list[int]] = {}
    for stop in changes:
        changed.setdefault(stop.driver_number, []).append(stop.in_lap)
    found = []
    for stop in visits.itertuples():
        driver, lap = stop.driver_number, stop.in_lap
        red = (driver, lap) in stopped
        fine = served.get((driver, lap))
        # 피트 통과나 잠깐 정지를 채울 때는 타이어를 바꿨는지 확실하지 않다.
        if (driver, lap) in through:
            background = ["페널티 이행"]
        else:
            background = _pit_background(stop, by_lap, gaps, changed, worn, limit, red, (driver, lap) in slow)
        passed, lost, gained, compared, unlucky = [], [], [], 0, False
        rivals = changed if stop.changed and not red and (driver, lap) not in through else {}
        for rival, theirs_all in rivals.items():
            near = [n for n in theirs_all if abs(n - lap) <= CYCLE_LAPS and (rival, n) not in stopped]
            if rival == driver or not near:
                continue
            theirs = min(near, key=lambda n: abs(n - lap))
            first, last = min(lap, theirs) - 1, max(lap, theirs) + 2
            spans = [(name, number) for name in (driver, rival) for number in (first, last)]
            if any(span not in ends for span in spans):
                continue
            # 그 사이 어느 쪽이든 한 번 더 들어갔으면 비교할 수 없다.
            if any(sum(first <= n <= last for n in entries[name]) != 1 for name in (driver, rival)):
                continue
            compared += 1
            was_ahead = places[(driver, first)] < places[(rival, first)]
            is_ahead = places[(driver, last)] < places[(rival, last)]
            if is_ahead and not was_ahead:
                passed.append(int(rival))
            elif was_ahead and not is_ahead:
                lost.append(int(rival))
                unlucky |= (rival, theirs) in slow and (driver, lap) not in slow
            before = (ends[(driver, first)] - ends[(rival, first)]).total_seconds()
            if abs(before) <= 10:
                gained.append(before - (ends[(driver, last)] - ends[(rival, last)]).total_seconds())
        ahead = [
            other.gap_s for other in gaps[(gaps["driver_number"] == driver) & (gaps["lap_number"] == lap + 1)].itertuples()
            if other.ahead and other.gap_s <= TRAFFIC_S and not by_lap[(driver, lap + 1)].neutral
        ]
        extra = stop.stop_s - usual - (fine or 0.0)
        reason = None
        if (driver, lap) in through:
            verdict, reason = "평가하지 않음", "페널티를 채우려고 들어간 피트스탑입니다."
        elif not stop.changed:
            verdict, reason = "평가하지 않음", "타이어를 바꾸지 않은 피트 통과입니다."
        elif red:
            verdict, reason = "판단 불가", "적기로 멈춘 동안 바꿔 시간 손실을 비교할 수 없습니다."
        elif not compared:
            verdict, reason = "판단 불가", f"{CYCLE_LAPS}랩 안에 함께 피트스탑한 비교 대상이 없습니다."
        elif len(passed) > len(lost):
            verdict = "순위를 올림"
        elif len(passed) < len(lost):
            verdict = "순위를 잃음"
        else:
            verdict = "순위 효과 없음"
        found.append(
            (driver, lap, tuple(background), compared, tuple(passed), tuple(lost),
             float(np.median(gained)) if gained else None,
             unlucky, fine, extra if stop.changed and not red and extra >= SLOW_STOP_S else None,
             ahead[0] if ahead else None, (driver, lap) in halts, verdict, reason)
        )
    table = pd.DataFrame(found, columns=columns)
    table["reason"] = pd.Series([row[-1] for row in found], dtype=object)
    return table.astype({"gained_s": float, "penalty_s": float, "stop_extra_s": float, "traffic_s": float})


def driver_strategies(session: SessionData, laps: pd.DataFrame) -> pd.DataFrame:
    """완주한 드라이버의 전략, 같은 선택을 한 인원, 가장 빠른 전략과의 시간 차이.

    slower_s는 계산으로 가장 빠른 1·2스톱 전략보다 더 걸린 시간이고, 음수면 실제 전략이
    빠르다. 계산할 수 없으면 reason에 이유를 적는다. 차이가 ci95_s 이하면 우열을 가릴 수 없다.
    """
    try:
        actual = simulate.actual_strategies(session, laps)
    except simulate.NotEnoughDataError:  # 결승 결과가 없다
        return pd.DataFrame(
            columns=["driver_number", "position", "compounds", "in_laps", "stops", "same_start", "same_order", "slower_s", "ci95_s", "reason"]
        )
    table = actual[["driver_number", "position", "compounds", "in_laps", "stops"]].copy()
    first = actual["compounds"].str[0]
    table["same_start"] = first.map(first.value_counts())
    table["same_order"] = actual["compounds"].map(actual["compounds"].value_counts())
    table["slower_s"], table["ci95_s"], table["reason"] = None, None, None
    try:
        model = simulate.model_from_race(session, laps)
    except simulate.NotEnoughDataError as error:
        table["reason"] = str(error)
        return table
    plans = [plan for stops in (1, 2) if (plan := simulate.best_plan(model, stops))]
    if not plans:
        table["reason"] = "자료로 확인된 타이어 수명 안에서는 완주하는 조합이 없습니다."
        return table
    best = min(plans, key=lambda plan: simulate.plan_time(model, plan.compounds, plan.stint_laps))
    stops = analysis.find_stops(laps)
    slowed = set(stops.loc[~stops["green"].astype(bool), "driver_number"])
    for index, row in actual.iterrows():
        reason = simulate.not_comparable(model, row, row["driver_number"] in slowed)
        if reason:
            table.loc[index, "reason"] = reason
            continue
        table.loc[index, ["slower_s", "ci95_s"]] = simulate.plan_difference(
            model, (row["compounds"], row["stint_laps"]), (best.compounds, best.stint_laps)
        )
    return table


# --- 퀄리파잉, 팀 동료, 챔피언십 -----------------------------------------------------


def qualifying_table(records: ReviewRecords) -> pd.DataFrame:
    """Q1·Q2·Q3 기록. gap_s는 마지막으로 달린 구간(segment)의 가장 빠른 기록과의 차이다."""
    table = records.qualifying[["driver_number", "position"]].copy()
    times = [
        [*row, None, None, None][:3] if isinstance(row, list) else [None] * 3
        for row in records.qualifying["durations_s"]
    ]
    parts = pd.DataFrame(times, columns=["q1_s", "q2_s", "q3_s"], index=table.index).astype(float)
    table = table.join(parts)
    fastest = parts.min()
    segments, gaps = [], []
    for row in parts.to_dict("records"):
        reached = [name for name, value in row.items() if pd.notna(value)]
        segments.append(reached[-1][:2].upper() if reached else None)
        gaps.append(row[reached[-1]] - fastest[reached[-1]] if reached else None)
    table["segment"], table["gap_s"] = pd.Series(segments, index=table.index, dtype=object), gaps
    table["gap_s"] = table["gap_s"].astype(float)
    return table


def race_pace(session: SessionData, laps: pd.DataFrame) -> pd.DataFrame:
    """타이어와 연료 차이를 뺀 드라이버별 한 랩 속도(pace_s)와 95% 오차(ci95_s).

    트래픽의 영향은 남아 있다. 타이어 보정값 자체의 오차는 들어 있지 않다.
    """
    used = analysis.within_distance(session, laps)
    tyres = None if analysis.is_wet(session) else analysis.fit_race(used)
    if tyres is None or not tyres.offset_s:
        return pd.DataFrame(columns=["pace_s", "ci95_s"], dtype=float)
    used = used[used["clean"] & used["compound"].isin(list(tyres.offset_s))]
    slopes = {name: estimate.per_lap_s for name, estimate in tyres.degradation.items()}
    pace = (
        used["lap_duration"] - used["compound"].map(tyres.offset_s).astype(float)
        - used["compound"].map(slopes).astype(float) * used["tyre_age"]
        + tyres.fuel_per_lap_s * used["lap_number"]
    )
    found = {}
    for driver, mine in pace.groupby(used["driver_number"]):
        if len(mine) < MIN_PACE_LAPS:
            continue
        blocks = mine.groupby(np.arange(len(mine)) // PACE_BLOCK).median()
        found[driver] = mine.median(), _t95(len(blocks)) * blocks.std() / np.sqrt(len(blocks))
    return pd.DataFrame.from_dict(found, orient="index", columns=["pace_s", "ci95_s"], dtype=float)


def team_mates(details: RaceDetails, records: ReviewRecords, pace: pd.DataFrame) -> pd.DataFrame:
    """같은 팀 두 드라이버의 비교. 최종 순위가 높은 쪽이 first다.

    차이는 모두 second에서 first를 뺀 값이라, 양수면 first가 빠르다. 퀄리파잉은 둘 다
    달린 마지막 구간에서 비교한다. 레이스 속도 차이가 pace_ci95_s 이하면 우열을 가릴 수 없다.
    """
    laps = qualifying_table(records).set_index("driver_number")
    place = details.results.set_index("driver_number")["position"]
    points = records.points.set_index("driver_number")["points"]
    found = []
    for team, group in details.drivers.groupby("team_name"):
        numbers = [number for number in group["driver_number"] if number in place.index]
        if len(numbers) != 2:
            continue
        first, second = sorted(numbers, key=lambda n: (pd.isna(place[n]), place[n]))
        segment = gap = None
        if first in laps.index and second in laps.index:
            for name in ("Q3", "Q2", "Q1"):
                pair = laps.loc[[first, second], f"{name.lower()}_s"]
                if pair.notna().all():
                    segment, gap = name, float(pair[second] - pair[first])
                    break
        both = first in pace.index and second in pace.index
        found.append(
            {
                "team": team, "first": int(first), "second": int(second),
                "segment": segment, "qualifying_gap_s": gap,
                "first_position": place[first], "second_position": place[second],
                "first_points": points.get(first), "second_points": points.get(second),
                "pace_gap_s": pace.loc[second, "pace_s"] - pace.loc[first, "pace_s"] if both else None,
                "pace_ci95_s": np.hypot(*pace.loc[[first, second], "ci95_s"]) if both else None,
            }
        )
    columns = [
        "team", "first", "second", "segment", "qualifying_gap_s", "first_position", "second_position",
        "first_points", "second_points", "pace_gap_s", "pace_ci95_s",
    ]
    table = pd.DataFrame(found, columns=columns)
    table = table.astype(
        {
            "first_position": "Int64", "second_position": "Int64",
            "qualifying_gap_s": float, "pace_gap_s": float, "pace_ci95_s": float,
        }
    )
    table["segment"] = pd.Series([row["segment"] for row in found], dtype=object)
    return table.sort_values("first_position", ignore_index=True)


def championship(table: pd.DataFrame) -> pd.DataFrame:
    """레이스 전후의 순위와 포인트. moved가 양수면 올라간 것이다."""
    change = table.copy()
    for column in ("position_start", "position_current"):
        change[column] = change[column].astype("Int64")
    change["moved"] = change["position_start"] - change["position_current"]
    change["scored"] = change["points_current"] - change["points_start"]
    return change


# --- 기록 카드 -----------------------------------------------------------------


@dataclass(frozen=True)
class Highlights:
    """없는 기록은 None이다."""

    fastest_lap: tuple[int, int, float] | None  # 드라이버, 랩, 초
    fastest_stop: tuple[int, int, float] | None
    air_c: float | None
    track_c: float | None
    wet: bool  # 레이스 동안 비 기록이 있거나 젖은 노면용 타이어를 썼다


def highlights(session: SessionData, records: ReviewRecords, laps: pd.DataFrame, visits: pd.DataFrame) -> Highlights:
    timed = analysis.within_distance(session, laps).dropna(subset=["lap_duration"])
    lap = stop = None
    if len(timed):
        best = timed.loc[timed["lap_duration"].idxmin()]
        lap = int(best["driver_number"]), int(best["lap_number"]), float(best["lap_duration"])
    stopped = visits[visits["changed"].astype(bool)].dropna(subset=["stop_s"])
    if len(stopped):
        best = stopped.loc[stopped["stop_s"].idxmin()]
        stop = int(best["driver_number"]), int(best["in_lap"]), float(best["stop_s"])
    during = analysis.while_running(session, records.weather)
    air, track = (during[name].astype(float).mean() for name in ("air_temperature", "track_temperature"))
    return Highlights(
        lap, stop, None if pd.isna(air) else float(air), None if pd.isna(track) else float(track),
        analysis.is_wet(session),
    )


# --- 리뷰 하나로 묶기 -------------------------------------------------------------


@dataclass(frozen=True)
class Review:
    order: pd.DataFrame
    changes: pd.DataFrame
    overtakes: pd.DataFrame
    pressure: pd.DataFrame
    lead_changes: pd.DataFrame
    interruptions: pd.DataFrame
    penalties: pd.DataFrame
    retirements: pd.DataFrame
    stints: pd.DataFrame
    visits: pd.DataFrame
    pit_effects: pd.DataFrame
    strategies: pd.DataFrame
    undercuts: pd.DataFrame
    points: pd.Series  # 드라이버 번호별 결승 포인트
    qualifying: pd.DataFrame
    team_mates: pd.DataFrame
    drivers_standing: pd.DataFrame
    teams_standing: pd.DataFrame
    highlights: Highlights


def build(session: SessionData, details: RaceDetails, records: ReviewRecords, laps: pd.DataFrame) -> Review:
    """laps는 annotate_laps의 결과다."""
    laps = repair_starts(laps)
    order = lap_order(session, laps, details.positions)
    visits = pit_visits(session, details, laps, order)
    used = analysis.within_distance(session, laps)
    return Review(
        order=order,
        changes=position_changes(details, records),
        overtakes=key_overtakes(session, laps, order, records.overtakes),
        pressure=pressure(order),
        lead_changes=lead_changes(order, start_positions(details, records)),
        interruptions=interruptions(details.race_control),
        penalties=penalties(details.race_control),
        retirements=retirements(details),
        stints=tyre_stints(session, laps),
        visits=visits,
        pit_effects=pit_effects(
            session, used, order, visits, served_penalties(details.race_control, visits)
        ),
        strategies=driver_strategies(session, laps),
        undercuts=analysis.undercuts(used, analysis.find_stops(used)),
        points=records.points.set_index("driver_number")["points"],
        qualifying=qualifying_table(records),
        team_mates=team_mates(details, records, race_pace(session, laps)),
        drivers_standing=championship(records.championship_drivers),
        teams_standing=championship(records.championship_teams),
        highlights=highlights(session, records, laps, visits),
    )
