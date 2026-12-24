"""1스톱과 2스톱 전략을 모두 계산해 비교하고, 결승 전 자료로 전략을 예측한다.

세이프티카와 트래픽이 없는 레이스를 가정한다. 연료 효과는 어떤 전략이든 같아서
비교할 때 상쇄된다. DB를 읽지 않는 순수 계산만 둔다.
"""

import math
from dataclasses import dataclass
from datetime import datetime
from itertools import product

import numpy as np
import pandas as pd

from pitstop import analysis
from pitstop.analysis import DRY, Z95
from pitstop.data import SessionData

MIN_STINT = 5
WINDOW_S = 1.0  # 최적값과 이 정도 차이면 같은 피트인 구간으로 본다
MIN_HISTORY = 3  # 예측 보정에 필요한 앞선 드라이 레이스 수
MAX_PRACTICE_CI = 0.15  # 프랙티스 오차가 이보다 크면 그 타이어는 예측하지 않는다
# 2026년 카타르는 타이어 한 세트를 27랩까지만 쓸 수 있다(피렐리 안전 규정).
TYRE_LAP_LIMIT = {"Lusail": 27}


class NotEnoughDataError(ValueError):
    """표본이 부족해 계산하지 않는다. 메시지를 그대로 사용자에게 보여준다."""


# --- 전략 계산 ----------------------------------------------------------------


@dataclass(frozen=True)
class RaceModel:
    """전략 시간 계산에 쓰는 값. 타이어별 값의 순서는 compounds를 따른다."""

    race_laps: int
    compounds: tuple[str, ...]
    offset_s: tuple[float, ...]
    per_lap_s: tuple[float, ...]
    pit_loss_s: float
    max_laps: tuple[int, ...]
    covariances: tuple[np.ndarray, ...]  # 순서: offset_s, per_lap_s, pit_loss_s
    spread: tuple[float, ...]  # 타이어별 95% 구간 배수
    pit_spread: float
    source: str

    @property
    def values(self) -> np.ndarray:
        return np.array([*self.offset_s, *self.per_lap_s, self.pit_loss_s])


@dataclass(frozen=True)
class Plan:
    compounds: tuple[str, ...]
    stint_laps: tuple[int, ...]
    windows: tuple[tuple[int, int], ...]  # 스톱마다 1초 안쪽으로 차이 나는 피트인 랩 범위

    @property
    def in_laps(self) -> tuple[int, ...]:
        return tuple(int(lap) for lap in np.cumsum(self.stint_laps)[:-1])


@dataclass(frozen=True)
class Comparison:
    one_stop: Plan | None
    two_stop: Plan | None
    difference_s: float | None  # 2스톱 - 1스톱. 양수면 1스톱이 빠르다
    ci95_s: float | None
    one_stop_chance: float | None  # 1스톱이 더 빠를 확률
    verdict: str
    reason: str


def _features(model: RaceModel, order: tuple[int, ...], lengths: np.ndarray) -> np.ndarray:
    """전략마다 타이어별 랩 수, 타이어별 누적 사용 랩, 스톱 수를 센다."""
    count = len(model.compounds)
    table = np.zeros((len(lengths), 2 * count + 1))
    for stint, compound in enumerate(order):
        laps = lengths[:, stint]
        table[:, compound] += laps
        table[:, count + compound] += laps * (laps - 1) / 2  # 0 + 1 + ... + (laps - 1)
    table[:, -1] = len(order) - 1
    return table


def _splits(total: int, stints: int) -> np.ndarray:
    first = np.arange(MIN_STINT, total - MIN_STINT + 1)
    if stints == 2:
        return np.column_stack([first, total - first])
    one, two = (grid.ravel() for grid in np.meshgrid(first, first, indexing="ij"))
    lengths = np.column_stack([one, two, total - one - two])
    return lengths[lengths[:, 2] >= MIN_STINT]


def best_plan(model: RaceModel, stops: int, start: str | None = None) -> Plan | None:
    """모든 타이어 순서와 피트인 랩을 계산해 가장 빠른 전략을 찾는다.

    드라이 타이어를 두 종류 이상 써야 한다. 이 모델에서는 순서를 바꿔도 시간이 같으므로
    같은 시간이면 start로 시작하는 전략을 고른다.
    """
    if stops not in (1, 2):
        raise ValueError("1스톱과 2스톱만 계산합니다.")
    splits = _splits(model.race_laps, stops + 1)
    limits = np.array(model.max_laps)
    best = None
    for rank, order in enumerate(product(range(len(model.compounds)), repeat=stops + 1)):
        if len(set(order)) < 2:
            continue
        lengths = splits[(splits <= limits[list(order)]).all(axis=1)]
        if not len(lengths):
            continue
        times = _features(model, order, lengths) @ model.values
        key = (round(float(times.min()), 6), model.compounds[order[0]] != start, rank)
        if best is None or key < best[0]:
            best = key, order, lengths, times
    if best is None:
        return None
    _, order, lengths, times = best
    near = np.cumsum(lengths[times <= times.min() + WINDOW_S], axis=1)
    return Plan(
        tuple(model.compounds[index] for index in order),
        tuple(int(laps) for laps in lengths[times.argmin()]),
        tuple((int(near[:, stop].min()), int(near[:, stop].max())) for stop in range(stops)),
    )


def pit_lap_times(model: RaceModel, stops: int, start: str | None = None) -> pd.DataFrame:
    """첫 피트인 랩마다 가장 빠른 전략과 그 시간. 시간의 기준은 plan_time과 같다.

    2스톱은 첫 피트인 랩을 고정하고 두 번째 피트인 랩과 타이어를 가장 빠르게 고른다.
    같은 시간이면 best_plan처럼 start로 시작하는 전략을 고른다.
    """
    splits = _splits(model.race_laps, stops + 1)
    limits = np.array(model.max_laps)
    best: dict[int, tuple] = {}
    for rank, order in enumerate(product(range(len(model.compounds)), repeat=stops + 1)):
        if len(set(order)) < 2:
            continue
        lengths = splits[(splits <= limits[list(order)]).all(axis=1)]
        if not len(lengths):
            continue
        times = _features(model, order, lengths) @ model.values
        for lap in np.unique(lengths[:, 0]):
            rows = np.flatnonzero(lengths[:, 0] == lap)
            row = rows[times[rows].argmin()]
            key = (round(float(times[row]), 6), model.compounds[order[0]] != start, rank)
            if lap not in best or key < best[lap][0]:
                best[lap] = key, float(times[row]), order, lengths[row]
    return pd.DataFrame(
        [
            {
                "lap": int(lap),
                "seconds": seconds,
                "compounds": tuple(model.compounds[index] for index in order),
                "in_laps": tuple(int(value) for value in np.cumsum(laps)[:-1]),
            }
            for lap, (_, seconds, order, laps) in sorted(best.items())
        ],
        columns=["lap", "seconds", "compounds", "in_laps"],
    )


def _plan_features(model: RaceModel, compounds: tuple[str, ...], laps: tuple[int, ...]) -> np.ndarray:
    order = tuple(model.compounds.index(compound) for compound in compounds)
    return _features(model, order, np.array([laps]))[0]


def plan_time(model: RaceModel, compounds: tuple[str, ...], laps: tuple[int, ...]) -> float:
    """기준 타이어로 닳지 않고 계속 달린 경우보다 더 걸리는 시간."""
    return float(_plan_features(model, compounds, laps) @ model.values)


def plan_difference(
    model: RaceModel, plan: tuple[tuple, tuple], other: tuple[tuple, tuple]
) -> tuple[float, float]:
    """plan이 other보다 더 걸리는 시간과 95% 오차. 전략은 (타이어 순서, 스틴트별 랩 수)다."""
    change = _plan_features(model, *plan) - _plan_features(model, *other)
    # 두 전략에 똑같이 쓰인 부분의 오차는 상쇄되므로 차이의 오차를 직접 구한다.
    error = math.sqrt(max(float(change @ matrix @ change) for matrix in model.covariances))
    used = {model.compounds.index(compound) for compound in plan[0] + other[0]}
    spread = max(model.pit_spread, *(model.spread[index] for index in used))
    return float(change @ model.values), spread * error


def compare(model: RaceModel, start: str | None = None) -> Comparison:
    one, two = best_plan(model, 1, start), best_plan(model, 2, start)
    if one is None or two is None:
        missing = "1스톱" if one is None else "2스톱"
        return Comparison(
            one, two, None, None, None, "판단 불가",
            f"자료로 확인된 타이어 수명 안에서는 {missing}으로 완주하는 조합이 없습니다.",
        )
    difference, margin = plan_difference(
        model, (two.compounds, two.stint_laps), (one.compounds, one.stint_laps)
    )
    # 확률도 표본 수를 반영해 넓힌 오차로 계산한다.
    chance = 0.5 * (1 + math.erf(difference * Z95 / (margin * math.sqrt(2)))) if margin else None
    if abs(difference) <= margin:
        verdict, reason = "판단 불가", "두 전략의 시간 차이가 오차 범위보다 작습니다."
    else:
        verdict = "1스톱이 빠름" if difference > 0 else "2스톱이 빠름"
        reason = "두 전략의 시간 차이가 오차 범위보다 큽니다."
    return Comparison(one, two, difference, margin, chance, verdict, reason)


# --- 치른 레이스 ----------------------------------------------------------------


def race_distance(session: SessionData) -> int:
    """공식 완주 랩 수. 가장 많이 달린 드라이버가 기준이다."""
    laps = session.session_results["number_of_laps"].dropna()
    if laps.empty:
        raise NotEnoughDataError("공식 결과표에 완주 랩 수가 없습니다.")
    return int(laps.max())


def model_from_race(session: SessionData, laps: pd.DataFrame) -> RaceModel:
    """결승 데이터로 추정한다. laps는 annotate_laps의 결과다."""
    if analysis.is_wet(session):
        raise NotEnoughDataError("비가 오거나 젖은 노면용 타이어를 쓴 레이스는 비교하지 않습니다.")
    distance = race_distance(session)
    laps = analysis.within_distance(session, laps)
    loss = analysis.pit_loss(analysis.find_stops(laps), session.pit_stops)
    if loss.median_s is None:
        raise NotEnoughDataError(
            f"정상 속도에서 한 피트스탑이 {loss.green_stops}개뿐이라 피트 손실을 알 수 없습니다."
        )
    tyres = analysis.fit_race(laps)
    if tyres is None or not tyres.offset_s:
        raise NotEnoughDataError("타이어끼리 비교할 표본이 부족합니다.")
    names = list(tyres.degradation)
    # 닳을수록 확실히 빨라진 것으로 나온 타이어는 다른 요인이 섞인 것이라 쓰지 않는다.
    kept = [
        index for index, name in enumerate(names)
        if tyres.degradation[name].per_lap_s + tyres.degradation[name].ci95_s >= 0
    ]
    if len(kept) < 2:
        raise NotEnoughDataError("성능 저하를 믿을 수 있는 타이어가 두 종류보다 적습니다.")
    chosen = [*kept, *(len(names) + index for index in kept)]
    pit_error = 1.2533 * (loss.q3_s - loss.q1_s) / 1.349 / math.sqrt(loss.green_stops)
    estimates = [tyres.degradation[names[index]] for index in kept]
    limit = TYRE_LAP_LIMIT.get(session.circuit, distance)
    return RaceModel(
        distance,
        tuple(names[index] for index in kept),
        tuple(tyres.offset_s[names[index]] for index in kept),
        tuple(max(estimate.per_lap_s, 0.0) for estimate in estimates),
        loss.median_s,
        tuple(min(estimate.max_age + 1, limit) for estimate in estimates),
        tuple(_with_pit(matrix[np.ix_(chosen, chosen)], pit_error) for matrix in tyres.covariances),
        tuple(analysis._t95(estimate.stints) for estimate in estimates),
        analysis._t95(loss.green_stops),
        "결승",
    )


def _with_pit(tyres: np.ndarray, pit_error: float) -> np.ndarray:
    joined = np.pad(tyres, ((0, 1), (0, 1)))
    joined[-1, -1] = pit_error**2
    return joined


def actual_strategies(session: SessionData, laps: pd.DataFrame) -> pd.DataFrame:
    """완주한 드라이버가 실제로 쓴 전략.

    적기로 멈춘 동안 바꾼 타이어는 시간 손실이 없으므로 stops에 넣지 않는다. 적기가
    나오기 전에 이미 바꾼 타이어는 넣는다.
    """
    control = session.race_control
    called = control["message"].fillna("").str.startswith("RED FLAG").astype(bool)
    reds = pd.to_datetime(control.loc[called, "date"], utc=True)
    distance = race_distance(session)
    results = session.session_results
    out = results[["dnf", "dns", "dsq"]].astype("boolean").fillna(False).any(axis=1)
    finished = results[results["position"].notna() & ~out]
    ordered = analysis.within_distance(session, laps).sort_values(["driver_number", "lap_number"])
    began = pd.to_datetime(ordered["date_start"], utc=True)
    elapsed = began.groupby(ordered["driver_number"]).diff(-1).dt.total_seconds().abs()
    ordered = ordered.assign(
        began=began, suspended=elapsed > 3 * ordered["lap_duration"].median()
    )
    rows = []
    for result in finished.itertuples():
        mine = ordered[ordered["driver_number"] == result.driver_number]
        if mine.empty:
            continue
        stints = mine.groupby("stint", sort=True).agg(
            compound=("compound", "first"), last=("lap_number", "max"), laps=("lap_number", "size")
        )
        ends = [int(lap) for lap in stints["last"]][:-1]
        halted = set(mine.loc[mine["suspended"], "lap_number"])
        starts = mine.set_index("lap_number")["began"]

        def free(lap: int) -> bool:
            if not {lap, lap + 1} & halted:
                return False
            resumed = starts.get(lap + 2, pd.NaT)
            earlier = reds if pd.isna(resumed) else reds[reds < resumed]
            out = starts.get(lap + 1, pd.NaT)
            return earlier.empty or pd.isna(out) or out >= earlier.max()

        rows.append(
            {
                "position": int(result.position),
                "driver_number": int(result.driver_number),
                "compounds": tuple(stints["compound"]),
                "stint_laps": tuple(int(count) for count in stints["laps"]),
                "in_laps": tuple(ends),
                "stops": sum(not free(lap) for lap in ends),
                "full_distance": int(mine["lap_number"].max()) == distance,
            }
        )
    columns = [
        "position", "driver_number", "compounds", "stint_laps", "in_laps", "stops", "full_distance",
    ]
    return pd.DataFrame(rows, columns=columns).sort_values("position", ignore_index=True)


def not_comparable(model: RaceModel, actual: pd.Series, slowed: bool) -> str | None:
    """실제 전략을 모델로 계산할 수 없는 이유. 계산할 수 있으면 None이다.

    actual은 actual_strategies의 한 줄, slowed는 세이프티카나 적기 때 멈췄는지다. 그때는
    손실이 작아서 정상 손실로 계산하면 실제 전략이 불리하게 나온다.
    """
    if slowed or actual["stops"] != len(actual["compounds"]) - 1:
        return "세이프티카나 적기 때 타이어를 바꿔 실제 손실을 정상 피트스탑처럼 계산할 수 없습니다."
    if not actual["full_distance"]:
        return "선두보다 한 바퀴 이상 뒤져 같은 거리로 비교할 수 없습니다."
    limits = dict(zip(model.compounds, model.max_laps))
    if any(count > limits.get(name, 0) for name, count in zip(actual["compounds"], actual["stint_laps"])):
        return "실제로 쓴 타이어의 표본이 부족하거나 자료로 확인된 수명을 넘었습니다."
    return None


def usual_stops(actual: pd.DataFrame, top: int = 10) -> int | None:
    """상위 드라이버가 가장 많이 쓴 스톱 수. 같으면 더 높은 순위에서 쓴 쪽이다."""
    stops = actual.head(top)["stops"]
    if stops.empty:
        return None
    counts = stops.value_counts()
    return int(next(value for value in stops if counts[value] == counts.max()))


@dataclass(frozen=True)
class Replay:
    driver_number: int
    laps: int
    predicted_s: float
    actual_s: float

    @property
    def error_s(self) -> float:
        return self.predicted_s - self.actual_s


def replay(session: SessionData, laps: pd.DataFrame, driver: int) -> Replay | None:
    """첫 스틴트의 속도만 보고 나머지 레이스를 예측해 실제 시간과 비교한다.

    타이어와 피트 손실은 다른 드라이버의 기록으로만 추정한다. 세이프티카 구간과
    타이어를 바꾸지 않은 피트 통과는 뺀다.
    """
    laps = analysis.within_distance(session, laps)
    others = laps[laps["driver_number"] != driver]
    tyres = analysis.fit_race(others)
    loss = analysis.pit_loss(analysis.find_stops(others), session.pit_stops)
    mine = laps[laps["driver_number"] == driver].sort_values("lap_number").set_index("lap_number")
    if tyres is None or not tyres.offset_s or loss.median_s is None or mine.empty:
        return None
    slope = {name: estimate.per_lap_s for name, estimate in tyres.degradation.items()}
    shape = (
        mine["compound"].map(tyres.offset_s).astype(float)
        + mine["compound"].map(slope).astype(float) * mine["tyre_age"]
        - tyres.fuel_per_lap_s * mine.index
    )
    first = mine["stint"] == mine["stint"].iloc[0]
    known = (mine["lap_duration"] - shape)[first & mine["clean"]].dropna()
    if len(known) < 5:
        return None
    predicted = shape + known.median()
    usable = mine["lap_duration"].notna() & predicted.notna() & ~mine["neutral"]
    usable &= mine.index >= first[first].index.max()
    for lap in mine.index[mine["out_lap"]]:
        both = lap - 1 in mine.index and usable[lap] and usable[lap - 1]
        if both and mine.loc[lap, "stint"] != mine.loc[lap - 1, "stint"]:
            predicted[lap] += loss.median_s
        else:
            usable[[label for label in (lap - 1, lap) if label in mine.index]] = False
    if not usable.any():
        return None
    return Replay(
        driver, int(usable.sum()), float(predicted[usable].sum()),
        float(mine.loc[usable, "lap_duration"].sum()),
    )


# --- 결승 전 예측 ---------------------------------------------------------------


@dataclass(frozen=True)
class Experience:
    """이미 치른 레이스에서 배운 것. 다음 레이스를 예측할 때 보정에 쓴다."""

    race_start: datetime
    race_slopes: dict[str, float]
    practice_slopes: dict[str, float]
    race_offsets: dict[str, float]  # 미디엄 대비
    practice_offsets: dict[str, float]
    pit_loss_s: float | None
    fuel_share: float  # 랩당 연료 효과 / 랩타임
    tyre_share: dict[str, float]  # 가장 오래 쓴 타이어 / 레이스 거리


def _practice(sessions: list[SessionData]) -> tuple[dict[str, analysis.Degradation], dict[str, float]]:
    """프랙티스의 성능 저하와 미디엄 대비 한 랩 속도 차이.

    연료 효과는 더하지 않는다. 결승과의 차이를 배울 때 함께 보정된다.
    """
    laps = [analysis.annotate_laps(session) for session in sessions if not analysis.is_wet(session)]
    if not laps:
        return {}, {}
    # 세션이 다르면 다른 주행이므로 드라이버 번호를 나눠 붙인다.
    separate = [part.assign(driver_number=part["driver_number"] * 10 + i) for i, part in enumerate(laps)]
    slopes = analysis.fit_long_runs(pd.concat(separate, ignore_index=True), 0.0, fuel_error_s=0.0)
    slopes = {name: value for name, value in slopes.items() if value.ci95_s <= MAX_PRACTICE_CI}
    together = pd.concat(laps, ignore_index=True)
    offsets = {}
    if soft := analysis.compound_pace_gap(together, "SOFT", "MEDIUM"):
        offsets["SOFT"] = -soft[0]
    if hard := analysis.compound_pace_gap(together, "MEDIUM", "HARD"):
        offsets["HARD"] = hard[0]
    return slopes, offsets


def learn(race: SessionData, practices: list[SessionData], race_start: datetime) -> Experience | None:
    """드라이 결승에서 프랙티스와의 차이를 배운다. 쓸 수 없는 레이스면 None이다."""
    if analysis.is_wet(race):
        return None
    try:
        distance = race_distance(race)
    except NotEnoughDataError:
        return None
    laps = analysis.within_distance(race, analysis.annotate_laps(race))
    tyres = analysis.fit_race(laps)
    if tyres is None:
        return None
    slopes, offsets = _practice(practices)
    base = tyres.offset_s.get("MEDIUM")
    return Experience(
        race_start,
        {name: value.per_lap_s for name, value in tyres.degradation.items()},
        {name: value.per_lap_s for name, value in slopes.items()},
        {} if base is None else {name: value - base for name, value in tyres.offset_s.items()},
        offsets,
        analysis.pit_loss(analysis.find_stops(laps), race.pit_stops).median_s,
        tyres.fuel_per_lap_s / float(laps["lap_duration"].median()),
        {name: (value.max_age + 1) / distance for name, value in tyres.degradation.items()},
    )


def _centre(values: list[float]) -> tuple[float, float] | None:
    """앞선 레이스들의 중앙값과, 다음 레이스가 거기서 벗어날 수 있는 오차.

    레이스마다 값 하나씩 넣는다. 오차에는 레이스 사이의 편차와 중앙값 자체의 오차가
    들어가고, 레이스가 적을수록 넓어진다. 쓰는 쪽에서는 Z95만 곱하면 된다.
    """
    count = len(values)
    if count < MIN_HISTORY:
        return None
    spread = float(np.std(values, ddof=1)) * math.sqrt(1 + 1.57 / count)
    return float(np.median(values)), spread * analysis._t95(count) / Z95


def _blend(*estimates: tuple[float, float] | None) -> tuple[float, float] | None:
    """오차가 작은 추정에 더 큰 비중을 둔다. 값은 (추정, 표준오차)다.

    추정들이 이번 레이스의 특이한 점을 함께 놓칠 수 있으므로, 합쳤다고 해서 가장
    정확한 추정보다 오차를 줄이지는 않는다. 추정끼리 어긋나면 그만큼 오차를 넓힌다.
    """
    usable = [(value, max(error, 1e-6)) for value, error in filter(None, estimates)]
    if not usable:
        return None
    weights = np.array([1 / error**2 for _, error in usable])
    value = float(np.dot(weights, [value for value, _ in usable]) / weights.sum())
    apart = float(np.dot(weights, [(one - value) ** 2 for one, _ in usable]) / weights.sum())
    return value, math.sqrt(min(error for _, error in usable) ** 2 + apart)


def predict(
    circuit: str,
    race_laps: int,
    race_start: datetime,
    practices: list[SessionData],
    sprint: SessionData | None,
    history: list[Experience],
) -> RaceModel:
    """결승 전에 알 수 있는 자료만으로 모델을 만든다.

    프랙티스 값을 앞선 레이스에서 배운 차이로 보정하고, 앞선 결승의 평균과 합친다.
    이번 결승이나 이후 레이스의 자료가 들어오면 ValueError를 낸다.
    """
    wrong = [s.name for s in practices if not s.name.startswith("Practice")]
    if wrong or (sprint is not None and sprint.name != "Sprint"):
        raise ValueError("결승 전 예측에는 프랙티스와 스프린트만 쓸 수 있습니다.")
    if any(past.race_start >= race_start for past in history):
        raise ValueError("이번 레이스와 그 이후의 결승은 예측에 쓸 수 없습니다.")
    if len(history) < MIN_HISTORY:
        raise NotEnoughDataError(f"앞서 치른 드라이 레이스가 {MIN_HISTORY}개보다 적어 예측할 수 없습니다.")
    pit = _centre([past.pit_loss_s for past in history if past.pit_loss_s is not None])
    if pit is None:
        raise NotEnoughDataError("앞선 레이스의 피트 손실 표본이 부족해 예측할 수 없습니다.")

    slopes, gaps = _practice(practices)
    # 한 레이스의 타이어들은 함께 움직이므로 레이스마다 평균 하나로 센다.
    changes = [
        [past.race_slopes[c] - past.practice_slopes[c]
         for c in past.race_slopes.keys() & past.practice_slopes.keys()]
        for past in history
    ]
    slope_shift = _centre([float(np.mean(change)) for change in changes if change])
    measured = {}
    if slope_shift:
        measured = {
            name: (value.per_lap_s + slope_shift[0], math.hypot(value.ci95_s / Z95, slope_shift[1]))
            for name, value in slopes.items()
        }
    from_sprint = {}
    if sprint is not None and not analysis.is_wet(sprint):
        from_sprint = _sprint_slopes(sprint, history)

    tyres = {}
    for name in DRY:
        if name not in measured | from_sprint or (name != "MEDIUM" and name not in gaps):
            continue
        usual = _centre([past.race_slopes[name] for past in history if name in past.race_slopes])
        if name in measured:
            slope = _blend(measured[name], usual)
        elif usual:
            # 스프린트는 보조다. 결승과의 차이를 배울 표본이 적어 오차를 결승 사이의 편차보다 줄이지 않는다.
            value, error = from_sprint[name]
            slope = _blend((value, max(error, usual[1])), usual)
        else:
            continue
        share = _centre([past.tyre_share[name] for past in history if name in past.tyre_share])
        offset = (0.0, 0.0)
        if name != "MEDIUM":
            shift = _centre(
                [past.race_offsets[name] - past.practice_offsets[name] for past in history
                 if name in past.race_offsets and name in past.practice_offsets]
            )
            offset = _blend(
                shift and (gaps[name] + shift[0], shift[1]),
                _centre([past.race_offsets[name] for past in history if name in past.race_offsets]),
            )
        if share and slope and offset:
            tyres[name] = offset, slope, share[0]
    if "MEDIUM" not in tyres or len(tyres) < 2:
        lacking = ", ".join(name for name in DRY if name not in tyres)
        raise NotEnoughDataError(f"결승 전 자료가 부족한 타이어가 있어 예측할 수 없습니다: {lacking}")

    limit = TYRE_LAP_LIMIT.get(circuit, race_laps)
    errors = [
        *(offset[1] for offset, _, _ in tyres.values()),
        *(slope[1] for _, slope, _ in tyres.values()),
        pit[1],
    ]
    # 성능 저하는 노면이나 기온 때문에 모든 타이어에서 함께 빗나갈 수 있다. 따로 빗나가는
    # 경우와 함께 빗나가는 경우를 모두 두고, 비교할 때 오차가 큰 쪽을 쓴다.
    apart = np.diag(np.square(errors))
    together = apart.copy()
    block = slice(len(tyres), 2 * len(tyres))
    together[block, block] = np.outer(errors[block], errors[block])
    return RaceModel(
        race_laps,
        tuple(tyres),
        tuple(offset[0] for offset, _, _ in tyres.values()),
        tuple(max(slope[0], 0.0) for _, slope, _ in tyres.values()),
        pit[0],
        tuple(min(round(share * race_laps), limit) for _, _, share in tyres.values()),
        (apart, together),
        (Z95,) * len(tyres),
        Z95,
        "결승 전 자료",
    )


def _sprint_slopes(sprint: SessionData, history: list[Experience]) -> dict[str, tuple[float, float]]:
    """스프린트의 성능 저하. 연료 효과와 그 불확실성은 앞선 결승에서 가져온다."""
    laps = analysis.within_distance(sprint, analysis.annotate_laps(sprint))
    fuel = _centre([past.fuel_share for past in history])
    if fuel is None:
        return {}
    lap_s = float(laps["lap_duration"].median())
    model = analysis.fit_race(laps, fuel[0] * lap_s, source="스프린트")
    if model is None:
        return {}
    # 타이어를 바꾸지 않으면 연료 효과를 잘못 잡은 만큼 저하도 똑같이 틀린다.
    return {
        name: (value.per_lap_s, math.hypot(value.ci95_s / Z95, fuel[1] * lap_s))
        for name, value in model.degradation.items()
        if value.ci95_s <= MAX_PRACTICE_CI
    }
