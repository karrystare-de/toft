"""transfer against a real SFTP server through the real driver: paramiko's server classes in
this process, on 127.0.0.1 with a free port (`sftp_server.py`), an honest one over a folder
and one that lies. Nothing but this machine is reached:

    uv run pytest -m "integration and sftp" plugins/transfer

Skipped where paramiko is not installed (the plugin's `sftp` extra)."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import logging
import os
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import Status
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import add_profile, failed, inline_session, ok

pytest.importorskip("paramiko")

import paramiko  # noqa: E402
from cryptography.hazmat.primitives import serialization as ser  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa  # noqa: E402

import toft_transfer  # noqa: E402

from .sftp_server import (  # noqa: E402
    PASSWORD,
    SAYS,
    Honest,
    Policy,
    Running,
    lies,
    serves,
    sftp_server,
)

pytestmark = [pytest.mark.integration, pytest.mark.sftp]
PASSPHRASE = "phrase-marker-51"


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(toft_transfer.MODULE,)) as session:
        ok(session.dispatch("storage.create", scope="exports", classification="internal"))
        yield session


@pytest.fixture
def root(tmp_path) -> Path:
    folder = tmp_path / "served"
    (folder / "out" / "old").mkdir(parents=True)
    (folder / "out" / "orders_1.csv").write_bytes(b"id\n1\n")
    (folder / "out" / "orders_2.csv").write_bytes(b"id\n2\n3\n")
    (folder / "out" / "empty.csv").write_bytes(b"")
    (folder / "out" / "big.bin").write_bytes(os.urandom(20 * 1024 * 1024 + 7))
    return folder


def add(s: Session, server: Running, name: str = "bank", *, timeout_s: float = 10,
        secret: str = PASSWORD, **settings: Any) -> str:  # fmt: skip
    add_profile(s, name, "sftp", secret=secret, settings=server.settings(**settings),
                connector={"timeout_s": timeout_s})  # fmt: skip
    return name


def download(s: Session, name: str, **params: Any):
    given = {"profile": "bank", "dir": "out", "to_scope": "exports", **params}
    return s.dispatch("transfer.download", name=name, **given)


def written() -> dict[str, bytes]:
    folder = toft_home() / "tenants" / "t" / "files" / "exports"
    return {p.name: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def nothing_left() -> bool:
    return not [p for p in toft_home().rglob("temp/scopes/*/*") if p.is_file()]


def _public(key: Any) -> paramiko.PKey:
    """What the server knows a private key by."""
    line = key.public_key().public_bytes(ser.Encoding.OpenSSH, ser.PublicFormat.OpenSSH)
    kind, blob = line.decode().split()[:2]
    kinds = {"ssh-ed25519": paramiko.Ed25519Key, "ssh-rsa": paramiko.RSAKey}
    return kinds.get(kind, paramiko.ECDSAKey)(data=base64.b64decode(blob))


# -- an honest server -------------------------------------------------------------------------


def test_from_an_unknown_key_to_rows(s, root):
    with sftp_server(serves(root)) as server:
        add_profile(s, "bank", "sftp", secret=PASSWORD, settings={
            "host": "127.0.0.1", "port": server.port, "user": "ann"})  # fmt: skip
        error = failed(s.dispatch("vault.test", name="bank"), "HOST_KEY_UNKNOWN")
        assert server.fingerprint in error.message and server.logins == []
        ok(s.dispatch("vault.edit", name="bank", settings=server.settings()))
        report = ok(s.dispatch("vault.test", name="bank")).report
        assert report["ok"] and report["host_key"].endswith(server.fingerprint)
        assert server.logins == [("password", PASSWORD)]

        listed = ok(s.dispatch("transfer.list", profile="bank", dir="out")).report
        sizes = {f["name"]: f["bytes"] for f in listed["files"]}
        assert sizes == {
            "big.bin": 20 * 1024 * 1024 + 7, "empty.csv": 0, "orders_1.csv": 5, "orders_2.csv": 7,
        }  # fmt: skip
        assert listed["folders"] == ["old"]

        res = ok(download(s, "*"))
        assert written() == {p.name: p.read_bytes() for p in (root / "out").glob("*.*")}
        big = next(f for f in res.report["files"] if f["source"] == "big.bin")
        whole = (root / "out" / "big.bin").read_bytes()
        assert big["sha256"] == hashlib.sha256(whole).hexdigest() and nothing_left()

        fetched = ok(s.dispatch("transfer.fetch_all", profile="bank", dir="out",
                                name="orders_2.csv"))  # fmt: skip
        assert fetched.value.column("id").to_pylist() == [2, 3]
        failed(download(s, "none.csv"), "REMOTE_NOT_FOUND")
        failed(download(s, "x", dir="nowhere"), "REMOTE_NOT_FOUND")
        failed(download(s, "old"), "NOT_A_FILE")
        for each in server.transports:  # each call closed its own, once the server sees it
            each.join(10)
            assert not each.is_alive()


def test_a_link_is_not_followed(s, root):
    try:
        (root / "out" / "latest.csv").symlink_to(root / "out" / "orders_1.csv")
    except OSError:
        pytest.skip("this account may not make a symlink")
    with sftp_server(serves(root)) as server:
        add(s, server)
        failed(download(s, "latest.csv"), "NOT_A_FILE")
        res = ok(download(s, "*.csv"))
        assert "latest.csv" not in written() and [w.code for w in res.warnings] == [
            "LINKS_LEFT_OUT"
        ]


def test_a_changed_key_is_refused_before_a_login(s, root):
    with sftp_server(serves(root)) as first, sftp_server(serves(root)) as second:
        add(s, second, fingerprint=first.fingerprint)
        for call in (s.dispatch("vault.test", name="bank"), download(s, "orders_1.csv")):
            error = failed(call, "HOST_KEY_CHANGED")
            assert first.fingerprint in error.message and second.fingerprint in error.message
        assert second.logins == [] and written() == {}


@pytest.mark.parametrize(
    "made",
    [
        ed25519.Ed25519PrivateKey.generate,
        lambda: ec.generate_private_key(ec.SECP256R1()),
        lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048),
    ],
    ids=["ed25519", "ecdsa", "rsa"],
)
def test_a_private_key_with_and_without_a_passphrase(s, root, made):
    def text(phrase: str | None) -> str:
        how = ser.BestAvailableEncryption(phrase.encode()) if phrase else ser.NoEncryption()
        return key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.OpenSSH, how).decode()

    key = made()
    with sftp_server(serves(root, ways="publickey", keys=[_public(key)])) as server:
        for name, secret in (
            ("plain", text(None)),
            ("locked", text(PASSPHRASE) + PASSPHRASE),
            ("spare", text(None) + "a passphrase it does not have"),
        ):
            add(s, server, name, secret=secret)
            assert ok(s.dispatch("vault.test", name=name)).report["login"] == "private key"
        logins = len(server.logins)
        for name, secret in (("bare", text(PASSPHRASE)), ("wrong", text(PASSPHRASE) + "other")):
            add(s, server, name, secret=secret)
            failed(s.dispatch("vault.test", name=name), "KEY_LOCKED")
        cut = text(None).splitlines()
        add(s, server, "cut", secret="\n".join([cut[0], *cut[2:]]))
        failed(s.dispatch("vault.test", name="cut"), "KEY_UNREADABLE")
        assert len(server.logins) == logins


def test_no_part_of_a_key_reaches_a_server_that_takes_any_password(s, root, tmp_path):
    """What the server received is what is asked here, not how the call ended."""

    class Lenient(str):
        __eq__ = lambda self, other: True  # noqa: E731
        __hash__ = str.__hash__

    key = ed25519.Ed25519PrivateKey.generate()
    how = ser.BestAvailableEncryption(b"ends in a space ")
    locked, plain = (
        key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.OpenSSH, each).decode()
        for each in (how, ser.NoEncryption())
    )
    pkcs8 = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    line = key.public_key().public_bytes(ser.Encoding.OpenSSH, ser.PublicFormat.OpenSSH).decode()
    takes = {
        "bom": "\ufeff" + plain,
        "comment": "# my key\n" + plain,
        "quoted": f'"{plain.strip()}"',
        "phrase": f"{locked}ends in a space ",
    }
    refused = {
        "bag": "Bag Attributes\n    localKeyID: 01\nKey Attributes: <none>\n" + pkcs8.decode(),
        "line": f"{line} ann@pc",
        "headless": plain.partition("\n")[2],
        "one-line": plain.replace("\n", " "),
        "putty": "\ufeffPuTTY-User-Key-File-3: ssh-ed25519\nPrivate-Lines: 1\nAAAA\n",
    }
    with sftp_server(serves(root, password=Lenient(), keys=[_public(key)])) as server:
        for name, secret in takes.items():
            add(s, server, name, secret=secret)
            assert ok(s.dispatch("vault.test", name=name)).report["login"] == "private key"
        for name, secret in refused.items():
            add(s, server, name, secret=secret)
            failed(s.dispatch("vault.test", name=name), "KEY_UNREADABLE")
        assert server.logins == [("publickey", "ssh-ed25519")] * len(takes)


# -- logins -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("policy", "code"),
    [
        ({"password": "another"}, "LOGIN_FAILED"),
        ({"ways": "publickey"}, "LOGIN_WAY_REFUSED"),
        ({"partial": True}, "LOGIN_NEEDS_MORE"),
        ({"ways": "keyboard-interactive", "questions": ("Password: ",)}, None),
        ({"ways": "keyboard-interactive", "questions": ("Password: ",), "password": "another"},
         "LOGIN_FAILED"),
        ({"ways": "keyboard-interactive", "questions": ("Password: ", "Code: ")},
         "LOGIN_NEEDS_MORE"),
        ({"drops_login": True}, "SFTP_BROKEN"),
    ],
)  # fmt: skip
def test_how_a_login_ends(s, root, policy, code):
    with sftp_server(serves(root, **policy)) as server:
        add(s, server)
        res = s.dispatch("vault.test", name="bank")
        if code is None:
            assert ok(res).report["login"] == "password"
        else:
            error = failed(res, code)
            assert SAYS not in error.message + error.hint
        # the password is no answer to a second question, and is not tried again as it was
        assert server.logins[1:] in ([], [("interactive", PASSWORD)], [
            ("interactive", PASSWORD), ("interactive", "")])  # fmt: skip


def test_a_server_that_hangs_up_once_its_key_is_known(s):
    """Wherever the end meets the call: in the handshake, at the key or at the login."""
    with sftp_server(Policy(drops_at_once=True)) as server:
        add(s, server)
        for _ in range(10):
            failed(s.dispatch("vault.test", name="bank"), "SFTP_BROKEN")


def test_a_user_with_no_sftp(s):
    with sftp_server(Policy()) as server:
        add(s, server)
        failed(s.dispatch("vault.test", name="bank"), "SFTP_NOT_OFFERED")


# -- what answers is no SSH server ------------------------------------------------------------


@contextmanager
def answers(talk: Callable[[socket.socket], None]) -> Iterator[int]:
    """A port where `talk` answers each connection, by itself in a thread."""
    done = threading.Event()
    with socket.create_server(("127.0.0.1", 0)) as listener:

        def serve() -> None:
            while True:
                try:
                    sock, _ = listener.accept()
                except OSError:
                    return
                with sock:
                    talk(sock)
                    done.wait(20)

        threading.Thread(target=serve, daemon=True).start()
        yield listener.getsockname()[1]
        done.set()


def drips(sock: socket.socket) -> None:
    try:
        for _ in range(100):
            sock.sendall(b"a line of a banner\r\n")
            time.sleep(0.1)
    except OSError:
        pass


@pytest.mark.parametrize(
    ("talk", "codes"),
    [
        (lambda sock: None, {"SFTP_TIMEOUT"}),
        (lambda sock: sock.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n" * 200), {"SFTP_BROKEN"}),
        (lambda sock: sock.close(), {"SFTP_BROKEN"}),
        (drips, {"SFTP_TIMEOUT", "SFTP_BROKEN"}),
        (lambda sock: sock.sendall(b"SSH-2.0-x\r\n"), {"SFTP_TIMEOUT"}),
    ],
    ids=["silent", "http", "hangs up", "drips", "a banner and no more"],
)
def test_what_is_no_ssh_server_is_given_up_in_time(s, talk, codes):
    with answers(talk) as port:
        add_profile(s, "bank", "sftp", secret=PASSWORD, connector={"timeout_s": 1},
                    settings={"host": "127.0.0.1", "port": port, "user": "ann"})  # fmt: skip
        start = time.monotonic()
        res = s.dispatch("vault.test", name="bank")
        assert res.status is Status.FAILED and res.errors[0].code in codes
        assert time.monotonic() - start < 8


def test_a_packet_past_256_kib_is_refused_before_it_is_read(s):
    """The length a packet claims is all of it that is read: OpenSSH takes none larger."""
    sent: list[int] = []

    def claims(sock: socket.socket) -> None:
        with contextlib.suppress(OSError):
            sock.sendall(b"SSH-2.0-x\r\n" + (300_000_004).to_bytes(4) + b"\x04" * 4)
            for _ in range(300):
                sock.sendall(bytes(2**20))
                sent.append(2**20)

    with answers(claims) as port:
        settings = {"host": "127.0.0.1", "port": port, "user": "ann", "fingerprint": None}
        given = {k: v for k, v in settings.items() if v is not None}
        add_profile(s, "bank", "sftp", secret=PASSWORD, settings=given,
                    connector={"timeout_s": 10})  # fmt: skip
        start = time.monotonic()
        failed(s.dispatch("vault.test", name="bank"), "SFTP_BROKEN")
        assert time.monotonic() - start < 5
    assert sum(sent) < 30 * 2**20  # what the two sockets hold, not what it says it is


def test_a_login_that_asks_2_32_questions_is_refused_by_their_number(s):
    claims = Policy(ways="keyboard-interactive", claims_questions=2**32 - 1)
    with sftp_server(claims) as server:
        add(s, server, timeout_s=10)
        start = time.monotonic()
        failed(s.dispatch("vault.test", name="bank"), "SFTP_BROKEN")
        assert time.monotonic() - start < 5


def test_nothing_listens(s):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
    add_profile(s, "bank", "sftp", secret=PASSWORD, connector={"timeout_s": 3},
                settings={"host": "127.0.0.1", "port": port, "user": "ann"})  # fmt: skip
    error = failed(s.dispatch("vault.test", name="bank"), "SFTP_UNREACHABLE")
    assert f"127.0.0.1:{port}" in error.message


# -- a server that means harm -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("endless names", "TOO_MANY_NAMES"),
        ("endless nothing", "SFTP_TIMEOUT"),
        ("attributes", "SFTP_BROKEN"),
        ("claims names", "SFTP_BROKEN"),
        ("long name", "SFTP_BROKEN"),
        ("garbage", "SFTP_BROKEN"),
    ],
)
def test_a_listing_that_lies_ends_in_time(case, code):
    seconds = 1 if code == "SFTP_TIMEOUT" else 60
    config = toft_transfer.configs.TransferConfig(max_list_s=seconds, max_names=20_000)
    with (
        inline_session(modules=(toft_transfer.MODULE,), transfer=config) as s,
        sftp_server(lies(case)) as server,
    ):
        add(s, server, timeout_s=5)
        start = time.monotonic()
        error = failed(s.dispatch("transfer.list", profile="bank"), code)
        assert time.monotonic() - start < 15 and SAYS not in error.message + error.hint


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("stall", "SFTP_TIMEOUT"),
        ("drip", "SFTP_TIMEOUT"),
        ("drop", "SFTP_BROKEN"),
        ("grows", "SIZE_MISMATCH"),
        ("no size", "SIZE_UNKNOWN"),
        ("pipe", "NOT_A_FILE"),
        ("attributes", "SFTP_BROKEN"),
        ("garbage", "SFTP_BROKEN"),
        ("no kind", None),
    ],
)
def test_a_file_that_lies_leaves_nothing(s, case, code):
    with sftp_server(lies(case)) as server:
        add(s, server, timeout_s=1.5)
        start = time.monotonic()
        res = download(s, "a.csv", dir="")
        if code is None:
            assert len(written()[next(iter(written()))]) == 400_000 and ok(res)
        else:
            error = failed(res, code)
            assert SAYS not in error.message + error.hint and written() == {}
        assert time.monotonic() - start < 10 and nothing_left()


def test_names_and_words_that_are_no_utf_8(s):
    """A name a server lists as latin-1 is asked for by its own bytes; and what it says of a
    file that is not there is no name's fault."""
    asked: list[tuple[int, bytes]] = []
    with sftp_server(lies("latin-1", 5, asked=asked)) as server:
        add(s, server)
        ok(s.dispatch("vault.test", name="bank"))
        listed = ok(s.dispatch("transfer.list", profile="bank")).report["files"]
        assert [f["name"] for f in listed] == ["a.csv", r"caf\xe9.csv", r"caf\xea.csv"]
        ok(download(s, "caf*.csv", dir=""))
        assert sorted(written()) == ["caf_xe9.csv", "caf_xea.csv"]
        ok(download(s, r"caf\xe9.csv", dir="", if_exists="overwrite"))
        looked = [text for kind, text in asked if kind == 7]
        opened = [text[:8] for kind, text in asked if kind == 3]
        assert looked == [b"caf\xe9.csv"]
        assert opened == [b"caf\xe9.csv", b"caf\xea.csv", b"caf\xe9.csv"]
    with sftp_server(lies("latin-1 words")) as server:
        add(s, server, "german")
        failed(download(s, "none.csv", dir="", profile="german"), "REMOTE_NOT_FOUND")


def test_a_silent_server_is_given_the_profile_s_time_within_a_listing():
    config = toft_transfer.configs.TransferConfig(max_list_s=60)
    with (
        inline_session(modules=(toft_transfer.MODULE,), transfer=config) as s,
        sftp_server(lies("no list")) as server,
    ):
        add(s, server, timeout_s=1)
        start = time.monotonic()
        error = failed(s.dispatch("transfer.list", profile="bank"), "SFTP_TIMEOUT")
        assert time.monotonic() - start < 15 and "longer than 1 seconds" in error.message


def test_every_file_opened_is_closed(s):
    asked: list[tuple[int, bytes]] = []
    with sftp_server(lies("", 5, asked=asked)) as server:
        add(s, server)
        ok(download(s, "*", dir=""))
        kinds = [kind for kind, _ in asked]
        # two files and the folder: OPEN and OPENDIR, each with its CLOSE
        assert (kinds.count(3), kinds.count(11), kinds.count(4)) == (2, 1, 3)


def test_no_more_than_the_window_is_asked_for_ahead(s):
    asked: list[tuple[int, bytes]] = []
    with sftp_server(lies("mute", 2**30, asked=asked)) as server:
        add(s, server, timeout_s=2)
        failed(download(s, "a.csv", dir=""), "SFTP_TIMEOUT")
        assert len([kind for kind, _ in asked if kind == 5]) == 8 * 2**20 // 2**15


def test_a_size_past_the_cap_is_refused_before_a_byte(s):
    with sftp_server(lies("grows", 2**63)) as server:
        add(s, server)
        failed(download(s, "a.csv", dir=""), "TOO_MUCH_DATA")


def test_the_folder_a_server_names_moves_no_cursor(s):
    with sftp_server(lies("")) as server:
        add(s, server)
        assert ok(s.dispatch("vault.test", name="bank")).report["folder"] == "/x?[2J"


def test_a_large_folder(s, tmp_path):
    folder = tmp_path / "many"
    folder.mkdir()

    class Many(Honest):
        def list_folder(self, path: str) -> Any:
            made = []
            for n in range(20_000):
                each = paramiko.SFTPAttributes()
                each.filename, each.st_mode, each.st_size = f"n{n:06}.csv", 0o100644, n
                each.attr = {"tag@bank.example": "x"}  # one of the server's own: passed over
                made.append(each)
            return made

    with sftp_server(Policy(subsystem=(paramiko.SFTPServer, (Many, folder)))) as server:
        add(s, server, timeout_s=30)
        res = ok(s.dispatch("transfer.list", profile="bank", name="n0?????.csv"))
        assert res.report["matched"] == 20_000 and len(res.report["files"]) == 1000
        assert [f["bytes"] for f in res.report["files"]] == list(range(1000))


# -- secrets ----------------------------------------------------------------------------------


def test_no_secret_and_no_word_of_the_server_s_is_kept_anywhere(s, root, capfd, caplog):
    """The password, the key, its passphrase and the server's own words: in no result, run,
    log, temp file or stream, when a call works and when each step of it fails."""
    caplog.set_level(logging.DEBUG)
    key = ed25519.Ed25519PrivateKey.generate()
    how = ser.BestAvailableEncryption(PASSPHRASE.encode())
    text = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.OpenSSH, how).decode()
    body = text.splitlines()[3]
    results = []
    with (
        sftp_server(serves(root, keys=[_public(key)])) as good,
        sftp_server(serves(root, password="another")) as no,
        sftp_server(lies("drop")) as drops,
    ):
        add(s, good, "bank")
        add(s, good, "keyed", secret=f"{text}{PASSPHRASE}\n")
        add(s, no, "wrong")
        add(s, drops, "drops", timeout_s=2)
        add(s, good, "changed", fingerprint=no.fingerprint)
        for name in ("bank", "keyed", "wrong", "drops", "changed"):
            results += [
                s.dispatch("vault.test", name=name),
                s.dispatch("transfer.list", profile=name, dir="out"),
                download(s, "orders_1.csv", profile=name, if_exists="overwrite"),
                s.dispatch("transfer.fetch_all", profile=name, dir="out", name="orders_1.csv"),
            ]
    streams = capfd.readouterr()
    kept = [repr(r) + str(r.to_dict()) for r in results] + [streams.out, streams.err, caplog.text]
    kept += [str(rec.__dict__) for rec in caplog.records]
    assert [r.status for r in results[:8]] == [Status.SUCCESS] * 8
    # a session's own lock can't be read while the session is open
    files = [p for p in toft_home().rglob("*") if p.is_file() and p.suffix != ".lock"]
    assert any(p.suffix == ".sqlite" for p in files)
    for marker in (PASSWORD, PASSPHRASE, body, SAYS):
        assert not [k for k in kept if marker in k], marker
        assert not [p for p in files if marker.encode() in p.read_bytes()], marker
