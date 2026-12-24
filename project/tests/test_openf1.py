import httpx
import pytest

from pitstop.openf1 import MIN_INTERVAL_S, OpenF1Client, OpenF1Error


class FakeTime:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def make_client(responses, times=None):
    fake = FakeTime()
    queue = list(responses)

    def handler(request):
        if times is not None:
            times.append(fake.now)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return OpenF1Client(httpx.MockTransport(handler), fake.clock, fake.sleep), queue


def test_requests_are_spaced_to_respect_rate_limit():
    times = []
    client, _ = make_client([httpx.Response(200, json=[])] * 31, times)
    for _ in range(31):
        client.get("laps", session_key=1)
    assert min(b - a for a, b in zip(times, times[1:])) >= MIN_INTERVAL_S - 1e-9
    assert times[30] - times[0] >= 60


def test_no_results_404_means_empty():
    client, _ = make_client([httpx.Response(404, json={"detail": "No results found."})])
    assert client.get("pit", session_key=1) == []


def test_other_404_is_an_error_and_not_retried():
    client, queue = make_client([httpx.Response(404, text="Not Found"), httpx.Response(200, json=[])])
    with pytest.raises(OpenF1Error, match="404"):
        client.get("typo")
    assert len(queue) == 1


def test_retries_rate_limit_server_and_network_errors():
    times = []
    client, _ = make_client(
        [
            httpx.Response(429, headers={"Retry-After": "40"}),
            httpx.Response(503),
            httpx.ConnectError("down"),
            httpx.Response(200, json=[{"a": 1}]),
        ],
        times,
    )
    assert client.get("laps") == [{"a": 1}]
    assert times[1] - times[0] >= 40


def test_retries_broken_body():
    client, _ = make_client(
        [
            httpx.Response(200, text="<html>error</html>"),
            httpx.Response(200, json={"detail": "busy"}),
            httpx.DecodingError("bad gzip"),
            httpx.Response(200, json=[]),
        ]
    )
    assert client.get("laps") == []


def test_broken_body_ends_as_openf1_error():
    client, _ = make_client([httpx.Response(200, text="oops")] * 5)
    with pytest.raises(OpenF1Error):
        client.get("laps")


def test_gives_up_after_repeated_failures():
    client, _ = make_client([httpx.Response(500)] * 5)
    with pytest.raises(OpenF1Error, match="500"):
        client.get("laps")
