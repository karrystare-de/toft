"""Where the console answers: on a port that its home keeps, so that links, bookmarks and the tabs
that are still open lead to it after a restart too. And how such a tab knows it again.

`TOFT_HOME/console.json` has the port, chosen at random at the first start, and a key of the home.
While the port is taken the console answers on another, says why (`Address.why`), and tries the
kept one again at its next start.

**While no console runs, any program of this computer can listen on that port**, and a tab that is
still open would send it what was typed. So a page is given a number and a key of its own
(`new_page`), and asks with each request for a proof that only a console of this home at this very
address can give (`proof`): an HMAC of the address and a word used once. It sends nothing to one
that can't. The key is made of the home's key, the home's path and the page's number, so the
console keeps no list of pages, and one that is started again gives the same proofs. A proof lets
nobody in, so it is given to a browser without the cookie too. What this stops and what it does not
is in the design, "The console's address"."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from toft.console.guard import HERE
from toft.console.listener import listen as listen_at
from toft.core import locks
from toft.core.paths import give_to_its_person, write_atomic

FILE = "console.json"
LOCK = "console.lock"
PORTS = range(20_000, 30_000)  # no system gives one of these to a program that asks for any
TRIES = 20  # ports at the first start, before the system picks one
KEY = 32  # bytes
ASKS, PROVES = "Toft-Page", "Toft-Here"  # the headers of a page's question, and of the proof
QUESTION = re.compile(r"([0-9a-f]{32})\.([0-9a-f]{32})", re.ASCII)
WAIT_S = 5.0  # for another first start to have its address
CONNECT_S = 3.0  # to learn that nobody listens: Windows asks a port three times, for 2 s
ANSWER_S = 3.0  # for whoever has the address to say who it is: a console may just be starting
HEADERS_MAX = 16 * 1024  # bytes of that answer

type Listen = Callable[[int], socket.socket]
type Why = Literal["console", "program", "system", "unread", "unkept"]

AGAIN = "The next start tries {usual}/ again."
ANOTHER_ONE = (
    "To have another address for good, stop the console and delete console.json in TOFT_HOME."
)
SAID: dict[Why, str] = {
    "console": "The usual address, {usual}/, has another console of this home, which runs already. "
    f"{AGAIN}",
    "program": "This console's usual address, {usual}/, is taken by another program. Don't open it "
    "while it is: that program would get the cookies of every console in your browser. "
    f"{AGAIN} {ANOTHER_ONE}",
    "system": "The system keeps back the port of the usual address, {usual}/, as Windows does with "
    f"those it lists for: netsh int ipv4 show excludedportrange tcp. {AGAIN} "
    f"{ANOTHER_ONE}",
    "unread": "The console's address in TOFT_HOME/console.json could not be read, so another was "
    "chosen, for good. Links and tabs of the address before no longer work.",
    "unkept": "The console's address could not be kept in TOFT_HOME/console.json. Links and tabs "
    "of this console work until it stops, and the next start takes another address.",
}


@dataclass(frozen=True, eq=False)
class Address:
    """Where a console listens. `kept`: it is the home's own address. When it is not, `usual` is
    that one, and `why` who has it: another `console` of this home, another `program`, or the
    `system`, which keeps the port back. With no `usual` one, `why` says that the note of it could
    not be read, so a new one is kept (`unread`), or that none can be (`unkept`)."""

    socket: socket.socket
    _key: bytes = field(default_factory=lambda: secrets.token_bytes(KEY), repr=False)
    kept: bool = False
    usual: str | None = None
    why: Why | None = None
    port: int = field(init=False)  # it is asked for after the socket is closed too

    def __post_init__(self) -> None:
        object.__setattr__(self, "port", self.socket.getsockname()[1])

    @property
    def origin(self) -> str:
        return _origin(self.port)

    @property
    def said(self) -> str | None:
        """What the owner is told, when this is not the usual address of before."""
        return None if self.why is None else SAID[self.why].format(usual=self.usual)

    def told(self) -> dict[str, str | None]:
        """That, for the page."""
        usual = None if self.usual is None else f"{self.usual}/"
        return {"usual": usual, "why": self.why, "said": self.said}

    def new_page(self) -> dict[str, str]:
        """The number and the key of a page, by which it knows this console again."""
        number = secrets.token_hex(16)
        return {"id": number, "key": _page_key(self._key, number).hex()}

    def proof(self, asks: str) -> str | None:
        """What proves this console to the page that `asks`; None when that is no question."""
        return _proof(self._key, self.origin, asks)


def take(home: Path, listen: Listen = listen_at) -> Address:
    """Listen at the address of `home`, which is chosen now when it has none; or at another one,
    while that is taken."""
    give_to_its_person()  # it may be the first toft of all, which makes its home
    try:
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = locks.wait_for(lambda: locks.try_lock(home / LOCK), wait_s=WAIT_S)
        try:
            found, was_there = _read(home)
            if found is None:
                return _chosen(home, listen, "unread" if was_there else None)
        finally:
            if lock is not None:
                locks.drop(lock, home / LOCK)
    except OSError:  # a disk that is full, a home that is no folder: the console runs all the same
        return Address(listen(0), why="unkept")
    port, secret = found
    key = _of_home(secret, home)
    with contextlib.suppress(OSError):
        return Address(listen(port), key, kept=True)
    why = _who(port, key)
    if why == "system":  # nobody has it: a console that just ended may have had it until now
        with contextlib.suppress(OSError):
            return Address(listen(port), key, kept=True)
    return Address(listen(0), key, usual=_origin(port), why=why)


def _chosen(home: Path, listen: Listen, why: Why | None) -> Address:
    """A new address, kept from now on."""
    secret = secrets.token_bytes(KEY)
    listener = _first_free(listen)
    try:
        note = {"port": listener.getsockname()[1], "key": secret.hex()}
        write_atomic(home / FILE, json.dumps(note).encode(), flush=True)
        return Address(listener, _of_home(secret, home), kept=True, why=why)
    except BaseException:
        listener.close()
        raise


def _first_free(listen: Listen) -> socket.socket:
    for _ in range(TRIES):
        with contextlib.suppress(OSError):
            return listen(secrets.choice(PORTS))
    return listen(0)


def _read(home: Path) -> tuple[tuple[int, bytes] | None, bool]:
    """The port and the key that `home` keeps, None when it has none that can be used; and whether
    there was a note of them."""
    try:
        held = (home / FILE).read_bytes()
    except FileNotFoundError:
        return None, False
    try:
        note = json.loads(held)
        port, key = note["port"], bytes.fromhex(note["key"])
    except (ValueError, TypeError, KeyError, RecursionError):
        return None, True
    if type(port) is not int or not 1024 <= port <= 65535 or len(key) != KEY:
        return None, True
    return (port, key), True


def _origin(port: int) -> str:
    return f"http://{HERE}:{port}"


# -- the proofs -----------------------------------------------------------------------------------


def _mac(key: bytes, text: str) -> bytes:
    return hmac.digest(key, text.encode("utf-8", "surrogatepass"), hashlib.sha256)


def _of_home(secret: bytes, home: Path) -> bytes:
    """The key of the home at its own path: a copy of it elsewhere is another home."""
    return _mac(secret, f"home {os.path.realpath(home)}")


def _page_key(key: bytes, number: str) -> bytes:
    return _mac(key, f"page {number}")


def _proof(key: bytes, origin: str, asks: str) -> str | None:
    question = QUESTION.fullmatch(asks)
    if question is None:
        return None
    number, word = question.groups()
    return _mac(_page_key(key, number), f"{origin} {word}").hex()


def _who(port: int, key: bytes) -> Why:
    """Who has the port: nothing it says is believed but a proof, for which it has a moment."""
    asks = f"{secrets.token_hex(16)}.{secrets.token_hex(16)}"
    wanted = _proof(key, _origin(port), asks)
    assert wanted is not None
    said = b""
    try:
        with socket.create_connection((HERE, port), CONNECT_S) as one:
            by = time.monotonic() + ANSWER_S
            one.sendall(
                f"GET /api/start HTTP/1.1\r\nHost: {HERE}:{port}\r\n{ASKS}: {asks}\r\n"
                "Connection: close\r\n\r\n".encode()
            )
            while b"\r\n\r\n" not in said and len(said) < HEADERS_MAX:
                one.settimeout(max(0.01, by - time.monotonic()))
                part = one.recv(4096)
                if not part or time.monotonic() > by:
                    break
                said += part
    except ConnectionRefusedError:
        return "system"  # nobody listens there, and yet it can't be had
    except OSError:  # it says nothing, or hung up
        return "program"
    proves = f"\r\n{PROVES}: {wanted}\r\n".encode().lower()
    return "console" if proves in said.lower() else "program"
