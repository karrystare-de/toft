"""`mail.download`: which attachments come, what they are called, and what is left out (criteria
4, 5, 7 and 8)."""

from __future__ import annotations

import hashlib

import pytest

import toft_mail
from toft.contracts import ExecutionResult, Status
from toft.core.tenant import toft_home
from toft.dispatch.http import Failure
from toft.testing import FakeAnswer, failed, http_answer, http_broken, inline_session, ok, plan_of
from toft_mail.configs import MailConfig

from .conftest import add_owa
from .graph_server import GRAPH, TOKEN, TOKEN_PATH, refused
from .world import File, Mail


def download(s, **params) -> ExecutionResult:
    return s.dispatch("mail.download", profile="ann", to_scope="raw", **params)


def names(res: ExecutionResult) -> list[str]:
    return [f["to_name"] for f in res.report.get("files", [])]


def codes(res: ExecutionResult) -> list[str]:
    return [e.code for e in res.errors]


def held(name: str, folder: str = "") -> bytes:
    return (toft_home() / "tenants" / "t" / "files" / "raw" / folder / name).read_bytes()


def label(s, subject: str) -> str:
    """The label `mail.list` gives the message with this subject."""
    rows = ok(s.dispatch("mail.list", profile="ann")).report["messages"]
    return next(r["message"] for r in rows if r["subject"] == subject)


def test_an_attachment_comes_whole_with_its_message_in_its_name(s, server, ann, raw):
    data = bytes(range(256)) * 1000
    server.world.add(Mail("Your invoice", [File("invoice.pdf", data)]), Mail("no files"))
    res = ok(download(s, to_dir="in"))
    (row,) = res.report["files"]
    name = f"invoice_{label(s, 'Your invoice')}.pdf"
    assert row == {
        "source": "invoice.pdf (Your invoice)", "to_scope": "raw", "to_dir": "in",
        "to_name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
        "action": "written",
    }  # fmt: skip
    assert held(name, "in") == data
    assert (res.report["messages"], res.report["matched"], res.report["bytes"]) == (1, 1, 256_000)


# -- two messages with one name --------------------------------------------------------------------


def test_two_messages_with_an_invoice_pdf_are_two_files(s, server, ann, raw):
    server.world.add(Mail("May", [File("invoice.pdf", b"may")], received="2026-05-02T08:00:00Z"))
    first = names(ok(download(s)))
    server.world.add(Mail("June", [File("invoice.pdf", b"june")], received="2026-06-02T08:00:00Z"))
    asked = len(server.asked)
    res = ok(download(s, if_exists="skip"))
    assert {f["to_name"]: f["action"] for f in res.report["files"]} == {
        first[0]: "skipped",
        f"invoice_{label(s, 'June')}.pdf": "written",
    }
    assert held(f"invoice_{label(s, 'June')}.pdf") == b"june" and held(first[0]) == b"may"
    assert len([a for a in server.asked[asked:] if a.endswith("$value")]) == 1, "only the new one"
    # and the same with a call that finds the second alone
    server.world.add(Mail("July", [File("invoice.pdf", b"july")], received="2026-07-02T08:00:00Z"))
    assert names(ok(download(s, since="2026-07-01", if_exists="skip"))) == [
        f"invoice_{label(s, 'July')}.pdf"
    ]


def test_two_of_one_name_in_a_message_are_told_apart_by_their_place(s, server, ann, raw):
    files = [File("a.csv", b"1"), File("b.csv"), File("A.CSV", b"2"), File("x/a.csv", b"3")]
    server.world.add(Mail("m", files))
    m = label(s, "m")
    assert sorted(names(ok(download(s)))) == sorted(
        [f"a_{m}.csv", f"b_{m}.csv", f"A_{m}-2.CSV", f"a_{m}-3.csv"]
    )
    assert (held(f"a_{m}.csv"), held(f"A_{m}-2.CSV"), held(f"a_{m}-3.csv")) == (b"1", b"2", b"3")
    # a call that leaves the first out calls the others the same
    assert names(ok(download(s, attachment="x/a.csv", to_dir="one"))) == [f"a_{m}-3.csv"]


def test_a_message_keeps_its_label_in_another_folder(s, server, ann, raw):
    server.world.add(Mail("m", [File("a.csv")]))
    first = names(ok(download(s)))
    server.world.folder("Inbox", "Done").extend(server.world.folder("Inbox"))
    server.world.folder("Inbox").clear()
    res = ok(download(s, folder="Inbox/Done", if_exists="skip"))
    assert names(res) == first and res.report["files"][0]["action"] == "skipped"


def test_a_file_already_there_is_refused_before_the_first_is_read(s, server, ann, raw):
    server.world.add(Mail("m", [File("a.csv"), File("b.csv")]))
    ok(download(s, attachment="b.csv"))
    asked = len(server.asked)
    error = failed(download(s), "FILE_EXISTS")
    assert "--if-exists skip" in error.hint
    assert not [a for a in server.asked[asked:] if a.endswith("$value")]
    assert ok(download(s, if_exists="overwrite")).report["matched"] == 2


def test_a_to_name_of_the_call_s_own(s, server, ann, raw):
    server.world.add(Mail("m", [File("a.csv")]))
    assert names(ok(download(s, to_name="{date}_{name}")))[0].endswith(f"_a_{label(s, 'm')}.csv")
    assert names(ok(download(s, to_name="orders.csv"))) == ["orders.csv"]
    # known while planning: nothing is asked of the server
    server.sent.clear()
    failed(download(s, to_name="orders.csv"), "FILE_EXISTS")
    assert server.sent == []


# -- which ones ------------------------------------------------------------------------------------


@pytest.fixture
def mails(server, ann) -> None:
    server.world.add(
        Mail("Orders 1", [File("orders_1.CSV"), File("notes.txt")],
             received="2026-12-01T08:00:00Z", sender=("Acme", "a@acme.test")),
        Mail("Orders 2", [File("orders_2.csv")], received="2026-12-02T08:00:00Z"),
        Mail("Chat", received="2026-12-03T08:00:00Z"),
    )  # fmt: skip


@pytest.mark.parametrize(
    ("params", "sources"),
    [
        ({}, ["orders_2.csv", "orders_1.CSV", "notes.txt"]),
        ({"attachment": "*.csv"}, ["orders_2.csv", "orders_1.CSV"]),
        ({"attachment": "NOTES.txt"}, ["notes.txt"]),
        ({"query": "from:acme"}, ["orders_1.CSV", "notes.txt"]),
        ({"since": "2026-12-02T00:00:00Z"}, ["orders_2.csv"]),
        ({"query": "orders", "attachment": "orders_?.csv", "since": "2026-12-01T12:00:00Z"},
         ["orders_2.csv"]),
    ],
)  # fmt: skip
def test_a_call_says_which_messages_and_which_attachments(s, mails, raw, params, sources):
    res = ok(download(s, **params))
    assert [f["source"].partition(" (")[0] for f in res.report["files"]] == sources


def test_messages_are_named_as_the_list_names_them(s, server, mails, raw):
    one, two = label(s, "Orders 1"), label(s, "Orders 2")
    res = ok(download(s, messages=(one, two), attachment="*.csv"))
    assert res.report["messages"] == 2 and len(names(res)) == 2
    filters = [dict(server.query(n)).get("$filter", "") for n in range(len(server.sent))]
    assert any("ge 2026-12-01T00:00:00Z and receivedDateTime lt 2026-12-02T00:00" in f
               for f in filters), "only the day it came is looked through"  # fmt: skip
    error = failed(download(s, messages=(one, "20261202-00000000"), to_dir="x"),
                   "MESSAGE_NOT_FOUND")  # fmt: skip
    assert "20261202-00000000" in error.message and one not in error.message
    assert "--folder" in error.hint
    # one with no attachments is there, and has none
    error = failed(download(s, messages=(label(s, "Chat"),)), "NOTHING_MATCHES")
    assert "none of 1 message(s) has a file attached" in error.message


@pytest.mark.parametrize(
    ("params", "said"),
    [
        ({"messages": ("invoice",)}, "`messages` 1"),
        ({"messages": ("20261204-3fa9c1d2", "20260231-3fa9c1d2")}, "`messages` 2"),
        ({"messages": ("20261204-3FA9C1D2",)}, "`messages` 1"),
        ({"messages": ("99991231-3fa9c1d2",)}, "`messages` 1"),
        ({"messages": ("20261204-3fa9c1d2",), "query": "x"}, "`messages`"),
        ({"messages": ("20261204-3fa9c1d2",), "since": "7d"}, "`messages`"),
        ({"messages": ("20261204-3fa9c1d2",) * 1001}, "1_000"),
        ({"attachment": " "}, "`attachment`"),
        ({"attachment": "x" * 256}, "`attachment`"),
    ],
)
def test_what_no_message_can_match_is_refused_before_a_job_starts(
    s, server, ann, raw, params, said
):
    error = failed(download(s, **params), "INVALID_PARAMS")
    assert said in error.message and server.sent == []


@pytest.mark.parametrize(
    ("params", "said", "fixes"),
    [
        ({"query": "zebra"}, "no message in `Inbox` that the query matches",
         ["3 message(s) were looked through"]),
        ({"query": "chat"}, "none of 1 message(s) has a file attached", ["toft mail list ann"]),
        ({"folder": "Drafts"}, "no message in `Drafts`", ["--folder"]),
        ({"attachment": "order_1.csv"},
         "none of 3 message(s) has an attachment that is or matches `order_1.csv`",
         ["Did you mean `orders_1.CSV`?", "They hold orders_2.csv, orders_1.CSV, notes.txt.",
          "toft mail list ann"]),
    ],
)  # fmt: skip
def test_a_call_that_finds_nothing_says_what_to_try(s, mails, raw, params, said, fixes):
    error = failed(download(s, **params), "NOTHING_MATCHES")
    assert said in error.message and all(fix in error.hint for fix in fixes), error.hint


# -- what is no file -------------------------------------------------------------------------------


def test_a_message_a_link_and_a_picture_are_said_and_never_read(s, server, ann, raw):
    files = [
        File("a.csv"),
        File("The offer", kind="item"),
        File("plan.xlsx", kind="reference"),
        File("odd", kind="hologram"),
        File("logo.png", inline=True, type="image/png"),
        File("scan.pdf", inline=True, type="application/pdf"),  # as Apple's Mail sends a file
    ]
    server.world.add(Mail("m", files))
    res = ok(download(s))
    assert [f["source"] for f in res.report["files"]] == ["a.csv (m)", "scan.pdf (m)"]
    others, pictures = res.warnings
    assert others.code == "ATTACHMENTS_LEFT_OUT" and "3 attachment(s)" in others.message
    assert "The offer (m) is a message" in others.message
    assert "plan.xlsx (m) is a link to a file elsewhere" in others.message
    assert "odd (m) is of a kind toft does not know" in others.message
    assert pictures.code == "PICTURES_LEFT_OUT" and "--attachment '*'" in pictures.hint
    assert len([a for a in server.asked if a.endswith("$value")]) == 2
    res = ok(download(s, attachment="*", to_dir="all"))
    assert len(names(res)) == 3 and [w.code for w in res.warnings] == ["ATTACHMENTS_LEFT_OUT"]
    error = failed(download(s, attachment="plan.xlsx", to_dir="b"), "NOTHING_MATCHES")
    assert "Not files: plan.xlsx (m) is a link" in error.hint


# -- names from outside --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "stem"),
    [
        ("../../etc/passwd", "passwd_{}"), ("C:\\temp\\a.csv", "a_{}.csv"),
        ('a<b>:"|?*.csv', "a_b______" + "_{}.csv"), ("a\x00\r\n.csv", "a____{}.csv"),
        ("trailing. . ", "trailing_{}"), ("đơn.csv", "đơn_{}.csv"),
    ],
)  # fmt: skip
def test_an_attachment_s_name_is_only_a_name(s, server, ann, raw, name, stem):
    server.world.add(Mail("m", [File(name, b"x")]))
    assert names(ok(download(s, to_dir="d"))) == [stem.format(label(s, "m"))]


def test_a_name_no_file_can_have_fails_alone(s, server, ann, raw):
    bad = ["", None, "CON", "nul.txt", "x" * 256, "..", "/"]
    server.world.add(Mail("m", [*(File(n) for n in bad), File("ok.csv")]))
    res = download(s)
    assert res.status is Status.PARTIAL and codes(res) == ["INVALID_NAME"] * len(bad)
    assert "CON (m)" in res.errors[2].message and "to_name=" not in res.errors[2].hint
    assert len(names(res)) == 1
    alone = download(s, attachment="CON", to_name="c.txt", to_dir="b")
    assert names(ok(alone)) == ["c.txt"], "the call names it itself"


# -- one bad attachment, and the server -----------------------------------------------------------


def _bytes_of(server, mail: Mail, at: int) -> str:
    from .world import an_id

    key = an_id("file", str(mail.number), str(at)).replace("=", "%3D")
    return server.path("messages", mail.id.replace("=", "%3D"), "attachments", key, "$value")


def test_one_that_can_t_be_read_does_not_stop_the_others(s, server, ann, raw):
    mail = Mail("m", [File("a.csv"), File("b.csv"), File("c.csv")])
    server.world.add(mail)
    server.on(_bytes_of(server, mail, 1), http_answer({}, 404))
    res = download(s)
    assert res.status is Status.PARTIAL and codes(res) == ["MAIL_NOT_FOUND"]
    assert "`b.csv`" in res.errors[0].message and len(names(res)) == 2


def test_a_message_gone_meanwhile_fails_alone(s, server, ann, raw):
    gone, there = Mail("gone", [File("a.csv")]), Mail("there", [File("b.csv")])
    server.world.add(gone, there)
    server.brings = "an error"  # so each message is asked for its attachments
    path = server.path("messages", gone.id.replace("=", "%3D"), "attachments")
    server.on(path, http_answer({}, 404))
    res = download(s)
    assert res.status is Status.PARTIAL and codes(res) == ["MAIL_NOT_FOUND"]
    assert label(s, "gone") in res.errors[0].message
    assert [f["source"] for f in res.report["files"]] == ["b.csv (there)"]


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (http_answer({}, 403), "ACCESS_DENIED"), (http_broken(), "HTTP_UNREACHABLE"),
        (http_answer({}, 429), "RATE_LIMITED"),
    ],
)  # fmt: skip
def test_after_the_server_refuses_no_more_is_asked_of_it(s, server, raw, reply, code):
    add_owa(s, "ann", connector={"retries": 0})
    mail = Mail("m", [File(f"{n}.csv") for n in range(4)])
    server.world.add(mail)
    server.on(_bytes_of(server, mail, 1), reply)
    res = download(s)
    assert res.status is Status.PARTIAL and codes(res) == [code]
    assert "1 file(s) came and 3 did not" in res.errors[0].hint and len(names(res)) == 1


@pytest.mark.parametrize(
    ("login", "answers", "code"),
    [
        ("oauth_client", (http_broken(Failure.TLS, "SSLError"),), "TLS_FAILED"),
        ("oauth_client", (http_broken(Failure.TIMEOUT, "TimeoutError"),), "HTTP_TIMEOUT"),
        ("oauth_device", (http_answer({}, 401),), "SIGN_IN_EXPIRED"),
    ],
)
def test_after_the_way_there_is_gone_no_more_is_asked_for(s, server, raw, login, answers, code):
    add_owa(s, "ann", login=login, connector={"retries": 0})
    mail = Mail("m", [File(f"{n}.csv") for n in range(4)])
    server.world.add(mail)

    def ends(request):
        server.on(TOKEN_PATH, refused("invalid_grant"))  # the sign-in is over meanwhile
        (answer,) = answers
        return answer

    server.on(_bytes_of(server, mail, 1), ends)
    res = download(s)
    assert codes(res) == [code] and "1 file(s) came and 3 did not" in res.errors[0].hint
    assert len([a for a in server.asked if a.endswith("$value")]) == 2


def test_a_sign_in_that_runs_out_halfway_is_renewed_or_ends_the_call(s, server, ann, raw):
    """A token lasts an hour, and a large download longer."""
    mail = Mail("m", [File(f"{n}.csv") for n in range(4)])
    server.world.add(mail)
    server.on(_bytes_of(server, mail, 1), http_answer({}, 401), http_answer(b"id"))
    assert len(ok(download(s)).report["files"]) == 4
    server.on(_bytes_of(server, mail, 1), http_answer({}, 401))
    server.on(TOKEN_PATH, http_answer({"access_token": TOKEN}), refused("invalid_client", 401))
    res = download(s, if_exists="overwrite")
    assert res.status is Status.PARTIAL and codes(res) == ["AUTH_FAILED"]
    assert "3 did not" in res.errors[0].hint and "--secret -" in res.errors[0].hint


def test_a_try_that_breaks_off_leaves_nothing_of_itself(s, server, ann, raw):
    from toft.dispatch.http import Failure

    mail = Mail("m", [File("a.csv", b"whole")])
    server.world.add(mail)
    server.on(
        _bytes_of(server, mail, 0),
        FakeAnswer(200, {}, (b"half of something longer", http_broken(Failure.BROKEN))),
        FakeAnswer(200, {"Content-Length": "9"}, (b"whole",)),
        http_answer(b"whole"),
    )
    assert held(names(ok(download(s)))[0]) == b"whole" and server.pauses == [1.0, 2.0]


def test_an_attachment_that_drips_is_given_up_and_the_next_one_comes(s, server, ann, raw):
    mail = Mail("m", [File("a.csv"), File("b.csv")])
    server.world.add(mail)

    def drip():
        for _ in range(1000):
            server.now += 100
            yield b"x"

    server.on(_bytes_of(server, mail, 0), FakeAnswer(200, {}, drip()))
    res = download(s)
    assert codes(res) == ["FILE_TOO_SLOW"] and "max_file_s" in res.errors[0].hint
    assert len(names(res)) == 1 and server.now < 4_000


def test_an_attachment_whose_end_nothing_says_is_not_taken_for_whole(s, server, ann, raw):
    """No length and no chunks: a connection that broke would look the same."""
    mail = Mail("m", [File("a.csv"), File("b.csv")])
    server.world.add(mail)
    server.on(_bytes_of(server, mail, 0), FakeAnswer(200, {}, (b"id\n1",)))
    chunked = FakeAnswer(200, {"Transfer-Encoding": "chunked"}, (b"id\n", b"1\n"))
    server.on(_bytes_of(server, mail, 1), chunked)
    res = download(s)
    assert codes(res) == ["RESPONSE_INCOMPLETE"] and "`a.csv`" in res.errors[0].message
    assert held(names(res)[0]) == b"id\n1\n"


def test_an_attachment_s_redirect_elsewhere_is_not_followed(s, server, ann, raw):
    mail = Mail("m", [File("a.csv")])
    server.world.add(mail)
    server.on(_bytes_of(server, mail, 0), http_answer(b"", 302, location="https://evil.test/a"))
    failed(download(s), "OFF_SITE_URL")
    assert "https://evil.test" not in server.hosts


def test_the_limits_hold_while_the_bytes_come(server):
    config = MailConfig(max_files=3, max_download_bytes=1_000)
    with inline_session(modules=(toft_mail.MODULE,), mail=config) as s:
        s.dispatch("storage.create", scope="raw").raise_for_error()
        add_owa(s, "ann")
        server.world.add(Mail("many", [File(f"{n}", b"") for n in range(4)]))
        assert "4 files" in failed(download(s, query="many"), "TOO_MANY_FILES").message
        server.world.add(Mail("large", [File("a", b"x" * 900), File("b", b"x" * 900)]))
        failed(download(s, query="large"), "TOO_MUCH_DATA")
        assert not [a for a in server.asked if a.endswith("$value")]
        # a server that says less than it sends
        mail = Mail("liar", [File("a", b""), File("b", b"")])
        server.world.add(mail)
        server.on(_bytes_of(server, mail, 0), http_answer(b"x" * 600))
        server.on(_bytes_of(server, mail, 1), http_answer(b"x" * 600))
        res = download(s, query="liar")
        assert codes(res) == ["TOO_MUCH_DATA"] and len(names(res)) == 1
        assert "max_download_bytes" in res.errors[0].hint
        assert server.answers[-1].read_bytes <= 600


def test_a_message_of_thousands_of_attachments_fails_alone(s, server, ann, raw):
    server.world.add(Mail("many", [File("x")] * 1001), Mail("one", [File("a.csv")]))
    res = download(s)
    assert codes(res) == ["TOO_MANY_ATTACHMENTS"] and len(names(res)) == 1


# -- the mailbox is only read ---------------------------------------------------------------------


def test_nothing_but_reading_is_asked_of_the_mailbox(s, server, ann, raw):
    server.world.add(Mail("m", [File("a.csv"), File("b", kind="item")]))
    ok(download(s))
    ok(s.dispatch("mail.fetch_all", profile="ann", attachment="a.csv"))
    ok(s.dispatch("mail.list", profile="ann"))
    ok(s.dispatch("mail.probe", profile="ann"))
    asked = [r for r in server.sent if r.site.origin == GRAPH]
    assert {(r.method, r.body) for r in asked} == {("GET", None)}


# -- a dry run and the plan -----------------------------------------------------------------------


def test_a_dry_run_asks_the_server_nothing_and_needs_no_secret(s, server, ann, raw):
    res = ok(download(s, dry_run=True, since="7d", query="a b"))
    assert res.report["would_write"] == [
        {"source": None, "to_scope": "raw", "to_dir": "", "to_name": None}
    ]
    (warning,) = res.warnings
    assert warning.code == "FILES_NOT_KNOWN"
    assert "toft mail list ann --folder Inbox --since 7d --query" in warning.hint
    assert server.sent == []


def test_a_mailbox_s_level_is_its_files(s, server, raw):
    add_owa(s, "ann")
    server.world.add(Mail("m", [File("a.csv")]))
    ok(s.dispatch("vault.edit", name="ann", classification="confidential"))
    error = failed(download(s), "CLASSIFICATION_BLOCKED")
    assert "ann" in error.message + error.hint and server.sent == []
    assert ok(download(s, allow_classification="confidential"))
    plan = plan_of(s, "mail.download", profile="ann", to_scope="raw",
                   allow_classification="confidential")  # fmt: skip
    assert "mail[owa]" in str(plan)
