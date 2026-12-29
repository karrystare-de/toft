"""Screens 9 and 10, the Knowledge home and a document's page, as their pages ask for them (ticket
111): every action is a dispatch, reading and autosaving are no run, a document's text is taken
exactly and as large as `docs` takes it, and it stands nowhere but where documents are kept."""

from __future__ import annotations

import asyncio
import http.client
import json
import socket
import threading
import zlib
from contextlib import suppress
from copy import deepcopy
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest

from toft import modules
from toft.console.screens import documents
from toft.console.server import Limits, Room, _Handler
from toft.core.errors import ErrorCategory
from toft.core.tenant import toft_home
from toft.session import Session, TenantCommands
from toft.testing import read_all

from .conftest import failed, until

ACME = "/api/levels/acme/"
D = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
WRITES = {"text": "a\r\nb", "base": 3, "writer": "w", "number": 4}


# -- every request is a dispatch in its level ------------------------------------------------------


def test_what_may_read_many_texts_holds_up_nothing_else_of_the_level():
    apart = {one.path for one in documents.ROUTES if one.apart}
    assert apart >= {f"documents/{{id}}/{it}" for it in ("preview", "unlinked", "broken_links")}
    assert "documents/texts" in apart


@pytest.mark.parametrize(
    ("target", "calls"),
    [
        ("documents", [("docs.list", {"limit": 51})]),
        (
            "documents?kind=idea&tags=a,b&stage=designed&status=all&level=tenant&sort=title&title=q"
            "&limit=100",
            [("docs.list", {"kind": "idea", "tags": "a,b", "stage": "designed", "status": "all",
                            "level": "tenant", "sort": "title", "title": "q", "limit": 101})],
        ),
        (
            "documents/texts?text=q",
            [("docs.search", {"text": "q", "status": "active", "part": True,
                              "beyond_titles": True, "limit": 51})],
        ),
        (
            "documents/texts?text=q&kind=idea&tags=a,b&stage=designed&status=all&level=tenant"
            "&limit=20",
            [("docs.search", {"text": "q", "kind": "idea", "tags": "a,b", "stage": "designed",
                              "status": "all", "level": "tenant", "part": True,
                              "beyond_titles": True, "limit": 21})],
        ),
        ("documents/words", [("docs.kinds", {}), ("docs.settings", {})]),
        (f"documents/{D}", [("docs.show", {"doc": D})]),
        (f"documents/{D}?from_version=2", [("docs.show", {"doc": D, "from_version": "2"})]),
        (f"documents/{D}?unless_edit=7", [("docs.show", {"doc": D, "unless_edit": "7"})]),
        (f"documents/{D}/versions", [("docs.versions", {"doc": D, "limit": 51})]),
        (f"documents/{D}/versions?limit=100", [("docs.versions", {"doc": D, "limit": 101})]),
        (f"documents/{D}/diff?a=1&b=3", [("docs.diff", {"doc": D, "a": "1", "b": "3"})]),
        (f"documents/{D}/unlinked", [("docs.unlinked", {"of": D})]),
        (f"documents/{D}/broken_links", [("docs.broken_links", {"doc": D})]),
    ],
)  # fmt: skip
def test_what_the_page_reads_is_dispatched_with_recording_off(start, target, calls):
    up = start(
        {
            "docs.list": {"documents": []},
            "docs.versions": {"versions": []},
            "docs.kinds": {"kinds": []},
            "docs.search": {"documents": []},
            "docs.show": {},
        }
    )
    assert up.browser.get(ACME + target).status == 200
    assert up.session("acme").calls == [("read", *call) for call in calls]


@pytest.mark.parametrize(
    ("target", "body", "operation", "params"),
    [
        ("documents/new", {"title": "T", "kind": "idea", "tags": ["x"], "description": "d"},
         "docs.new", {"title": "T", "kind": "idea", "tags": ["x"], "description": "d"}),
        ("documents/new", {"title": "T", "unsorted": True},
         "docs.new", {"title": "T", "unsorted": True}),
        ("documents/new", {"title": "T", "initiative": "I1"},
         "docs.new", {"title": "T", "initiative": "I1"}),
        (f"documents/{D}/draft", WRITES, "docs.draft", {"id": D, **WRITES}),
        (f"documents/{D}/place", {"line": 3, "letter": 7}, "docs.place",
         {"id": D, "line": 3, "letter": 7}),
        (f"documents/{D}/save", {}, "docs.save", {"doc": D}),
        (f"documents/{D}/save", {**WRITES, "name": "first"}, "docs.save",
         {"doc": D, **WRITES, "name": "first"}),
        (f"documents/{D}/save", {"from_version": 2}, "docs.save", {"doc": D, "from_version": 2}),
        (f"documents/{D}/name_version", {"of_version": 2, "name": "sent"}, "docs.name_version",
         {"doc": D, "of_version": 2, "name": "sent"}),
        (f"documents/{D}/aside", {"text": "mine"}, "docs.save",
         {"doc": D, "text": "mine", "name": "Kept aside", "aside": True}),
        (f"documents/{D}/add_sections", {"dry_run": True}, "docs.add_sections",
         {"doc": D, "dry_run": True}),
        (f"documents/{D}/add_sections", {"sections": ["Why"]}, "docs.add_sections",
         {"doc": D, "sections": ["Why"]}),
        (f"documents/{D}/make_task", {"line": 3, "says": "- [ ] Ask"}, "docs.make_task",
         {"doc": D, "line": 3, "says": "- [ ] Ask"}),
        (f"documents/{D}/rename", {"to": "U"}, "docs.rename", {"doc": D, "to": "U"}),
        (f"documents/{D}/kind", {"kind": "note"}, "docs.set_kind", {"doc": D, "kind": "note"}),
        (f"documents/{D}/fields", {"fields": {"stage": "designed"}}, "docs.set_fields",
         {"doc": D, "fields": {"stage": "designed"}}),
        (f"documents/{D}/link_mention", {"to": "T", "edit": 3, "start": 4, "end": 9},
         "docs.link_mention", {"doc": D, "to": "T", "edit": 3, "start": 4, "end": 9}),
        (f"documents/{D}/delete", {}, "docs.delete", {"doc": D}),
        (f"documents/{D}/restore", {"as_": "U"}, "docs.restore", {"doc": D, "as_": "U"}),
        (f"documents/{D}/archive", {}, "docs.archive", {"doc": D}),
        (f"documents/{D}/unarchive", {}, "docs.unarchive", {"doc": D}),
    ],
)  # fmt: skip
def test_what_changes_something_is_a_dispatch(start, target, body, operation, params):
    up = start({"docs.save": {"version": 2, "edit": 4}})
    assert up.browser.post(ACME + target, body).status == 200
    assert up.session("acme").dispatched == [(operation, params)]


def test_the_page_says_whether_there_are_more_and_asks_for_no_more_than_it_may(start):
    rows = [{"id": str(i)} for i in range(1200)]
    up = start({"docs.list": lambda s, limit, **p: {"documents": rows[:limit]}})

    def asked(query: str) -> tuple[int, bool]:
        said = up.browser.get(f"{ACME}documents?{query}").json()
        return len(said["documents"]), said["more"]

    assert asked("") == (50, True) and asked("limit=100") == (100, True)
    assert asked("limit=99999") == (1000, True)


# -- how much a request may hold -------------------------------------------------------------------


def test_the_console_takes_the_longest_text_that_docs_takes(start):
    """However JSON writes it: a NUL, one byte of the text, is six there."""
    (docs,) = (spec for spec in modules.MODULES if spec.name == "docs")
    most = docs.config_cls().max_text_bytes
    assert most == documents.TEXT_MAX
    got = []
    up = start({"docs.draft": lambda s, text, **p: got.append(text) or {"kept": True}})
    text = "\0" * most
    assert up.browser.post(f"{ACME}documents/{D}/draft", {**WRITES, "text": text}).status == 200
    assert got == [text]


@pytest.mark.parametrize(
    "target",
    [
        "runs/R1/cancel",
        f"documents/{D}/rename",
        f"documents/{D}/draft/more",  # no address of the console's
        f"documents/{D}",  # which is only read
        "commands/docs.draft",
    ],
)
def test_only_what_carries_a_text_takes_a_large_request(start, target):
    up = start()
    reply = up.browser.ask("POST", ACME + target, b"", content_length=str(2 * 1024 * 1024))
    assert reply.status == 413 and reply.error["code"] == "BODY_TOO_LARGE"
    assert up.calls == []


def test_what_no_text_needs_is_refused_before_it_is_read(start):
    up = start()
    target = f"{ACME}documents/{D}/draft"
    reply = up.browser.ask("POST", target, b"", content_length=str(documents.BODY + 1))
    assert reply.status == 413
    reply = up.browser.ask("POST", target, b"", content_length=str(10**12), cookie="no=1")
    assert reply.status == 403  # and who may not ask is told so first
    assert up.calls == []


def _sending(up, length: int, sent: bytes = b"{") -> socket.socket:
    """A connection whose request of `length` bytes has begun, and goes on when the test says."""
    con = socket.create_connection(("127.0.0.1", up.console.port), timeout=30)
    con.sendall(
        f"POST {ACME}documents/{D}/draft HTTP/1.1\r\nHost: {up.console.host}\r\n"
        f"Cookie: {up.browser.cookie}\r\nOrigin: {up.console.origin}\r\n"
        f"Content-Type: application/json\r\nContent-Length: {length}\r\n\r\n".encode()
        + sent
    )
    return con


def _draft(text: str) -> bytes:
    return json.dumps({**WRITES, "text": text}).encode()


def test_large_requests_wait_for_their_turn_so_that_many_never_fill_the_memory(start):
    mb = 1024 * 1024
    up = start(limits=Limits(large=5 * mb))
    first = _sending(up, 3 * mb)
    until(lambda: up.console.large.held == 3 * mb)
    done: list[int] = []
    second = threading.Thread(
        target=lambda: done.append(
            up.browser.ask("POST", f"{ACME}documents/{D}/draft", _draft("x" * 3 * mb)).status
        )
    )
    second.start()
    until(lambda: up.console.large.waiting == 1)
    assert up.browser.post(f"{ACME}documents/{D}/draft", WRITES).status == 200  # a small one: now
    assert done == [] and up.console.large.held == 3 * mb
    first.close()  # it went away, and leaves its room
    second.join(30)
    assert done == [200]
    until(lambda: up.console.large.held == 0)


def test_room_that_is_given_in_the_moment_a_request_stops_waiting_is_free_again():
    async def both() -> int:
        room = Room(10)
        await room.take(10, within_s=60)
        waits = asyncio.create_task(room.take(10, within_s=60))
        await asyncio.sleep(0)
        room.give(10)  # its turn comes ...
        waits.cancel()  # ... and it is gone
        with suppress(asyncio.CancelledError):
            await waits
        return room.held

    assert asyncio.run(both()) == 0


def test_a_large_request_that_waits_too_long_is_told_to_come_again(start):
    mb = 1024 * 1024
    up = start(limits=Limits(large=3 * mb, busy_s=0.2))
    with _sending(up, 3 * mb):
        until(lambda: up.console.large.held == 3 * mb)
        reply = up.browser.ask(
            "POST", f"{ACME}documents/{D}/draft", b"", content_length=str(2 * mb)
        )
        assert (reply.status, reply.error["code"]) == (503, "CONSOLE_BUSY")
    until(lambda: up.console.large.held == 0 and up.console.large.waiting == 0)
    assert up.browser.ask("POST", f"{ACME}documents/{D}/draft", _draft("x" * 2 * mb)).status == 200


def test_a_large_request_is_read_beside_the_loop(start, monkeypatch):
    """So the others are answered while Python is not at the JSON itself."""
    read_by, real_fields = [], _Handler._fields

    def fields(self):
        read_by.append(threading.current_thread().name)
        return real_fields(self)

    monkeypatch.setattr(_Handler, "_fields", fields)
    up = start({"docs.draft": {"kept": True}})
    for size in (10, 2 * 1024 * 1024):
        assert (
            up.browser.ask("POST", f"{ACME}documents/{D}/draft", _draft("x" * size)).status == 200
        )
    assert read_by[0] == "console-under-test" != read_by[1]


def test_a_large_request_says_how_large_it_is(start):
    """A browser always does; one that does not is held to what any other request is."""
    up = start()
    body = _draft("x" * 2_000_000)
    con = http.client.HTTPConnection("127.0.0.1", up.console.port, timeout=30)
    headers = {"Cookie": up.browser.cookie, "Origin": up.console.origin,
               "Content-Type": "application/json", "Host": up.console.host}  # fmt: skip
    with pytest.raises((OSError, http.client.HTTPException, AssertionError)):
        con.request("POST", f"{ACME}documents/{D}/draft", iter([body[:10], body[10:]]), headers,
                    encode_chunked=True)  # fmt: skip
        assert con.getresponse().status == 200
    con.close()
    assert up.calls == []


def test_a_text_that_holds_the_consoles_link_says_what_is_wrong_with_it(start):
    """It lets a browser in, so it is kept nowhere, a document included."""
    up = start()
    reply = up.browser.post(f"{ACME}documents/{D}/draft", {**WRITES, "text": up.console.link})
    assert reply.status == 400 and "link" in reply.error["message"] and reply.error["hint"]
    assert up.calls == []


# -- over toft's own sessions ----------------------------------------------------------------------


def ok(reply) -> dict[str, Any]:
    assert reply.status == 200, reply.text
    return reply.json()


def refused(reply, code: str) -> dict[str, Any]:
    assert reply.status != 200 and reply.error["code"] == code, reply.text
    assert reply.error["hint"]
    return reply.error


def new(real, title: str = "Plan", level: str = "acme", **fields: Any) -> dict[str, Any]:
    return ok(real.post(f"/api/levels/{level}/documents/new", {"title": title, **fields}))


def show(real, id_: str, level: str = "acme", query: str = "") -> dict[str, Any]:
    return ok(real.get(f"/api/levels/{level}/documents/{id_}{query}"))


def history(level: str) -> list[dict[str, Any]]:
    with Session(level, record=False, runs=False) as s:
        return s.dispatch("runs.list", all=True, limit=1000).report["runs"]


ODD = {
    "line ends": "a\r\nb\nc\rd\r\n",
    "none at the end": "a\nb",
    "blank": "",
    "spaces and tabs": "\t a  \n   \n\n\n",
    "a BOM": "\ufeff# x\n",
    "control characters": "a\0b\x01\x0b\x0c\x1b[0m\x7f\u0085\u2028\u2029\n",
    "letters of every kind": "🙂👩‍👩‍👧 e\u0301 é שלום \u202eabc\u202c مرحبا\n",
    "none": "none",
    "@last": "@last",
    "-": "-",
    "JSON": '{"a": [1, null]}',
    "a secret's shape": "password=hunter2 postgresql://u:p@h/db\n",
}


@pytest.mark.parametrize("text", ODD.values(), ids=ODD.keys())
def test_a_text_comes_back_as_it_was_sent(real, text):
    made = new(real)
    at = f"{ACME}documents/{made['id']}"
    ok(real.post(f"{at}/draft", {"text": text, "base": made["edit"], "writer": "w", "number": 1}))
    assert show(real, made["id"])["text"] == text
    ok(real.post(f"{at}/save"))
    assert show(real, made["id"])["text"] == text
    assert new(real, "Another", text=text)["bytes"] == len(text.encode())


def test_loading_and_autosaving_are_no_run_and_a_version_is_one(real):
    made = new(real)
    at = f"{ACME}documents/{made['id']}"
    before = len(history("acme"))
    said = ok(real.post(f"{at}/draft", {**WRITES, "base": made["edit"]}))
    assert said["kept"] and said["draft"]
    refused(real.post(f"{at}/draft", {**WRITES, "writer": "other", "text": "b"}), "DRAFT_STALE")
    for target in ("", "/versions", "/diff?a=1&b=1", "?from_version=1"):
        ok(real.get(at + target))
    ok(real.get(f"{ACME}documents"))
    ok(real.get(f"{ACME}documents/words"))
    assert len(history("acme")) == before
    assert ok(real.post(f"{at}/save"))["version"] == 2
    with Session("acme", record=False, runs=False) as s:  # its own calls are under it
        assert s.dispatch("runs.list", limit=1).report["runs"][0]["operation"] == "docs.save"


def test_a_text_that_was_not_changed_is_not_sent_again(real):
    made = new(real, text="a")
    said = show(real, made["id"], query=f"?unless_edit={made['edit']}")
    assert said["text"] is None and said["edit"] == made["edit"] and said["title"] == "Plan"
    assert show(real, made["id"], query=f"?unless_edit={made['edit'] - 1}")["text"] == "a"


def test_personals_documents_are_read_only_in_a_tenant(real):
    made = new(real, level="personal", text="mine")
    (row,) = ok(real.get(f"{ACME}documents"))["documents"]
    said = show(real, row["id"])
    assert said["read_only"] and said["text"] == "mine" and said["level"] == "personal"
    at = f"{ACME}documents/{row['id']}"
    for change, body in (
        ("draft", {**WRITES, "base": made["edit"]}),
        ("save", {"text": "theirs"}),
        ("rename", {"to": "x"}),
        ("kind", {"kind": "idea"}),
        ("delete", {}),
        ("archive", {}),
    ):
        refused(real.post(f"{at}/{change}", body), "PERSONAL_READ_ONLY")
    assert show(real, made["id"], "personal")["text"] == "mine"


def test_one_tenants_documents_are_not_told_to_another(real):
    made = new(real, "Plan of acme", text="secret of acme")
    for target in ("documents?status=all", "documents?title=acme", "search?text=acme&part=true"):
        assert "of acme" not in real.get(f"/api/levels/beta/{target}").text
    refused(real.get(f"/api/levels/beta/documents/{made['id']}"), "DOCUMENT_NOT_FOUND")


def test_an_archived_tenants_documents_are_read_and_not_changed(real):
    made = new(real, text="kept")
    with TenantCommands() as commands:
        commands.dispatch("tenant.archive", name="acme").raise_for_error()
    said = show(real, made["id"])
    assert said["text"] == "kept"
    at = f"{ACME}documents/{made['id']}"
    refused(real.post(f"{at}/draft", {**WRITES, "base": made["edit"]}), "TENANT_ARCHIVED")
    refused(real.post(f"{ACME}documents/new", {"title": "x"}), "TENANT_ARCHIVED")
    assert show(real, made["id"])["text"] == "kept"


def test_a_documents_text_is_kept_where_documents_are_and_nowhere_else(real):
    """Not in an error, run history, a log, or another catalog."""
    marker = "zebra-crossing-7Q"
    made = new(real, text=f"{marker} first")
    at = f"{ACME}documents/{made['id']}"
    said = ok(real.post(f"{at}/draft", {**WRITES, "text": f"{marker} 2", "base": made["edit"]}))
    replies = [
        real.post(f"{at}/draft", {**WRITES, "text": f"{marker} 3", "writer": "x"}),
        real.post(f"{at}/draft", {"text": [marker], "base": 1, "writer": "x", "number": 1}),
        real.post(f"{at}/draft", {marker: 1}),
        real.post(f"{at}/draft", {**WRITES, "text": f"{marker} \ud800"}),
        real.post(f"{at}/save", {"text": f"{marker} 4", "base": said["edit"] - 1}),
        real.post(f"{at}/save", {"text": f"{marker} 5", "base": marker}),
    ]
    assert all(r.status != 200 and marker not in r.text for r in replies), [r.text for r in replies]
    ok(real.post(f"{at}/save", {"text": f"{marker} 6"}))
    holding = {
        path.relative_to(toft_home()).as_posix()
        for path, held in read_all(toft_home()).items()
        if marker.encode() in held
    }
    assert holding and all("/catalogs/docs.sqlite" in path for path in holding), holding


def test_a_refused_call_says_why_and_leaves_the_text(start):
    said = failed("docs.draft", "DRAFT_STALE", ErrorCategory.CONFLICT, "edited since")
    up = start({"docs.draft": said})
    reply = up.browser.post(f"{ACME}documents/{D}/draft", WRITES)
    assert (reply.status, reply.error["code"]) == (409, "DRAFT_STALE")


# -- a text that another one came before, and one a page leaves as it closes -----------------------


def versions(real, id_: str) -> list[str]:
    """The texts of a document's versions, the first one first."""
    rows = ok(real.get(f"{ACME}documents/{id_}/versions"))["versions"]
    return [show(real, id_, query=f"?from_version={r['version']}")["text"] for r in rows][::-1]


def test_a_text_kept_aside_is_a_version_and_the_documents_text_stays(real):
    made = new(real, text="one")
    at = f"{ACME}documents/{made['id']}"
    aside = ok(real.post(f"{at}/aside", {"text": "mine"}))
    assert (aside["mine"], aside["theirs"], aside["edit"]) == (2, 3, made["edit"])
    again = ok(real.post(f"{at}/aside", {"text": "mine"}))  # its answer was lost
    assert {**again, "runs_made": []} == {**aside, "runs_made": []}
    ok(real.post(f"{at}/draft", {**WRITES, "text": "their draft", "base": aside["edit"]}))
    aside = ok(real.post(f"{at}/aside", {"text": "mine again"}))
    assert (aside["mine"], aside["theirs"]) == (5, 6)
    now = show(real, made["id"])
    assert (now["text"], now["edit"], now["draft"]) == ("their draft", aside["edit"], False)
    assert versions(real, made["id"]) == [
        "one", "mine", "one", "their draft", "mine again", "their draft"
    ]  # fmt: skip


def test_a_text_kept_aside_that_is_the_documents_own_adds_nothing(real):
    made = new(real, text="one")
    said = ok(real.post(f"{ACME}documents/{made['id']}/aside", {"text": "one"}))
    assert said["mine"] == said["theirs"] == 1
    assert versions(real, made["id"]) == ["one"]


def left(real, id_: str, **body: Any) -> dict[str, Any]:
    return ok(real.post(f"{ACME}documents/{id_}/left", {"writer": "w", "number": 9, **body}))


def test_a_page_that_closes_leaves_its_text_as_a_version(real):
    made = new(real, text="one")
    assert left(real, made["id"], text="two", base=made["edit"])["kept"] == "latest"
    assert versions(real, made["id"]) == ["one", "two"]
    said = show(real, made["id"])
    ok(real.post(f"{ACME}documents/{made['id']}/draft",
                 {"text": "three", "base": said["edit"], "writer": "w", "number": 10}))  # fmt: skip
    assert left(real, made["id"])["kept"] == "latest"  # nothing typed since its draft
    assert versions(real, made["id"]) == ["one", "two", "three"]
    assert left(real, made["id"])["kept"] == "latest"  # and nothing to keep at all
    assert versions(real, made["id"]) == ["one", "two", "three"]


def test_a_page_that_closes_never_takes_the_place_of_a_text_it_did_not_see(real):
    made = new(real, text="one")
    ok(real.post(f"{ACME}documents/{made['id']}/save", {"text": "theirs"}))
    assert left(real, made["id"], text="mine", base=made["edit"])["kept"] == "aside"
    assert show(real, made["id"])["text"] == "theirs"
    assert versions(real, made["id"]) == ["one", "theirs", "mine", "theirs"]


def splice(was: str, start: int, end: int, insert: str) -> dict[str, Any]:
    """What a page sends of a long text: which one it changed, and how. A page counts a letter
    outside the first 65,536 as two."""
    raw = was.encode("utf-16-le")
    return {"length": len(raw) // 2, "sum": zlib.crc32(raw), "from": start, "to": end,
            "insert": insert}  # fmt: skip


def test_a_page_that_closes_sends_only_what_changed_of_a_long_text(real):
    long = "🙂 é\r\n" * 400_000
    made = new(real, text=long)
    at = f"{ACME}documents/{made['id']}"
    piece = splice(long, 3, 4, "and more 🙂")
    assert left(real, made["id"], pieces=[piece])["kept"] == "latest"
    assert show(real, made["id"])["text"] == long[:2] + "and more 🙂" + long[3:]
    # of two it may have been made from, the one there is: a draft on its way may have come or not
    now = show(real, made["id"])
    ok(real.post(f"{at}/draft", {"text": "short", "base": now["edit"], "writer": "w",
                                 "number": 10}))  # fmt: skip
    pieces = [splice(now["text"], 0, 0, "x"), splice("short", 5, 5, "er")]
    assert left(real, made["id"], pieces=pieces, number=11)["kept"] == "latest"
    assert show(real, made["id"])["text"] == "shorter"


def test_a_piece_of_a_text_from_before_a_rename_does_not_take_the_name_back(real):
    """The page knows the text with the new name, and typed on in the one without it: the piece
    that makes that one says which text it was made from."""
    old = new(real, title="Old", text="")
    made = new(real, text="see [[Old]] ")
    was = show(real, made["id"])["edit"]
    with Session("acme", opened_by="script") as s:
        s.dispatch("docs.rename", doc=old["id"], to="New").raise_for_error()
    sent = {"text": "see [[Old]] a", "base": was, "writer": "w", "number": 1}
    drafted = ok(real.post(f"{ACME}documents/{made['id']}/draft", sent))
    assert drafted["text"] == "see [[New]] a"
    pieces = [splice(drafted["text"], 6, 13, "Old]] a b")]
    assert left(real, made["id"], pieces=pieces, base=was, number=2)["kept"] == "latest"
    assert show(real, made["id"])["text"] == "see [[New]] a b"


def test_what_was_typed_last_in_a_long_text_is_kept_also_when_another_came_before_it(real):
    """Nobody can tell what the whole text was, so none is made up: what was typed is a version."""
    made = new(real, text="one")
    ok(real.post(f"{ACME}documents/{made['id']}/save", {"text": "theirs"}))
    pieces = [splice("one", 3, 3, " and mine"), splice("one and", 7, 7, " mine")]
    assert left(real, made["id"], pieces=pieces)["kept"] == "part"
    assert show(real, made["id"])["text"] == "theirs"
    assert versions(real, made["id"]) == ["one", "theirs", " and mine", "theirs"]
    rows = ok(real.get(f"{ACME}documents/{made['id']}/versions"))["versions"]
    assert rows[1]["name"] == "Kept aside: only what was typed last"
    taken_out = [splice("one", 0, 1, "")]
    assert left(real, made["id"], pieces=taken_out)["kept"] == "none"  # nothing was typed
    assert len(versions(real, made["id"])) == 4


def test_a_piece_goes_into_no_other_text_that_is_as_long(real):
    made = new(real, text="theirs")
    assert left(real, made["id"], pieces=[splice("mine..", 6, 6, " more")])["kept"] == "part"
    assert show(real, made["id"])["text"] == "theirs"
    assert versions(real, made["id"]) == ["theirs", " more", "theirs"]


@pytest.mark.parametrize(
    "piece",
    [
        {}, "x", {"length": "5"}, {"sum": None}, {"from": -1}, {"from": 4, "to": 2}, {"to": 99},
        {"insert": 5}, {"insert": "\ud83d"}, {"from": 1.5}, {"from": True},
    ],
    ids=str,
)  # fmt: skip
def test_a_piece_that_makes_no_sense_changes_nothing(real, piece):
    made = new(real, text="short")
    if isinstance(piece, dict) and piece:
        piece = {**splice("short", 0, 0, "x"), **piece}
    reply = real.post(
        f"{ACME}documents/{made['id']}/left", {"pieces": [piece], "writer": "w", "number": 1}
    )
    assert reply.status in (400, 409), reply.text
    assert show(real, made["id"])["text"] == "short"


def test_a_document_that_holds_the_consoles_link_is_not_shown_with_another_text(real):
    """What a browser would come in by is taken out of every answer, and the page would send the
    text back without it: it is not opened. The link works once, so it is opened a moment later."""
    made = new(real)
    with Session("acme", opened_by="script") as s:
        s.dispatch("docs.save", doc=made["id"], text=f"see {real.console.link}").raise_for_error()
    link = real.console.link
    refused(real.get(f"{ACME}documents/{made['id']}"), "HOLDS_LINK")
    real.enter()
    assert show(real, made["id"])["text"] == f"see {link}"


# -- a preset that a text shows --------------------------------------------------------------------


def of_type(type_: str, name: str = "daily", **more: Any) -> dict[str, Any]:
    return {"id": name.upper(), "title": name, "is": type_, "status": "active", **more}


def test_the_presets_are_read_once_for_all_that_a_text_shows_and_only_then(start):
    shown: dict[str, Any] = {"![[a.png]]": of_type("library_file"), "![[none]]": None}
    never = {"last_status": None, "last_run_at": None, "last_run": None}
    half = {"id": "HALF", "name": "half", "operation": None, "asks_for": None, **never}
    up = start(
        {
            "docs.library_shown": lambda s, **p: {"shown": deepcopy(shown)},
            "runs.presets": {"presets": [half]},
        }
    )
    asked = {"links": list(shown)}
    assert up.browser.post(f"{ACME}documents/{D}/shown", asked).json()["shown"] == shown
    assert [call[1] for call in up.session("acme").calls] == ["docs.library_shown"]
    shown |= {"![[preset:half]]": of_type("preset", "half"), "![[lost]]": of_type("preset", "lost")}
    up.session("acme").calls.clear()
    said = up.browser.post(f"{ACME}documents/{D}/shown", asked).json()["shown"]
    called = [call[:2] for call in up.session("acme").calls]
    assert called == [("read", "docs.library_shown"), ("read", "runs.presets")]
    # one that a save left without its call can't run; the list may have one no more
    assert said["![[preset:half]]"]["preset"] == {
        **never, "operation": None, "runs": False, "own": False,
    }  # fmt: skip
    assert said["![[lost]]"]["preset"] is None


def test_a_text_that_shows_a_preset_says_its_call_and_its_last_run_and_starts_none(real):
    save = {"operation": "storage.list", "params": {"kind": "folder"}}
    with Session("personal", opened_by="script") as mine:
        for name in ("daily", "theirs"):
            mine.dispatch("runs.preset_save", name=name, **save).raise_for_error()
    with Session("acme", opened_by="script") as s:
        for name in ("daily", "idle", "old"):
            s.dispatch("runs.preset_save", name=name, **save).raise_for_error()
        s.dispatch("runs.preset_run", name="daily").raise_for_error()
        ran = s.read("runs.presets").report["presets"][0]
        assert (ran["name"], ran["last_status"]) == ("daily", "success")
        (old,) = s.read("artifacts.find", name="old", exact=True).report["artifacts"]
        s.dispatch("artifacts.set_status", id=old["id"], status="archived").raise_for_error()
    links = ["![[preset:daily]]", "![[idle]]", "![[personal:preset:daily]]", "![[personal:theirs]]"]
    links += ["![[preset:old]]", "![[preset:gone]]"]
    doc = new(real, text="\n".join(links))["id"]
    before = len(history("acme"))
    reply = real.post(f"{ACME}documents/{doc}/shown", {"links": links})
    assert reply.status == 200, reply.text
    daily, idle, copied, theirs, old, gone = (reply.json()["shown"][one] for one in links)
    assert (daily["is"], daily["title"], daily["status"]) == ("preset", "daily", "active")
    never = {"last_status": None, "last_run_at": None, "last_run": None}
    can = {"operation": "storage.list", "runs": True, "own": False}
    assert daily["preset"] == {
        **can, "last_status": "success", "last_run": ran["last_run"],
        "last_run_at": ran["last_run_at"],
    }  # fmt: skip
    assert idle["preset"] == {**can, **never}
    # personal's runs only as the tenant's own: whether there is one of that name
    assert copied["preset"] == {**can, **never, "own": True}
    assert theirs["preset"] == {**can, **never}
    assert (old["status"], old["preset"]) == ("archived", None)
    assert gone is None
    assert len(history("acme")) == before


# -- a saved view of the Knowledge home ------------------------------------------------------------

VIEWS = json.loads(
    (Path(__file__).parents[3] / "console" / "tests" / "documentviews.json").read_text("utf-8")
)["same"]


@pytest.fixture
def shelf(real) -> None:
    """Documents of every kind of filter, in acme and in Personal, and other things so called."""
    acme = ("load", "Notes of the load", "CA PHE", "Zebra", "Old load notes")
    for level, titles in (("personal", ("Load notes", "Cà phê", "zebra")), ("acme", acme)):
        for at, title in enumerate(titles):
            tags = [["oracle"], ["oracle/slow", "q3"], ["x"], ["oracles"], ["q3", "ORACLE/fast"]][
                at
            ]
            made = new(real, title, level, kind=("idea", "note")[at % 2], tags=tags)
            if title == "Zebra":
                ok(real.post(f"{ACME}documents/{made['id']}/kind", {"kind": "daily log"}))
            if title in ("Old load notes", "zebra"):
                ok(real.post(f"/api/levels/{level}/documents/{made['id']}/archive"))
        with Session(level) as s:
            s.dispatch("storage.create", scope="load-notes", kind="folder").raise_for_error()
            s.dispatch("artifacts.tag", id="load-notes", tags=["oracle", "q3"]).raise_for_error()


def test_a_view_that_the_knowledge_home_saves_shows_what_its_list_showed(real, shelf):
    """On Artifacts, in the count beside its name and in Ctrl+K: in the same order."""
    seen: list[int] = []
    for case in VIEWS:
        there = ok(real.get(f"{ACME}documents?{urlencode({**case['list'], 'limit': 100})}"))
        shown = [row["id"] for row in there["documents"]]
        view = {**case["view"]["filter"], "sort": case["view"]["sort"], "limit": 100}
        asked = urlencode({key: value for key, value in view.items() if value})
        found = ok(real.get(f"{ACME}artifacts?{asked}"))
        assert [row["id"] for row in found["artifacts"]] == shown, case
        ok(real.post(f"{ACME}views/save", {"name": "it", **case["view"]}))
        (kept,) = ok(real.get(f"{ACME}views?counted=true"))["views"]
        assert (kept["artifacts"], kept["valid"]) == (len(shown), True), case
        seen.append(len(shown))
    assert min(seen) > 0 and len(set(seen)) > 3  # each finds some, and not all the same
