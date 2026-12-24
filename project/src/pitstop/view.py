"""화면에 쓸 표와 그래프. Streamlit을 쓰지 않으므로 화면 없이 시험할 수 있다."""

import re

import altair as alt
import pandas as pd

from pitstop import analysis, data, labels, simulate
from pitstop.labels import TYRES, UNKNOWN, describe, josa, usual_start
from pitstop.summary import Race

# F1 중계와 같은 타이어 색. 색만으로 구분하지 않도록 막대 안에 이름을 적는다.
TYRE_COLOURS = {
    "소프트": "#e34948", "미디엄": "#eda100", "하드": "#bdbdb9", "인터미디어트": "#008a17", "웨트": "#257de0",
    UNKNOWN: "#e8e8e5",
}
STOP_COLOURS = {"1스톱": "#257de0", "2스톱": "#f47230"}
INK, MUTED, GRID = "#191919", "#666666", "#e8e8e5"
LINE_COLOURS = ("#257de0", "#f47230", "#00b894", "#6a4ce2")  # 비교하려고 고른 드라이버
REST = "#cfcfcb"
SHOWN_S = 30.0  # 이보다 느린 전략은 그래프에서 뺀다
KEY_OVERTAKES = 10  # 먼저 보여줄 추월 수
# 표의 칸에 들어가도록 줄인 말
SHORT = {
    "세이프티카나 VSC로 손실이 줄어든 때": "세이프티카·VSC 중", "적기로 레이스가 멈춤": "적기 중",
    "노면 변화에 맞춘 타이어 교체": "노면 변화", "먼저 들어간 경쟁자에 대응": "경쟁자에 대응", "앞차를 노린 언더컷": "언더컷",
}
BAND_NAMES = {"세이프티카": "SC"}
LABEL_LAPS = 9  # 이보다 짧은 스틴트에는 글자가 들어가지 않는다


def safe_markdown(text: str) -> str:
    """AI가 쓴 글과 외부에서 받은 이름에서 굵은 글씨와 목록만 살린다.

    링크와 그림은 외부 주소를 부를 수 있고, "20~24랩"의 물결표는 취소선으로 바뀐다.
    글자로 적은 주소도 저절로 링크가 되므로 폭 없는 문자를 넣어 끊는다.
    """
    text = re.sub(r"([\\\[\]<>~$`|&])", r"\\\1", text)
    return re.sub(r"(?i)(https?|ftp|mailto|xmpp)(?=:)|(www)(?=\.)|@", "\\g<0>\u200b", text)


# --- 피트인 시점 ----------------------------------------------------------------


def pit_lap_table(model: simulate.RaceModel, start: str | None) -> pd.DataFrame:
    """피트인 랩마다, 가장 빠른 전략보다 몇 초 더 걸리는지."""
    parts = [
        simulate.pit_lap_times(model, stops, start).assign(stops=f"{stops}스톱") for stops in (1, 2)
    ]
    table = pd.concat([part for part in parts if not part.empty], ignore_index=True) if any(
        not part.empty for part in parts
    ) else parts[0]
    if table.empty:
        return pd.DataFrame(columns=["전략", "첫 피트인 랩", "더 걸리는 시간(초)", "타이어와 피트인"])
    return pd.DataFrame(
        {
            "전략": table["stops"],
            "첫 피트인 랩": table["lap"],
            "더 걸리는 시간(초)": (table["seconds"] - table["seconds"].min()).round(1),
            "타이어와 피트인": [describe(*row) for row in zip(table["compounds"], table["in_laps"])],
        }
    )


def pit_lap_chart(table: pd.DataFrame, result: simulate.Comparison, race_laps: int) -> alt.LayerChart:
    """최적으로 표시하는 점은 result의 전략이다.

    타이어 순서만 바꾼 전략은 시간이 같아서 표에서 가장 작은 값을 찾으면 다른 랩이 나올 수 있다.
    """
    shown = table[table["더 걸리는 시간(초)"] <= SHOWN_S]
    plans = {"1스톱": result.one_stop, "2스톱": result.two_stop}
    first = shown["전략"].map({name: plan.in_laps[0] for name, plan in plans.items() if plan})
    best = shown[shown["첫 피트인 랩"] == first]
    best = best.assign(이름=[f"{row[0]} 최적 {row[1]}랩" for row in best[["전략", "첫 피트인 랩"]].to_numpy()])
    names = [name for name in STOP_COLOURS if name in set(shown["전략"])]
    x = alt.X(
        "첫 피트인 랩:Q", title="첫 피트인 랩", scale=alt.Scale(domain=[0, race_laps]),
        axis=alt.Axis(grid=False, tickMinStep=1),
    )
    y = alt.Y("더 걸리는 시간(초):Q", title="가장 빠른 전략보다 더 걸리는 시간(초)", scale=alt.Scale(domainMin=0))
    colour = alt.Color(
        "전략:N", title=None, scale=alt.Scale(domain=names, range=[STOP_COLOURS[name] for name in names]),
        legend=alt.Legend(orient="top") if len(names) > 1 else None,
    )
    tooltip = ["전략", "첫 피트인 랩", "더 걸리는 시간(초)", "타이어와 피트인"]
    near = alt.selection_point(on="pointerover", nearest=True, fields=["첫 피트인 랩", "전략"], empty=False)
    lines = alt.Chart(shown).mark_line(strokeWidth=2).encode(x, y, colour)
    hover = (
        alt.Chart(shown).mark_point(size=90, filled=True)
        .encode(x, y, colour, opacity=alt.condition(near, alt.value(1), alt.value(0)), tooltip=tooltip)
        .add_params(near)
    )
    marks = alt.Chart(best).mark_point(size=110, filled=True, stroke="white", strokeWidth=2, opacity=1).encode(
        x, y, colour, tooltip=tooltip
    )
    # 흰 테두리를 깔아 글자가 선과 겹쳐도 읽히게 한다.
    words = alt.Chart(best).encode(x, y, text="이름:N")
    halo = words.mark_text(dy=-16, fontSize=13, fontWeight="bold", stroke="white", strokeWidth=5)
    labels = words.mark_text(dy=-16, fontSize=13, fontWeight="bold", color=INK)
    return _style(alt.layer(lines, hover, marks, halo, labels).properties(height=360))


# --- 타이어 사용 ----------------------------------------------------------------


def tyre_table(race: Race) -> pd.DataFrame:
    """드라이버마다 어떤 타이어로 몇 랩을 달렸는지. 순위 순이고 완주하지 못한 드라이버는 뒤에 둔다."""
    rows = []
    for result in ranked(race).itertuples():
        name = race.names.driver(result.driver_number)
        stints = race.review.stints[race.review.stints["driver_number"] == result.driver_number]
        for stint in stints.sort_values("stint").itertuples():
            rows.append(
                {
                    "순서": f"{labels.place(result)} {name}", "드라이버": name,
                    "타이어": TYRES.get(stint.compound, UNKNOWN),
                    "시작 랩": stint.first_lap, "마지막 랩": stint.last_lap, "랩 수": stint.last_lap - stint.first_lap + 1,
                    "새 타이어": "모름" if pd.isna(stint.fresh) else "예" if stint.fresh else "아니오",
                }
            )
    return pd.DataFrame(rows, columns=["순서", "드라이버", "타이어", "시작 랩", "마지막 랩", "랩 수", "새 타이어"])


def tyre_chart(table: pd.DataFrame) -> alt.LayerChart:
    order = list(dict.fromkeys(table["순서"]))
    used = [name for name in TYRE_COLOURS if name in set(table["타이어"])]
    shown = table.assign(
        시작=table["시작 랩"] - 1, 가운데=(table["시작 랩"] - 1 + table["마지막 랩"]) / 2,
        글자=table["타이어"] + " " + table["랩 수"].astype(str),
    )
    y = alt.Y("순서:N", sort=order, title=None, axis=alt.Axis(ticks=False, domain=False, labelLimit=160))
    limit = int(table["마지막 랩"].max())
    scale = alt.Scale(domain=[0, limit], nice=False)
    bars = alt.Chart(shown).mark_bar(height=20, cornerRadius=4, stroke="white", strokeWidth=2).encode(
        alt.X("시작:Q", title="랩", scale=scale, axis=alt.Axis(grid=False, tickMinStep=1)),
        y,
        alt.X2("마지막 랩:Q"),
        alt.Color(
            "타이어:N", title=None, legend=alt.Legend(orient="top"),
            scale=alt.Scale(domain=used, range=[TYRE_COLOURS[name] for name in used]),
        ),
        tooltip=["드라이버", "타이어", "시작 랩", "마지막 랩", "랩 수", "새 타이어"],
    )
    labels = alt.Chart(shown[shown["랩 수"] >= LABEL_LAPS]).mark_text(fontSize=11).encode(
        alt.X("가운데:Q", scale=scale), y, text="글자:N",
        color=alt.condition(
            alt.FieldOneOfPredicate("타이어", ["소프트", "인터미디어트", "웨트"]), alt.value("white"), alt.value(INK)
        ),
    )
    return _style(alt.layer(bars, labels).properties(height=26 * len(order) + 60))


def _style(chart: alt.LayerChart) -> alt.LayerChart:
    return (
        chart.configure_axis(labelColor=MUTED, titleColor=MUTED, gridColor=GRID, labelFontSize=12, titleFontSize=12)
        .configure_legend(labelColor=INK, labelFontSize=13)
        .configure_view(stroke=None)
    )


# --- 1스톱과 2스톱 비교 -----------------------------------------------------------


def strategy(session: data.SessionData, laps: pd.DataFrame) -> tuple[simulate.RaceModel, simulate.Comparison, str | None]:
    """그래프와 요약에 함께 쓰는 계산. 표본이 부족하면 NotEnoughDataError를 낸다."""
    model = simulate.model_from_race(session, laps)
    start = usual_start(simulate.actual_strategies(session, laps))
    return model, simulate.compare(model, start), start


def verdict_line(result: simulate.Comparison) -> str:
    if result.difference_s is None:
        return f"판단 불가: {result.reason}"
    faster = "1스톱" if result.difference_s > 0 else "2스톱"
    line = f"{faster}이 {abs(result.difference_s):.1f}초 빠르게 계산됨 (오차 ±{result.ci95_s:.1f}초)"
    return f"판단 불가: {line}. {result.reason}" if result.verdict == "판단 불가" else line


# --- 공통 표기 ------------------------------------------------------------------


def ranked(race: Race) -> pd.DataFrame:
    """결과표를 순위 순으로. 순위가 없는 드라이버는 뒤에 둔다."""
    return race.details.results.sort_values(["position", "driver_number"], na_position="last")


def lap_time(seconds: float | None) -> str:
    if seconds is None or pd.isna(seconds):
        return "-"
    minutes, rest = divmod(round(float(seconds) * 1000), 60_000)
    return f"{minutes}:{rest / 1000:06.3f}"


def _text(value: object, form: str = "{}") -> str:
    """표에 넣을 글자. 빈 값은 줄표로 보여준다."""
    return "-" if value is None or pd.isna(value) else form.format(value)


def _moved(value: object) -> str:
    if value is None or pd.isna(value):
        return "-"
    return f"▲{int(value)}" if value > 0 else f"▼{int(-value)}" if value < 0 else "="


def _table(rows: list[dict], columns: list[str]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=columns)


# --- 한눈에 보기 ----------------------------------------------------------------


def podium(race: Race) -> list[tuple[str, str, str]]:
    """1~3위의 (순위, 이름, 팀과 선두와의 차이)."""
    found = []
    for row in ranked(race).dropna(subset=["position"]).head(3).itertuples():
        margin = labels.gap(row)
        note = f" · 선두와 {margin}" if margin and margin != "선두" else ""
        found.append((f"{int(row.position)}위", race.names.driver(row.driver_number), race.names.team(row.driver_number) + note))
    return found


def cards(race: Race) -> list[tuple[str, str, str]]:
    """기록 카드의 (이름, 값, 설명). 기록이 없는 카드는 뺀다."""
    best, name, found = race.review.highlights, race.names.driver, []
    pole = race.review.qualifying[race.review.qualifying["position"] == 1]
    if len(pole):
        row = pole.iloc[0]
        found.append(("퀄리파잉 1위", name(row["driver_number"]), lap_time(row["q3_s"])))
    if best.fastest_lap:
        driver, lap, seconds = best.fastest_lap
        found.append(("가장 빠른 랩", lap_time(seconds), f"{name(driver)} · {lap}랩"))
    if best.fastest_stop:
        driver, lap, seconds = best.fastest_stop
        found.append(("가장 빠른 피트스탑", f"{seconds:.1f}초", f"{name(driver)} · {lap}랩"))
    if best.air_c is not None:
        track = "" if best.track_c is None else f"노면 {best.track_c:.0f}°C"
        found.append(("기온", f"{best.air_c:.0f}°C", track + (" · 비 또는 젖은 노면" if best.wet else "")))
    return found


# --- 퀄리파잉과 팀 동료 -----------------------------------------------------------


def qualifying(race: Race) -> pd.DataFrame:
    rows = [
        {
            "순위": _text(row.position, "{:.0f}"), "드라이버": race.names.driver(row.driver_number),
            "팀": race.names.team(row.driver_number), "Q1": lap_time(row.q1_s), "Q2": lap_time(row.q2_s),
            "Q3": lap_time(row.q3_s), "마지막으로 달린 구간": _text(row.segment),
            "그 구간 1위와 차이(초)": _text(row.gap_s, "+{:.3f}"),
        }
        for row in race.review.qualifying.sort_values("position", na_position="last").itertuples()
    ]
    return _table(
        rows, ["순위", "드라이버", "팀", "Q1", "Q2", "Q3", "마지막으로 달린 구간", "그 구간 1위와 차이(초)"]
    )


def team_mates(race: Race) -> pd.DataFrame:
    """같은 팀 두 드라이버. 결승 순위가 높은 쪽을 먼저 적는다."""
    rows = []
    results = race.details.results.set_index("driver_number")
    for row in race.review.team_mates.itertuples():
        first, second = race.names.driver(row.first), race.names.driver(row.second)
        faster = "-"
        if pd.notna(row.qualifying_gap_s):
            winner = first if row.qualifying_gap_s > 0 else second
            faster = f"{winner} {abs(row.qualifying_gap_s):.3f}초 ({row.segment})" if row.qualifying_gap_s else "같음"
        pace = "-"
        if pd.notna(row.pace_gap_s) and pd.notna(row.pace_ci95_s):
            size = f"{abs(row.pace_gap_s):.2f}초 ±{row.pace_ci95_s:.2f}"
            clear = abs(row.pace_gap_s) > row.pace_ci95_s
            pace = f"{first if row.pace_gap_s > 0 else second} {size}" if clear else f"판단 불가 ({size})"
        rows.append(
            {
                "팀": labels.TEAMS.get(row.team, row.team), "드라이버": f"{first} / {second}",
                "결승": " / ".join(labels.place(results.loc[number]) for number in (row.first, row.second)),
                "포인트": f"{_text(row.first_points, '{:g}')} / {_text(row.second_points, '{:g}')}",
                "퀄리파잉에서 빠른 쪽": faster, "결승 랩당 속도가 빠른 쪽": pace,
            }
        )
    return _table(rows, ["팀", "드라이버", "결승", "포인트", "퀄리파잉에서 빠른 쪽", "결승 랩당 속도가 빠른 쪽"])


# --- 레이스 흐름 ----------------------------------------------------------------


def bands(race: Race) -> pd.DataFrame:
    """세이프티카, VSC, 적기 구간. 끝난 기록이 없으면 다음 구간이 시작할 때까지로 본다."""
    rows, items = [], race.review.interruptions.dropna(subset=["first_lap"]).reset_index(drop=True)
    for index, row in items.iterrows():
        first, last = int(row["first_lap"]), row["last_lap"]
        if pd.isna(last):
            last = items["first_lap"].iloc[index + 1] if index + 1 < len(items) else first
        rows.append({"종류": row["kind"], "시작": first - 1, "끝": max(int(last), first), "랩": f"{first}~{int(last)}랩"})
    return _table(rows, ["종류", "시작", "끝", "랩"])


def position_table(race: Race) -> pd.DataFrame:
    """랩마다의 순위. 0랩은 출발 순위다."""
    order = race.review.order
    starts = race.review.changes.dropna(subset=["start"])
    table = pd.concat(
        [
            pd.DataFrame({"번호": starts["driver_number"], "랩": 0, "순위": starts["start"].astype(int)}),
            pd.DataFrame({"번호": order["driver_number"], "랩": order["lap_number"], "순위": order["place"].astype(int)}),
        ],
        ignore_index=True,
    )
    return table.assign(드라이버=table["번호"].map(race.names.driver))


def position_chart(race: Race, colours: dict[int, int]) -> alt.LayerChart:
    """고른 드라이버만 색으로 강조한다. colours는 드라이버 번호별 LINE_COLOURS의 순서다.

    스물두 명을 모두 다른 색으로 구분할 수는 없어 나머지는 회색으로 둔다.
    """
    table = position_table(race)
    shown = [number for number in ranked(race)["driver_number"] if number in colours]
    names = [race.names.driver(number) for number in shown]
    # 완주하지 못한 드라이버의 선은 멈춘 랩에서 끝난다.
    ends = table.loc[table.groupby("번호")["랩"].idxmax()]
    total, drivers = int(table["랩"].max()), int(table["순위"].max())
    x = alt.X("랩:Q", title="랩 (0은 출발 순위)", scale=alt.Scale(domain=[0, total], nice=False), axis=alt.Axis(grid=False, tickMinStep=1))
    y = alt.Y("순위:Q", title="순위", scale=alt.Scale(domain=[drivers + 0.5, 0.5], nice=False), axis=alt.Axis(grid=False, values=[1, 5, 10, 15, 20]))
    colour = alt.Color(
        "드라이버:N", title=None, legend=alt.Legend(orient="top"),
        scale=alt.Scale(domain=names, range=[LINE_COLOURS[colours[number]] for number in shown]),
    )
    layers = []
    slowed = bands(race).assign(이름=lambda table: table["종류"].replace(BAND_NAMES))
    if len(slowed):
        area = alt.Chart(slowed).encode(alt.X("시작:Q", scale=alt.Scale(domain=[0, total], nice=False)), tooltip=["종류", "랩"])
        layers.append(area.mark_rect(color="#f0efe9").encode(alt.X2("끝:Q")))
        layers.append(area.mark_text(align="left", baseline="bottom", dx=2, dy=-3, fontSize=11, color=MUTED).encode(y=alt.value(0), text="이름:N"))
    chosen = table["번호"].isin(shown)
    layers.append(alt.Chart(table[~chosen]).mark_line(strokeWidth=1.2, color=REST).encode(x, y, detail="번호:N"))
    if chosen.any():
        layers.append(alt.Chart(table[chosen]).mark_line(strokeWidth=2.5).encode(x, y, colour))
    # 중간에 멈춘 드라이버의 이름은 다른 선 위에 놓이므로 흰 테두리를 깐다.
    words = alt.Chart(ends).encode(x, y, text="드라이버:N")
    layers.append(words.mark_text(align="left", dx=6, fontSize=11, stroke="white", strokeWidth=4))
    layers.append(words.mark_text(align="left", dx=6, fontSize=11, color=INK))
    near = alt.selection_point(on="pointerover", nearest=True, fields=["번호", "랩"], empty=False)
    layers.append(
        alt.Chart(table).mark_point(size=70, filled=True, color=INK)
        .encode(x, y, opacity=alt.condition(near, alt.value(1), alt.value(0)), tooltip=["드라이버", "랩", "순위"])
        .add_params(near)
    )
    return _style(alt.layer(*layers).properties(height=520, padding={"right": 80, "top": 5, "left": 5, "bottom": 5}))


def moments(race: Race) -> pd.DataFrame:
    """선두 변경, 세이프티카, 페널티, 중도 포기를 랩 순서로."""
    result, name, rows = race.review, race.names.driver, []
    for row in result.interruptions.itertuples():
        ended = f" ({int(row.last_lap)}랩까지)" if pd.notna(row.last_lap) else ""
        rows.append((row.first_lap, row.kind, f"{josa(row.kind, '이', '가')} 나옴{ended}"))
    for row in result.lead_changes.itertuples():
        rows.append((row.lap, "선두 변경", f"{name(row.previous)} → {name(row.driver)} ({row.cause})"))
    for row in result.penalties.itertuples():
        reason = f": {labels.REASONS.get(row.reason, row.reason)}" if row.reason else ""
        rows.append((row.lap, "페널티", f"{name(row.driver)}, {labels.PENALTIES.get(row.kind, row.kind)}{reason}"))
    for row in result.retirements.itertuples():
        rows.append((None if pd.isna(row.laps) else row.laps + 1, "중도 포기", f"{name(row.driver)} (원인은 데이터에 없음)"))
    rows.sort(key=lambda row: float("inf") if row[0] is None or pd.isna(row[0]) else row[0])
    return _table([{"랩": _text(lap, "{:.0f}"), "종류": kind, "내용": text} for lap, kind, text in rows], ["랩", "종류", "내용"])


# --- 추월과 배틀 ----------------------------------------------------------------


def overtakes(race: Race) -> pd.DataFrame:
    """주요 추월. 높은 순위를 놓고 벌인 것부터, 같으면 오래 지킨 것부터 적는다."""
    name = race.names.driver
    table = race.review.overtakes.sort_values(["place", "held_laps", "lap"], ascending=[True, False, True])

    def tyre(compound: object, age: object) -> str:
        return f"{TYRES.get(compound, UNKNOWN)} {_text(age, '{:.0f}랩째')}"

    rows = [
        {
            "랩": row.lap, "순위": f"{row.place}위", "앞지른 드라이버": name(row.driver), "상대": name(row.rival),
            "자리를 지킨 랩": f"{row.held_laps}랩" + (" (끝까지)" if row.to_finish else ""),
            "타이어": f"{tyre(row.tyre, row.tyre_age + 1)} / {tyre(row.rival_tyre, row.rival_tyre_age + 1)}",
        }
        for row in table.itertuples()
    ]
    return _table(rows, ["랩", "순위", "앞지른 드라이버", "상대", "자리를 지킨 랩", "타이어"])


def pressure(race: Race) -> pd.DataFrame:
    name = race.names.driver
    rows = [
        {
            "랩": f"{row.first_lap}~{row.last_lap}", "이어진 랩": row.laps, "놓고 다툰 순위": f"{row.place}위",
            "앞에서 지킨 드라이버": name(row.rival), "뒤에서 쫓은 드라이버": name(row.driver),
            "가장 가까웠던 간격(초)": f"{row.closest_s:.1f}",
        }
        for row in race.review.pressure.itertuples()
    ]
    return _table(
        rows, ["랩", "이어진 랩", "놓고 다툰 순위", "앞에서 지킨 드라이버", "뒤에서 쫓은 드라이버", "가장 가까웠던 간격(초)"]
    )


# --- 피트 전략 -----------------------------------------------------------------


def strategies(race: Race) -> pd.DataFrame:
    rows = []
    short = (("세이프티카", "세이프티카·적기 때 교체"), ("한 바퀴", "한 바퀴 이상 뒤짐"), ("표본", "타이어 표본 부족"))
    for row in race.review.strategies.sort_values("position").itertuples():
        note = row.reason
        if note is None or pd.isna(note):
            size = f"{abs(row.slower_s):.1f}초 ±{row.ci95_s:.1f}"
            if abs(row.slower_s) <= row.ci95_s:
                note = f"판단 불가 (차이 {size})"
            else:
                note = f"{size} {'느림' if row.slower_s > 0 else '빠름'}"
        else:
            note = "계산하지 않음: " + next((text for word, text in short if word in note), note)
        rows.append(
            {
                "순위": f"{int(row.position)}위", "드라이버": race.names.driver(row.driver_number),
                "전략": describe(row.compounds, row.in_laps), "같은 타이어 순서": f"{row.same_order}명",
                "계산상 가장 빠른 전략과 비교": note,
            }
        )
    return _table(rows, ["순위", "드라이버", "전략", "같은 타이어 순서", "계산상 가장 빠른 전략과 비교"])


def _pit_note(race: Race, row: object) -> str:
    """평가의 근거를 한 줄로."""
    name = lambda numbers: ", ".join(race.names.driver(number) for number in numbers)  # noqa: E731
    parts = []
    if row.passed:
        parts.append(f"{name(row.passed)} 앞지름")
    if row.lost_to:
        parts.append(f"{name(row.lost_to)}에게 내줌")
    if row.unlucky:
        parts.append("먼저 들어간 뒤 세이프티카나 VSC가 나옴")
    if pd.notna(row.penalty_s):
        parts.append(f"페널티 {row.penalty_s:.0f}초 포함")
    if pd.notna(row.stop_extra_s):
        parts.append(f"정차가 보통보다 {row.stop_extra_s:.1f}초 김")
    if pd.notna(row.traffic_s):
        parts.append(f"나와서 앞차와 {row.traffic_s:.1f}초")
    if isinstance(row.reason, str):
        parts.append(row.reason.rstrip("."))
    return " · ".join(parts) or f"비교한 {row.compared}명과 순서가 그대로임"


def pit_stops(race: Race) -> pd.DataFrame:
    """피트스탑마다 들어간 배경(추정)과 순위에 준 효과. 결승 순위 순이다."""
    effects, visits = race.review.pit_effects, race.review.visits
    if effects.empty:
        return _table([], ["번호", "드라이버", "피트인 랩", "당시 상황(추정)", "평가", "정차(초)", "직전 → 직후", "설명"])
    joined = effects.merge(
        visits[["driver_number", "in_lap", "stop_s", "place_before", "place_after"]], on=["driver_number", "in_lap"]
    )
    places = {number: index for index, number in enumerate(ranked(race)["driver_number"])}
    joined = joined.sort_values(["driver_number", "in_lap"], key=lambda c: c.map(places) if c.name == "driver_number" else c)
    rows = [
        {
            "번호": row.driver_number, "드라이버": race.names.driver(row.driver_number), "피트인 랩": row.in_lap,
            "당시 상황(추정)": " · ".join(SHORT.get(text, text) for text in row.background) or "기록만으로 알 수 없음",
            "평가": row.verdict, "정차(초)": "-" if row.halted else _text(row.stop_s, "{:.1f}"),
            "직전 → 직후": f"{_text(row.place_before, '{}위')} → {_text(row.place_after, '{}위')}",
            "설명": _pit_note(race, row),
        }
        for row in joined.itertuples()
    ]
    return pd.DataFrame(rows)


def undercuts(race: Race) -> pd.DataFrame:
    name = race.names.driver
    rows = [
        {
            "종류": row.kind, "뒤에서 노린 드라이버": name(row.chaser), "앞에 있던 드라이버": name(row.leader),
            "먼저 피트인한 랩": row.first_in_lap, "피트인 간격(랩)": row.laps_apart,
            "줄인 시간(초)": f"{row.gained_s:+.1f}", "앞질렀나": "예" if row.passed else "아니오",
        }
        for row in race.review.undercuts.sort_values("first_in_lap").itertuples()
    ]
    return _table(
        rows,
        ["종류", "뒤에서 노린 드라이버", "앞에 있던 드라이버", "먼저 피트인한 랩", "피트인 간격(랩)", "줄인 시간(초)", "앞질렀나"],
    )


def tyre_wear(race: Race) -> pd.DataFrame:
    """타이어가 랩마다 얼마나 느려졌는지. 젖은 레이스와 표본이 부족한 레이스는 빈 표다."""
    model = None
    if not analysis.is_wet(race.session):
        model = analysis.fit_race(analysis.within_distance(race.session, race.laps))
    rows = [
        {
            "타이어": TYRES[tyre], "랩당 느려진 시간(초)": f"{value.per_lap_s:+.3f} ±{value.ci95_s:.3f}",
            "근거 스틴트": value.stints, "판정": value.verdict,
        }
        for tyre, value in (model.degradation.items() if model else ())
    ]
    return _table(rows, ["타이어", "랩당 느려진 시간(초)", "근거 스틴트", "판정"])


# --- 결과와 포인트 ---------------------------------------------------------------


def results(race: Race) -> pd.DataFrame:
    changes = race.review.changes.set_index("driver_number")
    scored = race.review.points
    rows = []
    for row in ranked(race).itertuples():
        change = changes.loc[row.driver_number]
        rows.append(
            {
                "결과": labels.place(row), "드라이버": race.names.driver(row.driver_number),
                "팀": race.names.team(row.driver_number), "출발": _text(change["start"], "{}위"),
                "변화": _moved(change["gained"]), "선두와 차이": labels.gap(row) or "-",
                "포인트": _text(scored.get(row.driver_number), "{:g}"), "마친 랩": _text(row.number_of_laps, "{:.0f}"),
            }
        )
    return _table(rows, ["결과", "드라이버", "팀", "출발", "변화", "선두와 차이", "포인트", "마친 랩"])


def standings(race: Race, teams: bool = False) -> pd.DataFrame:
    """레이스가 끝난 뒤의 챔피언십 순위와 변화."""
    table = race.review.teams_standing if teams else race.review.drivers_standing
    kind = "팀" if teams else "드라이버"
    rows = [
        {
            "순위": _text(row.position_current, "{}"), "변화": _moved(row.moved),
            kind: labels.TEAMS.get(row.team_name, row.team_name) if teams else race.names.driver(row.driver_number),
            "포인트": _text(row.points_current, "{:g}"), "이번 결승": _text(row.scored, "+{:g}"),
        }
        for row in table.sort_values("position_current", na_position="last").itertuples()
    ]
    return _table(rows, ["순위", "변화", kind, "포인트", "이번 결승"])
