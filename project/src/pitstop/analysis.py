"""피트 손실 시간, 타이어 성능 저하, 언더컷 효과를 계산한다.

시간은 모두 초, 성능 저하와 연료 효과는 랩당 초다. DB를 읽지 않는 순수 계산만 둔다.
"""

import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from pitstop.data import SessionData

DRY = ("SOFT", "MEDIUM", "HARD")
MIN_RUN = {"SOFT": 3, "MEDIUM": 5, "HARD": 5}  # 이보다 짧은 연속 주행은 쓰지 않는다
MIN_STINTS = 3
MIN_STOPS = 5
SLOW_LAP = 1.05  # 드라이버 중앙값보다 이만큼 느리면 정상 주행으로 보지 않는다
UNDERCUT_MAX_GAP = 3.0
UNDERCUT_MAX_LAPS = 5
NEGLIGIBLE_S = 0.03  # 20랩을 달려도 0.6초인 저하. 이보다 작으면 없는 것으로 본다
Z95 = 1.96
# 표본이 적을수록 넓어지는 95% 구간의 배수(t분포). 키는 자유도다.
T95 = {
    1: 12.71, 2: 4.30, 3: 3.18, 4: 2.78, 5: 2.57, 6: 2.45, 7: 2.36, 8: 2.31, 9: 2.26,
    10: 2.23, 12: 2.18, 15: 2.13, 20: 2.09, 30: 2.04, 60: 2.00,
}


def _t95(clusters: int) -> float:
    """표에 없는 자유도는 바로 아래 값을 써서 구간을 좁게 잡지 않는다."""
    return T95[max(key for key in T95 if key <= max(clusters - 1, 1))]


# --- 랩 정리 -----------------------------------------------------------------


def neutral_windows(race_control: pd.DataFrame, lap_s: float) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """세이프티카, VSC, 적기로 정상 속도를 낼 수 없던 시간대를 찾는다."""

    def seconds(value: float) -> pd.Timedelta:
        return pd.Timedelta(seconds=value)

    windows = []
    started: dict[str, pd.Timestamp] = {}
    ordered = race_control.sort_values("seq")
    for row in ordered.assign(message=ordered["message"].fillna("")).itertuples():
        message = row.message
        if message == "SAFETY CAR DEPLOYED":
            if "vsc" in started:  # VSC가 세이프티카로 바뀌면 종료 메시지가 없다
                windows.append((started.pop("vsc"), row.date))
            started.setdefault("sc", row.date)
        elif message == "SAFETY CAR IN THIS LAP" and "sc" in started:
            # 이 랩이 끝나야 재시작한다.
            windows.append((started.pop("sc"), row.date + seconds(1.2 * lap_s)))
        elif message == "VSC DEPLOYED":
            started.setdefault("vsc", row.date)
        elif message == "VSC ENDING" and "vsc" in started:
            windows.append((started.pop("vsc"), row.date + seconds(20)))
        elif message == "RED FLAG" or message.startswith("RED FLAG - "):
            started.setdefault("red", row.date)
        elif (match := re.search(r"WILL RESUME AT \d+:(\d+)", message)) and "red" in started:
            # 재개 시각은 현지 시각이라 분만 비교한다.
            wait = (int(match[1]) - row.date.minute) % 60
            end = row.date + pd.Timedelta(minutes=wait) + seconds(3 * lap_s)
            windows.append((started.pop("red") - seconds(2 * lap_s), end))
            # 적기 전에 나온 세이프티카와 VSC는 중단과 함께 끝난다.
            windows += [(started.pop(kind), end) for kind in ("sc", "vsc") if kind in started]
        elif message.endswith("WILL NOT BE RESUMED") and "red" in started:
            windows.append((started.pop("red") - seconds(2 * lap_s), row.date))
    if started:
        last = race_control["date"].max()
        windows += [(start, last) for start in started.values()]
    return windows


def annotate_laps(session: SessionData) -> pd.DataFrame:
    """랩마다 타이어, 사용 랩 수, 정상 주행 여부(clean)를 붙인다.

    OpenF1의 타이어 교체 랩은 일부 레이스에서 한 랩씩 어긋난다. 피트아웃 랩 표시가
    가장 정확하므로 앞뒤 한 랩 안에 있으면 그 랩을 교체 시점으로 삼는다.
    """
    laps = session.laps.sort_values(["driver_number", "lap_number"]).reset_index(drop=True)
    laps["lap_duration"] = laps["lap_duration"].astype(float)
    laps["out_lap"] = laps["is_pit_out_lap"].astype(bool)
    following = laps.groupby("driver_number")[["lap_number", "out_lap"]].shift(-1)
    laps["in_lap"] = (following["out_lap"] == True) & (  # noqa: E712
        following["lap_number"] == laps["lap_number"] + 1
    )

    typical = laps["lap_duration"].median()
    start = pd.to_datetime(laps["date_start"], utc=True)
    end = start + pd.to_timedelta(laps["lap_duration"].fillna(typical), unit="s")
    laps["neutral"] = False
    for begin, finish in neutral_windows(session.race_control, typical):
        laps["neutral"] |= (start < finish) & (end > begin)

    laps["compound"] = None
    laps["tyre_age"] = np.nan
    laps["stint"] = 0
    known = session.stints.sort_values("stint_number").astype(
        {"lap_start": float, "lap_end": float, "tyre_age_at_start": float}
    )
    for driver, stints in known.groupby("driver_number"):
        mine = laps["driver_number"] == driver
        out_laps = laps.loc[mine & laps["out_lap"], "lap_number"]
        previous_end = 0.0
        for stint in stints.itertuples():
            first, compound = stint.lap_start, stint.compound
            if np.isnan(first):  # 교체 시점을 모르면 그 구간은 타이어를 모르는 것으로 둔다
                first, compound = previous_end + 1, None
            previous_end = first if np.isnan(stint.lap_end) else stint.lap_end
            nearby = out_laps[(out_laps - first).abs() <= 1]
            if stint.stint_number > 1 and len(nearby):
                first = nearby.loc[(nearby - first).abs().idxmin()]
            rows = mine & (laps["lap_number"] >= first)
            laps.loc[rows, "compound"] = compound
            laps.loc[rows, "tyre_age"] = (
                laps.loc[rows, "lap_number"] - first + stint.tyre_age_at_start
            )
            laps.loc[rows, "stint"] = stint.stint_number

    laps["clean"] = (
        laps["lap_duration"].notna()
        & laps["compound"].isin(DRY)
        & laps["tyre_age"].notna()
        & ~laps["neutral"]
        & ~laps["in_lap"]
        & ~laps["out_lap"]
        & (laps["lap_number"] > 1)
    )
    median = laps["lap_duration"].where(laps["clean"]).groupby(laps["driver_number"]).transform("median")
    laps["clean"] &= laps["lap_duration"] <= SLOW_LAP * median
    return laps


def within_distance(session: SessionData, laps: pd.DataFrame) -> pd.DataFrame:
    """드라이버마다 공식 완주 랩까지만 남긴다. 랩 데이터에는 결승선 뒤의 랩이 섞여 있다."""
    if "number_of_laps" not in session.session_results:
        return laps
    official = session.session_results.set_index("driver_number")["number_of_laps"].dropna()
    if official.empty:
        return laps
    limit = laps["driver_number"].map(official).astype(float).fillna(float(official.max()))
    return laps[laps["lap_number"] <= limit]


def while_running(session: SessionData, weather: pd.DataFrame) -> pd.DataFrame:
    """첫 랩을 시작한 때부터 마지막 드라이버가 마지막 랩을 마칠 때까지의 날씨 기록."""
    laps = within_distance(session, session.laps)
    start = pd.to_datetime(laps["date_start"], utc=True)
    end = start + pd.to_timedelta(laps["lap_duration"].astype(float).fillna(0), unit="s")
    return weather[pd.to_datetime(weather["date"], utc=True).between(start.min(), end.max())]


def is_wet(session: SessionData) -> bool:
    """달리는 동안 비 기록이 있거나 젖은 노면용 타이어를 쓴 세션인지 본다."""
    wet_tyres = session.stints["compound"].isin(["INTERMEDIATE", "WET"]).any()
    rain = while_running(session, session.weather)["rainfall"].astype(float)
    return bool(wet_tyres or (rain > 0).any())


# --- 피트 손실 ----------------------------------------------------------------


@dataclass(frozen=True)
class PitLoss:
    """green_stops가 MIN_STOPS보다 적으면 median_s는 None이다(표본 부족)."""

    median_s: float | None
    q1_s: float | None
    q3_s: float | None
    green_stops: int
    lane_median_s: float | None  # 피트레인 통과 시간. 표본이 부족할 때 참고용


def find_stops(laps: pd.DataFrame) -> pd.DataFrame:
    """타이어를 바꾼 피트스탑과 잃은 시간을 찾는다.

    손실은 인 랩과 아웃 랩의 합에서 앞뒤 정상 랩 두 개분을 뺀 값이다.
    타이어를 바꾸지 않은 피트 통과(페널티 등)는 넣지 않는다.
    """
    stops = []
    for driver, group in laps.groupby("driver_number"):
        by_lap = group.set_index("lap_number")
        for out_lap in by_lap.index[by_lap["out_lap"]]:
            in_lap = out_lap - 1
            if in_lap not in by_lap.index:
                continue
            before, after = by_lap.loc[in_lap], by_lap.loc[out_lap]
            if before["stint"] == after["stint"]:
                continue
            pace = by_lap.loc[by_lap["clean"], "lap_duration"]
            earlier = pace[(pace.index < in_lap) & (pace.index >= in_lap - 5)].tail(3)
            later = pace[(pace.index > out_lap) & (pace.index <= out_lap + 5)].head(3)
            green = not (before["neutral"] or after["neutral"])
            loss = np.nan
            if green and len(earlier) >= 2 and len(later) >= 2:
                loss = (
                    before["lap_duration"] + after["lap_duration"] - earlier.median() - later.median()
                )
            stops.append(
                {
                    "driver_number": driver,
                    "in_lap": int(in_lap),
                    "from_compound": before["compound"],
                    "to_compound": after["compound"],
                    "green": bool(green),
                    "loss_s": loss,
                }
            )
    columns = ["driver_number", "in_lap", "from_compound", "to_compound", "green", "loss_s"]
    return pd.DataFrame(stops, columns=columns)


def pit_loss(stops: pd.DataFrame, pit_stops: pd.DataFrame) -> PitLoss:
    losses = stops["loss_s"].dropna().astype(float)
    lane = pit_stops["lane_duration"].dropna().astype(float)
    lane = lane[lane < 60]  # 적기 때 피트에 서 있던 시간을 뺀다
    lane_median = float(lane.median()) if len(lane) else None
    if len(losses) < MIN_STOPS:
        return PitLoss(None, None, None, len(losses), lane_median)
    q1, median, q3 = losses.quantile([0.25, 0.5, 0.75])
    return PitLoss(float(median), float(q1), float(q3), len(losses), lane_median)


# --- 타이어 성능 저하 -----------------------------------------------------------


@dataclass(frozen=True)
class Degradation:
    per_lap_s: float
    ci95_s: float
    stints: int
    laps: int
    max_age: int  # 관측된 가장 오래된 타이어. 이 범위를 넘는 예측은 하지 않는다
    source: str

    @property
    def verdict(self) -> str:
        if self.per_lap_s - self.ci95_s > 0:
            return "저하 확인"
        if self.per_lap_s + self.ci95_s < 0:
            return "판단 불가"  # 닳을수록 빨라질 수는 없다. 다른 요인이 섞였다
        if self.per_lap_s + self.ci95_s <= NEGLIGIBLE_S:
            return "뚜렷한 저하 없음"
        return "판단 불가"  # 오차가 커서 저하가 있는지 알 수 없다


@dataclass(frozen=True)
class TyreModel:
    """기준 타이어 대비 새 타이어의 속도 차이와 랩당 성능 저하."""

    degradation: dict[str, Degradation]
    offset_s: dict[str, float] = field(default_factory=dict)
    fuel_per_lap_s: float | None = None  # 연료가 줄고 노면이 좋아지며 빨라지는 정도
    fuel_ci95_s: float | None = None
    residual_s: float | None = None
    # 기준 차이와 저하의 공분산. 순서는 타이어별 offset_s, 타이어별 per_lap_s다.
    # 오차를 구하는 두 방식의 값이며, 쓰는 쪽에서 큰 값을 고른다.
    covariances: tuple[np.ndarray, ...] = field(default=(), repr=False, compare=False)


def _least_squares(
    design: np.ndarray, target: np.ndarray, clusters: np.ndarray
) -> tuple[np.ndarray, tuple[np.ndarray, np.ndarray], np.ndarray]:
    """계수, 두 방식의 공분산, 잔차.

    같은 스틴트의 랩끼리는 비슷하므로 묶어서 오차를 구한다. 스틴트가 적으면 이 값이
    실제보다 작게 나오므로 일반 공분산도 함께 주고, _errors가 큰 쪽을 쓴다.
    """
    beta, *_ = np.linalg.lstsq(design, target, rcond=None)
    residual = target - design @ beta
    bread = np.linalg.inv(design.T @ design)
    meat = np.zeros_like(bread)
    names = np.unique(clusters)
    for name in names:
        score = design[clusters == name].T @ residual[clusters == name]
        meat += np.outer(score, score)
    correction = len(names) / max(len(names) - 1, 1)
    clustered = bread @ meat @ bread * correction
    freedom = max(len(target) - design.shape[1], 1)
    ordinary = bread * (residual @ residual) / freedom
    return beta, (clustered, ordinary), residual


def _errors(covariances: tuple[np.ndarray, ...]) -> np.ndarray:
    return np.sqrt(np.max([np.diag(matrix) for matrix in covariances], axis=0))


def fit_race(
    laps: pd.DataFrame,
    fuel_per_lap_s: float | None = None,
    min_run: dict[str, int] = MIN_RUN,
    source: str = "결승",
) -> TyreModel | None:
    """랩타임 = 드라이버 속도 + 타이어 차이 + 성능 저하 × 사용 랩 − 연료 효과 × 랩.

    드라이버마다 교체 시점이 달라 성능 저하와 연료 효과를 나눌 수 있다. 나눌 수
    없으면 None이다. 타이어를 바꾼 드라이버가 없으면 타이어 차이는 드라이버 속도와
    구분할 수 없어 offset_s를 비운다. fuel_per_lap_s를 주면 그 값으로 고정해 결과가 달라지는지 본다.
    """
    used = laps[laps["clean"]].copy()
    used["run"] = used["driver_number"].astype(str) + "-" + used["stint"].astype(str)
    size = used.groupby("run")["lap_number"].transform("size")
    used = used[size >= used["compound"].map(min_run).astype(float)]
    counts = used.groupby("compound")["run"].nunique()
    compounds = [compound for compound in DRY if counts.get(compound, 0) >= MIN_STINTS]
    used = used[used["compound"].isin(compounds)]
    if used.empty:
        return None

    for attempt in range(3):
        drivers = used["driver_number"].unique()
        columns = [used["driver_number"] == driver for driver in drivers]
        compared = []
        for compound in compounds[1:]:
            candidate = [*columns, used["compound"] == compound]
            if np.linalg.matrix_rank(np.column_stack(candidate).astype(float)) == len(candidate):
                columns = candidate
                compared.append(compound)
        first_slope = len(columns)
        columns += [used["tyre_age"] * (used["compound"] == compound) for compound in compounds]
        target = used["lap_duration"].to_numpy(float)
        if fuel_per_lap_s is None:
            columns.append(-used["lap_number"])
        else:
            target = target + fuel_per_lap_s * used["lap_number"].to_numpy(float)
        design = np.column_stack([np.asarray(column, dtype=float) for column in columns])
        if len(used) <= design.shape[1] or np.linalg.matrix_rank(design) < design.shape[1]:
            return None
        beta, covariances, residual = _least_squares(design, target, used["run"].to_numpy())
        # 실수나 트래픽으로 튄 랩을 뺀다.
        centre = np.median(residual)
        spread = 1.4826 * np.median(np.abs(residual - centre))
        keep = np.abs(residual - centre) <= max(3.5 * spread, 1e-6)
        if keep.all() or attempt == 2:
            break
        used = used[keep]

    error = _errors(covariances)
    degradation = {}
    for index, compound in enumerate(compounds):
        mine = used[used["compound"] == compound]
        degradation[compound] = Degradation(
            float(beta[first_slope + index]),
            float(_t95(mine["run"].nunique()) * error[first_slope + index]),
            int(mine["run"].nunique()),
            len(mine),
            int(mine["tyre_age"].max()),
            source,
        )
    offsets = {}
    shared = ()
    if compared == compounds[1:]:
        offsets = {compounds[0]: 0.0}
        offsets |= {c: float(beta[len(drivers) + i]) for i, c in enumerate(compared)}
        # 드라이버와 연료 항을 뺀 부분. 기준 타이어의 차이는 0이라 첫 행과 열은 0이다.
        chosen = np.arange(len(drivers), first_slope + len(compounds))
        shared = tuple(
            np.pad(matrix[np.ix_(chosen, chosen)], ((1, 0), (1, 0))) for matrix in covariances
        )
    estimated = fuel_per_lap_s is None
    return TyreModel(
        degradation,
        offsets,
        float(beta[-1]) if estimated else fuel_per_lap_s,
        float(_t95(used["run"].nunique()) * error[-1]) if estimated else None,
        float(residual.std()),
        shared,
    )


def fit_long_runs(
    laps: pd.DataFrame,
    fuel_per_lap_s: float,
    fuel_error_s: float = 0.02,
    min_run: dict[str, int] = MIN_RUN,
    source: str = "프랙티스",
) -> dict[str, Degradation]:
    """프랙티스에서 비슷한 페이스로 이어 달린 구간으로 성능 저하를 추정한다.

    연료량을 알 수 없어 연료 효과를 가정값으로 더하고, 그 불확실성만큼 오차를 넓힌다.
    """
    usable = laps[
        laps["lap_duration"].notna()
        & laps["compound"].isin(DRY)
        & laps["tyre_age"].notna()
        & ~laps["in_lap"]
        & ~laps["out_lap"]
        & ~laps["neutral"]
    ].sort_values(["driver_number", "lap_number"])
    # 랩이 끊기거나 앞 랩과 2% 넘게 차이 나면 새 구간으로 본다(전력 주행과 냉각 랩 분리).
    previous = usable.groupby(["driver_number", "stint"])[["lap_number", "lap_duration"]].shift()
    broken = (usable["lap_number"] - previous["lap_number"] != 1) | (
        (usable["lap_duration"] / previous["lap_duration"] - 1).abs() > 0.02
    )
    usable = usable.assign(run=broken.cumsum())
    size = usable.groupby("run")["lap_number"].transform("size")
    usable = usable[size >= usable["compound"].map(min_run).astype(float)]

    result = {}
    for compound, group in usable.groupby("compound"):
        runs = group["run"].nunique()
        if runs < MIN_STINTS:
            continue
        by_run = group.groupby("run")
        age = group["tyre_age"] - by_run["tyre_age"].transform("mean")
        pace = group["lap_duration"] - by_run["lap_duration"].transform("mean")
        beta, covariances, _ = _least_squares(
            age.to_numpy(float)[:, None], pace.to_numpy(float), group["run"].to_numpy()
        )
        result[compound] = Degradation(
            float(beta[0]) + fuel_per_lap_s,
            float(np.hypot(_t95(runs) * _errors(covariances)[0], Z95 * fuel_error_s)),
            int(runs),
            len(group),
            int(group["tyre_age"].max()),
            source,
        )
    return result


# --- 한 랩 속도 ----------------------------------------------------------------


def compound_pace_gap(laps: pd.DataFrame, faster: str, slower: str) -> tuple[float, int] | None:
    """같은 드라이버의 최고 기록으로 구한 타이어 간 한 랩 속도 차이와 드라이버 수.

    1~2랩짜리 짧은 주행도 쓴다. 비교할 드라이버가 5명보다 적으면 None이다.
    """
    timed = laps[laps["lap_duration"].notna() & ~laps["in_lap"] & ~laps["out_lap"] & ~laps["neutral"]]
    best = timed.pivot_table(
        index="driver_number", columns="compound", values="lap_duration", aggfunc="min"
    )
    if faster not in best or slower not in best:
        return None
    gap = (best[slower] - best[faster]).dropna()
    return (float(gap.median()), len(gap)) if len(gap) >= 5 else None


# --- 언더컷과 오버컷 -------------------------------------------------------------


def undercuts(laps: pd.DataFrame, stops: pd.DataFrame) -> pd.DataFrame:
    """가까이 달리던 두 드라이버의 피트 시점 차이로 얻은 시간을 구한다.

    뒤따르던 드라이버(chaser)가 먼저 들어가면 언더컷, 나중에 들어가면 오버컷이다.
    gained_s는 chaser가 줄인 시간이고, passed는 두 피트스탑 뒤에 앞섰는지다.
    """
    starts = laps.assign(date_start=pd.to_datetime(laps["date_start"], utc=True)).pivot(
        index="lap_number", columns="driver_number", values="date_start"
    )
    neutral = laps.pivot(index="lap_number", columns="driver_number", values="neutral")
    # 타이어를 바꾸지 않은 페널티 통과도 세야 하므로 stops가 아니라 랩에서 찾는다.
    in_laps = laps[laps["in_lap"]].groupby("driver_number")["lap_number"].apply(set).to_dict()
    green = stops[stops["green"]]
    found = []
    for first in green.itertuples():
        for second in green.itertuples():
            wait = second.in_lap - first.in_lap
            if first.driver_number == second.driver_number or not 1 <= wait <= UNDERCUT_MAX_LAPS:
                continue
            after = second.in_lap + 2  # 두 번째 드라이버의 아웃 랩이 끝난 시점
            pair = [first.driver_number, second.driver_number]
            if first.in_lap not in starts.index or after not in starts.index:
                continue
            times = starts.loc[[first.in_lap, after], pair]
            span = neutral.loc[first.in_lap : after - 1, pair]
            if times.isna().any(axis=None) or (span == True).any(axis=None):  # noqa: E712
                continue
            # 그 사이 어느 쪽이든 한 번 더 들어갔으면 비교할 수 없다.
            if any(
                sum(first.in_lap <= lap < after for lap in in_laps[driver]) != 1 for driver in pair
            ):
                continue
            # 양수면 먼저 들어간 드라이버가 뒤에 있다.
            before_gap, after_gap = (
                (times[pair[0]] - times[pair[1]]).dt.total_seconds().to_numpy(float)
            )
            if before_gap == 0 or abs(before_gap) > UNDERCUT_MAX_GAP:
                continue
            undercut = before_gap > 0
            chaser, leader = pair if undercut else pair[::-1]
            gap = abs(before_gap)
            later = after_gap if undercut else -after_gap
            found.append(
                {
                    "kind": "언더컷" if undercut else "오버컷",
                    "chaser": chaser,
                    "leader": leader,
                    "first_in_lap": first.in_lap,
                    "laps_apart": wait,
                    "gap_before_s": gap,
                    "gained_s": gap - later,
                    "passed": bool(later < 0),
                }
            )
    columns = [
        "kind", "chaser", "leader", "first_in_lap", "laps_apart", "gap_before_s", "gained_s", "passed",
    ]
    return pd.DataFrame(found, columns=columns)
