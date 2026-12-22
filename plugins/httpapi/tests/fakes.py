"""A fake server behind a fake transport: no network, no socket and no waiting. A test says what
each path answers; the server keeps every request that reached it (`sent`) and every wait asked
for (`pauses`)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Self
from urllib.parse import parse_qsl

from toft_httpapi.transport import Failure, Sent, TransportFailed


@dataclass
class FakeAnswer:
    """An answer: `chunks` is its body as the network gives it, one read each. An exception
    among them is raised by the read that reaches it."""

    status: int = 200
    headers: Mapping[str, str] = field(default_factory=dict)
    chunks: Any = ()
    closed: bool = False
    read_bytes: int = 0

    def __post_init__(self) -> None:
        self._left = iter(self.chunks)
        self._rest = b""

    def header(self, name: str) -> str | None:
        return {k.lower(): v for k, v in self.headers.items()}.get(name.lower())

    def read(self, most: int) -> bytes:
        if not self._rest:
            data = next(self._left, b"")
            if isinstance(data, BaseException):
                raise data
            self._rest = data
        out, self._rest = self._rest[:most], self._rest[most:]
        self.read_bytes += len(out)
        return out

    def close(self) -> None:
        self.closed = True

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def answer(body: Any = b"", status: int = 200, **headers: str) -> FakeAnswer:
    """An answer with `body` (bytes as they are, anything else as JSON), its Content-Length
    right, and `headers` (`content_disposition="..."`)."""
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    named = {k.replace("_", "-"): v for k, v in headers.items()}
    return FakeAnswer(status, {"Content-Length": str(len(data)), **named}, (data,) if data else ())


def broken(kind: Failure = Failure.UNREACHABLE, error: str = "ConnectionRefusedError") -> Any:
    return TransportFailed(kind, error)


type Reply = FakeAnswer | TransportFailed | Callable[[Sent], Any]


class FakeServer:
    """What the job's requests reach. `on(path, *replies)`: what a path answers, one reply a
    request, the last again and again."""

    def __init__(self) -> None:
        self.sent: list[Sent] = []
        self.answers: list[FakeAnswer] = []
        self.pauses: list[float] = []
        self.now = 0.0
        self._replies: dict[str, list[Reply]] = {}

    def on(self, path: str, *replies: Reply) -> None:
        self._replies[path] = list(replies)

    # -- the transport ----------------------------------------------------------------------

    def send(self, request: Sent, timeout_s: float) -> FakeAnswer:
        self.sent.append(request)
        path = request.target.partition("?")[0]
        replies = self._replies.get(path)
        if replies is None:
            reply: Any = answer({"error": "no such path"}, 404)
        else:
            reply = replies.pop(0) if len(replies) > 1 else replies[0]
        if callable(reply):
            reply = reply(request)
        if isinstance(reply, BaseException):
            raise reply
        # a reply given again starts anew
        fresh = FakeAnswer(reply.status, reply.headers, reply.chunks)
        self.answers.append(fresh)
        return fresh

    def pause(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.now += seconds

    def clock(self) -> float:
        return self.now

    # -- what a test asks ----------------------------------------------------------------------

    @property
    def targets(self) -> list[str]:
        return [r.target for r in self.sent]

    @property
    def hosts(self) -> set[str]:
        return {r.site.origin for r in self.sent}

    def query(self, index: int = -1) -> list[tuple[str, str]]:
        return parse_qsl(self.sent[index].target.partition("?")[2], keep_blank_values=True)

    def headers(self, index: int = -1) -> dict[str, str]:
        return {name.lower(): value for name, value in self.sent[index].headers}
