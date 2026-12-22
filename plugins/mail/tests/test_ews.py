"""exchangelib held to what a mailbox's profile allows, against an Exchange server the test plays
on 127.0.0.1, with TLS and a real NTLM login: where a request goes, what it asks, how much of an
answer is read, and what each of the server's failures says to do.

They need exchangelib: uv run pytest -m "integration and ews" plugins/mail"""

from __future__ import annotations

import base64
import contextlib
import gc
import inspect
import logging
import os
import textwrap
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
from .ews_server import content, cut, exchange_server, fault, message, refused, send, soap
from .world import MAILBOX, File, Mail

pytestmark = [pytest.mark.integration, pytest.mark.ews]
READS = {"GetFolder", "FindFolder", "FindItem", "GetItem", "GetAttachment"}
CONFIG = MailConfig(max_page_bytes=300_000, max_download_bytes=2_000_000)
PAGES = ("GetFolder", "FindFolder", "FindItem", "GetItem")


@pytest.fixture
def s(exchange) -> Iterator[Session]:
    with inline_session(modules=(toft_mail.MODULE,), mail=CONFIG) as session:
        ok(session.dispatch("storage.create", scope="raw", classification="internal"))
        exchange.add_profile(session, "ann")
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
    ],
)
def test_each_failure_says_what_to_do_in_toft_s_words(s, exchange, reply, code, fix):
    exchange.on("GetFolder", reply)
    error = failed(probe(s), code)
    assert fix in error.hint, error.hint
    assert "said-by-exchange" not in error.message + error.hint


def test_a_server_that_goes_quiet_is_waited_for_as_long_as_the_profile_says(s, exchange):
    """The one wait of these tests: how long a socket waits is the operating system's to tell."""
    exchange.add_profile(s, "hasty", connector={"timeout_s": 0.2})
    exchange.on("GetFolder", send(b"x", content_length="9"))
    assert "timeout_s" in failed(probe(s, "hasty"), "HTTP_TIMEOUT").hint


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


@pytest.mark.parametrize("share", [0, 0.3, 0.5, 0.75, 0.999])
@pytest.mark.parametrize("operation", [*PAGES, "GetAttachment"])
def test_an_answer_that_breaks_off_is_no_answer(s, exchange, operation, share):
    """exchangelib reads what it can of one: a list cut short was a short list, and a success."""
    exchange.world.add(*(Mail(f"{n}", [File("a.csv", b"id\n1\n" * 99)]) for n in range(10)))
    exchange.world.folder("Inbox", "Bills")
    folder = "Inbox/Bills" if operation == "FindFolder" else "Inbox"
    whole = given(s, exchange, operation, folder)
    exchange.on(operation, cut(whole, share))
    res = download(s, folder=folder, to_dir="again")
    assert res.status is Status.FAILED
    assert {e.code for e in res.errors} == {"ANSWER_UNREADABLE"}


def given(s, exchange, operation: str, folder: str = "Inbox") -> bytes:
    """What the server itself answers `operation` with, in a download."""
    download(s, folder=folder)
    return next(body for asked, body in exchange.gave if asked == operation)


@pytest.mark.parametrize(
    "file",
    [
        "aWQKMQo", "aWQKMQo==", "aWQK=MQo", "aWQK*MQo=", "aWQ=KMQo", "aWQKMQo=aWQKMQo=",
        "aWQKMQo=\u00e9", "aWQK<t:x/>MQo=", "aWQKMQo=</t:Content><t:Content>aWQK",
    ],
)  # fmt: skip
def test_a_file_that_is_no_base64_to_its_end_fails_alone(s, exchange, file):
    exchange.world.add(Mail("m", [File("a.csv", b"id\n1\n"), File("b.csv", b"good")]))
    whole = content(b"id\n1\n")
    assert "aWQKMQo=" in whole
    exchange.on("GetAttachment", send(soap(whole.replace("aWQKMQo=", file))), None)
    res = download(s)
    assert [e.code for e in res.errors] == ["ANSWER_UNREADABLE"]
    assert [f["source"] for f in res.report["files"]] == ["b.csv (m)"]


def test_base64_in_lines_is_the_same_file(s, exchange):
    exchange.world.add(Mail("m", [File("a.csv", b"id\n1\n")]))
    lines = content(b"id\n1\n").replace("aWQKMQo=", "\r\naWQK\r\n MQ\n\to=\r\n")
    exchange.on("GetAttachment", send(soap(lines)))
    (row,) = ok(download(s)).report["files"]
    assert row["size"] == 5


def test_a_character_no_xml_can_hold_costs_only_itself(s, exchange):
    """Exchange sends such a one of a subject by its number."""
    exchange.world.add(Mail("a SUBJECT b", [File("a.csv")]))
    body = given(s, exchange, "GetItem")
    said = body.replace(b"SUBJECT", b"&#x1F;|&#x1F4E7;|&#38;lt;|&#60;b&#62;|\x07|&#xFFFF;")
    exchange.on("GetItem", send(said))
    (row,) = ok(s.dispatch("mail.list", profile="ann")).report["messages"]
    assert row["subject"] == "a ?|\U0001f4e7|&lt;|<b>|?|? b"


def _page(offset: int, *, last: str = "false", total: str = "9", items: str = "<t:Items/>") -> str:
    return message(
        "FindItem",
        f'<m:RootFolder TotalItemsInView="{total}" IndexedPagingOffset="{offset}" '
        f'IncludesLastItemInRange="{last}">{items}</m:RootFolder>',
    )


def test_the_same_page_again_is_asked_for_once(s, exchange):
    exchange.on("FindItem", send(soap(_page(1))))
    failed(s.dispatch("mail.list", profile="ann"), "PAGE_LOOP")
    assert exchange.asked.count("FindItem") == 2


def test_pages_without_end_stop_in_time(s, exchange):
    def slow(handler) -> None:
        exchange.now += 200
        send(soap(_page(exchange.asked.count("FindItem"))))(handler)

    exchange.on("FindItem", slow)
    error = failed(s.dispatch("mail.list", profile="ann"), "LIST_TOO_LONG")
    assert "max_list_s" in error.hint and exchange.asked.count("FindItem") == 4  # 600 seconds


@pytest.mark.parametrize(
    "page",
    [
        _page(0), _page(-1), _page(3, last="maybe"), _page(3, items=""),
        _page(3, last="true", items=""), _page(3).replace(' IndexedPagingOffset="3"', ""),
        _page(3).replace(' IncludesLastItemInRange="false"', ""),
    ],
)  # fmt: skip
def test_a_page_that_contradicts_itself_is_never_the_last(s, exchange, page):
    """exchangelib guesses, and may then take the list to end there."""
    exchange.on("FindItem", send(soap(page)))
    res = s.dispatch("mail.list", profile="ann")
    assert [e.code for e in res.errors] in (["ANSWER_UNREADABLE"], ["PAGE_LOOP"])


def test_no_message_is_dropped_because_it_does_not_say_when_it_came(s, exchange):
    exchange.world.add(Mail("one", [File("a.csv")]), Mail("two", [File("a.csv")]))
    body = given(s, exchange, "FindItem")
    when = b"<t:DateTimeReceived>2026-12-04T09:15:00Z</t:DateTimeReceived>"
    exchange.on("FindItem", send(body.replace(when, b"", 1)))
    failed(s.dispatch("mail.list", profile="ann"), "ANSWER_UNREADABLE")
    # a contact kept in the folder is none
    contact = b'<t:Contact><t:ItemId Id="AAMk"/><t:Subject>Bob</t:Subject></t:Contact>'
    exchange.on("FindItem", send(body.replace(b"<t:Items>", b"<t:Items>" + contact)))
    assert ok(s.dispatch("mail.list", profile="ann")).report["shown"] == 2


def _drip(exchange, seconds: int):
    """An answer with no end in sight, a space at a time, each after `seconds`."""

    def drip(handler) -> None:
        handler.send_response(200)
        handler.send_header("Content-Length", "100000")
        handler.end_headers()
        with contextlib.suppress(OSError):  # toft hangs up
            for _ in range(100):
                exchange.now += seconds
                handler.wfile.write(b" ")

    return drip


def test_a_page_that_drips_stops_in_time(s, exchange):
    exchange.on("FindItem", _drip(exchange, 20))
    failed(s.dispatch("mail.list", profile="ann"), "LIST_TOO_LONG")


def test_an_attachment_that_drips_is_given_up_and_the_next_one_comes(s, exchange):
    exchange.world.add(Mail("m", [File("a.csv"), File("b.csv")]))
    exchange.on("GetAttachment", _drip(exchange, 200), None)
    res = download(s)
    assert [e.code for e in res.errors] == ["FILE_TOO_SLOW"]
    assert "max_file_s" in res.errors[0].hint and len(res.report["files"]) == 1


def test_entities_and_nested_elements_cost_nothing(s, exchange):
    bomb = "".join(f'<!ENTITY a{n} "{f"&a{n - 1};" * 10}">' for n in range(1, 12))
    document = f'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a0 "aaaaaaaaaa">{bomb}]><x>&a11;</x>'
    for answer in (document.encode(), b"<a>" * 90_000):
        exchange.on("GetFolder", send(answer))
        failed(probe(s), "ANSWER_UNREADABLE")


@pytest.mark.parametrize("one", ['a{0}="1"', 'xmlns:a{0}="u{0}"'])
def test_an_element_with_attributes_without_end_never_reaches_exchangelib(one):
    """Its parser compares each with all the others: 40,000 take it half a minute, and a page may
    hold 600,000. Exchange's own elements have a few."""
    from toft_mail.types.ews.answers import file_in, well_formed

    def page(count: int) -> bytes:
        return f"<x {' '.join(one.format(n) for n in range(count))}/>".encode()

    assert well_formed(page(50)) == page(50)
    assert well_formed(b"<x>" + page(50) * 3 + b"</x>")  # each for itself
    for read in (well_formed, lambda page: list(file_in([page]))):
        with pytest.raises(ValueError, match="too many attributes"):
            read(page(1_000))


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


# -- what a search does not give -------------------------------------------------------------------


def test_a_page_of_messages_costs_two_requests_and_none_a_message(s, exchange):
    exchange.world.add(*(Mail(f"{n}", [File("a.csv")]) for n in range(250)))
    assert len(download(s, if_exists="skip", query="9").report["files"]) == 43
    asked = exchange.asked
    assert asked.count("FindItem") == asked.count("GetItem") == 3


def test_a_page_too_large_with_its_attachments_comes_without(s, exchange):
    exchange.world.add(*(Mail(f"{n}", [File("x" * 999)] * 9) for n in range(40)))
    rows = ok(s.dispatch("mail.list", profile="ann")).report["messages"]
    assert [len(r["attachments"]) for r in rows] == [9] * 40
    assert rows[0]["sender"] == "Ann Example <ann@example.com>"
    assert exchange.asked.count("GetItem") == 2 + 40


def test_a_message_the_server_can_t_give_is_said_and_the_others_come(s, exchange):
    exchange.world.add(
        Mail("bill 1", [File("a.csv")]),
        Mail("bill 2", [File("b.csv")], trouble="ErrorItemCorrupt"),
    )
    res = ok(s.dispatch("mail.list", profile="ann"))
    assert {m["subject"]: m["attachments"] for m in res.report["messages"]} == {
        "bill 1": ["a.csv"], "bill 2": ["(not known)"],
    }  # fmt: skip
    assert "ErrorItemCorrupt" in res.warnings[0].message
    res = download(s, query="bill")
    assert [e.code for e in res.errors] == ["EXCHANGE_ERROR"] and not res.warnings
    assert [f["source"] for f in res.report["files"]] == ["a.csv (bill 1)"]
    # its sender's address is not known, so whether the query matches it is not either
    res = ok(download(s, query="from:example.com", to_dir="again"))
    (warning,) = res.warnings
    broken = next(m["message"] for m in ok(s.dispatch("mail.list", profile="ann")).report[
        "messages"] if m["subject"] == "bill 2")  # fmt: skip
    assert warning.code == "MESSAGES_NOT_KNOWN" and broken in warning.message
    exchange.world.folders[("Inbox",)].pop(0)
    error = failed(download(s, query="from:example.com"), "NOTHING_MATCHES")
    assert broken in error.hint


def test_a_server_too_busy_for_one_message_is_asked_no_more(s, exchange):
    exchange.world.add(Mail("m", [File("a.csv")], trouble="ErrorServerBusy"), Mail("n"))
    failed(s.dispatch("mail.list", profile="ann"), "RATE_LIMITED")
    assert exchange.asked.count("GetItem") == 1


def test_an_address_that_is_exchange_s_own_name_of_someone_is_left_out(s, exchange):
    exchange.world.add(Mail("m", [File("a.csv")], sender=("Bob", "/O=ACME/CN=RECIPIENTS/CN=BOB")))
    body = given(s, exchange, "GetItem").replace(b">SMTP<", b">EX<")
    exchange.on("GetItem", send(body))
    (row,) = ok(s.dispatch("mail.list", profile="ann")).report["messages"]
    assert row["sender"] == "Bob"


# -- exchangelib as another version of it may be built --------------------------------------------


@pytest.fixture
def driver(monkeypatch) -> Iterator[pytest.MonkeyPatch]:
    """To change exchangelib with; what the engine made of it before is made anew."""
    from toft_mail.types.ews import guarded

    monkeypatch.setenv("REQUESTS_CA_BUNDLE", os.environ["SSL_CERT_FILE"])  # it would get through
    guarded.services.cache_clear()
    yield monkeypatch
    monkeypatch.undo()
    guarded.services.cache_clear()


def rename_the_hook(driver, *, gone: bool) -> None:
    """The method that makes a connection has another name, and nobody calls the old one."""
    from exchangelib import protocol

    theirs = protocol.BaseProtocol
    source = textwrap.dedent(inspect.getsource(theirs.create_session))
    names = dict(vars(protocol))
    exec(source.replace("self.raw_session(", "self.new_session("), names)
    driver.setattr(theirs, "create_session", names["create_session"])
    driver.setattr(theirs, "new_session", theirs.__dict__["raw_session"], raising=False)
    if gone:
        driver.delattr(theirs, "raw_session")


@pytest.mark.parametrize("gone", [False, True])
def test_a_connection_the_guard_does_not_hold_is_never_used(s, exchange, driver, gone):
    rename_the_hook(driver, gone=gone)
    error = failed(probe(s), "DRIVER_NOT_SUPPORTED")
    assert exchange.asked == [] and exchange.logins == 0
    assert "exchangelib 5.6.1" in error.message and "exchangelib==5.6.1" in error.hint


def test_an_answer_to_a_request_the_guard_never_saw_is_taken_for_none(s, exchange, driver):
    from exchangelib.protocol import BaseProtocol
    from requests.adapters import HTTPAdapter

    exchange.world.add(Mail("m", [File("a.csv")]))
    theirs, given = BaseProtocol.get_session, []

    def get_session(self):
        session = theirs(self)
        if given:  # the first was looked at, and the next is made another way
            session.adapters.clear()
            session.mount("https://", HTTPAdapter())
        given.append(session)
        return session

    driver.setattr(BaseProtocol, "get_session", get_session)
    failed(s.dispatch("mail.list", profile="ann"), "DRIVER_NOT_SUPPORTED")
    assert exchange.asked == ["GetFolder"], "the first answer ended it"


@pytest.mark.parametrize("name", ["_elems_to_objs", "_get_paging_values"])
def test_what_the_guard_replaces_must_be_there(s, exchange, driver, name):
    from exchangelib.services import common

    for service in (common.EWSService, common.EWSPagingService):
        if name in vars(service):
            driver.delattr(service, name)
    failed(probe(s), "DRIVER_NOT_SUPPORTED")
    assert exchange.asked == []


def test_a_service_called_otherwise_names_the_driver_not_the_server(s, exchange, driver):
    from exchangelib.services import FindItem

    theirs = FindItem.call
    driver.setattr(FindItem, "call", lambda self, folders, page: theirs(self, folders))
    error = failed(s.dispatch("mail.list", profile="ann"), "DRIVER_NOT_SUPPORTED")
    assert "exchangelib 5.6.1" in error.message and "toft vault show" not in error.hint
    assert exchange.asked == ["GetFolder"]


def test_what_the_driver_no_longer_has_names_the_driver(s, exchange, driver):
    import exchangelib.properties

    driver.delattr(exchangelib.properties, "DistinguishedFolderId")
    failed(probe(s), "DRIVER_NOT_SUPPORTED")


def test_the_version_a_hint_names_is_the_one_these_tests_ran_with():
    from importlib import metadata

    from toft_mail.errors import EXCHANGELIB

    assert metadata.version("exchangelib") == EXCHANGELIB


# -- what is left behind, and the way there --------------------------------------------------------


def test_the_password_is_gone_from_memory_once_the_call_is_done(s, exchange):
    """exchangelib keeps each connection it makes, with its login, for the process's life."""
    from exchangelib import Credentials

    ok(probe(s))
    gc.collect()
    assert [c for c in gc.get_objects() if isinstance(c, Credentials)] == []


def test_a_server_on_this_computer_is_reached_without_a_proxy(s, exchange, monkeypatch):
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    ok(probe(s))
