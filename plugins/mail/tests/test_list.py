"""`mail.list`: a folder's messages as a report (criterion 3), folders by name and by path, exact
times, and a query toft matches itself. What a server says is text, never markup (criterion 5's
kind), and nothing is marked read (criterion 7)."""

from __future__ import annotations

import re
from dataclasses import fields
from datetime import UTC, datetime

import pytest

from toft.testing import FakeAnswer, failed, http_answer, inline_session, ok
from toft_mail import MODULE
from toft_mail.configs import MailConfig
from toft_mail.params import DownloadParams, MessageParams

from .conftest import add_owa
from .graph_server import GRAPH
from .world import File, Mail


def listed(s, **params) -> list[dict]:
    return ok(s.dispatch("mail.list", profile="ann", **params)).report["messages"]


def subjects(s, **params) -> list[str]:
    return [m["subject"] for m in listed(s, **params)]


def test_a_message_is_listed_with_what_names_it_and_its_attachments(s, server, ann):
    server.world.add(
        Mail("Old", received="2026-12-01T10:00:00Z"),
        Mail(
            "Your invoice",
            [
                File("invoice.pdf"),
                File("logo.png", inline=True, type="image/png"),
                File("The offer", kind="item"),
                File("plan.xlsx", kind="reference"),
            ],
            received="2026-12-04T23:15:00Z",
            sender=("Acme GmbH", "billing@acme.test"),
        ),
    )
    res = ok(s.dispatch("mail.list", profile="ann"))
    new, old = res.report["messages"]
    assert new == {
        "message": new["message"],
        "received": "2026-12-04T23:15:00Z",
        "sender": "Acme GmbH <billing@acme.test>",
        "subject": "Your invoice",
        "attachments": [
            "invoice.pdf",
            "The offer (a message)",
            "plan.xlsx (a link to a file elsewhere)",
            "(1 picture(s) in its text)",
        ],
    }
    assert new["message"].startswith("20261204-") and len(new["message"]) == 17
    assert (old["subject"], old["attachments"]) == ("Old", [])
    assert (res.report["shown"], res.report["folder"]) == (2, "Inbox") and not res.warnings
    assert res.value is None, "a report, not data"
    assert steps(server) == ["inbox", "messages"], "the attachments come along"


def steps(server) -> list[str]:
    return [asked.rpartition("/")[2] for asked in server.asked]


@pytest.mark.parametrize("brings", ["their bytes too", "an error"])
def test_a_graph_that_brings_no_attachments_along_is_asked_for_each_message(
    s, server, ann, raw, brings
):
    """Microsoft documents `$expand` of a message's attachments, not that a list takes it."""
    server.brings = brings
    server.world.add(Mail("one", [File("a.csv")]), Mail("two"), Mail("three", [File("b.csv")]))
    rows = ok(s.dispatch("mail.list", profile="ann")).report["messages"]
    assert [r["attachments"] for r in rows] == [["a.csv"], [], ["b.csv"]]
    assert steps(server) == ["inbox", "messages", "messages", *["attachments"] * 3]
    res = ok(s.dispatch("mail.download", profile="ann", to_scope="raw"))
    assert len(res.report["files"]) == 2


def test_a_page_too_large_with_its_attachments_comes_without(server):
    with inline_session(modules=(MODULE,), mail=MailConfig(max_page_bytes=30_000)) as s:
        add_owa(s, "ann")
        server.page = 5
        server.world.add(*(Mail(f"{n}", [File("x" * 1999)] * 4) for n in range(8)))
        rows = ok(s.dispatch("mail.list", profile="ann")).report["messages"]
        assert len(rows) == 8 and all(len(r["attachments"]) == 4 for r in rows)
        assert steps(server).count("messages") == 3 and steps(server).count("attachments") == 8


@pytest.mark.parametrize(
    "more",
    [
        {"attachments": [], "hasAttachments": True},
        {"attachments@odata.nextLink": f"{GRAPH}/v1.0/users/ann/messages/m/attachments?$skip=1"},
    ],
)
def test_a_message_whose_attachments_may_not_all_have_come_is_asked_itself(s, server, ann, more):
    mail = Mail("m", [File("a.csv"), File("b.csv")])
    server.world.add(mail)
    record = {
        "id": mail.id, "subject": "m", "receivedDateTime": mail.received, "hasAttachments": True,
        "attachments": [{"@odata.type": "#microsoft.graph.fileAttachment", "id": "x", "name": "a"}],
    }  # fmt: skip
    server.on(_messages(server), http_answer({"value": [{**record, **more}]}))
    (row,) = ok(s.dispatch("mail.list", profile="ann")).report["messages"]
    assert row["attachments"] == ["a.csv", "b.csv"]


def test_a_message_with_as_many_attachments_as_a_page_holds_is_asked_itself(s, server, ann):
    """How many of them come along is nowhere said: one with ten may have more."""
    server.world.add(Mail("nine", [File("a")] * 9), Mail("ten", [File("a")] * 10))
    ok(s.dispatch("mail.list", profile="ann"))
    assert steps(server) == ["inbox", "messages", "attachments"]


def test_every_request_only_reads_and_goes_to_the_mailbox_s_own_server(s, server, ann):
    server.world.add(Mail("a", [File("a.csv")]))
    ok(s.dispatch("mail.list", profile="ann"))
    assert {r.method for r in server.sent if r.site.origin == GRAPH} == {"GET"}
    assert [r.method for r in server.sent if r.site.origin != GRAPH] == ["POST"]  # the token's


# -- folders ---------------------------------------------------------------------------------------


@pytest.fixture
def folders(server, ann) -> None:
    world = server.world
    world.call_it("inbox", "Posteingang")
    world.add(Mail("in"), folder=("Posteingang",))
    world.add(Mail("bill"), folder=("Posteingang", "Rechnungen"))
    world.add(Mail("2026"), folder=("Posteingang", "Rechnungen", "A/B 2026"))
    world.add(Mail("top"), folder=("Kunden",))


@pytest.mark.parametrize(
    ("folder", "found"),
    [
        ("Inbox", "in"), ("INBOX", "in"), ("Posteingang", "in"), ("Inbox/Rechnungen", "bill"),
        ("posteingang/rechnungen", "bill"), ("Inbox / Rechnungen", "bill"),
        ("Inbox/Rechnungen/A/B 2026", "2026"), ("kunden", "top"),
    ],
)  # fmt: skip
def test_a_folder_is_named_by_its_name_or_its_path_in_any_language(s, folders, folder, found):
    assert subjects(s, folder=folder) == [found]


def test_a_folder_is_found_past_the_first_page_of_them(s, server, ann):
    server.page = 2
    server.world.add(Mail("far"), folder=("Zulu",))
    assert subjects(s, folder="Zulu") == ["far"]


@pytest.mark.parametrize(
    ("folder", "said", "fix"),
    [
        ("Kunde", "no folder `Kunde` at the mailbox's top", "Did you mean `Kunden`?"),
        ("Rechnungen", "at the mailbox's top", "Did you mean `Inbox/Rechnungen`?"),
        ("Inbox/Rechnung", "`Rechnung` in `Inbox`", "Did you mean `Rechnungen`?"),
        ("Kunden/x", "`x` in `Kunden`", "It holds no folder."),
    ],
)
def test_a_folder_that_is_not_there_says_what_is(s, folders, folder, said, fix):
    error = failed(s.dispatch("mail.list", profile="ann", folder=folder), "FOLDER_NOT_FOUND")
    assert said in error.message and fix in error.hint and "Inbox/Invoices" in error.hint


@pytest.mark.parametrize("folder", ["", "/Inbox", "Inbox/", "Inbox//x", "/".join("a" * 21)])
def test_a_path_no_folder_has_is_refused_before_a_job_starts(s, server, ann, folder):
    error = failed(s.dispatch("mail.list", profile="ann", folder=folder), "INVALID_PARAMS")
    assert "`folder`" in error.message and server.sent == []


# -- since -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("since", "found"),
    [
        ("2026-12-04T09:15:00Z", ["on", "after"]),
        ("2026-12-04T10:15:00+01:00", ["on", "after"]),
        ("2026-12-04T09:15:00.500Z", ["after"]),
        ("2026-12-04T09:15:01Z", ["after"]),
        ("2026-12-04T04:15:00-05:00", ["on", "after"]),
        ("2026-12-04T09:14:59+00:00", ["before", "on", "after"]),
    ],
)
def test_since_is_exact_in_any_zone(s, server, ann, since, found):
    server.world.add(
        Mail("before", received="2026-12-04T09:14:59Z"),
        Mail("on", received="2026-12-04T09:15:00Z"),
        Mail("after", received="2026-12-04T09:15:01Z"),
    )
    assert subjects(s, since=since) == found[::-1]


def test_a_time_with_no_zone_is_local_and_the_report_says_which_it_was(s, server, ann, monkeypatch):
    server.world.add(Mail("a", received="2026-12-04T09:15:00Z"))
    res = ok(s.dispatch("mail.list", profile="ann", since="2026-12-01T00:00:00+02:00"))
    assert res.report["since"] == "2026-11-30T22:00:00Z"
    assert "receivedDateTime ge 2026-11-30T22:00:00Z" in dict(server.query(-1))["$filter"]
    assert ok(s.dispatch("mail.list", profile="ann")).report["since"] is None
    failed(s.dispatch("mail.list", profile="ann", since="yesterday"), "INVALID_PARAMS")


# -- query -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("invoice", ["Invoice March 2026", "RE: invoice"]),
        ("INVOICE acme", ["Invoice March 2026"]),
        ('"march 2026"', ["Invoice March 2026"]),
        ('"2026 march"', []),
        ("subject:acme", []),
        ("from:acme subject:march", ["Invoice March 2026"]),
        ("FROM:billing@acme.test", ["Invoice March 2026"]),
        ("RE: invoice", ["RE: invoice"]),
        ("12:30", ["Lunch 12:30"]),
        ('subject:"lunch 12"', ["Lunch 12:30"]),
        ("it's", []),
    ],
)
def test_a_query_is_words_in_the_subject_or_the_sender(s, server, ann, query, found):
    server.world.add(
        Mail("Lunch 12:30", received="2026-12-01T01:00:00Z"),
        Mail("RE: invoice", received="2026-12-02T01:00:00Z"),
        Mail("Invoice March 2026", received="2026-12-03T01:00:00Z",
             sender=("Acme", "billing@acme.test")),
    )  # fmt: skip
    assert subjects(s, query=query) == found
    assert query not in str(server.sent[-1].target), "the server is asked for no text"


@pytest.mark.parametrize(
    ("query", "fix"),
    [
        ("", "--query"), ("  ", "--query"), ('""', "--query"), ("x" * 1001, "words that matter"),
        ("to:bob", "subject and its sender only"), ("received:today", "--since"),
        ("attachment:x.pdf", "--attachment"),
    ],
)  # fmt: skip
def test_a_query_that_says_nothing_is_refused_before_a_job_starts(s, server, ann, query, fix):
    error = failed(s.dispatch("mail.list", profile="ann", query=query), "INVALID_PARAMS")
    assert "`query`" in error.message and fix in error.hint and server.sent == []


def test_a_query_that_matches_nothing_says_what_to_try(s, server, ann):
    server.world.add(Mail("a"), Mail("b"))
    res = ok(s.dispatch("mail.list", profile="ann", query="zebra", since="2026-01-01"))
    (warning,) = res.warnings
    assert warning.code == "NOTHING_MATCHES" and res.report["messages"] == []
    assert "2 message(s) were looked through" in warning.hint and "fewer words" in warning.hint
    assert "earlier --since" in warning.hint and "--folder" in warning.hint
    (warning,) = ok(s.dispatch("mail.list", profile="ann", folder="Drafts")).warnings
    assert "no message in `Drafts`" in warning.message and "query" not in warning.hint


# -- what a server may send ------------------------------------------------------------------------


def test_only_the_newest_are_shown_and_no_more_is_asked_for(s, server, ann):
    server.page = 60
    for n in range(300):
        server.world.add(Mail(f"{n}", received=f"2026-12-01T{n // 60:02}:{n % 60:02}:00Z"))
    res = ok(s.dispatch("mail.list", profile="ann"))
    assert [m["subject"] for m in res.report["messages"]] == [f"{n}" for n in range(299, 199, -1)]
    assert [w.code for w in res.warnings] == ["LIST_SHORTENED"]
    assert len(server.asked) == 3, "the Inbox, and two pages of the five there are"


def test_a_message_s_text_is_data_and_can_t_move_a_cursor(s, server, ann):
    server.world.add(
        Mail("\x1b[2J<b>bold</b>\r\n\u202etxt", [File("\x1b]0;x\x07.csv")], sender=("\n", "\0")),
        Mail("x" * 5000),
        Mail(None, sender=("", "")),
    )
    rows = {m["subject"][:4]: m for m in listed(s)}
    assert rows["?[2J"]["subject"] == "?[2J<b>bold</b>???txt"
    assert rows["?[2J"]["attachments"] == ["?]0;x?.csv"] and rows["?[2J"]["sender"] == "? <?>"
    assert len(rows["xxxx"]["subject"]) == 200
    assert rows[""]["sender"] == ""


DAY = "2026-12-04T09:00:00Z"


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        ({"value": None}, "ANSWER_UNREADABLE"),
        ({"value": [1]}, "ANSWER_UNREADABLE"),
        ({"value": [{"id": 7}]}, "ANSWER_UNREADABLE"),
        ({"value": [{"id": "../bob", "receivedDateTime": DAY}]}, "ANSWER_UNREADABLE"),
        ({"value": [{"id": "", "receivedDateTime": DAY}]}, "ANSWER_UNREADABLE"),
        ({"value": [{"id": "A", "receivedDateTime": "soon"}]}, "ANSWER_UNREADABLE"),
        ({"value": [{"id": "A"}]}, "ANSWER_UNREADABLE"),
        ([1], "ANSWER_UNREADABLE"),
        (b"<html>", "ANSWER_UNREADABLE"),
        (b"[" * 200_000, "ANSWER_UNREADABLE"),
        ({"value": [], "@odata.nextLink": 5}, "ANSWER_UNREADABLE"),
        ({"value": [], "@odata.nextLink": "https://evil.test/v1.0/x"}, "OFF_SITE_URL"),
        ({"value": [], "@odata.nextLink": "http://graph.microsoft.com/v1.0/x"}, "OFF_SITE_URL"),
        ({"value": [], "@odata.nextLink": "//evil.test/v1.0/x"}, "OFF_SITE_URL"),
        ({"value": [], "@odata.nextLink": "https://graph.microsoft.com@evil.test/"},
         "OFF_SITE_URL"),
    ],
)  # fmt: skip
def test_an_answer_that_is_not_what_was_asked_for_is_refused(s, server, ann, answer, code):
    inbox = server.world.path_of("inbox")
    assert inbox is not None
    server.on(_messages(server), http_answer(answer))
    failed(s.dispatch("mail.list", profile="ann"), code)
    assert server.hosts == {GRAPH, "https://login.microsoftonline.com"}
    assert "evil" not in " ".join(server.targets)


def _messages(server) -> str:
    from .world import an_id

    return server.path("mailFolders", an_id("folder", "Inbox").replace("=", "%3D"), "messages")


def test_a_redirect_elsewhere_takes_no_token_with_it(s, server, ann):
    server.on(_messages(server), http_answer(b"", 302, location="https://evil.test/x"))
    failed(s.dispatch("mail.list", profile="ann"), "OFF_SITE_URL")
    assert "https://evil.test" not in server.hosts


def test_pages_without_end_stop(s, server, ann):
    first = _messages(server)
    link = f"{GRAPH}{first}?$skiptoken=1"
    server.on(first, http_answer({"value": [], "@odata.nextLink": link}))
    error = failed(s.dispatch("mail.list", profile="ann"), "PAGE_LOOP")
    assert "never the last" in error.message and len(server.asked) == 3


def test_a_page_that_drips_ends_with_the_time_a_list_may_take(s, server, ann):
    """One page alone may take longer: 15 minutes, for the shared client."""

    def drip():
        for _ in range(1000):
            server.now += 20
            yield b" "

    server.on(_messages(server), FakeAnswer(200, {}, drip()))
    failed(s.dispatch("mail.list", profile="ann"), "LIST_TOO_LONG")
    assert server.now <= 620 + 20 and server.answers[-1].closed


def test_a_call_looks_at_so_many_messages_for_so_long_and_no_more(server):
    config = MailConfig(max_messages=5, max_list_s=30, max_page_bytes=2_000)
    with inline_session(modules=(MODULE,), mail=config) as s:
        add_owa(s, "ann")
        server.page = 2
        server.world.add(*(Mail(f"{n}") for n in range(6)))
        error = failed(s.dispatch("mail.list", profile="ann", query="zebra"), "TOO_MANY_MESSAGES")
        assert "--since" in error.hint and "max_messages" in error.hint
        slow = server.path("mailFolders", "inbox")
        server.on(slow, http_answer(b"", 503, retry_after="40"),
                  http_answer({"id": "A", "displayName": "Inbox"}))  # fmt: skip
        error = failed(s.dispatch("mail.list", profile="ann"), "LIST_TOO_LONG")
        assert "max_list_s" in error.hint
        server.on(slow, http_answer({"id": "A" * 3000}))
        error = failed(s.dispatch("mail.list", profile="ann"), "RESPONSE_TOO_LARGE")
        assert "max_page_bytes" in error.hint and "--since" in error.hint


@pytest.mark.parametrize(
    ("operation", "params", "says"),
    [
        ("mail.list", {}, "--since 7d"),
        ("mail.list", {"since": "2026-12-01"}, "a later --since"),
        ("mail.download", {"to_scope": "raw"}, "--messages"),
        ("mail.download", {"to_scope": "raw", "messages": ("20261204-3fa9c1d2",)},
         "fewer messages in one call (--messages)"),
        ("mail.probe", {}, "Run it again"),
    ],
)  # fmt: skip
@pytest.mark.parametrize(
    "code",
    ["TOO_MANY_MESSAGES", "LIST_TOO_LONG", "RATE_LIMITED", "PAGE_LOOP", "RESPONSE_TOO_LARGE"],
)
def test_a_hint_names_only_options_the_operation_has(server, operation, params, says, code):
    config = MailConfig(max_messages=3, max_list_s=30, max_page_bytes=5_000)
    with inline_session(modules=(MODULE,), mail=config) as s:
        ok(s.dispatch("storage.create", scope="raw", classification="internal"))
        add_owa(s, "ann", connector={"retries": 1})
        server.world.add(*(Mail(f"{n}") for n in range(4)))
        at = server.path("mailFolders", "inbox")
        page = {"id": "A", "displayName": "Inbox"}
        match code:
            case "LIST_TOO_LONG":
                server.on(at, http_answer(b"", 503, retry_after="40"), http_answer(page))
            case "RATE_LIMITED":
                server.on(at, http_answer(b"", 429))
            case "RESPONSE_TOO_LARGE":
                server.on(at, http_answer({"id": "A" * 6000}))
            case "PAGE_LOOP":
                link = f"{GRAPH}{_messages(server)}?$skiptoken=1"
                server.on(_messages(server), http_answer({"value": [], "@odata.nextLink": link}))
        if operation == "mail.probe":
            if code in ("TOO_MANY_MESSAGES", "PAGE_LOOP"):
                return  # it asks for no messages
            operation, params = "vault.test", {"name": "ann"}
        else:
            params = {"profile": "ann", **params}
        hint = failed(s.dispatch(operation, **params), code).hint
    taken = DownloadParams if operation == "mail.download" else MessageParams
    options = {field.name for field in fields(taken)} if operation != "vault.test" else set()
    assert set(re.findall(r"--([a-z_]+)", hint)) <= options
    assert says in hint or (code == "RATE_LIMITED" and says == "Run it again")


def test_a_mailbox_too_large_is_read_the_way_the_hint_says(server):
    with inline_session(modules=(MODULE,), mail=MailConfig(max_messages=3)) as s:
        add_owa(s, "ann")
        server.world.add(*(Mail(f"{n}") for n in range(4)))
        now = datetime.now(UTC).isoformat()
        server.world.add(Mail("new", received=now))
        hint = failed(s.dispatch("mail.list", profile="ann"), "TOO_MANY_MESSAGES").hint
        (since,) = re.findall(r"--since (\w+)", hint)
        assert subjects(s, since=since) == ["new"]
