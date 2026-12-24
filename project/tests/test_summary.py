"""요약의 수치 확인과 저장 명령을 시험한다."""

import json
from contextlib import nullcontext
from dataclasses import replace

import pandas as pd
import pytest

from pitstop import data, db, summary
from pitstop.summary import data_facts, problems, tidy, unsupported_numbers
from samples import make_race
from test_analysis import START

GOOD = ["노리스가 1위로 출발해 끝까지 앞서며 우승했습니다.", "피아스트리는 5.0초 뒤진 2위로 들어왔습니다.", "챔피언십 선두는 노리스로 바뀌었습니다."]


def kept(lines, author="claude"):
    return data.Summary(tuple(lines), author, summary.fingerprint(summary.facts(make_race())))


RESULT = {
    "날짜": "7월 26일", "레이스 랩 수": 70, "시간 차이(초)": 11.2, "오차(±초)": 2.8, "확률(%)": 63,
    "전략": "소프트 → 하드 → 하드 (피트인 22, 45랩)", "구간": ["18~24랩"], "선두와 차이": "15.1초",
    "순위": [{"출발 순위": 8, "결승 순위": 5}], "포인트": 219.0,
}


@pytest.mark.parametrize(
    ("text", "missing"),
    [
        ("11.2초, 약 11초, 오차 2.8초", []), ("1스톱과 2스톱, 2026년", []), ("11.3초", ["11.3초"]), ("12초", ["12초"]),
        ("1,234초", ["1234초"]), ("23랩과 23랩", ["23랩"]), ("22랩과 45번째 바퀴", []), ("22초를 잃어요", ["22초"]),
        ("4초 빨라요", ["4초"]), ("18~24랩", []), ("8위에서 5위", []), ("10위", ["10위"]), ("63%", []), ("70%", ["70%"]),
        ("219포인트", []), ("220포인트", ["220포인트"]), ("219랩", ["219랩"]), ("45포인트", ["45포인트"]),
        ("선두가 3번", ["3번"]), ("4명 포기", ["4명"]), ("시즌 3번째 우승", ["3번"]), ("F1 Q3", []), ("1위와 15.1초 차이", []),
    ],
)
def test_unsupported_numbers(text, missing):
    assert unsupported_numbers(text, data_facts(RESULT)) == missing


def test_facts_are_named_and_carry_units():
    source = summary.facts(make_race())
    text = json.dumps(source, ensure_ascii=False, allow_nan=False)
    assert source["결승 상위권"][0] == {
        "결승 순위": 1, "드라이버": "노리스", "팀": "Team", "출발 순위": 1, "선두와 차이": "선두",
    }
    assert "NaN" not in text and (10.0, "랩") in data_facts(source) and (25.0, "초") not in data_facts(source)
    assert source["레이스 전 챔피언십 선두"] == "피아스트리"


def test_problems():
    source = summary.facts(make_race())
    assert problems(GOOD, source) == []
    assert "2줄" in problems(GOOD[:2], source)[0]
    assert "99초" in problems([*GOOD[:2], "마지막 차이는 99초였다고 합니다."], source)[0]
    assert "알론소" in problems([*GOOD[:2], "알론소가 가장 많이 순위를 올렸습니다."], source)[0]
    assert "페라리" in problems([*GOOD[:2], "페라리가 전략으로 앞섰다고 합니다."], source)[0]
    assert problems([*GOOD[:2], "선두는 레이스 동안 9번 바뀌었습니다."], source) == ["자료에 없거나 단위가 다른 수치: 9번"]
    assert "자여야" in problems([*GOOD[:2], "짧음"], source)[0]


def test_tidy():
    assert tidy(" 171.0포인트와 12.5포인트, 2.0초 ") == "171포인트와 12.5포인트, 2.0초"


def test_saved_summary_is_used_only_while_it_matches():
    race = make_race()
    assert summary.lines_for(replace(race, saved=kept(GOOD))) == (GOOD, True)
    # 수치가 모두 맞아도 요약을 쓸 때와 자료가 다르면 쓰지 않는다.
    lines, saved = summary.lines_for(replace(race, saved=data.Summary(tuple(GOOD), "claude", "옛 지문")))
    assert not saved and lines[0] == "노리스가 1위로 출발해 우승했습니다. 2위 피아스트리보다 5.0초 앞섰습니다."
    assert lines[-1] == "레이스 뒤 드라이버 챔피언십 선두는 노리스이며 35포인트입니다."


@pytest.fixture
def command(monkeypatch):
    """DB 없이 명령을 실행한다. 저장한 요약을 돌려준다."""
    sessions = pd.DataFrame(
        [(1, 1, "Suzuka", "Japanese Grand Prix", "Race", START), (2, 2, "Monza", "Italian Grand Prix", "Race", START)],
        columns=["session_key", "meeting_key", "circuit", "meeting_name", "session_name", "date_start"],
    )
    stored = {}
    monkeypatch.setattr(db, "connect", lambda: nullcontext())
    monkeypatch.setattr(data, "list_sessions", lambda conn: sessions)
    monkeypatch.setattr(summary, "load_race", lambda conn, key: replace(make_race(), saved=stored.get(key)))
    monkeypatch.setattr(summary, "save", lambda conn, key, lines, author, source: stored.update({key: kept(lines, author)}))

    def run(*arguments):
        monkeypatch.setattr("sys.argv", ["summary", *arguments])
        return summary.main(), stored

    return run


def test_summary_is_checked_before_saving(command, capsys):
    assert command("--race", "Suzuka", "--write", *GOOD) == (0, {1: kept(GOOD)})
    assert command("--race", "Suzuka", "--author", "person", "--write", *GOOD)[1] == {1: kept(GOOD, "person")}
    code, stored = command("--race", "Monza", "--write", *GOOD[:2], "마지막 차이는 99초였다고 합니다.")
    assert code == 1 and set(stored) == {1} and "99초" in capsys.readouterr().err


def test_facts_come_with_the_rules(command, capsys):
    assert command("--race", "Suzuka", "--facts") == (0, {})
    text = capsys.readouterr().out
    assert summary.RULES in text and json.loads(text[text.index("{"):]) == summary.facts(make_race())
    for arguments in (["--facts"], ["--write", *GOOD]):
        with pytest.raises(SystemExit):
            command(*arguments)


def test_missing_and_old_summaries_are_listed(command, capsys):
    _, stored = command("--race", "Suzuka", "--write", *GOOD)
    command()
    text = capsys.readouterr().out
    assert "[Monza] 요약 없음" in text and "[Suzuka]" not in text
    stored[1] = stored[1]._replace(facts_hash="옛 지문")
    command()
    assert "[Suzuka] 계산과 달라짐" in capsys.readouterr().out
    command("--show")
    assert "Claude, 오래돼서" in capsys.readouterr().out
    stored.update({1: kept(GOOD), 2: kept(GOOD)})
    command()
    assert capsys.readouterr().out == "모두 최신입니다.\n"


def test_race_without_results_has_no_summary(command, monkeypatch, capsys):
    whole = make_race()
    session = replace(whole.session, session_results=whole.session.session_results.iloc[:0])
    monkeypatch.setattr(summary, "load_race", lambda conn, key: make_race(session, gaps=[]))
    assert command("--race", "Suzuka", "--write", *GOOD) == (1, {})
    assert "결승 결과가 없어" in capsys.readouterr().err
    command()
    assert "결승 결과 없음" in capsys.readouterr().out
