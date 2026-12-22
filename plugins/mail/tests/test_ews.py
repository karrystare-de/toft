"""exchangelib held to what a mailbox's profile allows, against an Exchange server the test plays
on 127.0.0.1, with TLS and a real NTLM login: where a request goes, what it asks, how much of an
answer is read, and what each of the server's failures says to do.

They need exchangelib: uv run pytest -m "integration and ews" plugins/mail"""

from __future__ import annotations

import base64
import contextlib
import logging
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

import toft_mail
from toft.contracts import Status
from toft.core.tenant import toft_home
from toft.session import Session
from toft.testing import failed, inline_session, ok, server_certificate
from toft_mail.configs import MailConfig

from .conftest import SECRET
from .ews_server import content, exchange_server, fault, message, refused, send, soap
from .world import MAILBOX, File, Mail

pytestmark = [pytest.mark.integration, pytest.mark.ews]
READS = {"GetFolder", "FindFolder", "FindItem", "GetItem", "GetAttachment"}
CONFIG = MailConfig(max_page_bytes=300_000, max_download_bytes=2_000_000, max_list_s=3)


@pytest.fixture
def s(exchange) -> Iterator[Session]:
    with inline_session(modules=(toft_mail.MODULE,), mail=CONFIG) as session:
        ok(session.dispatch("storage.create", scope="raw", classification="internal"))
        exchange.add_profile(session, "ann", connector={"timeout_s": 1})
        yield session


def download(s, **params):
    return s.dispatch("mail.download", profile="ann", to_scope="raw", **params)


def probe(s, name: str = "ann"):
    return s.dispatch("vault.test", name=name)


# -- signing in ------------------------------------------------------------------------------------


def test_one_login_serves_a_whole_call_which_only_reads(s, exchange):
    exchange.world.add(Mail("m", [File("a.csv"), File("b.csv")]))
    ok(download(s))
    assert exchange.logins == 1
    assert exchange.asked == ["GetFolder", "FindItem", "GetItem", "GetAttachment", "GetAttachment"]
    ok(s.dispatch("mail.list", profile="ann", folder="Inbox"))
    ok(s.dispatch("mail.fetch_all", profile="ann", attachment="a.csv"))
    failed(s.dispatch("mail.list", profile="ann", folder="Nope"), "FOLDER_NOT_FOUND")
    assert set(exchange.asked) == READS
    assert exchange.hosts == {f"127.0.0.1:{exchange.port}"}


def test_a_wrong_password_is_tried_once(s, exchange):
    exchange.add_profile(s, "bad", secret="another-pw/91")
    exchange.world.add(Mail("m", [File("a.csv")]))
    error = failed(probe(s, "bad"), "AUTH_FAILED")
    assert "toft vault edit bad --secret -" in error.hint and "NTLM" in error.hint
    assert exchange.logins == 1, "each try counts towards locking the account"
    assert exchange.asked == []


def test_the_password_is_nowhere_but_in_the_vault(s, exchange, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    exchange.world.add(Mail("m", [File("a.csv", b"id\n1\n")]))
    said = [ok(probe(s)), ok(download(s))]
    exchange.on("FindItem", send(b"<x/>", 500))
    said.append(s.dispatch("mail.list", profile="ann"))
    s.close()
    shown = "".join(map(str, said)) + caplog.text + "".join(capfd.readouterr())
    kept = [p.read_bytes() for p in Path(toft_home()).rglob("*") if p.is_file()]
    for form in (SECRET, base64.b64encode(SECRET.encode()).decode()):
        assert form not in shown
        assert not any(form.encode() in data for data in kept)
    assert "exchangelib" not in {r.name.partition(".")[0] for r in caplog.records}


def test_a_server_nobody_vouches_for_is_told_nothing(s, exchange, monkeypatch, tmp_path):
    monkeypatch.delenv("SSL_CERT_FILE")
    error = failed(probe(s), "TLS_FAILED")
    assert "SSL_CERT_FILE" in error.hint and exchange.logins == 0
    misnamed, context = server_certificate(tmp_path, "other", "127.0.0.9")
    monkeypatch.setenv("SSL_CERT_FILE", str(misnamed))
    with exchange_server(context) as other:
        exchange.add_profile(s, "other", server=f"127.0.0.1:{other.port}")
        failed(probe(s, "other"), "TLS_FAILED")
        assert other.logins == 0


def test_a_redirect_is_not_followed(s, exchange, tmp_path):
    _, context = server_certificate(tmp_path, "elsewhere", "127.0.0.1")
    with exchange_server(context) as elsewhere:
        to = f"https://127.0.0.1:{elsewhere.port}/EWS/Exchange.asmx"
        for status in (301, 302, 307, 308):
            exchange.on("GetFolder", send(b"", status, location=to))
            error = failed(probe(s), "REDIRECTED")
            assert str(elsewhere.port) not in error.message + error.hint
        assert elsewhere.logins == 0 and elsewhere.asked == []


def test_a_server_that_is_not_there(s, exchange):
    exchange.add_profile(s, "gone", server="127.0.0.1:1")
    assert "server" in failed(probe(s, "gone"), "HTTP_UNREACHABLE").hint


# -- what the server says no with ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "code", "fix"),
    [
        (refused("GetFolder", "ErrorNonExistentMailbox"), "MAILBOX_NOT_FOUND", "platform owa"),
        (refused("GetFolder", "ErrorItemNotFound"), "MAILBOX_NOT_FOUND", "full access"),
        (refused("GetFolder", "ErrorAccessDenied"), "ACCESS_DENIED", "full access"),
        (refused("GetFolder", "ErrorServerBusy"), "RATE_LIMITED", "in a few minutes"),
        (refused("GetFolder", "ErrorPasswordExpired"), "AUTH_FAILED", "--secret -"),
        (refused("GetFolder", "ErrorMailboxStoreUnavailable"), "EXCHANGE_ERROR", "administrator"),
        (refused("GetFolder", "ErrorOfTheirOwn"), "ANSWER_UNREADABLE", "toft vault show ann"),
        (send(b"no", 403), "ACCESS_DENIED", "Exchange Web Services turned on"),
        (send(b"no", 404), "HTTP_ERROR", "`server`"),
        (send(b"no", 404, connection="close"), "HTTP_ERROR", "`server`"),
        (send(b"no", 401), "AUTH_FAILED", "NTLM"),
        (send(b"no", 500), "HTTP_ERROR", "in a few minutes"),
        (send(b"no", 503), "HTTP_ERROR", "in a few minutes"),
        (send(b"<html>"), "ANSWER_UNREADABLE", "toft vault show ann"),
        (send(b""), "ANSWER_UNREADABLE", "toft vault show ann"),
        (send(soap(message("FindItem", ""))), "ANSWER_UNREADABLE", "toft vault show ann"),
        (send(soap(message("GetFolder", "<m:Folders/>"))), "ANSWER_UNREADABLE", "vault show"),
        (send(b"x" * 300_001), "RESPONSE_TOO_LARGE", "max_page_bytes"),
        (send(b"x", content_encoding="gzip"), "ENCODING_NOT_SUPPORTED", "must answer"),
        (send(b"x", content_length="9"), "HTTP_TIMEOUT", "timeout_s"),
    ],
)
def test_each_failure_says_what_to_do_in_toft_s_words(s, exchange, reply, code, fix):
    exchange.on("GetFolder", reply)
    error = failed(probe(s), code)
    assert fix in error.hint, error.hint
    assert "said-by-exchange" not in error.message + error.hint


def test_an_older_server_is_asked_in_its_own_version(s, exchange):
    exchange.on("GetFolder", send(soap(fault("ErrorInvalidServerVersion")), 500), None)
    ok(probe(s))
    assert exchange.asked == ["GetFolder"] * 2


def test_a_mailbox_the_user_may_not_open(s, exchange):
    exchange.add_profile(s, "bob", mailbox="bob@example.com")
    failed(probe(s, "bob"), "MAILBOX_NOT_FOUND")


# -- what the server sends -------------------------------------------------------------------------


def test_one_attachment_that_fails_does_not_stop_the_next(s, exchange):
    exchange.world.add(Mail("m", [File(f"{n}.csv", b"x" * n) for n in range(1, 5)]))
    whole = content(b"good")
    exchange.on(
        "GetAttachment",
        refused("GetAttachment", "ErrorItemNotFound"),
        send(soap(content(b"cut short"))[:-40]),
        send(soap(message("GetAttachment", "<m:Attachments/>"))),
        send(soap(whole)),
    )
    res = download(s)
    assert res.status is Status.PARTIAL
    assert [e.code for e in res.errors] == ["MAIL_NOT_FOUND", *["ANSWER_UNREADABLE"] * 2]
    (row,) = res.report["files"]
    assert row["size"] == 4


def test_a_file_larger_than_it_said_stops_at_the_call_s_limit(s, exchange):
    exchange.world.add(Mail("m", [File("a.bin", b"x"), File("b.bin", b"x")]))
    exchange.on("GetAttachment", send(soap(content(b"x" * 1_500_000))))
    res = download(s)
    assert [e.code for e in res.errors] == ["TOO_MUCH_DATA"] and res.status is Status.PARTIAL
    assert [f["size"] for f in res.report["files"]] == [1_500_000]


def test_an_answer_that_says_no_length_is_counted_as_it_comes(s, exchange):
    def pour(handler) -> None:
        handler.send_response(200)
        handler.send_header("Connection", "close")
        handler.end_headers()
        with contextlib.suppress(OSError):  # toft hangs up
            for _ in range(20):
                handler.wfile.write(b"<a/>" * 16_384)

    exchange.on("GetFolder", pour)
    assert "max_page_bytes" in failed(probe(s), "RESPONSE_TOO_LARGE").hint


def test_an_answer_that_never_comes_to_its_file_is_given_up(s, exchange):
    exchange.world.add(Mail("m", [File("a.bin", b"x"), File("b.bin", b"y")]))
    answer = soap(content(b"x")).replace(b"<s:Body>", b" " * 1_400_000 + b"<s:Body>")
    exchange.on("GetAttachment", send(answer), send(soap(content(b"y"))))
    res = download(s)
    assert [e.code for e in res.errors] == ["ANSWER_UNREADABLE"], res.errors
    assert len(res.report["files"]) == 1


def test_pages_without_end_stop_in_time(s, exchange):
    page = (
        '<m:RootFolder TotalItemsInView="9" IndexedPagingOffset="1" '
        'IncludesLastItemInRange="false"><t:Items/></m:RootFolder>'
    )
    exchange.on("FindItem", send(soap(message("FindItem", page))))
    started = time.monotonic()
    error = failed(s.dispatch("mail.list", profile="ann"), "LIST_TOO_LONG")
    assert "max_list_s" in error.hint and time.monotonic() - started < 20


def test_an_answer_that_drips_stops_in_time(s, exchange):
    def drip(handler) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", "100000")
        handler.end_headers()
        for _ in range(40):
            handler.wfile.write(b" ")
            handler.wfile.flush()
            time.sleep(0.2)  # the server's own pace, under the profile's timeout_s

    exchange.on("FindItem", drip)
    failed(s.dispatch("mail.list", profile="ann"), "LIST_TOO_LONG")


def test_entities_and_nested_elements_cost_nothing(s, exchange):
    bomb = "".join(f'<!ENTITY a{n} "{f"&a{n - 1};" * 10}">' for n in range(1, 12))
    document = f'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a0 "aaaaaaaaaa">{bomb}]><x>&a11;</x>'
    for answer in (document.encode(), b"<a>" * 90_000):
        exchange.on("GetFolder", send(answer))
        started = time.monotonic()
        failed(probe(s), "ANSWER_UNREADABLE")
        assert time.monotonic() - started < 10


def test_what_would_change_the_mailbox_is_stopped_before_it_is_sent(exchange):
    """Whatever asks for it, toft or exchangelib: the guard is under both."""
    from exchangelib.services import DeleteItem, SendItem

    from toft.dispatch.http import Site
    from toft_mail.errors import EwsErrors
    from toft_mail.types.ews.guarded import NotARead, Watch, connected

    site = Site("https", "127.0.0.1", exchange.port, "/EWS/Exchange.asmx")
    account = connected(Watch(site, EwsErrors("ann"), 5), MAILBOX, "CORP\\ann", SECRET)
    delete = DeleteItem(account=account).call(
        items=["AAMk"],
        delete_type="HardDelete",
        send_meeting_cancellations="SendToNone",
        affected_task_occurrences="AllOccurrences",
        suppress_read_receipts=True,
    )
    answer = SendItem(account=account).call(items=["AAMk"], saved_item_folder=None)
    for asked in (delete, answer):
        with pytest.raises(NotARead, match="does not only read"):
            list(asked)
    with pytest.raises(NotARead, match="another server"):
        account.protocol.get_session().post("https://127.0.0.1:1/EWS/Exchange.asmx", b"")
    account.protocol.close()
    assert exchange.logins == 0 and exchange.asked == []
