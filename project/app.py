"""그랑프리 리뷰 화면. 실행: uv run streamlit run app.py"""

import psycopg
import streamlit as st

from pitstop import data, db, labels, simulate, summary, view
from pitstop.config import MissingSettingError
from pitstop.summary import Race

CACHE_S = 12 * 3600  # 발표 중에 만료되어 다시 읽지 않도록 넉넉히 잡는다
WRITERS = {"claude": "AI(Claude)가", "person": "사람이"}
EVERYONE = "전체"
PICK_COLUMNS = 8

st.set_page_config(page_title="F1 그랑프리 리뷰", page_icon="🏁", layout="wide")


@st.cache_resource(ttl=CACHE_S, show_spinner="레이스 목록을 불러오는 중입니다.")
def get_races() -> dict[int, str]:
    """세션 번호와 화면에 보여줄 이름. 치른 순서다."""
    with db.connect() as conn:
        sessions = data.list_sessions(conn)
    races = sessions[sessions["session_name"] == "Race"]
    return {row.session_key: labels.race_label(row.circuit, row.meeting_name) for row in races.itertuples()}


# 여러 화면이 함께 쓰므로 받은 표를 고치지 않는다.
@st.cache_resource(ttl=CACHE_S, max_entries=50, show_spinner=False)
def get_race(session_key: int) -> Race:
    with db.connect() as conn:
        return summary.load_race(conn, session_key)


@st.cache_resource(ttl=CACHE_S, max_entries=50, show_spinner=False)
def get_strategy(_race: Race, session_key: int) -> tuple:
    return view.strategy(_race.session, _race.laps)


def show_table(table, empty: str) -> None:
    if table.empty:
        st.info(empty)
    else:
        st.dataframe(table, hide_index=True, height="content")


def show_overview(race: Race) -> None:
    lines, saved = summary.lines_for(race)
    st.subheader("핵심 요약")
    for line in lines:
        st.markdown(f"- {view.safe_markdown(line)}")
    st.caption(
        f"{WRITERS[race.saved.author]} 계산 결과를 바탕으로 미리 쓴 요약입니다. 숫자는 계산 결과와 자동으로 대조했습니다." if saved
        else "계산 결과를 정해진 문장에 넣은 요약입니다."
    )
    st.subheader("포디움")
    if winners := view.podium(race):
        for column, (place, name, note) in zip(st.columns(3), winners):
            with column.container(border=True):
                st.caption(place)
                st.markdown(f"### {view.safe_markdown(name)}")
                st.caption(view.safe_markdown(note))
    if cards := view.cards(race):
        st.subheader("주요 기록")
        for column, (title, value, note) in zip(st.columns(len(cards)), cards):
            with column.container(border=True):
                st.caption(title)
                st.markdown(f"### {view.safe_markdown(value)}")
                st.caption(view.safe_markdown(note) or "-")


def show_qualifying(race: Race) -> None:
    show_table(view.qualifying(race), "퀄리파잉 기록이 없습니다.")
    st.caption("비 등으로 노면 상태가 달라질 수 있어 Q1, Q2, Q3 기록을 서로 비교하지 않고, 같은 구간의 1위와 비교합니다.")
    st.subheader("팀 동료 비교")
    show_table(view.team_mates(race), "비교할 팀 동료 기록이 없습니다.")
    st.caption(
        "같은 차를 타는 두 드라이버의 비교입니다. 결승 속도는 타이어와 연료 차이를 뺀 값이며, 앞차에 막힌 영향은 남아 있습니다. "
        "차이가 오차(±)보다 작으면 판단 불가입니다."
    )


def pick_drivers(race: Race) -> dict[int, int]:
    """체크한 드라이버와 그래프 색의 번호. 처음에는 1~3위를 고른다.

    다른 드라이버를 빼거나 더해도 남은 드라이버의 색은 바뀌지 않는다.
    """
    drivers, limit = view.ranked(race)["driver_number"].tolist(), len(view.LINE_COLOURS)
    keys = {number: f"pick-{race.session.session_key}-{number}" for number in drivers}
    for index, number in enumerate(drivers):
        st.session_state.setdefault(keys[number], index < 3)
    picked = [number for number in drivers if st.session_state[keys[number]]]
    name = f"colours-{race.session.session_key}"
    before = st.session_state.get(name, {})
    # 빠르게 연달아 누르면 나머지 상자를 잠그기 전에 한도를 넘을 수 있어, 먼저 고른 드라이버만 남긴다.
    for number in sorted(picked, key=lambda number: number not in before)[limit:]:
        st.session_state[keys[number]] = False
        picked.remove(number)

    def clear() -> None:
        for key in keys.values():
            st.session_state[key] = False

    title, button = st.columns([5, 1], vertical_alignment="bottom")
    title.markdown(f"**비교할 드라이버** (최대 {limit}명, 결승 순위 순)")
    button.button("모두 해제", on_click=clear, disabled=not picked, width="stretch")
    for start in range(0, len(drivers), PICK_COLUMNS):
        for column, number in zip(st.columns(PICK_COLUMNS), drivers[start:start + PICK_COLUMNS]):
            full = len(picked) >= limit and number not in picked
            column.checkbox(
                view.safe_markdown(race.names.driver(number)), key=keys[number], disabled=full, persist_state="session",
            )
    if len(picked) >= limit:
        st.caption(f"{limit}명을 모두 골랐습니다. 다른 드라이버를 보려면 먼저 한 명을 해제하세요.")

    colours = {number: slot for number, slot in before.items() if number in picked}
    for number in picked:
        if number not in colours:
            colours[number] = next(slot for slot in range(limit) if slot not in colours.values())
    st.session_state[name] = colours
    return colours


def show_flow(race: Race) -> None:
    st.altair_chart(view.position_chart(race, pick_drivers(race)), theme=None)
    st.caption(
        "랩을 마칠 때의 순위입니다. 선에 마우스를 올리면 드라이버를 볼 수 있습니다. 회색 띠는 세이프티카(SC), VSC, 적기 구간입니다. "
        "페널티가 더해진 최종 순위와 다를 수 있습니다."
    )
    st.subheader("결정적 순간")
    show_table(view.moments(race), "선두 변경, 세이프티카, 페널티, 중도 포기 기록이 없습니다.")
    st.caption("VSC(가상 세이프티카)는 실제 차량 없이 모든 드라이버가 정해진 속도로 늦추는 것입니다.")


def show_battles(race: Race) -> None:
    table = view.overtakes(race)
    st.subheader("주요 추월")
    show_table(table.head(view.KEY_OVERTAKES), "기준에 맞는 추월이 없습니다.")
    if len(table) > view.KEY_OVERTAKES:
        with st.expander(f"나머지 {len(table) - view.KEY_OVERTAKES}건 보기"):
            show_table(table.iloc[view.KEY_OVERTAKES :], "")
    st.caption(
        "10위 안에서 앞지른 뒤 3랩 이상, 또는 끝까지 자리를 지킨 것만 골랐습니다. 피트스탑과 첫 랩, 세이프티카와 적기 때의 순위 변화는 뺐습니다. "
        "타이어는 앞지른 드라이버 / 상대의 순서입니다."
    )
    st.subheader("추월 압박")
    show_table(view.pressure(race), "5랩 이상 1초 안으로 붙어 달린 구간이 없습니다.")
    st.caption("앞차에 1초 안으로 5랩 이상 붙었지만 지나가지 못한 구간입니다. 실제로 추월을 시도했는지는 데이터로 알 수 없습니다.")


def show_pit_laps(race: Race) -> None:
    if limit := simulate.TYRE_LAP_LIMIT.get(race.session.circuit):
        st.info(f"이 레이스에서는 규정상 타이어 한 세트를 {limit}랩까지만 쓸 수 있었습니다.")
    try:
        model, result, start = get_strategy(race, race.session.session_key)
    except simulate.NotEnoughDataError as error:
        st.info(f"판단 불가: {error}")
        return
    st.markdown(f"**{view.safe_markdown(view.verdict_line(result))}**")
    table = view.pit_lap_table(model, start)
    if table.empty:
        return
    st.altair_chart(view.pit_lap_chart(table, result, model.race_laps), theme=None)
    st.caption(
        "선이 낮을수록 빠릅니다. 2스톱은 첫 피트인 랩마다 두 번째 피트인을 가장 좋은 때로 골랐습니다. "
        f"{view.SHOWN_S:.0f}초 넘게 느린 경우는 그리지 않았습니다. "
        "세이프티카와 트래픽이 없다고 가정한 계산입니다."
    )
    with st.expander("표로 보기"):
        st.dataframe(table, hide_index=True)


def show_strategy(race: Race) -> None:
    st.subheader("드라이버별 타이어")
    tyres = view.tyre_table(race)
    if tyres.empty:
        st.info("타이어 기록이 없습니다.")
    else:
        st.altair_chart(view.tyre_chart(tyres), theme=None)
        st.caption("막대 하나가 타이어 한 세트로 달린 구간입니다. 막대가 바뀌는 곳에서 타이어를 바꿨습니다.")
        with st.expander("표로 보기"):
            show_table(tyres.drop(columns="순서"), "")

    st.subheader("피트스탑 평가")
    stops = view.pit_stops(race)
    drivers = list(dict.fromkeys(stops["번호"]))
    chosen = st.selectbox(
        "드라이버", [EVERYONE, *drivers], key="pit-driver",
        format_func=lambda number: number if number == EVERYONE else race.names.driver(number),
    )
    if chosen != EVERYONE:
        stops = stops[stops["번호"] == chosen]
    show_table(stops.drop(columns="번호"), "피트스탑 기록이 없습니다.")
    st.caption(
        "평가는 10랩 안에 함께 타이어를 바꾼 드라이버와, 둘 다 피트스탑을 마친 뒤의 순서를 비교한 것입니다. "
        "팀이 실제로 왜 불렀는지는 데이터에 없어 당시 상황만 추정으로 적었습니다. "
        "언더컷은 앞차보다 먼저 타이어를 바꿔 새 타이어의 속도로 앞지르는 전략입니다."
    )

    st.subheader("전략 비교")
    show_table(view.strategies(race), "완주한 드라이버의 전략 기록이 없습니다.")
    with st.expander("언더컷과 오버컷"):
        show_table(view.undercuts(race), "가까이 달리다 다른 때 피트에 들어간 경우가 없습니다.")
        st.caption("오버컷은 앞차보다 늦게 타이어를 바꿔 앞지르는 전략입니다. 정상 속도에서 들어간 경우만 셌습니다.")
    with st.expander("타이어 성능 저하"):
        show_table(view.tyre_wear(race), "젖은 노면이었거나 표본이 부족해 계산하지 않았습니다.")
        st.caption("같은 타이어로 한 랩 더 달릴 때마다 느려진 시간입니다. 연료가 줄어 빨라지는 효과는 뺐습니다.")

    st.subheader("한 번 멈추는 것과 두 번 멈추는 것")
    show_pit_laps(race)


def show_results(race: Race) -> None:
    show_table(view.results(race), "결승 결과가 없습니다.")
    st.caption("최종 순위에는 레이스 뒤에 더해진 페널티가 반영되어 있습니다. 변화는 출발 순위와의 차이입니다.")
    left, right = st.columns(2)
    with left:
        st.subheader("드라이버 챔피언십")
        show_table(view.standings(race), "챔피언십 기록이 없습니다.")
    with right:
        st.subheader("팀 챔피언십")
        show_table(view.standings(race, teams=True), "챔피언십 기록이 없습니다.")
    st.caption("이 레이스가 끝난 때의 순위입니다. 변화와 포인트는 결승 전과 비교한 것입니다.")


SECTIONS = {
    "한눈에 보기": show_overview, "퀄리파잉": show_qualifying, "레이스 흐름": show_flow,
    "추월과 배틀": show_battles, "피트 전략": show_strategy, "결과와 포인트": show_results,
}


def main() -> None:
    races = get_races()
    if not races:
        st.info("저장된 레이스가 없습니다. 먼저 데이터를 수집하세요.")
        return
    with st.sidebar:
        st.title("🏁 F1 그랑프리 리뷰")
        key = st.selectbox("레이스", list(races), index=len(races) - 1, format_func=races.get)
        st.caption("2026 시즌의 결승을 돌아봅니다.")
        st.caption("숫자는 모두 프로그램이 계산했습니다. 핵심 요약의 문장은 AI가 미리 쓴 것일 수 있습니다.")
        st.caption("데이터: OpenF1 (CC BY-NC-SA 4.0). F1과 관련 없는 비공식 프로젝트입니다.")
    title = view.safe_markdown(races[key])
    # 제목보다 먼저 읽는다. 그러지 않으면 새 제목 아래에 이전 레이스의 그래프가 남아 보인다.
    with st.spinner(f"{title} 기록을 불러오는 중입니다. 처음 여는 레이스는 몇 초 걸립니다."):
        race = get_race(key)
    st.header(title)
    for tab, show in zip(st.tabs(list(SECTIONS)), SECTIONS.values()):
        with tab:
            show(race)


try:
    main()
except (MissingSettingError, db.DatabaseConnectionError) as error:
    st.error(str(error))
except psycopg.Error as error:
    st.error(db.describe_error(error))
