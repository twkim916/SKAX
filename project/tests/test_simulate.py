"""답을 아는 가상의 값으로 전략 계산과 결승 전 예측을 확인한다."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from itertools import product

import numpy as np
import pandas as pd
import psycopg
import pytest

from pitstop import analysis, cli, data, db, simulate
from test_analysis import DEG, FUEL, OFFSET, PIT_IN, PIT_OUT, PLANS, START, make_session

RACE_DAY = datetime(2026, 6, 1, tzinfo=timezone.utc)


def make_model(laps=30, offset=(0.0, 0.4, 0.9), slope=(0.12, 0.07, 0.03), pit=20.0, limit=(30, 30, 30), error=0.0):
    return simulate.RaceModel(
        laps, ("SOFT", "MEDIUM", "HARD"), offset, slope, pit, limit,
        (np.diag([0.0] * 6 + [error**2]),), (1.96,) * 3, 1.96, "시험",
    )


def race_session(plans=PLANS, total=40, **options):
    session = make_session(plans, total=total, **options)
    results = pd.DataFrame(
        {
            "driver_number": list(plans), "position": range(1, len(plans) + 1), "number_of_laps": total,
            "dnf": False, "dns": False, "dsq": False, "durations_s": None,
        }
    )
    return replace(session, session_results=results)


def lap_by_lap(model, compounds, laps):
    total = model.pit_loss_s * (len(compounds) - 1)
    for compound, count in zip(compounds, laps):
        index = model.compounds.index(compound)
        for age in range(count):
            total += model.offset_s[index] + model.per_lap_s[index] * age
    return total


@pytest.mark.parametrize("stops", [1, 2])
@pytest.mark.parametrize("limit", [(30, 30, 30), (8, 12, 18)])
def test_best_plan_matches_lap_by_lap_search(stops, limit):
    model = make_model(limit=limit)
    plan = simulate.best_plan(model, stops)
    best = min(
        lap_by_lap(model, compounds, laps)
        for compounds in product(model.compounds, repeat=stops + 1) if len(set(compounds)) > 1
        for laps in product(range(simulate.MIN_STINT, 31), repeat=stops + 1)
        if sum(laps) == 30
        and all(count <= limit[model.compounds.index(c)] for c, count in zip(compounds, laps))
    )
    assert lap_by_lap(model, plan.compounds, plan.stint_laps) == pytest.approx(best)
    assert simulate.plan_time(model, plan.compounds, plan.stint_laps) == pytest.approx(best)
    assert sum(plan.stint_laps) == 30 and len(plan.in_laps) == stops


def test_window_covers_exactly_the_laps_within_one_second():
    model = make_model()
    plan = simulate.best_plan(model, 1)
    best = lap_by_lap(model, plan.compounds, plan.stint_laps)
    near = [
        lap for lap in range(simulate.MIN_STINT, 26)
        if lap_by_lap(model, plan.compounds, (lap, 30 - lap)) <= best + simulate.WINDOW_S
    ]
    assert plan.windows == ((near[0], near[-1]),)


def test_start_tyre_only_breaks_ties():
    model = make_model()
    soft, medium = simulate.best_plan(model, 1, "SOFT"), simulate.best_plan(model, 1, "MEDIUM")
    assert (soft.compounds, soft.stint_laps) == (("SOFT", "MEDIUM"), (13, 17))
    assert (medium.compounds, medium.stint_laps) == (("MEDIUM", "SOFT"), (17, 13))
    assert "HARD" not in simulate.best_plan(model, 1, "HARD").compounds


def test_unreachable_distance_is_undecided():
    result = simulate.compare(make_model(limit=(12, 12, 12)))
    assert result.one_stop is None and result.two_stop is not None
    assert (result.verdict, result.difference_s) == ("판단 불가", None)
    assert "1스톱" in result.reason


def test_verdict_depends_on_error_of_the_difference():
    one = simulate.compare(make_model(pit=40.0, error=1.0))
    assert one.verdict == "1스톱이 빠름" and one.difference_s > 0
    assert one.ci95_s == pytest.approx(1.96)  # 스톱 하나만큼만 다르다
    assert one.one_stop_chance > 0.99
    unsure = simulate.compare(make_model(pit=40.0, error=100.0))
    assert unsure.verdict == "판단 불가" and 0.5 < unsure.one_stop_chance < 0.8
    steep = simulate.compare(make_model(slope=(1.0, 1.0, 1.0), pit=10.0, error=1.0))
    assert steep.verdict == "2스톱이 빠름" and steep.one_stop_chance < 0.01


def test_model_from_race_recovers_known_values():
    session = race_session()
    model = simulate.model_from_race(session, analysis.annotate_laps(session))
    assert model.compounds == ("SOFT", "MEDIUM", "HARD")
    assert model.offset_s == pytest.approx(tuple(OFFSET.values()), abs=1e-6)
    assert model.per_lap_s == pytest.approx(tuple(DEG.values()), abs=1e-6)
    assert model.pit_loss_s == pytest.approx(PIT_IN + PIT_OUT, abs=0.5)
    assert model.max_laps == (18, 26, 30)
    assert all(matrix.shape == (7, 7) for matrix in model.covariances)


def test_covariance_matches_reported_interval():
    laps = analysis.annotate_laps(race_session(noise=0.2))
    fitted = analysis.fit_race(laps)
    for index, estimate in enumerate(fitted.degradation.values()):
        error = max(matrix[3 + index, 3 + index] for matrix in fitted.covariances) ** 0.5
        assert analysis._t95(estimate.stints) * error == pytest.approx(estimate.ci95_s)


def test_tyre_lap_limit_applies_only_at_its_circuit():
    session = replace(race_session(), circuit="Lusail")
    model = simulate.model_from_race(session, analysis.annotate_laps(session))
    assert model.max_laps == (18, 26, 27)


def test_model_refuses_wet_or_short_of_stops():
    wet = race_session()
    wet.stints.loc[0, "compound"] = "INTERMEDIATE"
    with pytest.raises(simulate.NotEnoughDataError, match="비가"):
        simulate.model_from_race(wet, analysis.annotate_laps(wet))
    few = race_session({driver: PLANS[driver] for driver in (1, 2, 3, 4)})
    with pytest.raises(simulate.NotEnoughDataError, match="4개뿐"):
        simulate.model_from_race(few, analysis.annotate_laps(few))


def test_actual_strategies_ignore_extra_lap_and_red_flag_changes():
    session = race_session()
    session.session_results.loc[1, "dnf"] = True
    session.session_results["number_of_laps"] = 39
    # 1번은 10랩 뒤 적기로 30분 멈춘 동안 타이어를 바꿨다.
    late = (session.laps["driver_number"] == 1) & (session.laps["lap_number"] > 10)
    session.laps.loc[late, "date_start"] += pd.Timedelta(minutes=30)
    actual = simulate.actual_strategies(session, analysis.annotate_laps(session))
    assert actual["driver_number"].tolist() == [1, 3, 4, 5, 6]
    first = actual.iloc[0]
    assert (first["compounds"], first["stint_laps"]) == (("SOFT", "HARD"), (10, 29))
    assert (first["in_laps"], first["stops"]) == ((10,), 0)
    assert actual["stops"].tolist()[1:] == [1] * 4


@pytest.mark.parametrize(("seconds", "stops"), [(-30, 0), (30, 1)])
def test_stop_before_a_red_flag_still_counts(seconds, stops):
    session = race_session()
    laps = session.laps
    one = laps["driver_number"] == 1
    out_start = laps.loc[one & (laps["lap_number"] == 11), "date_start"].iloc[0]
    laps.loc[one & (laps["lap_number"] > 11), "date_start"] += pd.Timedelta(minutes=30)
    red = pd.DataFrame(
        {"date": [out_start + pd.Timedelta(seconds=seconds)], "message": ["RED FLAG - RACE SUSPENDED"], "seq": [0]}
    )
    session = replace(session, race_control=red)
    actual = simulate.actual_strategies(session, analysis.annotate_laps(session))
    assert actual.iloc[0]["stops"] == stops


def test_lapped_driver_is_cut_at_own_distance():
    session = race_session()
    session.session_results.loc[2, "number_of_laps"] = 39
    laps = analysis.within_distance(session, analysis.annotate_laps(session))
    assert laps.groupby("driver_number")["lap_number"].max().to_dict() == {1: 40, 2: 40, 3: 39, 4: 40, 5: 40, 6: 40}
    actual = simulate.actual_strategies(session, analysis.annotate_laps(session))
    assert actual["full_distance"].tolist() == [True, True, False, True, True, True]


def test_usual_stops_prefers_higher_finisher_on_a_tie():
    assert simulate.usual_stops(pd.DataFrame({"stops": [2, 1, 1, 2, 3]})) == 2
    assert simulate.usual_stops(pd.DataFrame({"stops": []})) is None


def test_replay_predicts_the_rest_of_the_race():
    plans = PLANS | {7: [("SOFT", 12), ("HARD", 40)], 8: [("MEDIUM", 20), ("HARD", 40)]}
    session = race_session(plans)
    result = simulate.replay(session, analysis.annotate_laps(session), 7)
    assert result.laps == 29  # 12랩(인 랩)부터 40랩까지
    assert abs(result.error_s) < 0.5


def test_replay_skips_safety_car_and_drive_through():
    plans = PLANS | {7: [("SOFT", 12), ("HARD", 40)], 8: [("MEDIUM", 20), ("HARD", 40)]}
    at = lambda lap: START + pd.Timedelta(seconds=90 * lap)
    session = race_session(
        plans, messages=[(at(33), "SAFETY CAR DEPLOYED"), (at(35), "SAFETY CAR IN THIS LAP")],
        slow={(7, 25): 20.0},
    )
    session.laps.loc[(session.laps["driver_number"] == 7) & (session.laps["lap_number"] == 25), "is_pit_out_lap"] = True
    result = simulate.replay(session, analysis.annotate_laps(session), 7)
    assert result.laps < 29 - 2 - 2 + 1 and abs(result.error_s) < 0.5


def make_history(count=4):
    slopes = {"SOFT": 0.12, "MEDIUM": 0.07, "HARD": 0.03}
    return [
        simulate.Experience(
            RACE_DAY - timedelta(days=7 * (index + 1)),
            slopes, {name: value + 0.05 for name, value in slopes.items()},
            {"SOFT": -0.4, "MEDIUM": 0.0, "HARD": 0.5}, {"SOFT": -1.0, "HARD": 1.0},
            22.0 + index % 2, 0.0006, {"SOFT": 0.4, "MEDIUM": 0.6, "HARD": 0.8},
        )
        for index in range(count)
    ]


def make_practice(name="Practice 2"):
    """연료 효과를 빼면 결승보다 저하가 랩당 0.05초 큰 프랙티스."""
    plans = {driver: [("SOFT", 12), ("MEDIUM", 28), ("HARD", 44)] for driver in range(1, 7)}
    session = replace(make_session(plans, total=44), name=name)
    extra = session.laps["lap_number"] * (FUEL + 0.05)
    session.laps["lap_duration"] += extra
    return session


def test_prediction_corrects_practice_with_earlier_races():
    model = simulate.predict("Test", 60, RACE_DAY, [make_practice()], None, make_history())
    assert model.compounds == ("SOFT", "MEDIUM", "HARD")
    assert model.per_lap_s == pytest.approx((0.12, 0.07, 0.03), abs=0.01)
    assert model.pit_loss_s == 22.5
    assert model.max_laps == (24, 36, 48)
    assert model.source == "결승 전 자료"


def test_interval_is_wider_with_fewer_races():
    centre, error = simulate._centre([20.0, 22.0, 24.0])
    assert centre == 22 and 1.96 * error == pytest.approx(2 * 4.30 * (1 + 1.57 / 3) ** 0.5)
    assert simulate._centre([20.0, 22.0]) is None


def test_blend_never_beats_its_best_estimate():
    assert simulate._blend((0.07, 0.03), (0.07, 0.03), None) == (pytest.approx(0.07), pytest.approx(0.03))
    value, error = simulate._blend((0.10, 0.03), (0.04, 0.03))
    assert value == pytest.approx(0.07) and error == pytest.approx(0.03 * 2**0.5)  # 0.03씩 떨어져 있다
    assert simulate._blend(None, None) is None


def test_one_race_is_not_enough_to_correct_practice():
    history = [replace(past, practice_slopes={}) for past in make_history()]
    history[0] = make_history()[0]
    with pytest.raises(simulate.NotEnoughDataError, match="타이어"):
        simulate.predict("Test", 60, RACE_DAY, [make_practice()], None, history)


def test_shared_tyre_error_is_considered():
    history = make_history()
    history = [
        replace(past, race_slopes={name: value + 0.01 * index for name, value in past.race_slopes.items()})
        for index, past in enumerate(history)
    ]
    model = simulate.predict("Test", 60, RACE_DAY, [make_practice()], None, history)
    apart, together = model.covariances
    assert apart[3, 4] == 0 and together[3, 4] == pytest.approx((apart[3, 3] * apart[4, 4]) ** 0.5)
    assert np.linalg.eigvalsh(together).min() > -1e-12


def test_sprint_fills_only_missing_tyres_with_race_sized_error(monkeypatch):
    history = [
        replace(past, race_slopes={name: value + 0.01 * index for name, value in past.race_slopes.items()},
                fuel_share=0.0005 + 0.0001 * index)
        for index, past in enumerate(make_history())
    ]
    plans = {driver: [("SOFT" if driver % 2 else "MEDIUM", 20)] for driver in range(1, 9)}
    sprint = replace(race_session(plans, total=20), name="Sprint")
    found = simulate._sprint_slopes(sprint, history)
    assert set(found) == {"SOFT", "MEDIUM"}
    fuel_error = simulate._centre([past.fuel_share for past in history])[1] * 90
    assert all(error >= 0.95 * fuel_error for _, error in found.values())
    practice = make_practice()
    alone = simulate.predict("Test", 60, RACE_DAY, [practice], None, history)
    both = simulate.predict("Test", 60, RACE_DAY, [practice], sprint, history)
    assert both.per_lap_s == alone.per_lap_s

    # 프랙티스에서 소프트를 길게 달리지 않았으면 스프린트로 채운다.
    short = make_practice()
    soft = short.stints["compound"] == "SOFT"
    short.stints.loc[soft & (short.stints["driver_number"] > 2), "compound"] = None
    history = [replace(past, practice_offsets={"SOFT": -1.0, "HARD": 1.0}) for past in history]
    gap = lambda laps, fast, slow: (1.0, 6)
    monkeypatch.setattr(analysis, "compound_pace_gap", gap)
    assert "SOFT" not in simulate.predict("Test", 60, RACE_DAY, [short], None, history).compounds
    filled = simulate.predict("Test", 60, RACE_DAY, [short], sprint, history)
    usual = simulate._centre([past.race_slopes["SOFT"] for past in history])[1]
    assert filled.compounds[0] == "SOFT" and filled.covariances[0][3, 3] ** 0.5 >= usual * 0.999


def test_learn_skips_wet_races_and_missing_results():
    race = race_session()
    learned = simulate.learn(race, [make_practice()], RACE_DAY)
    assert learned.race_slopes["SOFT"] == pytest.approx(DEG["SOFT"], abs=1e-6)
    assert learned.practice_slopes["SOFT"] - learned.race_slopes["SOFT"] == pytest.approx(0.05, abs=1e-6)
    assert learned.race_offsets["MEDIUM"] == 0
    missing = replace(race, session_results=race.session_results.assign(number_of_laps=None))
    assert simulate.learn(missing, [], RACE_DAY) is None
    race.stints.loc[0, "compound"] = "WET"
    assert simulate.learn(race, [], RACE_DAY) is None


def test_prediction_rejects_race_data_and_later_races():
    practice, history = make_practice(), make_history()
    for name in ("Race", "Qualifying"):
        with pytest.raises(ValueError, match="프랙티스와 스프린트만"):
            simulate.predict("Test", 60, RACE_DAY, [replace(practice, name=name)], None, history)
    with pytest.raises(ValueError, match="프랙티스와 스프린트만"):
        simulate.predict("Test", 60, RACE_DAY, [practice], replace(practice, name="Race"), history)
    history[0] = replace(history[0], race_start=RACE_DAY)
    with pytest.raises(ValueError, match="이후의 결승"):
        simulate.predict("Test", 60, RACE_DAY, [practice], None, history)


def test_prediction_refuses_without_history_or_practice():
    with pytest.raises(simulate.NotEnoughDataError, match="적어"):
        simulate.predict("Test", 60, RACE_DAY, [make_practice()], None, make_history(2))
    with pytest.raises(simulate.NotEnoughDataError, match="SOFT, MEDIUM, HARD"):
        simulate.predict("Test", 60, RACE_DAY, [], None, make_history())


def make_calendar():
    names = [("Catalunya", "Barcelona Grand Prix"), ("Monza", "Italian Grand Prix"), ("Madring", "Spanish Grand Prix")]
    rows = []
    for index, (circuit, meeting) in enumerate(names):
        for offset, name in enumerate(("Practice 1", "Race")):
            rows.append(
                (10 * index + offset, index, circuit, meeting, name, START + pd.Timedelta(days=7 * index + offset))
            )
    columns = ["session_key", "meeting_key", "circuit", "meeting_name", "session_name", "date_start"]
    return pd.DataFrame(rows, columns=columns)


@pytest.mark.parametrize("stops", [1, 2])
def test_pit_lap_times_agree_with_best_plan(stops):
    session = race_session()
    model = simulate.model_from_race(session, analysis.annotate_laps(session))
    table = simulate.pit_lap_times(model, stops, "SOFT")
    plan = simulate.best_plan(model, stops, "SOFT")
    fastest = table.loc[table["seconds"].idxmin()]
    assert fastest["seconds"] == pytest.approx(simulate.plan_time(model, plan.compounds, plan.stint_laps))
    assert table["lap"].is_unique and (table["lap"] >= simulate.MIN_STINT).all()
    for row in table.itertuples():
        ends = (0, *row.in_laps, model.race_laps)
        laps = tuple(b - a for a, b in zip(ends, ends[1:]))
        assert row.in_laps[0] == row.lap
        assert simulate.plan_time(model, row.compounds, laps) == pytest.approx(row.seconds)


def test_find_race():
    sessions = make_calendar()
    assert data.find_race(sessions, "monza")["session_key"] == 11
    assert data.find_race(sessions, " italian ")["session_key"] == 11
    for text in ("grand prix", "없는곳", ""):
        with pytest.raises(ValueError, match="Catalunya"):
            data.find_race(sessions, text)


def test_history_and_prediction_never_touch_this_race_or_later(monkeypatch):
    sessions = make_calendar()
    used = []

    class Loaded(dict):
        def __getitem__(self, key):
            used.append(key)
            return key

    monkeypatch.setattr(simulate, "learn", lambda race, practices, start: (race, practices, start))
    monkeypatch.setattr(simulate, "predict", lambda *arguments: arguments)
    race = data.find_race(sessions, "Monza")
    arguments = cli.prediction(sessions, Loaded(), race, 53)
    assert set(used) == {0, 1, 10}  # 앞선 주말 전체와 이번 주말의 프랙티스
    assert arguments[3] == [10] and arguments[4] is None


def test_free_tyre_change_is_not_priced():
    session = race_session()
    assert "최적 전략보다" in "\n".join(cli.compare_lines(session))
    late = (session.laps["driver_number"] == 1) & (session.laps["lap_number"] > 10)
    session.laps.loc[late, "date_start"] += pd.Timedelta(minutes=30)
    first = next(line for line in cli.compare_lines(session) if line.startswith("1위"))
    assert "최적 전략보다" not in first


def test_stop_under_safety_car_is_not_priced():
    at = lambda lap: START + pd.Timedelta(seconds=89 * lap)
    session = race_session(
        PLANS | {7: [("SOFT", 12), ("HARD", 40)]},
        messages=[(at(9), "SAFETY CAR DEPLOYED"), (at(10), "SAFETY CAR IN THIS LAP")],
    )
    lines = cli.compare_lines(session)
    assert "최적 전략보다" not in next(line for line in lines if line.startswith("1위"))
    assert "최적 전략보다" in next(line for line in lines if line.startswith("3위"))


def test_tyre_limit_is_explained():
    assert "27랩까지만" in "\n".join(cli.compare_lines(replace(race_session(), circuit="Lusail")))


def test_query_errors_hide_the_original_text():
    text = db.describe_error(psycopg.OperationalError("connection to server at secret-host failed"))
    assert "secret-host" not in text and "연결" in text
    text = db.describe_error(psycopg.DataError("bad value secret"))
    assert "secret" not in text and "연결" not in text


@pytest.mark.db
def test_server_errors_are_shown():
    with db.connect() as conn, pytest.raises(psycopg.Error) as caught:
        conn.execute("select 1 / 0")
    assert "division by zero" in db.describe_error(caught.value)


def test_compare_and_analyze_output_is_readable():
    session = race_session()
    text = "\n".join(cli.compare_lines(session) + cli.analyze_lines(session))
    assert "1스톱 최적" in text and "판정:" in text and "피트 손실:" in text
    assert "None" not in text and "nan" not in text
