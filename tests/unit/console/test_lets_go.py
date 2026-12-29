"""The console keeps nothing of a request that it answered: a page that stays open on a screen asks
some four times a minute, day after day."""

from __future__ import annotations

import gc
import weakref

import pytest
from tests.unit.console.conftest import until
from tornado.web import RequestHandler

ACME = "/api/levels/acme/"
DOCUMENT = f"{ACME}documents/01JZ0000000000000000000000"


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[weakref.ref[RequestHandler]]:
    """Each request that any console of this test gets from now on."""
    seen: list[weakref.ref[RequestHandler]] = []
    begins = RequestHandler.__init__

    def begin(self: RequestHandler, *args: object, **kwargs: object) -> None:
        seen.append(weakref.ref(self))
        begins(self, *args, **kwargs)

    monkeypatch.setattr(RequestHandler, "__init__", begin)
    return seen


@pytest.mark.parametrize(
    ("method", "target", "body", "says"),
    [
        ("GET", "/api/start", None, 200),
        ("GET", "/api/nothing", None, 404),
        ("GET", f"{ACME}nothing/here", None, 404),
        ("GET", f"{ACME}documents/%ff", None, 404),
        ("GET", "/lab/%ff", None, 404),
        ("GET", "/nothing", None, 404),
        ("POST", "/api/start", b"{}", 405),
        ("GET", "/api/worked", None, 405),
        ("GET", f"{DOCUMENT}/rename", None, 405),
        ("POST", "/", b"{}", 405),
        # refused before a body is read: the connection closes then, and one still on its way resets it
        ("PUT", "/api/start", None, 405),
        ("POST", f"{DOCUMENT}/rename", b"no json", 400),
        ("POST", f"{DOCUMENT}/rename", b"[]", 400),
        ("POST", f"{DOCUMENT}/rename", b'{"title": "THE LINK"}', 400),
        ("GET", DOCUMENT, None, 409),  # what it holds is not shown
    ],
)
def test_nothing_of_a_request_stays_once_it_is_answered(
    start, requests, method, target, body, says
):
    holds = {"docs.show": lambda session, **_: {"id": "D1", "text": up.console.link}}
    up = start(holds, enter=False)
    # let in without the link being used, which is what the last ones have to hold
    up.browser.cookie = up.console.guard.set_cookie.split(";")[0]
    if body is not None:
        body = body.replace(b"THE LINK", up.console.link.encode())
    requests.clear()
    for _ in range(5):
        assert up.browser.ask(method, target, body).status == says
    assert len(requests) == 5

    def gone() -> bool:
        gc.collect()  # a request and what it was refused with hold each other until then
        return not [one for one in requests if one() is not None]

    until(gone)
