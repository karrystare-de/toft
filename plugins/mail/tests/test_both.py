"""What both platforms promise, asked through the same calls: Exchange Online as Microsoft Graph
answers (a fake transport), and an Exchange server of one's own, through exchangelib, NTLM and
TLS. One that says something else than the other would let a fault of its engine through.

The second half needs exchangelib: uv run pytest -m "integration and ews" plugins/mail"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

import toft_mail
from toft.testing import failed, inline_session, ok
from toft_mail.configs import MailConfig

from .conftest import add_owa
from .world import File, Mail, World

REAL = pytest.param("ews", marks=[pytest.mark.integration, pytest.mark.ews])


@pytest.fixture(params=["owa", REAL])
def world(request, server) -> World:
    """The mailbox of profile `ann`, on each platform."""
    if request.param == "owa":
        server.page = 2
        return server.world
    exchange = request.getfixturevalue("exchange")
    exchange.page = 2
    return exchange.world


@pytest.fixture
def s(request, world) -> Iterator:
    config = MailConfig(max_messages=50, max_download_bytes=2_000_000)
    with inline_session(modules=(toft_mail.MODULE,), mail=config) as session:
        if "ews" in request.node.callspec.id:
            request.getfixturevalue("exchange").add_profile(session, "ann")
        else:
            add_owa(session, "ann")
        ok(session.dispatch("storage.create", scope="raw", classification="internal"))
        yield session


def listed(s, **params) -> list[dict]:
    return ok(s.dispatch("mail.list", profile="ann", **params)).report["messages"]


def subjects(s, **params) -> list[str]:
    return [m["subject"] for m in listed(s, **params)]


def download(s, **params):
    return s.dispatch("mail.download", profile="ann", to_scope="raw", **params)


def test_the_profile_is_tested(s, world):
    world.call_it("inbox", "Posteingang")
    assert "Posteingang" in str(ok(s.dispatch("vault.test", name="ann")).report)


def test_messages_come_newest_first_with_who_sent_them_and_what_they_hold(s, world):
    files = [File("a.csv"), File("The offer", kind="item"), File("plan.xlsx", kind="reference"),
             File("logo.png", inline=True, type="image/png"), File("b.csv")]  # fmt: skip
    world.add(
        Mail("first", received="2026-12-01T10:00:00Z", sender=("", "x@y.test")),
        Mail("<b>third</b> & \u00fc", files, received="2026-12-03T10:00:00Z"),
        Mail(None, received="2026-12-02T10:00:00Z", sender=("Zo\u00eb", "")),
    )
    rows = listed(s)
    assert [(r["received"], r["sender"], r["subject"]) for r in rows] == [
        ("2026-12-03T10:00:00Z", "Ann Example <ann@example.com>", "<b>third</b> & \u00fc"),
        ("2026-12-02T10:00:00Z", "Zo\u00eb", ""),
        ("2026-12-01T10:00:00Z", "x@y.test", "first"),
    ]
    assert rows[0]["attachments"] == [
        "a.csv", "The offer (a message)", "plan.xlsx (a link to a file elsewhere)", "b.csv",
        "(1 picture(s) in its text)",
    ]  # fmt: skip


def test_a_sender_is_found_by_their_address(s, world):
    """An Exchange server's list of messages gives a sender's name alone."""
    world.add(Mail("bill", [File("a.csv")], sender=("Billing", "robot@acme.test")), Mail("hello"))
    assert subjects(s, query="from:acme.test") == ["bill"]
    assert [m["sender"] for m in listed(s, query="acme")] == ["Billing <robot@acme.test>"]
    assert ok(download(s, query="from:robot@acme.test")).report["messages"] == 1


def test_a_long_subject_is_read_to_its_end(s, world):
    """An Exchange server's list of messages gives the first 255 characters."""
    world.add(Mail("x" * 260 + " zebra", [File("a.csv")]))
    assert len(ok(download(s, query="zebra")).report["files"]) == 1


INLINE = [
    File("scan.pdf", b"pdf", inline=True, type="application/pdf"),  # as Apple's Mail sends one
    File("scan2.pdf", b"pdf2", inline=True),
    File("logo.png", b"png", inline=True, type="image/png"),
    File("sign.GIF", b"gif", inline=True),  # of no type its sender knew
]


def test_a_message_with_only_what_is_shown_in_its_text_is_looked_into(s, world):
    """Exchange says of such a message that it has no attachments, and a program may send any
    file so."""
    world.add(Mail("m", INLINE), Mail("only a logo", [INLINE[2]]))
    assert [m["attachments"] for m in listed(s)] == [
        ["scan.pdf", "scan2.pdf", "(2 picture(s) in its text)"], ["(1 picture(s) in its text)"],
    ]  # fmt: skip
    res = ok(download(s))
    assert [f["source"] for f in res.report["files"]] == ["scan.pdf (m)", "scan2.pdf (m)"]
    (warning,) = res.warnings
    assert warning.code == "PICTURES_LEFT_OUT" and "3 picture(s)" in warning.message
    # a pattern that names them brings them
    res = ok(download(s, attachment="*.png", to_dir="png"))
    assert len(res.report["files"]) == 2
    assert len(ok(download(s, attachment="*", to_dir="all")).report["files"]) == 5


def test_a_message_that_can_t_be_read_is_listed_with_what_is_known(s, world):
    many = Mail("many", [File("x")] * 1001, received="2026-12-03T10:00:00Z")
    world.add(many, Mail("one", [File("a.csv")]))
    res = ok(s.dispatch("mail.list", profile="ann"))
    assert [(m["subject"], m["attachments"]) for m in res.report["messages"]] == [
        ("one", ["a.csv"]), ("many", ["(not known)"]),
    ]  # fmt: skip
    (warning,) = res.warnings
    assert warning.code == "ATTACHMENTS_NOT_KNOWN" and "more than 1_000" in warning.message
    assert res.report["messages"][1]["message"] in warning.message


def test_a_message_gone_while_the_messages_are_read_costs_only_itself(s, world):
    here, gone = Mail("here", [File("a.csv")]), Mail("gone", [File("b.csv")])
    world.add(gone, here)

    def move() -> None:
        world.folders[("Inbox",)].remove(gone)

    world.after_a_page = [move]
    assert "here" in subjects(s)
    world.folders[("Inbox",)].append(gone)
    world.after_a_page = [move]
    res = download(s)
    assert [f["source"] for f in res.report["files"]] == ["a.csv (here)"]
    assert [e.code for e in res.errors] == ["MAIL_NOT_FOUND"]


def test_folders_by_name_and_by_path(s, world):
    world.call_it("inbox", "Posteingang")
    for n in range(4):
        world.folder(f"Other {n}")
    world.add(Mail("bill"), folder=("Posteingang", "Rechnungen"))
    world.add(Mail("top"), folder=("Kunden",))
    assert subjects(s, folder="Inbox/rechnungen") == ["bill"]
    assert subjects(s, folder="KUNDEN") == ["top"]
    error = failed(s.dispatch("mail.list", profile="ann", folder="Kunde"), "FOLDER_NOT_FOUND")
    assert "Did you mean `Kunden`?" in error.hint


def test_since_is_exact(s, world):
    for second in ("14:59", "15:00", "15:01"):
        world.add(Mail(second, received=f"2026-12-04T09:{second}Z"))
    assert subjects(s, since="2026-12-04T10:15:00+01:00") == ["15:01", "15:00"]
    assert subjects(s, since="2026-12-04T09:15:00.5Z") == ["15:01"]


def test_a_message_named_as_the_list_names_it(s, world):
    world.add(*(Mail(f"{n}", [File("a.csv", b"%d" % n)]) for n in range(5)))
    label = next(r["message"] for r in listed(s) if r["subject"] == "3")
    (row,) = ok(download(s, messages=(label,))).report["files"]
    assert row["to_name"] == f"a_{label}.csv"


def test_two_invoices_and_a_second_run_that_brings_only_the_new_one(s, world):
    world.add(Mail("May", [File("invoice.pdf", b"may")], received="2026-05-02T08:00:00Z"))
    ok(download(s))
    world.add(Mail("June", [File("invoice.pdf", b"june")], received="2026-06-02T08:00:00Z"))
    rows = ok(download(s, if_exists="skip")).report["files"]
    assert sorted(r["action"] for r in rows) == ["skipped", "written"]


@pytest.mark.parametrize("size", [0, 1, 2, 3, 1_000_003])
def test_an_attachment_comes_whole(s, world, size):
    import hashlib

    data = bytes(n * 7 % 251 for n in range(size))
    world.add(Mail("m", [File("a.bin", data)]))
    (row,) = ok(download(s)).report["files"]
    assert (row["size"], row["sha256"]) == (size, hashlib.sha256(data).hexdigest())


def test_one_attachment_as_rows(s, world):
    world.add(Mail("m", [File("a.csv", b"id\n1\n2\n"), File("b.txt")]))
    res = ok(s.dispatch("mail.fetch_all", profile="ann", attachment="*.csv"))
    assert res.value.to_pylist() == [{"id": 1}, {"id": 2}]


def test_mail_that_comes_while_the_messages_are_read_counts_none_twice(s, world):
    """The newest come first, so one more moves the last of a page to the next."""
    world.add(*(Mail(f"{n}", [File("a.csv", b"%d" % n)]) for n in range(4)))

    def another() -> None:
        world.add(Mail("new", received="2026-12-05T00:00:00Z", files=[File("a.csv")]))

    world.after_a_page = [another]
    assert sorted(subjects(s)) == ["0", "1", "2", "3"]
    world.after_a_page = [another]
    assert len(ok(download(s)).report["files"]) == 5


def test_a_mailbox_larger_than_a_call_looks_through(s, world):
    world.add(*(Mail(f"{n}") for n in range(51)))
    res = s.dispatch("mail.list", profile="ann", query="zebra")
    failed(res, "TOO_MANY_MESSAGES")


@pytest.fixture
def after_a_page(request, server, world) -> Callable[[float], int]:
    """`after_a_page(seconds)` lets the job's clock go on so far with each page of messages from
    now on; `after_a_page.count()` is how many there were."""
    ews = "ews" in request.node.callspec.id
    there = request.getfixturevalue("exchange") if ews else server
    given: list[float] = []

    def slow(seconds: float) -> None:
        def go_on() -> None:
            given.append(seconds)
            there.now += seconds
            world.after_a_page.append(go_on)

        world.after_a_page = [go_on]

    slow.count = lambda: len(given)  # type: ignore[attr-defined]
    return slow


def test_pages_that_never_end_are_so_many_and_no_more(s, world, after_a_page, monkeypatch):
    monkeypatch.setattr("toft_mail.graph.MAX_PAGES", 5)
    monkeypatch.setattr("toft_mail.types.ews.MAX_PAGES", 5)
    world.endless = True
    after_a_page(1)
    failed(s.dispatch("mail.list", profile="ann"), "PAGE_LOOP")
    assert after_a_page.count() == 5


def test_pages_that_never_end_are_read_for_so_long_and_no_longer(s, world, after_a_page):
    world.endless = True
    after_a_page(100)
    failed(s.dispatch("mail.list", profile="ann"), "LIST_TOO_LONG")
    assert after_a_page.count() == 7  # 600 seconds, and the page after


def test_a_file_as_large_as_the_call_may_bring_comes_and_one_byte_more_does_not(s, world):
    """Whatever the server says its size is."""
    world.add(Mail("just", [File("a.bin", b"x" * 2_000_000, says=0)]))
    world.add(Mail("over", [File("a.bin", b"x" * 2_000_001, says=0)]))
    (row,) = ok(download(s, query="just")).report["files"]
    assert row["size"] == 2_000_000
    failed(download(s, query="over"), "TOO_MUCH_DATA")
    # what one file took is gone for the next
    world.add(Mail("two", [File("a.bin", b"x" * 1_999_999, says=0), File("b.bin", b"xy", says=0)]))
    res = download(s, query="two")
    assert [e.code for e in res.errors] == ["TOO_MUCH_DATA"] and len(res.report["files"]) == 1


def test_a_folder_of_more_folders_or_files_than_a_call_takes(s, world, monkeypatch):
    monkeypatch.setattr("toft_mail.folders.MAX_FOLDERS", 6)
    monkeypatch.setattr("toft_mail.search.MAX_FOUND", 3)
    world.folder("Sixth")
    world.add(Mail("m", [File(f"{n}", b"") for n in range(3)]), folder=("Sixth",))
    assert len(ok(download(s, folder="Sixth")).report["files"]) == 3
    world.add(Mail("n", [File("3", b"")]), folder=("Sixth",))
    failed(download(s, folder="Sixth"), "TOO_MANY_FILES")
    world.folder("Seventh")
    failed(download(s, folder="Sixth"), "TOO_MANY_FOLDERS")


def test_a_message_of_a_thousand_attachments_and_one_more_fails_alone(s, world):
    world.add(Mail("many", [File("x")] * 1001), Mail("one", [File("a.csv")]))
    res = download(s)
    assert [e.code for e in res.errors] == ["TOO_MANY_ATTACHMENTS"]
    assert len(res.report["files"]) == 1
