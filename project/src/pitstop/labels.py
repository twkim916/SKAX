"""화면과 요약에 쓰는 한국어 이름과 표기. 목록에 없는 이름은 원본을 그대로 쓴다."""

from typing import Any

import pandas as pd

UNKNOWN = "알 수 없음"
TYRES = {"SOFT": "소프트", "MEDIUM": "미디엄", "HARD": "하드", "INTERMEDIATE": "인터미디어트", "WET": "웨트"}
RACES = {
    "Melbourne": "호주", "Shanghai": "중국", "Suzuka": "일본", "Miami": "마이애미", "Montreal": "캐나다",
    "Monte Carlo": "모나코", "Catalunya": "바르셀로나", "Spielberg": "오스트리아", "Silverstone": "영국",
    "Spa-Francorchamps": "벨기에", "Hungaroring": "헝가리", "Zandvoort": "네덜란드", "Monza": "이탈리아",
    "Madring": "스페인", "Baku": "아제르바이잔", "Kuala Lumpur": "바레인", "Singapore": "싱가포르",
    "Austin": "미국", "Mexico City": "멕시코", "Interlagos": "상파울루", "Las Vegas": "라스베이거스",
    "Lusail": "카타르", "Yas Marina Circuit": "아부다비",
}
DRIVERS = {
    "ALB": "알본", "ALO": "알론소", "ANT": "안토넬리", "BEA": "베어먼", "BOR": "보르톨레토", "BOT": "보타스",
    "CAM": "카마라", "COL": "콜라핀토", "GAS": "가슬리", "HAD": "하자르", "HAM": "해밀턴", "HIR": "히라카와",
    "HUL": "휠켄베르크", "LAW": "로슨", "LEC": "르클레르", "LIN": "린드블라드", "NOR": "노리스", "OCO": "오콘",
    "PER": "페레스", "PIA": "피아스트리", "RUS": "러셀", "SAI": "사인츠", "STR": "스트롤", "TSU": "츠노다",
    "VER": "페르스타펜",
}
TEAMS = {
    "Alpine": "알핀", "Aston Martin": "애스턴마틴", "Audi": "아우디", "Cadillac": "캐딜락", "Ferrari": "페라리",
    "Haas F1 Team": "하스", "McLaren": "맥라렌", "Mercedes": "메르세데스", "Racing Bulls": "레이싱불스",
    "Red Bull Racing": "레드불", "Williams": "윌리엄스",
}
PENALTIES = {
    "5 SECOND TIME PENALTY": "5초 페널티", "10 SECOND TIME PENALTY": "10초 페널티",
    "DRIVE THROUGH PENALTY": "드라이브스루 페널티(피트레인 통과)", "STOP-AND-GO PENALTY": "스톱앤고 페널티(피트에서 정지)",
}
REASONS = {
    "SPEEDING IN THE PIT LANE": "피트레인 과속", "CAUSING A COLLISION": "충돌 유발", "CAUSING A COLLISON": "충돌 유발",
    "TRACK LIMITS": "트랙 이탈 반복", "TRACK LIMITS (5TH OFFENCE)": "트랙 이탈 반복",
    "TRACK LIMITS (6TH OFFENCE)": "트랙 이탈 반복", "YELLOW FLAG INFRINGEMENT": "황색기 위반",
    "LEAVING THE TRACK AND GAINING AN ADVANTAGE": "트랙을 벗어나 이득을 얻음",
    "STARTING PROCEDURE INFRINGEMENT": "출발 절차 위반", "MORE THAN ONE CHANGE OF DIRECTION": "방어 중 두 번 이상 방향 변경",
    "VSC INFRINGEMENT": "VSC 규정 위반", "FALSE START - OUT OF POSITION": "출발 위치 위반",
    "FALSE START - MOVING BEFORE SIGNAL": "출발 신호 전에 움직임", "IGNORING BLUE FLAGS": "청색기 무시",
    "FAILING TO SERVE TIME PENALTY CORRECTLY": "페널티를 바르게 이행하지 않음",
    "FAILING TO FOLLOW RACE DIRECTORS INSTRUCTIONS – ESCAPE ROAD INSTRUCTIONS": "탈출로 사용 지시 위반",
    "REJOINING UNSAFELY": "위험하게 트랙으로 복귀",
}


def race_label(circuit: str, meeting_name: str) -> str:
    """메뉴에 보여줄 이름. 한국어 이름을 모르는 서킷은 대회 이름을 그대로 쓴다."""
    name = RACES.get(circuit)
    return f"{name} 그랑프리 ({circuit})" if name else f"{meeting_name} ({circuit})"


def describe(compounds: tuple, in_laps: tuple[int, ...]) -> str:
    tyres = " → ".join(TYRES.get(name, UNKNOWN) for name in compounds)
    return f"{tyres} (피트인 {', '.join(map(str, in_laps))}랩)" if in_laps else f"{tyres} (피트인 없음)"


class Names:
    """드라이버 번호를 이름으로 바꾼다. 이번 레이스에 나오지 않은 번호는 season에서 찾는다.

    챔피언십 순위에는 다른 레이스에만 나온 드라이버도 들어 있다.
    """

    def __init__(self, drivers: pd.DataFrame, season: pd.DataFrame | None = None) -> None:
        tables = [drivers] if season is None else [season, drivers]
        self._rows = {row.driver_number: row for table in tables for row in table.itertuples()}

    def code(self, number: int) -> str:
        row = self._rows.get(number)
        return row.name_acronym if row is not None and isinstance(row.name_acronym, str) else f"{number}번"

    def driver(self, number: int) -> str:
        known = DRIVERS.get(self.code(number))
        if known:
            return known
        row = self._rows.get(number)
        return row.full_name if row is not None and isinstance(row.full_name, str) else f"{number}번"

    def team(self, number: int) -> str:
        row = self._rows.get(number)
        name = row.team_name if row is not None else None
        return TEAMS.get(name, name) if isinstance(name, str) else UNKNOWN


def status(row: Any) -> str:
    for flag, text in (("dsq", "실격"), ("dns", "출전하지 않음"), ("dnf", "중도 포기")):
        value = getattr(row, flag)
        if pd.notna(value) and value:
            return text
    return "완주" if pd.notna(row.position) else "기록 없음"


def place(row: Any) -> str:
    return f"{int(row.position)}위" if pd.notna(row.position) else status(row)


def gap(row: Any) -> str | None:
    """선두와의 차이."""
    if pd.notna(row.position) and row.position == 1:
        return "선두"
    if pd.notna(row.gap_to_leader_laps):
        return f"{int(row.gap_to_leader_laps)}랩"
    return f"{row.gap_to_leader_s:.1f}초" if pd.notna(row.gap_to_leader_s) else None


def number(value: float) -> str:
    """포인트처럼 대개 정수인 값. 0.5점은 그대로 보여준다."""
    return f"{value:g}"


def josa(word: str, closed: str, opened: str) -> str:
    """받침에 맞는 조사를 붙인다. 한글로 끝나지 않으면 둘 다 적는다."""
    if word == "VSC":  # "브이에스시"로 읽는다
        return word + opened
    last = ord(word[-1]) - 0xAC00 if word else -1
    if not 0 <= last < 11172:
        return f"{word}{closed}({opened})"
    return word + (closed if last % 28 else opened)


def usual_start(actual: pd.DataFrame) -> str | None:
    start = actual["compounds"].str[0].mode()
    return start.iloc[0] if len(start) else None
