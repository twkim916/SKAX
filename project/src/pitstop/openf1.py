"""OpenF1 API 클라이언트. 무료 등급 제한(초당 3회, 분당 30회)을 지킨다."""

import time
from collections.abc import Callable
from typing import Any

import httpx

BASE_URL = "https://api.openf1.org/v1/"
MIN_INTERVAL_S = 2.1  # 분당 약 28회
MAX_ATTEMPTS = 5

Row = dict[str, Any]


class OpenF1Error(RuntimeError):
    """재시도해도 응답을 받지 못했을 때 발생한다."""


class OpenF1Client:
    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = httpx.Client(base_url=BASE_URL, timeout=60, transport=transport)
        self._clock = clock
        self._sleep = sleep
        self._next_at = clock()

    def __enter__(self) -> "OpenF1Client":
        return self

    def __exit__(self, *_: object) -> None:
        self._http.close()

    def get(self, endpoint: str, **params: int | str) -> list[Row]:
        """행 목록을 돌려준다. OpenF1이 '결과 없음'으로 답하면 빈 목록이다."""
        problem = ""
        for attempt in range(MAX_ATTEMPTS):
            self._wait_turn()
            retry_after = 0.0
            try:
                response = self._http.get(endpoint, params=params)
            except httpx.RequestError as error:
                problem = type(error).__name__
            else:
                if response.status_code == 404 and "No results found" in response.text:
                    return []
                if response.status_code == 200:
                    rows = _rows(response)
                    if rows is not None:
                        return rows
                    problem = "응답을 해석할 수 없음"
                else:
                    problem = f"HTTP {response.status_code}"
                    if response.status_code != 429 and response.status_code < 500:
                        break
                retry_after = _seconds(response.headers.get("Retry-After"))
            if attempt < MAX_ATTEMPTS - 1:
                self._sleep(max(retry_after, 5.0 * 2**attempt))
        raise OpenF1Error(f"{endpoint} {params}: {problem}")

    def _wait_turn(self) -> None:
        delay = self._next_at - self._clock()
        if delay > 0:
            self._sleep(delay)
        self._next_at = self._clock() + MIN_INTERVAL_S


def _rows(response: httpx.Response) -> list[Row] | None:
    try:
        rows = response.json()
    except ValueError:
        return None
    return rows if isinstance(rows, list) else None


def _seconds(value: str | None) -> float:
    try:
        return float(value) if value else 0.0
    except ValueError:
        return 0.0
