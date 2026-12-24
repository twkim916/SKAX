"""여러 테스트가 함께 쓰는 가상의 기록."""

import pandas as pd

from pitstop import analysis, data, labels, review
from pitstop.summary import Race
from test_analysis import START
from test_simulate import race_session

CODES = {1: "NOR", 2: "PIA", 3: "VER", 4: "LEC", 5: "HAM", 6: "RUS"}


def make_details(session, gaps=None, notes=()):
    laps = session.laps
    positions = []
    for lap, group in laps.groupby("lap_number"):
        ends = group.assign(end=group["date_start"] + pd.to_timedelta(group["lap_duration"], unit="s"))
        for place, row in enumerate(ends.sort_values("end").itertuples(), 1):
            positions.append((row.driver_number, row.end, place))
    results = session.session_results.assign(gap_to_leader_s=[0.0, 5.0, 10.0, 15.0, 20.0, 25.0] if gaps is None else gaps, gap_to_leader_laps=None)
    control = pd.DataFrame(
        [(index, START, lap, "Other", None, text) for index, (lap, text) in enumerate(notes)],
        columns=["seq", "date", "lap_number", "category", "flag", "message"],
    )
    return data.RaceDetails(
        pd.DataFrame([(n, c, f"Driver {c}", "Team") for n, c in CODES.items()], columns=["driver_number", "name_acronym", "full_name", "team_name"]),
        pd.DataFrame(positions, columns=["driver_number", "date", "position"]),
        results,
        control,
        session.pit_stops.assign(stop_duration=2.5),
    )


def passing(session, driver, rival, lap, place=1, after=30.0):
    """driver가 lap번째 랩을 시작하고 after초 뒤에 rival을 앞질렀다는 기록."""
    laps = session.laps.set_index(["driver_number", "lap_number"])
    date = laps.loc[(driver, lap), "date_start"] + pd.Timedelta(seconds=after)
    return pd.DataFrame(
        [(date, driver, rival, place)],
        columns=["date", "overtaking_driver_number", "overtaken_driver_number", "position"],
    )


def make_records(session, **changes):
    numbers = session.laps["driver_number"].unique().tolist()
    standing = {"position_start": [2, 1], "position_current": [1, 2], "points_start": [10.0, 12.0], "points_current": [35.0, 30.0]}
    base = {
        "overtakes": passing(session, 2, 1, 5),
        "grid": pd.DataFrame({"driver_number": numbers, "position": range(1, len(numbers) + 1)}),
        "qualifying": pd.DataFrame(
            {"driver_number": numbers[:3], "position": [1, 2, None], "durations_s": [[80.0, 79.0, 78.0], [80.5, 79.2, None], None]}
        ),
        "points": pd.DataFrame({"driver_number": numbers, "points": 1.0}),
        "championship_drivers": pd.DataFrame({"driver_number": [1, 2]} | standing),
        "championship_teams": pd.DataFrame({"team_name": ["A", "B"]} | standing),
        "weather": pd.DataFrame(
            {"date": [START - pd.Timedelta(hours=1), START + pd.Timedelta(minutes=5)], "air_temperature": [10.0, 20.0],
             "track_temperature": [15.0, 30.0], "rainfall": [0.0, 0.0]}
        ),
    }
    return data.ReviewRecords(**(base | changes))


def make_race(session=None, notes=(), gaps=None, saved=None, **changes):
    """changes는 make_records에 넘기는 기록이다."""
    session = session or race_session()
    details, laps = make_details(session, gaps, notes), analysis.annotate_laps(session)
    built = review.build(session, details, make_records(session, **changes), laps)
    return Race(session, details, laps, built, labels.Names(details.drivers), saved)
