"""Where the console answers (ticket 119): the port that its home keeps, what it does when that is
taken, and how a page that was open knows it again."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import shutil
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from toft.console.address import FILE, PORTS, PROVES, Address, take
from toft.console.guard import HERE

from .conftest import Browser, running

NONCE = "0123456789abcdef" * 2


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "home"


@contextlib.contextmanager
def taken(home: Path, **how) -> Iterator[Address]:
    address = take(home, **how)
    with contextlib.closing(address.socket):
        yield address


@pytest.fixture
def another(home: Path) -> Iterator[Callable[..., int]]:
    """`another(answers)`: a program that is no toft listens on the port that `home` keeps."""
    with contextlib.ExitStack() as left:

        def make(answers: Callable[[socket.socket], None] = lambda one: None) -> int:
            with taken(home) as address:
                port = address.port
            listener = left.enter_context(contextlib.closing(socket.socket()))
            listener.bind((HERE, port))
            listener.listen()
            came: list[socket.socket] = []

            def serve() -> None:
                with contextlib.suppress(OSError):
                    while True:
                        came.append(listener.accept()[0])
                        threading.Thread(target=quietly, args=(came[-1],), daemon=True).start()

            def quietly(one: socket.socket) -> None:
                with contextlib.suppress(OSError):
                    answers(one)

            left.callback(lambda: [one.close() for one in came])
            threading.Thread(target=serve, daemon=True).start()
            return port

        yield make


# -- the port ------------------------------------------------------------------------------------


def test_a_home_keeps_the_port_it_was_given_first(home):
    with taken(home) as first:
        assert first.port in PORTS and first.kept
        assert first.usual is None and first.why is None
    kept = json.loads((home / FILE).read_text(encoding="utf-8"))
    assert kept["port"] == first.port and len(bytes.fromhex(kept["key"])) == 32
    if os.name != "nt":
        assert (home / FILE).stat().st_mode & 0o777 == 0o600
    with taken(home) as second:
        assert second.port == first.port and second.kept
    assert not [one for one in home.iterdir() if one.name != FILE]  # no lock, no half-written file


def test_no_system_gives_out_a_port_of_that_range_by_itself():
    """Linux begins at 32768, Windows and macOS at 49152: one that a program is given for a
    moment would keep the console from its address."""
    assert min(PORTS) > 1023 and max(PORTS) < 32768


def test_two_homes_have_an_address_each(tmp_path):
    with taken(tmp_path / "one") as one, taken(tmp_path / "other") as other:
        assert one.kept and other.kept and one.port != other.port


def test_two_consoles_at_once_have_one_each_and_the_first_address_stays(home):
    with taken(home) as first:
        kept = (home / FILE).read_bytes()
        with running_at(first), taken(home) as second:
            assert second.port != first.port and not second.kept
            assert second.usual == f"http://127.0.0.1:{first.port}" and second.why == "console"
        assert (home / FILE).read_bytes() == kept
    with taken(home) as again:
        assert again.port == first.port and again.kept and again.why is None


def test_many_that_start_at_once_in_a_new_home_agree_on_one(home):
    found: list[Address] = []
    gate = threading.Barrier(6)

    def start() -> None:
        gate.wait()
        found.append(take(home))

    threads = [threading.Thread(target=start) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    try:
        assert len({one.port for one in found}) == 6
        (kept,) = [one for one in found if one.kept]
        assert json.loads((home / FILE).read_text(encoding="utf-8"))["port"] == kept.port
        assert {one.usual for one in found if one is not kept} == {f"http://{HERE}:{kept.port}"}
    finally:
        for one in found:
            one.socket.close()


def drips(one: socket.socket) -> None:
    """An answer that never ends: a byte now and then."""
    one.sendall(b"HTTP/1.1 200 OK\r\nX: ")
    while True:
        one.sendall(b"x")
        time.sleep(0.02)


@pytest.mark.parametrize(
    "answers",
    [
        lambda one: None,  # it takes the connection, and says nothing
        lambda one: one.close(),
        drips,
        lambda one: one.sendall(b"\xff" * 100_000),
        lambda one: one.sendall(f"HTTP/1.1 403 x\r\nToft-Here: {'0' * 64}\r\n\r\n".encode()),
    ],
)
def test_another_program_at_the_address_is_said_and_holds_up_little(home, another, answers):
    port = another(answers)
    began = time.monotonic()
    with taken(home) as address:
        assert time.monotonic() - began < 5
        assert address.port != port and address.usual == f"http://127.0.0.1:{port}"
        assert address.why == "program" and not address.kept


def test_a_port_that_the_system_keeps_back_is_said(home):
    with taken(home) as first:
        port = first.port

    def listen(wanted: int = 0) -> socket.socket:
        if wanted == port:
            raise PermissionError(13, "reserved")  # what Windows says of a range of Hyper-V's
        from toft.console.listener import listen

        return listen(wanted)

    with taken(home, listen=listen) as address:
        assert address.why == "system" and address.usual == f"http://127.0.0.1:{port}"
        assert str(port) in (address.said or "") and FILE in (address.said or "")
    with taken(home) as again:  # it is tried again at the next start
        assert again.port == port and again.kept


def test_a_port_that_the_console_before_held_a_moment_ago_is_had(home):
    """Windows gives it back a moment after a console was killed with tabs open."""
    from toft.console.listener import listen

    with taken(home) as first:
        port = first.port
    asked_for: list[int] = []

    def late(wanted: int = 0) -> socket.socket:
        asked_for.append(wanted)
        if len(asked_for) == 1:
            raise OSError(10048, "in use")
        return listen(wanted)

    with taken(home, listen=late) as address:
        assert address.port == port and address.kept and address.why is None
    assert asked_for == [port, port]


@pytest.mark.parametrize(
    "held",
    [
        "", "no json", "[]", "{}", '{"port": 25000}',
        '{"port": 80, "key": "%s"}' % ("0" * 64),
        '{"port": 99999, "key": "%s"}' % ("0" * 64),
        '{"port": true, "key": "%s"}' % ("0" * 64),
        '{"port": 25000, "key": "00"}',
        '{"port": 25000, "key": "%s"}' % ("x" * 64),
        "[" * 100_000,
    ],
)  # fmt: skip
def test_a_note_that_cannot_be_read_is_made_anew_and_said(home, held):
    home.mkdir()
    (home / FILE).write_text(held, encoding="utf-8")
    with taken(home) as address:
        assert address.kept and address.why == "unread" and address.usual is None
        assert FILE in (address.said or "")
    with taken(home) as again:
        assert again.port == address.port and again.why is None


def test_the_note_is_whole_and_on_the_disk_or_not_there(home, monkeypatch):
    """A power cut as it is written would else leave a home with half an address: another one from
    then on, and each bookmark dead."""
    did: list[str] = []
    flush, move = os.fsync, os.replace
    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", lambda fd: (did.append("flushed"), flush(fd)))
        patched.setattr(os, "replace", lambda *names: (did.append("moved"), move(*names)))
        with taken(home) as address:
            assert address.kept and did == ["flushed", "moved"]


def test_a_note_that_could_not_be_moved_into_its_place_is_none(home, monkeypatch):
    def fails(*names: object) -> None:
        raise PermissionError(5, "a virus scanner holds it")

    with monkeypatch.context() as patched:
        patched.setattr(os, "replace", fails)
        with taken(home) as address:
            assert address.why == "unkept"
    assert not [path.name for path in home.iterdir() if path.suffix in (".json", ".tmp")]


def test_a_home_that_takes_no_file_has_a_console_all_the_same(tmp_path):
    (tmp_path / "file").write_text("no folder", encoding="utf-8")
    with taken(tmp_path / "file") as address:
        assert address.why == "unkept" and not address.kept and address.usual is None
        assert "until it stops" in (address.said or "")


# -- how a page knows its console again ---------------------------------------------------------


def said_to(page: dict[str, str], origin: str) -> str:
    """What only the page's own console can say: worked out as the design has it."""
    said = f"{origin} {NONCE}".encode()
    return hmac.new(bytes.fromhex(page["key"]), said, hashlib.sha256).hexdigest()


def test_a_console_started_again_proves_itself_to_a_page_of_before(home):
    with taken(home) as first:
        page, other = first.new_page(), first.new_page()
        assert page["id"] != other["id"] and page["key"] != other["key"]
        assert first.proof(f"{page['id']}.{NONCE}") == said_to(page, first.origin)
    with taken(home) as again:
        assert again.proof(f"{page['id']}.{NONCE}") == said_to(page, first.origin)


def test_no_other_console_can(home, tmp_path):
    """One of another home, also a copy of this one at the same port; and one of this home at
    another address, which a program at this one may pass the question on to."""
    with taken(home) as first:
        page = first.new_page()
        asks, proves = f"{page['id']}.{NONCE}", said_to(page, first.origin)
        with taken(home) as second:
            assert second.proof(asks) == said_to(page, second.origin) != proves
    shutil.copytree(home, tmp_path / "copy")
    with taken(tmp_path / "copy") as copy:
        assert copy.port == first.port and copy.proof(asks) not in (None, proves)
    with taken(tmp_path / "other") as other:
        assert other.proof(asks) != proves


@pytest.mark.parametrize(
    "asks", ["", ".", NONCE, f"{NONCE}.", f"{NONCE}.{NONCE}x", f"{NONCE}.{NONCE.upper()}",
             f"{NONCE}.{NONCE}\n", f"{NONCE}.{'٣' * 32}", f"{NONCE} {NONCE}"],
)  # fmt: skip
def test_it_answers_nothing_but_a_page_s_question(home, asks):
    with taken(home) as address:
        assert address.proof(asks) is None


def test_its_key_is_in_no_repr(home):
    with taken(home) as address:
        key = json.loads((home / FILE).read_text(encoding="utf-8"))["key"]
        assert key not in repr(address) and str(bytes.fromhex(key)) not in repr(address)


@contextlib.contextmanager
def running_at(address: Address) -> Iterator[None]:
    from toft.console.server import Console

    from .conftest import PAGES, FakeSession

    def open_fake(level: str) -> FakeSession:
        return FakeSession(level, {})

    console = Console(
        specs=(),
        open_session=open_fake, open_reader=open_fake, open_passing=open_fake,
        open_in=lambda level, _: open_fake(level), open_commands=lambda: open_fake(""),
        pages=PAGES, at=address,
    )  # fmt: skip
    with running(console):
        yield


# -- the console's answers -----------------------------------------------------------------------


def asked(browser: Browser, page: dict[str, str], **headers) -> str | None:
    """What the console says to the question of `page`."""
    return browser.get("/api/start", toft_page=f"{page['id']}.{NONCE}", **headers).headers[PROVES]


def test_the_page_is_told_its_number_and_where_the_console_is(start):
    said = start().browser.get("/api/start").json()
    assert set(said["page"]) == {"id", "key"}
    assert said["address"] == {"usual": None, "why": None, "said": None}


def test_a_page_that_is_open_gets_its_proof_also_when_the_browser_is_not_let_in(start, home):
    """So it knows a console that was started again before it sends that one anything, and the
    proof lets nobody in."""
    up = start(at=take(home))
    page = up.browser.get("/api/start").json()["page"]
    assert asked(up.browser, page) == said_to(page, up.console.origin)
    up.stop()
    up = start(at=take(home), enter=False)
    reply = up.browser.get("/api/start", toft_page=f"{page['id']}.{NONCE}")
    assert reply.status == 403 and reply.error["code"] == "NO_TOKEN"
    assert reply.headers[PROVES] == said_to(page, up.console.origin)
    assert "Set-Cookie" not in reply.headers and "Clear-Site-Data" not in reply.headers


@pytest.mark.parametrize(
    "headers",
    [{"host": "localhost"}, {"origin": "http://127.0.0.1:1"}, {"sec_fetch_site": "same-site"},
     {"sec_fetch_site": "cross-site"}],
)  # fmt: skip
def test_no_other_site_is_told_a_proof_or_clears_what_is_kept(start, headers):
    up = start()
    page = up.browser.get("/api/start").json()["page"]
    assert asked(up.browser, page) is not None and asked(up.browser, page, **headers) is None
    assert up.browser.get("/left", **headers).headers["Clear-Site-Data"] is None


def test_the_link_has_the_browser_drop_what_another_program_left_there(start):
    reply = start(enter=False).browser.enter()
    assert reply.status == 303 and reply.headers["Set-Cookie"]
    assert reply.headers["Clear-Site-Data"] == '"cache", "storage"'


@pytest.mark.parametrize(
    "how",
    [
        {"sec_fetch_site": "same-origin", "sec_fetch_dest": "empty"},  # a service worker
        {"sec_fetch_site": "same-origin", "sec_fetch_dest": "document"},  # a page that goes there
        {"sec_fetch_site": "none", "sec_fetch_dest": "iframe"},
        {"sec_fetch_site": ["none", "same-origin"]},
    ],
)
def test_a_link_that_a_page_opens_lets_nobody_in_and_is_used_up(start, how):
    up = start(enter=False)
    link = up.console.link
    reply = up.browser.get(link.removeprefix(up.console.origin), **how)
    assert reply.status == 403 and "Set-Cookie" not in reply.headers
    assert up.console.link != link  # it may have been read there
    # what was left goes with a second request: the first one's own worker would wait for itself
    assert "Clear-Site-Data" not in reply.headers and '<img src="/left"' in reply.text
    gone = up.browser.get("/left", sec_fetch_site="same-origin")
    assert gone.status == 403 and gone.headers["Clear-Site-Data"] == '"cache", "storage"'
    opened = {"sec_fetch_site": "none", "sec_fetch_dest": "document"}
    reply = up.browser.get(up.console.link.removeprefix(up.console.origin), **opened)
    assert reply.status == 303 and reply.headers["Set-Cookie"]


def test_the_home_s_key_is_in_no_answer(start, home):
    up = start(at=take(home))
    key = json.loads((home / FILE).read_text(encoding="utf-8"))["key"]
    for target in ("/", "/api/start", "/api/levels/acme/runs"):
        assert key not in up.browser.get(target).text
