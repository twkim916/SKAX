"""답을 아는 가상의 레이스로 리뷰 계산을 확인한다."""

from dataclasses import replace

import pandas as pd
import pytest

from pitstop import analysis, review
from samples import make_details, make_records, passing
from test_analysis import START, make_session
from test_simulate import race_session

TOTAL = 20


def race(plans=None, slow=None, messages=(), total=TOTAL, **options):
    plans = plans or {driver: [("HARD", total)] for driver in (1, 2, 3)}
    session = race_session(plans, total=total, slow=slow, messages=messages, **options)
    return session, analysis.annotate_laps(session)


def order_of(session, laps):
    return review.lap_order(session, laps, make_details(session, gaps=[0.0] * len(session.session_results)).positions)


def found(session, laps, *records):
    table = review.key_overtakes(session, laps, order_of(session, laps), pd.concat(records, ignore_index=True))
    return [(row.lap, row.driver, row.rival, row.held_laps) for row in table.itertuples()]


def test_lap_order_and_start():
    session, laps = race(slow={(1, 5): 2.0})
    order = order_of(session, laps).set_index(["lap_number", "driver_number"])["place"]
    assert [order[(4, n)] for n in (1, 2, 3)] == [1, 2, 3]
    assert [order[(5, n)] for n in (1, 2, 3)] == [2, 1, 3]


def finish(slow, feed, grid_gap=0.0, extra_lap=False):
    """순위 기록이 feed 순서로 남았을 때 마지막 랩을 마친 순서."""
    session, laps = race(grid_gap=grid_gap, slow=slow)
    date = laps["date_start"].max() + pd.Timedelta(seconds=85)
    if extra_lap:  # 1번만 결승선 뒤의 랩 기록이 있다
        last = laps[(laps["driver_number"] == 1) & (laps["lap_number"] == TOTAL)]
        end = last["date_start"] + pd.to_timedelta(last["lap_duration"], unit="s")
        laps = pd.concat([laps, last.assign(lap_number=TOTAL + 1, date_start=end)], ignore_index=True)
    positions = pd.DataFrame({"driver_number": feed, "date": [date] * 3, "position": [1, 2, 3]})
    order = review.lap_order(session, laps, positions)
    last = order[order["lap_number"] == TOTAL].sort_values("place")
    assert last["place"].tolist() == [1, 2, 3]
    return last["driver_number"].tolist()


def test_position_feed_only_settles_a_close_finish():
    assert finish({(2, 2): -1.9}, [2, 1, 3]) == [2, 1, 3]
    assert finish({(2, 2): -1.9}, [2, 1, 3], extra_lap=True) == [2, 1, 3]
    assert finish({(2, 2): -1.9, (3, 2): -3.8}, [3, 2, 1]) == [3, 2, 1]
    # 크게 앞서 들어왔는데 순위 기록이 뒤바뀌었으면 페널티이므로 트랙 순서를 지킨다.
    assert finish({}, [2, 1, 3], grid_gap=1.0) == [1, 2, 3]


def test_key_overtake_is_kept_for_three_laps():
    session, laps = race(slow={(1, 5): 4.0})
    assert found(session, laps, passing(session, 2, 1, 5)) == [(5, 2, 1, 16)]
    assert found(session, laps, passing(session, 2, 1, 5, place=11)) == []
    # 결승선 바로 뒤에 온 기록은 앞 랩의 추월이다.
    assert found(session, laps, passing(session, 2, 1, 6, after=2)) == [(5, 2, 1, 16)]
    # 이미 앞서 있었으면 추월이 아니다.
    assert found(session, laps, passing(session, 2, 1, 9)) == []


@pytest.mark.parametrize(("back", "expected"), [(7, []), (8, [(5, 2, 1, 3)])])
def test_overtake_lost_too_soon_is_dropped(back, expected):
    session, laps = race(slow={(1, 5): 4.0, (2, back): 4.0})
    assert found(session, laps, passing(session, 2, 1, 5)) == expected


def test_overtake_near_the_finish_must_last_to_the_flag():
    session, laps = race(slow={(1, 19): 4.0})
    assert found(session, laps, passing(session, 2, 1, 19)) == [(19, 2, 1, 2)]
    session, laps = race(slow={(1, 19): 4.0, (2, 20): 4.0})
    assert found(session, laps, passing(session, 2, 1, 19)) == []


def test_pit_stops_and_first_lap_are_not_overtakes():
    plans = {1: [("SOFT", 8), ("HARD", TOTAL)], 2: [("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    session, laps = race(plans)
    assert found(session, laps, passing(session, 2, 1, 8), passing(session, 2, 1, 9)) == []
    session, laps = race(slow={(1, 1): 2.0})
    assert found(session, laps, passing(session, 2, 1, 1)) == []


def at(lap, seconds=10):
    return START + pd.Timedelta(seconds=90 * (lap - 1) + seconds)


def test_safety_car_restart_counts_but_red_flag_restart_does_not():
    safety = [(at(5), "SAFETY CAR DEPLOYED"), (at(7), "SAFETY CAR IN THIS LAP")]
    session, laps = race(slow={(1, 8): 4.0}, messages=safety)
    assert found(session, laps, passing(session, 2, 1, 8, after=12)) == [(8, 2, 1, 13)]
    session, laps = race(slow={(1, 6): 4.0}, messages=safety)
    assert found(session, laps, passing(session, 2, 1, 6)) == []
    # 재개 시각에서 3랩 뒤까지, 그 시각이 든 랩은 통째로 뺀다.
    red = [(at(5), "RED FLAG - RACE SUSPENDED"), (at(5, 20), f"RACE WILL RESUME AT 12:{at(6).minute:02d}")]
    window = analysis.neutral_windows(race(messages=red)[0].race_control, 90)[0]
    lap = int((window[1] - START).total_seconds() // 90) + 1
    session, laps = race(slow={(1, lap): 4.0}, messages=red)
    assert found(session, laps, passing(session, 2, 1, lap, after=80)) == []


def test_pressure_needs_five_laps_without_a_pass():
    session, laps = race(grid_gap=0.5, slow={(2, 2): -0.3})
    table = review.pressure(order_of(session, laps))
    first = table.iloc[0]
    assert (first["driver"], first["rival"], first["place"], first["first_lap"]) == (2, 1, 1, 2)
    assert first["laps"] >= 5 and first["closest_s"] < 1
    # 압박 끝에 지나갔으면 추월이므로 넣지 않는다.
    session, laps = race(grid_gap=0.5, slow={(2, 2): -0.3, (1, 8): 3.0})
    passed = review.pressure(order_of(session, laps))
    assert not ((passed["driver"] == 2) & (passed["rival"] == 1)).any()
    # 앞차가 피트에 들어가 끝났으면 트랙에서는 지나가지 못한 것이다.
    plans = {1: [("HARD", 7), ("HARD", TOTAL)], 2: [("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    session, laps = race(plans, grid_gap=0.5, slow={(2, 2): -0.3})
    table = review.pressure(order_of(session, laps))
    mine = table[(table["driver"] == 2) & (table["rival"] == 1)]
    assert list(zip(mine["first_lap"], mine["last_lap"])) == [(2, 6)]


def test_lead_changes_name_the_cause():
    plans = {1: [("SOFT", 8), ("HARD", TOTAL)], 2: [("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    session, laps = race(plans, slow={(2, 14): 5.0})
    table = review.lead_changes(order_of(session, laps), pd.Series({1: 1, 2: 2, 3: 3}))
    rows = [(row.driver, row.previous, row.cause) for row in table.itertuples()]
    assert rows == [(2, 1, "앞선 선두의 피트스탑"), (3, 2, "트랙에서 순위 변화")]


def test_wrong_lap_start_is_repaired():
    session, laps = race()
    clean = review.repair_starts(laps)
    late = laps["date_start"].where(
        ~((laps["driver_number"] == 1) & (laps["lap_number"] == 6)), laps["date_start"] + pd.Timedelta(seconds=30)
    )
    broken = laps.assign(date_start=late)
    assert order_of(session, broken)["driver_number"].tolist() != order_of(session, laps)["driver_number"].tolist()
    gap = (review.repair_starts(broken)["date_start"] - clean["date_start"]).dt.total_seconds().abs()
    assert gap.max() < 0.01
    # 한 랩 건너 둘이 틀려도 사이의 맞는 랩은 바꾸지 않는다.
    twice = laps["date_start"] + pd.to_timedelta(30.0 * ((laps["driver_number"] == 1) & laps["lap_number"].isin([6, 8])), unit="s")
    gap = (review.repair_starts(laps.assign(date_start=twice))["date_start"] - clean["date_start"]).dt.total_seconds().abs()
    assert gap.max() < 0.01
    # 다음 랩이 짧아지지 않았으면 실제로 멈춘 것일 수 있어 그대로 둔다.
    stopped = laps["date_start"] + pd.to_timedelta(30.0 * ((laps["driver_number"] == 1) & (laps["lap_number"] >= 6)), unit="s")
    kept = review.repair_starts(laps.assign(date_start=stopped))
    assert (kept["date_start"] - clean["date_start"]).dt.total_seconds().max() == 30


def test_missing_lap_of_the_leader_is_not_a_lead_change():
    session, laps = race()
    order = order_of(session, laps)
    order = order[~((order["driver_number"] == 1) & (order["lap_number"] == 5))].copy()
    order["place"] = order.groupby("lap_number")["end"].rank().astype(int)
    assert review.lead_changes(order, pd.Series({1: 1, 2: 2, 3: 3})).empty
    gone = order[~((order["driver_number"] == 1) & (order["lap_number"] >= 5))].copy()
    gone["place"] = gone.groupby("lap_number")["end"].rank().astype(int)
    table = review.lead_changes(gone, pd.Series({1: 1, 2: 2, 3: 3}))
    assert table.to_numpy().tolist() == [[5, 2, 1, "앞선 선두가 멈춤"]]


def test_lapped_drivers_finish_on_their_own_last_lap():
    session, _ = race(slow={(2, 18): 4.0})
    results = session.session_results.assign(number_of_laps=[20, 19, 19])
    session = replace(session, session_results=results)
    laps = analysis.annotate_laps(session)
    assert found(session, laps, passing(session, 3, 2, 18)) == [(18, 3, 2, 2)]
    session = replace(session, session_results=results.assign(dnf=[False, True, False]))
    assert found(session, laps, passing(session, 3, 2, 18)) == []


def test_overtake_before_the_rival_pits_is_not_counted():
    plans = {1: [("HARD", 7), ("HARD", TOTAL)], 2: [("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    session, laps = race(plans, slow={(1, 5): 4.0})
    assert found(session, laps, passing(session, 2, 1, 5)) == []


def effects(plans, served=None, **options):
    session, laps = race(plans, **options)
    details = make_details(session, gaps=[0.0] * len(plans))
    order = review.lap_order(session, laps, details.positions)
    visits = review.pit_visits(session, details, laps, order)
    return review.pit_effects(session, laps, order, visits, served or {}).set_index("driver_number")


def test_undercut_is_a_good_pit_stop():
    plans = {n: [("HARD", last), ("HARD", TOTAL)] for n, last in ((1, 10), (2, 8), (3, 12))}
    table = effects(plans, slow={(2, 9): -3.0})
    assert table["verdict"].to_dict() == {1: "순위를 잃음", 2: "순위를 올림", 3: "순위 효과 없음"}
    assert (table.loc[2, "passed"], table.loc[1, "lost_to"]) == ((1,), (2,))
    assert table.loc[2, "gained_s"] > 0 and not table.loc[1, "unlucky"]
    assert "앞차를 노린 언더컷" in table.loc[2, "background"]
    assert "먼저 들어간 경쟁자에 대응" in table.loc[1, "background"]


def test_losing_to_a_safety_car_stop_is_bad_luck():
    plans = {1: [("HARD", 8), ("HARD", TOTAL)], 2: [("HARD", 11), ("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    messages = [(at(11), "SAFETY CAR DEPLOYED"), (at(13), "SAFETY CAR IN THIS LAP")]
    table = effects(plans, slow={(2, 12): -15.0}, messages=messages)
    assert table.loc[1, "lost_to"] == (2,) and table.loc[1, "unlucky"]
    assert table.loc[2, "background"][0] == "세이프티카나 VSC로 손실이 줄어든 때"


def test_safety_car_right_after_the_stop_is_bad_luck():
    plans = {1: [("HARD", 8), ("HARD", TOTAL)], 2: [("HARD", 10), ("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    messages = [(at(9, 40), "SAFETY CAR DEPLOYED"), (at(13), "SAFETY CAR IN THIS LAP")]
    table = effects(plans, slow={(2, 11): -15.0}, messages=messages)
    assert table.loc[1, "unlucky"] and not any("세이프티카" in text for text in table.loc[1, "background"])
    assert "세이프티카나 VSC로 손실이 줄어든 때" in table.loc[2, "background"]


def test_stop_after_the_restart_is_a_normal_stop():
    plans = {1: [("HARD", 8), ("HARD", TOTAL)], 2: [("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    messages = [(at(5), "SAFETY CAR DEPLOYED"), (at(7), "SAFETY CAR IN THIS LAP")]
    assert not any("세이프티카" in text for text in effects(plans, messages=messages).loc[1, "background"])


@pytest.mark.parametrize(("seconds", "during"), [(700, True), (760, False)])
def test_red_flag_after_the_stop_does_not_change_its_meaning(seconds, during):
    """1번은 출발하고 약 730초 뒤에 피트에 들어간다."""
    plans = {1: [("HARD", 8), ("HARD", TOTAL)], 2: [("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    messages = [(START + pd.Timedelta(seconds=seconds), "RED FLAG - RACE SUSPENDED")]
    row = effects(plans, messages=messages).loc[1]
    assert ("적기로 레이스가 멈춤" in row["background"]) is during
    assert ("적기" in row["reason"]) is during


def test_back_to_back_stops_are_not_blamed_on_each_other():
    plans = {1: [("HARD", 10), ("HARD", 13), ("HARD", TOTAL)], 2: [("HARD", 11), ("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    assert set(effects(plans)["verdict"]) == {"판단 불가"}


def test_rival_with_two_stops_counts_once():
    plans = {1: [("HARD", 20), ("HARD", 40)], 2: [("HARD", 14), ("HARD", 26), ("HARD", 40)], 3: [("HARD", 40)]}
    assert effects(plans, total=40).loc[1, "compared"] == 1


def test_car_ahead_that_already_stopped_is_not_undercut():
    plans = {1: [("HARD", 5), ("HARD", TOTAL)], 2: [("HARD", 14), ("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    table = effects(plans, slow={(2, 6): 21.0})
    assert "앞차를 노린 언더컷" not in table.loc[2, "background"]


def test_penalty_stops_are_explained():
    plans = {1: [("HARD", 8), ("HARD", TOTAL)], 2: [("HARD", 10), ("HARD", TOTAL)], 3: [("HARD", TOTAL)]}
    table = effects(plans, served={(1, 8): None, (2, 10): 5.0})
    assert table.loc[1, "background"] == ("페널티 이행",) and table.loc[1, "verdict"] == "평가하지 않음"
    # 페널티를 채운 상대와는 비교하지 않는다.
    assert table.loc[2, "penalty_s"] == 5.0 and table.loc[2, "compared"] == 0


def test_lonely_stop_cannot_be_judged():
    table = effects({1: [("HARD", 8), ("HARD", TOTAL)], 2: [("HARD", TOTAL)], 3: [("HARD", TOTAL)]})
    assert table.loc[1, "verdict"] == "판단 불가" and "비교 대상" in table.loc[1, "reason"]


def test_served_penalties_are_matched_to_the_stop():
    visits = pd.DataFrame(
        {
            "driver_number": [10, 10, 6, 5, 7, 1, 2, 3], "in_lap": [16, 40, 9, 12, 20, 9, 9, 9],
            "stop_s": [8.4, 2.5, None, 2.5, 12.9, 2.5, 2.5, 2.5],
        }
    )
    double = "FIA STEWARDS: PENALTY SERVED - 5 SECOND TIME PENALTY FOR CAR 7 (X) - TRACK LIMITS"
    control = pd.DataFrame(
        [
            (21, "FIA STEWARDS: PENALTY SERVED - 5 SECOND TIME PENALTY FOR CAR 10 (GAS) - CAUSING A COLLISION"),
            (13, "FIA STEWARDS: PENALTY SERVED - DRIVE THROUGH PENALTY FOR CAR 6 (HAD) - FALSE START"),
            (15, "FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 5 (BOR) - TRACK LIMITS"),
            (24, double), (24, double),
        ],
        columns=["lap_number", "message"],
    )
    assert review.served_penalties(control, visits) == {(10, 16): 5.0, (6, 9): None, (7, 20): 10.0}


def test_penalties_and_interruptions():
    control = pd.DataFrame(
        [
            (3, "FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 10 (GAS) - SPEEDING IN THE PIT LANE (16:02:16)"),
            (4, "FIA STEWARDS: PENALTY SERVED - 5 SECOND TIME PENALTY FOR CAR 10 (GAS) - SPEEDING IN THE PIT LANE"),
            (5, "FIA STEWARDS: STOP-AND-GO PENALTY FOR CAR 6 (HAD)"),
            (6, "FIA STEWARDS: INCIDENT INVOLVING CAR 63 (RUS) UNDER INVESTIGATION - FAILING TO SERVE TIME PENALTY CORRECTLY"),
            (7, "VSC DEPLOYED"), (8, "SAFETY CAR DEPLOYED"), (10, "SAFETY CAR IN THIS LAP"),
            (12, "RED FLAG - RACE SUSPENDED"), (12, "RACE WILL RESUME AT 15:33"), (15, None),
            (20, "VSC DEPLOYED"), (21, "VSC ENDING"),
        ],
        columns=["lap_number", "message"],
    )
    control["seq"] = range(len(control))
    rows = [tuple(row) for row in review.penalties(control).astype(object).itertuples(index=False)]
    assert rows == [(3, 10, "5 SECOND TIME PENALTY", "SPEEDING IN THE PIT LANE"), (5, 6, "STOP-AND-GO PENALTY", None)]
    table = review.interruptions(control)
    assert table["kind"].tolist() == ["VSC", "세이프티카", "적기", "VSC"]
    assert table["first_lap"].tolist() == [7, 8, 12, 20]
    assert table["last_lap"].fillna(0).tolist() == [0, 10, 12, 21]


def test_start_uses_the_real_order_and_dnf_has_no_gain():
    session, _ = race()
    results = session.session_results.assign(dnf=[False, False, True], position=[1, 2, None])
    session = replace(session, session_results=results)
    details = make_details(session, gaps=[0.0] * 3)
    first = pd.DataFrame({"driver_number": [2, 3, 1], "date": START - pd.Timedelta(minutes=30), "position": [1, 2, 3]})
    details = replace(details, positions=pd.concat([first, details.positions]))
    table = review.position_changes(details, make_records(session)).set_index("driver_number")
    assert table["start"].tolist() == [3, 1, 2] and table["planned_start"].tolist() == [1, 2, 3]
    assert (table.loc[1, "gained"], table.loc[2, "gained"]) == (2, -1)
    assert pd.isna(table.loc[3, "gained"])


def test_whole_review_of_a_strategy_race():
    session = race_session()
    laps = analysis.annotate_laps(session)
    details = make_details(session)
    result = review.build(session, details, make_records(session), laps)
    one = result.stints[result.stints["driver_number"] == 1]
    assert list(zip(one["compound"], one["first_lap"], one["last_lap"], one["fresh"])) == [("SOFT", 1, 10, True), ("HARD", 11, 40, True)]
    visit = result.visits[result.visits["driver_number"] == 1].iloc[0]
    assert (visit["in_lap"], visit["stop_s"], visit["changed"], visit["slowed"]) == (10, 2.5, True, False)
    assert visit["place_before"] == 1 and visit["place_after"] > 1
    plans = result.strategies.set_index("driver_number")
    assert plans.loc[1, "same_start"] == 2 and plans.loc[1, "same_order"] == 1
    assert (plans["slower_s"].dropna() >= -1e-6).all() and plans["slower_s"].notna().any()
    assert (plans["reason"].notna() | plans["slower_s"].notna()).all()
    effect = result.pit_effects.set_index("driver_number")
    assert "타이어 성능 저하" in effect.loc[1, "background"]
    qatar = replace(session, circuit="Lusail")
    limited = review.build(qatar, details, make_records(qatar), laps).pit_effects.set_index("driver_number")
    assert [n for n in limited.index if "타이어 사용 한도" in limited.loc[n, "background"]] == [6]
    assert result.highlights.air_c == 20.0 and result.highlights.track_c == 30.0
    assert result.highlights.fastest_stop[2] == 2.5 and not result.highlights.wet
    assert result.drivers_standing["moved"].tolist() == [1, -1]
    assert result.drivers_standing["scored"].tolist() == [25.0, 18.0]


def test_strategy_explains_when_it_cannot_be_priced():
    session, laps = race()
    table = review.driver_strategies(session, laps)
    assert table["slower_s"].isna().all() and table["reason"].str.len().gt(0).all()


def test_qualifying_and_team_mates():
    session, _ = race()
    records = make_records(session)
    table = review.qualifying_table(records)
    assert table["segment"].fillna("").tolist() == ["Q3", "Q2", ""]
    assert table["gap_s"].iloc[:2].tolist() == pytest.approx([0.0, 0.2])
    details = make_details(session, gaps=[0.0] * 3)
    details = replace(details, drivers=details.drivers[details.drivers["driver_number"] <= 2])
    pace = pd.DataFrame({"pace_s": {1: 90.0, 2: 90.3}, "ci95_s": {1: 0.3, 2: 0.4}})
    pair = review.team_mates(details, records, pace).iloc[0]
    # 둘 다 달린 마지막 구간인 Q2에서 비교한다.
    assert (pair["first"], pair["second"], pair["segment"]) == (1, 2, "Q2")
    assert pair["qualifying_gap_s"] == pytest.approx(0.2) and pair["pace_gap_s"] == pytest.approx(0.3)
    assert pair["pace_ci95_s"] == pytest.approx(0.5)
    # 뒤 번호가 앞서 들어왔으면 그 드라이버가 기준이다.
    results = details.results.assign(position=[2, 1, 3])
    pair = review.team_mates(replace(details, results=results), records, pace).iloc[0]
    assert (pair["first"], pair["second"]) == (2, 1) and pair["qualifying_gap_s"] == pytest.approx(-0.2)


def test_race_pace_removes_tyre_and_fuel():
    session = race_session()
    pace = review.race_pace(session, analysis.annotate_laps(session))["pace_s"]
    assert (pace - pace[1]).tolist() == pytest.approx([0.1 * n for n in range(6)], abs=1e-6)
    wet = replace(session, weather=rainy(5))
    assert review.race_pace(wet, analysis.annotate_laps(wet)).empty


def rainy(minute):
    """출발하고 minute분 뒤에만 비가 온 날씨 기록."""
    dates = [START + pd.Timedelta(minutes=value) for value in (minute, 10)]
    return pd.DataFrame({"date": dates, "air_temperature": 20.0, "track_temperature": 30.0, "rainfall": [1.0, 0.0]})


def test_wet_race_still_gives_a_review():
    session = replace(race_session(), weather=rainy(5))
    result = review.build(session, make_details(session), make_records(session, weather=rainy(5)), analysis.annotate_laps(session))
    assert result.strategies["reason"].notna().all() and result.highlights.wet
    assert result.team_mates.empty or result.team_mates["pace_gap_s"].isna().all()
    assert len(result.pit_effects) == 6
    # 출발 전이나 끝난 뒤에만 비가 왔으면 젖은 노면의 레이스가 아니다.
    for minute in (-30, 90):
        dry = replace(session, weather=rainy(minute))
        result = review.build(dry, make_details(dry), make_records(dry, weather=rainy(minute)), analysis.annotate_laps(dry))
        assert not result.highlights.wet and result.strategies["reason"].isna().any()


def test_missing_records_give_empty_tables():
    session = make_session({1: [("HARD", 5)]}, total=5)
    laps = analysis.annotate_laps(session)
    empty = pd.DataFrame(columns=["driver_number", "date", "position"])
    order = review.lap_order(session, laps, empty)
    none = pd.DataFrame(columns=["date", "overtaking_driver_number", "overtaken_driver_number", "position"])
    assert review.key_overtakes(session, laps, order, none).empty
    assert review.pressure(order).empty
    assert review.lead_changes(order, pd.Series(dtype=int)).empty
