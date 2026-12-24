"""저장된 실제 결승을 읽어 분석까지 이어지는지 확인한다. 읽기만 한다."""

import pytest

from pitstop import analysis, data, db, review, simulate

pytestmark = pytest.mark.db


def test_load_real_race_and_analyse():
    with db.connect() as conn:
        sessions = data.list_sessions(conn)
        races = sessions[sessions["session_name"] == "Race"]
        key = int(races.loc[races["circuit"] == "Catalunya", "session_key"].iloc[0])
        session = data.load_session(conn, key)
        pair = data.load_sessions(conn, [key, int(races["session_key"].iloc[0])])
        with pytest.raises(ValueError):
            data.load_session(conn, -1)
    laps = analysis.annotate_laps(session)
    loss = analysis.pit_loss(analysis.find_stops(laps), session.pit_stops)
    assert 15 < loss.median_s < 35
    assert analysis.fit_race(laps).degradation["HARD"].verdict == "저하 확인"
    assert pair[key].laps.equals(session.laps) and len(pair) == 2
    assert simulate.race_distance(session) == 66
    assert simulate.compare(simulate.model_from_race(session, laps)).two_stop is not None


def test_review_of_a_real_race():
    with db.connect() as conn:
        sessions = data.list_sessions(conn)
        races = sessions[sessions["session_name"] == "Race"]
        key = int(races.loc[races["circuit"] == "Baku", "session_key"].iloc[0])
        session, details, records = data.load_session(conn, key), data.load_details(conn, key), data.load_review(conn, key)
    result = review.build(session, details, records, analysis.annotate_laps(session))
    winner = int(details.results.iloc[0]["driver_number"])
    last = result.order[result.order["lap_number"] == result.order["lap_number"].max()]
    assert int(last.loc[last["place"] == 1, "driver_number"].iloc[0]) == winner  # 0.2초 차이로 끝난 레이스
    assert len(result.qualifying) == 22 and len(result.teams_standing) == 11 and len(result.overtakes)
