import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import requests


class FrozenClock:
    def __init__(self, start: datetime) -> None:
        self.current = start

    def advance(self, delta: timedelta) -> None:
        self.current += delta

    def datetime_class(self) -> type[datetime]:
        clock = self

        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                value = clock.current
                return value if tz is None else value.astimezone(tz)

        return FrozenDatetime


@dataclass(frozen=True)
class Reply:
    status: int = 200
    url: str | None = None
    html: str = ""
    raises: type[Exception] | None = None


@dataclass
class FakeTransport:
    reply: Reply = field(default_factory=Reply)
    by_url: dict[str, Reply] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def send(self, adapter, request, **kwargs) -> requests.Response:
        with self.lock:
            self.calls.append(request.url)
        reply = self.by_url.get(request.url, self.reply)
        if reply.raises is not None:
            raise reply.raises("synthetic transport failure")
        response = requests.Response()
        response.status_code = reply.status
        response.url = reply.url or request.url
        response._content = reply.html.encode("utf-8")
        response.encoding = "utf-8"
        response.request = request
        return response


START = datetime(2026, 11, 2, 12, 0, 0, tzinfo=UTC)


def install(monkeypatch, transport: FakeTransport, clock: FrozenClock) -> None:
    monkeypatch.setattr(
        requests.adapters.HTTPAdapter, "send", lambda adapter, request, **kw: transport.send(adapter, request, **kw)
    )
    frozen = clock.datetime_class()
    monkeypatch.setattr("server.fii_scraper.datetime", frozen)
    monkeypatch.setattr("meridian_provider_fii.fund_fundamentals.datetime", frozen)
