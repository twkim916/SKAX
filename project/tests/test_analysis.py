"""답을 아는 가상의 레이스로 계산을 확인한다."""

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from pitstop import analysis
from pitstop.data import SessionData

START = pd.Timestamp("2026-06-01T12:00:00Z")
DEG = {"SOFT": 0.12, "MEDIUM": 0.07, "HARD": 0.03}
OFFSET = {"SOFT": 0.0, "MEDIUM": 0.4, "HARD": 0.9}
FUEL = 0.05
PIT_IN, PIT_OUT = 4.0, 18.0


def make_session(plans, total=40, noise=0.0, messages=(), shift=0, slow=None, grid_gap=1.0):
    """plans: {드라이버: [(타이어, 마지막 랩), ...]}. shift는 스틴트 기록을 어긋나게 한다."""
    rng = np.random.default_rng(0)
    laps, stints, pits = [], [], []
    for order, (driver, plan) in enumerate(plans.items()):
        clock = START + pd.Timedelta(seconds=grid_gap * order)
        first = 1
        for number, (compound, last) in enumerate(plan, 1):
            moved = shift if number > 1 else 0
            stints.append((driver, number, first + moved, last + shift, compound, 0))
            for lap in range(first, last + 1):
                out_lap, in_lap = number > 1 and lap == first, last < total and lap == last
                duration = 90 + 0.1 * order + OFFSET[compound] + DEG[compound] * (lap - first)
                duration += -FUEL * lap + noise * rng.normal()
                duration += PIT_OUT * out_lap + PIT_IN * in_lap + (slow or {}).get((driver, lap), 0)
                laps.append((driver, lap, clock, duration, out_lap))
                clock += pd.Timedelta(seconds=duration)
                if in_lap:
                    pits.append((driver, lap, 22.0))
            first = last + 1
    control = pd.DataFrame(messages, columns=["date", "message"])
    control["seq"] = range(len(control))
    return SessionData(
        1, "Test", "Race",
        pd.DataFrame(laps, columns=["driver_number", "lap_number", "date_start", "lap_duration", "is_pit_out_lap"]),
        pd.DataFrame(stints, columns=["driver_number", "stint_number", "lap_start", "lap_end", "compound", "tyre_age_at_start"]),
        pd.DataFrame(pits, columns=["driver_number", "lap_number", "lane_duration"]),
        control,
        pd.DataFrame({"date": [START], "rainfall": [0.0]}),
        pd.DataFrame({"driver_number": [], "durations_s": []}),
    )


PLANS = {
    1: [("SOFT", 10), ("HARD", 40)],
    2: [("SOFT", 14), ("MEDIUM", 40)],
    3: [("MEDIUM", 18), ("HARD", 40)],
    4: [("MEDIUM", 22), ("SOFT", 40)],
    5: [("HARD", 24), ("MEDIUM", 40)],
    6: [("HARD", 28), ("SOFT", 40)],
}


@pytest.mark.parametrize("shift", [-1, 0, 1])
def test_tyre_age_follows_out_lap_even_when_stints_are_shifted(shift):
    laps = analysis.annotate_laps(make_session(PLANS, shift=shift))
    one = laps[laps["driver_number"] == 1].set_index("lap_number")
    assert (one.loc[10, "compound"], one.loc[11, "compound"]) == ("SOFT", "HARD")
    assert (one.loc[10, "tyre_age"], one.loc[11, "tyre_age"]) == (9, 0)
    assert one.index[one["in_lap"]].tolist() == [10]
    assert not one.loc[[1, 10, 11], "clean"].any()


@pytest.mark.parametrize("noise", [0.0, 0.2])
def test_fit_race_recovers_known_degradation_and_fuel(noise):
    model = analysis.fit_race(analysis.annotate_laps(make_session(PLANS, noise=noise)))
    tolerance = 0.03 if noise else 1e-6
    for compound, expected in DEG.items():
        assert model.degradation[compound].per_lap_s == pytest.approx(expected, abs=tolerance)
    assert model.fuel_per_lap_s == pytest.approx(FUEL, abs=tolerance)
    assert model.offset_s["HARD"] == pytest.approx(0.9, abs=0.3 if noise else 1e-6)
    assert model.degradation["HARD"].max_age == 29


def test_fit_race_with_wrong_fuel_moves_the_answer():
    laps = analysis.annotate_laps(make_session(PLANS))
    fixed = analysis.fit_race(laps, fuel_per_lap_s=FUEL)
    wrong = analysis.fit_race(laps, fuel_per_lap_s=FUEL + 0.03)
    assert fixed.degradation["SOFT"].per_lap_s == pytest.approx(DEG["SOFT"], abs=1e-6)
    assert wrong.degradation["SOFT"].per_lap_s > fixed.degradation["SOFT"].per_lap_s


def test_fit_race_refuses_when_age_and_fuel_cannot_be_separated():
    plans = {driver: [("HARD", 40)] for driver in range(1, 7)}
    assert analysis.fit_race(analysis.annotate_laps(make_session(plans))) is None


def test_fit_race_drops_compound_with_too_few_stints():
    plans = {1: PLANS[1], 3: PLANS[3], 5: [("HARD", 24), ("HARD", 40)], 7: [("HARD", 30), ("HARD", 40)]}
    model = analysis.fit_race(analysis.annotate_laps(make_session(plans)))
    assert set(model.degradation) == {"HARD"}


def test_pit_loss_matches_added_time_and_needs_enough_stops():
    session = make_session(PLANS)
    laps = analysis.annotate_laps(session)
    stops = analysis.find_stops(laps)
    assert stops["in_lap"].tolist() == [10, 14, 18, 22, 24, 28]
    loss = analysis.pit_loss(stops, session.pit_stops)
    assert loss.median_s == pytest.approx(PIT_IN + PIT_OUT, abs=0.5)
    assert loss.green_stops == 6
    few = analysis.pit_loss(stops.head(4), session.pit_stops)
    assert (few.median_s, few.green_stops, few.lane_median_s) == (None, 4, 22.0)


def test_drive_through_is_not_a_tyre_stop():
    session = make_session({1: [("HARD", 40)]})
    session.laps.loc[session.laps["lap_number"] == 20, "is_pit_out_lap"] = True
    assert analysis.find_stops(analysis.annotate_laps(session)).empty


def test_safety_car_laps_and_stops_are_excluded():
    at = lambda lap: START + pd.Timedelta(seconds=89 * lap)
    messages = [(at(9), "SAFETY CAR DEPLOYED"), (at(12), "SAFETY CAR IN THIS LAP")]
    laps = analysis.annotate_laps(make_session(PLANS, messages=messages))
    one = laps[laps["driver_number"] == 1].set_index("lap_number")
    assert one.loc[10:12, "neutral"].all()
    assert not one.loc[[5, 20], "neutral"].any()
    stops = analysis.find_stops(laps).set_index("driver_number")
    assert not stops.loc[1, "green"] and np.isnan(stops.loc[1, "loss_s"])
    assert stops.loc[5, "green"]


def test_neutral_windows_for_vsc_red_flag_and_unfinished_safety_car():
    minute = lambda value: START + pd.Timedelta(minutes=value)
    control = pd.DataFrame(
        [
            (minute(1), "VSC DEPLOYED"), (minute(3), "VSC ENDING"),
            (minute(10), "SAFETY CAR DEPLOYED"), (minute(12), "RED FLAG - RACE SUSPENDED"),
            (minute(50), "RACE WILL RESUME AT 15:05"),
            (minute(80), "SAFETY CAR DEPLOYED"), (minute(85), "CHEQUERED FLAG"),
        ],
        columns=["date", "message"],
    ).assign(seq=range(7))
    vsc, red, before_red, last = analysis.neutral_windows(control, lap_s=60)
    assert vsc == (minute(1), minute(3) + pd.Timedelta(seconds=20))
    assert red == (minute(10), minute(68))  # 50분에 "05분 재개" = 65분, 여기에 3랩
    assert before_red == (minute(10), minute(68))
    assert last == (minute(80), minute(85))


def test_undercut_and_overcut():
    # 2번이 1초 뒤에서 달리다가 먼저 들어가 새 타이어로 시간을 번다.
    session = make_session({1: [("SOFT", 20), ("SOFT", 40)], 2: [("SOFT", 17), ("SOFT", 40)]})
    laps = analysis.annotate_laps(session)
    result = analysis.undercuts(laps, analysis.find_stops(laps))
    assert len(result) == 1
    row = result.iloc[0]
    assert (row["kind"], row["chaser"], row["leader"], row["laps_apart"]) == ("언더컷", 2, 1, 3)
    # 새 타이어로 달린 3랩 × 0.12초 × 17랩에서, 2번의 느린 속도와 이후 3랩 더 쓴 타이어를 뺀다.
    starts = laps.pivot(index="lap_number", columns="driver_number", values="date_start")
    gap = (starts[2] - starts[1]).dt.total_seconds()
    assert row["gained_s"] == pytest.approx(gap[17] - gap[22], abs=1e-6)
    assert row["gained_s"] > 0 and row["passed"]

    session = make_session({1: [("SOFT", 17), ("SOFT", 40)], 2: [("SOFT", 20), ("SOFT", 40)]})
    laps = analysis.annotate_laps(session)
    row = analysis.undercuts(laps, analysis.find_stops(laps)).iloc[0]
    assert (row["kind"], row["chaser"], row["passed"]) == ("오버컷", 2, False)
    assert row["gained_s"] < 0


def test_long_runs_ignore_push_laps_and_add_fuel():
    slow = {(driver, lap): 12.0 for driver in range(1, 5) for lap in (3, 5, 7)}
    plans = {driver: [("MEDIUM", 20)] for driver in range(1, 5)}
    laps = analysis.annotate_laps(make_session(plans, total=20, slow=slow))
    estimate = analysis.fit_long_runs(laps, fuel_per_lap_s=FUEL)["MEDIUM"]
    assert estimate.per_lap_s == pytest.approx(DEG["MEDIUM"], abs=1e-6)
    assert estimate.stints == 4 and estimate.laps == 4 * 13  # 8~20랩
    assert estimate.ci95_s >= 1.96 * 0.02
    assert estimate.source == "프랙티스"


@pytest.mark.parametrize(
    ("value", "error", "verdict"),
    [
        (0.05, 0.02, "저하 확인"),
        (0.005, 0.02, "뚜렷한 저하 없음"),
        (-0.05, 0.02, "판단 불가"),
        (0.08, 0.10, "판단 불가"),  # 오차가 커서 0.18초일 수도 있다
    ],
)
def test_verdict(value, error, verdict):
    assert analysis.Degradation(value, error, 5, 50, 20, "결승").verdict == verdict


def test_compound_gap():
    rows = [(d, c, 90 + 0.1 * d + extra) for d in range(1, 7) for c, extra in (("SOFT", 0), ("MEDIUM", 0.6))]
    laps = pd.DataFrame(rows, columns=["driver_number", "compound", "lap_duration"]).assign(
        in_lap=False, out_lap=False, neutral=False
    )
    assert analysis.compound_pace_gap(laps, "SOFT", "MEDIUM") == (pytest.approx(0.6), 6)
    assert analysis.compound_pace_gap(laps, "SOFT", "HARD") is None
    assert analysis.compound_pace_gap(laps[laps["driver_number"] < 5], "SOFT", "MEDIUM") is None


def test_missing_stint_values_only_drop_that_stint():
    session = make_session(PLANS)
    stints = session.stints.astype({"lap_start": object, "tyre_age_at_start": object})
    first = (stints["driver_number"] == 1) & (stints["stint_number"] == 2)
    second = (stints["driver_number"] == 2) & (stints["stint_number"] == 2)
    stints.loc[first, "lap_start"] = None
    stints.loc[second, "tyre_age_at_start"] = None
    object.__setattr__(session, "stints", stints)
    laps = analysis.annotate_laps(session)
    clean = laps[laps["clean"]].groupby("driver_number")["lap_number"].max()
    assert (clean[1], clean[2], clean[3]) == (9, 13, 40)
    assert analysis.fit_race(laps) is not None


def test_missing_message_and_vsc_that_becomes_safety_car():
    minute = lambda value: START + pd.Timedelta(minutes=value)
    control = pd.DataFrame(
        [
            (minute(1), None), (minute(2), "VSC DEPLOYED"), (minute(4), "SAFETY CAR DEPLOYED"),
            (minute(8), "SAFETY CAR IN THIS LAP"), (minute(60), "CHEQUERED FLAG"),
        ],
        columns=["date", "message"],
    ).assign(seq=range(5))
    assert analysis.neutral_windows(control, lap_s=100) == [
        (minute(2), minute(4)), (minute(4), minute(10)),
    ]


def test_practice_and_qualifying_red_flags():
    minute = lambda value: START + pd.Timedelta(minutes=value)
    control = pd.DataFrame(
        [
            (minute(10), "RED FLAG"), (minute(12), "SESSION WILL RESUME AT 14:20"),
            (minute(40), "RED FLAG"), (minute(45), "Q1 WILL NOT BE RESUMED"), (minute(90), "END"),
        ],
        columns=["date", "message"],
    ).assign(seq=range(5))
    assert analysis.neutral_windows(control, lap_s=60) == [
        (minute(8), minute(23)), (minute(38), minute(45)),
    ]


def test_fixed_fuel_works_without_any_tyre_change():
    plans = {d: [("SOFT" if d % 2 else "MEDIUM", 20)] for d in range(1, 9)}
    model = analysis.fit_race(
        analysis.annotate_laps(make_session(plans, total=20)), fuel_per_lap_s=FUEL, source="스프린트"
    )
    assert model.degradation["SOFT"].per_lap_s == pytest.approx(DEG["SOFT"], abs=1e-6)
    assert model.degradation["MEDIUM"].per_lap_s == pytest.approx(DEG["MEDIUM"], abs=1e-6)
    assert model.offset_s == {}


def test_t_value_grows_for_few_stints():
    assert analysis._t95(3) == 4.30
    assert analysis._t95(14) == 2.18  # 자유도 13은 표의 12를 쓴다
    assert analysis._t95(500) == 2.00


def test_interval_contains_the_truth_about_as_often_as_it_claims():
    laps = analysis.annotate_laps(make_session(PLANS | {7: [("SOFT", 12), ("HARD", 40)]}))
    hits = dict.fromkeys(DEG, 0)
    for seed in range(60):
        noise = np.random.default_rng(seed).normal(0, 0.3, len(laps))
        model = analysis.fit_race(laps.assign(lap_duration=laps["lap_duration"] + noise))
        for compound, estimate in model.degradation.items():
            hits[compound] += abs(estimate.per_lap_s - DEG[compound]) <= estimate.ci95_s
    assert min(hits.values()) >= 0.93 * 60


def test_undercut_skips_pairs_with_a_drive_through():
    session = make_session({1: [("SOFT", 20), ("SOFT", 40)], 2: [("SOFT", 17), ("SOFT", 40)]})
    extra = (session.laps["driver_number"] == 2) & (session.laps["lap_number"] == 20)
    session.laps.loc[extra, "is_pit_out_lap"] = True
    laps = analysis.annotate_laps(session)
    assert analysis.undercuts(laps, analysis.find_stops(laps)).empty


def test_is_wet():
    session = make_session(PLANS)
    assert not analysis.is_wet(session)
    for minutes, expected in ((-30, False), (30, True), (90, False)):  # 출발 전, 레이스 중, 끝난 뒤의 비
        weather = pd.DataFrame({"date": [START + pd.Timedelta(minutes=minutes)], "rainfall": [1.0]})
        assert analysis.is_wet(replace(session, weather=weather)) is expected
    session.stints.loc[0, "compound"] = "INTERMEDIATE"
    assert analysis.is_wet(session)
