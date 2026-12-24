from dataclasses import replace

import pandas as pd
import pytest

from pitstop import analysis, labels, simulate, view
from samples import make_details, make_race
from test_simulate import race_session


@pytest.fixture
def race():
    session = race_session()
    return session, make_details(session), analysis.annotate_laps(session)


def test_pit_lap_table_and_chart(race):
    session, _, laps = race
    model, result, start = view.strategy(session, laps)
    table = view.pit_lap_table(model, start)
    assert table["더 걸리는 시간(초)"].min() == 0
    one = table[table["전략"] == "1스톱"]
    best = one.loc[one["더 걸리는 시간(초)"].idxmin()]
    low, high = result.one_stop.windows[0]
    assert low <= best["첫 피트인 랩"] <= high
    spec = view.pit_lap_chart(table, result, model.race_laps).to_dict()
    assert len(spec["layer"]) == 5
    rows = [row for values in spec["datasets"].values() for row in values]
    assert max(row["더 걸리는 시간(초)"] for row in rows) <= view.SHOWN_S


@pytest.mark.parametrize("start", ["SOFT", "MEDIUM", "HARD"])
def test_marked_lap_is_the_best_plan(race, start):
    model, _, _ = view.strategy(race[0], race[2])
    result = simulate.compare(model, start)
    table = view.pit_lap_table(model, start)
    spec = view.pit_lap_chart(table, result, model.race_laps).to_dict()
    marked = {row["이름"] for rows in spec["datasets"].values() for row in rows if "이름" in row}
    assert marked == {
        f"1스톱 최적 {result.one_stop.in_laps[0]}랩", f"2스톱 최적 {result.two_stop.in_laps[0]}랩",
    }


def test_pit_lap_table_without_one_stop(race):
    session, _, laps = race
    model, _, start = view.strategy(session, laps)
    short = simulate.RaceModel(**{**vars(model), "max_laps": tuple(18 for _ in model.max_laps)})
    table = view.pit_lap_table(short, start)
    assert set(table["전략"]) == {"2스톱"}
    view.pit_lap_chart(table, simulate.compare(short, start), model.race_laps).to_dict()
    none = simulate.RaceModel(**{**vars(model), "max_laps": tuple(6 for _ in model.max_laps)})
    assert view.pit_lap_table(none, start).empty


def test_tyre_table_covers_every_lap_and_puts_retired_last():
    session = race_session()
    session.session_results.loc[0, ["position", "dnf"]] = [None, True]
    table = view.tyre_table(make_race(session))
    assert table["순서"].iloc[0] == "2위 피아스트리" and table["순서"].iloc[-1] == "중도 포기 노리스"
    assert (table.groupby("순서")["랩 수"].sum() == 40).all()
    assert table[table["드라이버"] == "노리스"]["타이어"].tolist() == ["소프트", "하드"]
    view.tyre_chart(table).to_dict()


def test_unknown_tyre_is_named():
    session = race_session()
    session.stints.loc[session.stints["driver_number"] == 1, "compound"] = None
    assert "알 수 없음" in set(view.tyre_table(make_race(session))["타이어"])


@pytest.mark.parametrize(
    ("difference", "margin", "verdict", "expected"),
    [
        (11.2, 2.8, "1스톱이 빠름", "1스톱이 11.2초 빠르게 계산됨 (오차 ±2.8초)"),
        (-1.0, 3.0, "판단 불가", "판단 불가: 2스톱이 1.0초 빠르게 계산됨 (오차 ±3.0초). 이유"),
        (None, None, "판단 불가", "판단 불가: 이유"),
    ],
)
def test_verdict_line(difference, margin, verdict, expected):
    assert view.verdict_line(simulate.Comparison(None, None, difference, margin, None, verdict, "이유")) == expected


def test_safe_markdown():
    assert view.safe_markdown("**굵게** 20~24랩") == "**굵게** 20\\~24랩"
    assert view.safe_markdown("![x](https://a.b)") == "!\\[x\\](https\u200b://a.b)"
    assert view.safe_markdown("\\[x\\](y)") == "\\\\\\[x\\\\\\](y)"
    assert view.safe_markdown("https&#58;//a.b") == "https\\&#58;//a.b"
    assert view.safe_markdown("주소는www.a.b a@b.c") == "주소는www\u200b.a.b a@\u200bb.c"
    assert "<img" not in view.safe_markdown("<img src=x>").replace("\\<", "")


def test_names_and_race_label():
    assert labels.race_label("Suzuka", "Japanese Grand Prix") == "일본 그랑프리 (Suzuka)"
    assert labels.race_label("New", "New Grand Prix") == "New Grand Prix (New)"
    columns = ["driver_number", "name_acronym", "full_name", "team_name"]
    season = pd.DataFrame([(1, "OLD", "Old Name", "Audi"), (22, "TSU", "Yuki", "Audi")], columns=columns)
    names = labels.Names(pd.DataFrame([(1, "NOR", "Lando", "McLaren"), (5, "NEW", "New Driver", None)], columns=columns), season)
    assert [names.driver(n) for n in (1, 5, 22, 99)] == ["노리스", "New Driver", "츠노다", "99번"]
    assert [names.team(n) for n in (1, 5)] == ["맥라렌", "알 수 없음"]


@pytest.mark.parametrize(
    ("seconds", "text"), [(88.778, "1:28.778"), (59.9996, "1:00.000"), (120.0, "2:00.000"), (None, "-"), (float("nan"), "-")]
)
def test_lap_time(seconds, text):
    assert view.lap_time(seconds) == text


NOTES = [
    (12, "FIA STEWARDS: 5 SECOND TIME PENALTY FOR CAR 2 (PIA) - SPEEDING IN THE PIT LANE"),
    (3, "FIA STEWARDS: 10 SECOND TIME PENALTY FOR CAR 3 (VER) - SOMETHING NEW"),
    (8, "SAFETY CAR DEPLOYED"), (9, "SAFETY CAR IN THIS LAP"), (20, "VSC DEPLOYED"),
]


def tables(race):
    names = (
        "qualifying", "team_mates", "moments", "overtakes", "pressure", "strategies", "pit_stops", "undercuts",
        "tyre_wear", "results", "standings", "tyre_table",
    )
    return {name: getattr(view, name)(race) for name in names} | {"teams": view.standings(race, teams=True)}


@pytest.mark.parametrize("wet", [False, True])
def test_no_table_shows_empty_values(wet):
    session = race_session()
    session.session_results.loc[5, ["position", "dnf"]] = [None, True]
    if wet:
        session.stints.loc[0, "compound"] = "INTERMEDIATE"
    race = make_race(session, notes=NOTES)
    for name, table in tables(race).items():
        assert not table.astype(str).apply(lambda column: column.str.contains("nan|None|<NA>|NaT")).any(axis=None), name
    assert view.tyre_wear(race).empty is wet


def test_moments_are_in_lap_order_and_in_korean():
    session = race_session()
    session.session_results.loc[5, ["position", "dnf", "number_of_laps"]] = [None, True, 30]
    table = view.moments(make_race(session, notes=NOTES))
    laps = table["랩"].astype(int).tolist()
    assert laps == sorted(laps)
    texts = table["내용"].tolist()
    assert "피아스트리, 5초 페널티: 피트레인 과속" in texts and "페르스타펜, 10초 페널티: SOMETHING NEW" in texts
    assert "세이프티카가 나옴 (9랩까지)" in texts and "VSC가 나옴" in texts and table["내용"].iloc[-1].startswith("러셀 (원인은")
    assert table["랩"].iloc[-1] == "31"


def test_bands_without_an_end():
    bands = view.bands(make_race(notes=[(8, "SAFETY CAR DEPLOYED"), (10, "RED FLAG - RACE SUSPENDED"), (20, "VSC DEPLOYED")]))
    assert bands[["시작", "끝"]].to_numpy().tolist() == [[7, 10], [9, 20], [19, 20]]


def test_position_chart_highlights_only_picked_drivers():
    race = make_race(notes=NOTES)
    table = view.position_table(race)
    assert table[table["랩"] == 0].sort_values("순위")["드라이버"].iloc[0] == "노리스"
    first, second = view.LINE_COLOURS[:2]
    for colours, expected in (({}, []), ({5: 0, 2: 1}, [(["피아스트리", "해밀턴"], [second, first])])):
        spec = view.position_chart(race, colours).to_dict()
        scales = [layer["encoding"]["color"]["scale"] for layer in spec["layer"] if "scale" in layer["encoding"].get("color", {})]
        assert [(scale["domain"], scale["range"]) for scale in scales] == expected


def test_results_and_standings():
    race = make_race()
    table = view.results(race)
    assert table.iloc[0].tolist() == ["1위", "노리스", "Team", "1위", "=", "선두", "1", "40"]
    drivers = view.standings(race)
    assert drivers["변화"].tolist() == ["▲1", "▼1"] and drivers["이번 결승"].tolist() == ["+25", "+18"]


def test_pit_stops_explain_each_verdict():
    table = view.pit_stops(make_race())
    assert table["드라이버"].tolist() == ["노리스", "피아스트리", "페르스타펜", "르클레르", "해밀턴", "러셀"]
    assert table["설명"].str.len().gt(0).all() and "언더컷" not in table["평가"].tolist()
    passed = table[table["평가"] == "순위를 올림"]["설명"]
    lost = table[table["평가"] == "순위를 잃음"]["설명"]
    assert passed.str.contains("앞지름").all() and lost.str.contains("내줌").all()


def test_podium_and_cards():
    race = make_race()
    assert view.podium(race)[0] == ("1위", "노리스", "Team") and "선두와 5.0초" in view.podium(race)[1][2]
    assert [title for title, *_ in view.cards(race)] == ["퀄리파잉 1위", "가장 빠른 랩", "가장 빠른 피트스탑", "기온"]


def test_time_stopped_by_a_red_flag_is_not_a_pit_stop_time():
    session = race_session()
    race = make_race(session)
    lap = session.laps[(session.laps["driver_number"] == 1) & (session.laps["lap_number"] == 10)].iloc[0]
    control = session.race_control.iloc[:0].copy()
    control.loc[0, ["seq", "date", "lap_number", "message"]] = [0, lap["date_start"] + pd.Timedelta(seconds=30), 10, "RED FLAG - RACE SUSPENDED"]
    control["date"] = pd.to_datetime(control["date"], utc=True)
    halted = make_race(replace(session, race_control=control))
    first = [view.pit_stops(item).iloc[0] for item in (race, halted)]
    assert [(row["피트인 랩"], row["정차(초)"]) for row in first] == [(10, "2.5"), (10, "-")]


def test_battles_and_team_mates_are_written_out():
    race = make_race()
    columns = {
        "overtakes": ["lap", "driver", "rival", "place", "held_laps", "to_finish", "tyre", "tyre_age", "rival_tyre", "rival_tyre_age"],
        "pressure": ["first_lap", "last_lap", "laps", "driver", "rival", "place", "closest_s"],
        "team_mates": ["team", "first", "second", "segment", "qualifying_gap_s", "first_position", "second_position",
                       "first_points", "second_points", "pace_gap_s", "pace_ci95_s"],
    }
    for name, expected in columns.items():
        assert list(getattr(race.review, name).columns) == expected  # 계산 결과의 열이 바뀌면 함께 고친다
    rows = {
        "overtakes": [(5, 2, 1, 1, 36, True, "HARD", 4, None, float("nan"))],
        "pressure": [(6, 12, 7, 3, 2, 1, 0.42)],
        "team_mates": [("McLaren", 1, 2, "Q3", 0.2, 1, 2, 25, 18, 0.05, 0.3), ("Ferrari", 4, 5, "Q2", -0.1, 4, 5, 1, 0, -0.5, 0.2)],
    }
    tables = {name: pd.DataFrame(rows[name], columns=columns[name]) for name in rows}
    race = replace(race, review=replace(race.review, **tables))
    assert view.overtakes(race).iloc[0].tolist() == [5, "1위", "피아스트리", "노리스", "36랩 (끝까지)", "하드 5랩째 / 알 수 없음 -"]
    assert view.pressure(race).iloc[0].tolist() == ["6~12", 7, "1위", "피아스트리", "페르스타펜", "0.4"]
    assert view.team_mates(race).to_numpy().tolist() == [
        ["맥라렌", "노리스 / 피아스트리", "1위 / 2위", "25 / 18", "노리스 0.200초 (Q3)", "판단 불가 (0.05초 ±0.30)"],
        ["페라리", "르클레르 / 해밀턴", "4위 / 5위", "1 / 0", "해밀턴 0.100초 (Q2)", "해밀턴 0.50초 ±0.20"],
    ]
