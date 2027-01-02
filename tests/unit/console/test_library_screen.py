"""Screen 12, the library, as its page asks for it: a file goes in as it comes and leaves nothing
when it stops, and one that comes out does nothing as a page of the console."""

from __future__ import annotations

import http.client
import json
import socket
import time
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import IO, Any

import pytest

from toft.console.screens import ROUTES
from toft.console.server import Limits
from toft.console.transfers import SENT
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import toft_home
from toft.session import Session, TenantCommands

from .conftest import Browser, Reply, over_own_sessions, until
from .test_commands import ended

ACME = "/api/levels/acme/"
PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
PNG = b"\x89PNG\r\n\x1a\n" + bytes(40)


def send(browser: Browser, data: bytes, **said: Any) -> Reply:
    said = {"name": "paper.pdf"} | said
    body = json.dumps(said).encode() + b"\n" + data
    return browser.ask("POST", ACME + "library/send", body, content_type=SENT)


def sent(browser: Browser, data: bytes, name: str, **said: Any) -> str:
    reply = send(browser, data, name=name, **said)
    assert reply.status == 200, reply.text
    return reply.json()["id"]


def files(browser: Browser) -> list[dict[str, Any]]:
    return browser.get(ACME + "library").json()["files"]


def on_disk() -> list[Path]:
    """The library's files and what is in the temp scopes, but the locks."""
    tenant = toft_home() / "tenants" / "acme"
    found = [*(tenant / "temp").rglob("*"), *(tenant / "files" / "library").rglob("*")]
    return [path for path in found if path.is_file() and path.suffix != ".lock"]


def runs() -> list[tuple[str, str, str]]:
    """Every run of acme that no other made: its operation, its status and its id."""
    with Session("acme", record=False, runs=False) as s:
        found = s.dispatch("runs.list", limit=100).raise_for_error().report["runs"]
    return [(one["operation"], one["status"], one["run_id"]) for one in found]


# -- a file comes in -------------------------------------------------------------------------------


def test_a_file_that_a_page_sends_is_added(real):
    reply = send(real, PDF, title="Paper", source="the web", tags=["lake"])
    said = reply.json()
    assert (reply.status, said["added"], said["title"], said["bytes"]) == (
        200, True, "Paper", len(PDF),
    )  # fmt: skip
    (one,) = files(real)
    assert (one["source"], one["tags"], one["missing"]) == ("the web", ["lake"], False)
    assert [path.read_bytes() for path in on_disk()] == [PDF]
    assert [name for name, *_ in runs()] == ["docs.library_put"]
    again = send(real, PDF, name="b.pdf").json()
    assert (again["id"], again["added"]) == (said["id"], False)
    assert [w["code"] for w in again["warnings"]] == ["LIBRARY_FILE_THERE"]


def test_a_file_larger_than_any_other_request_comes_in(acme_and_beta):
    data = b"0123456789abcdef" * 200_000
    with over_own_sessions(limits=Limits(body=1000)) as browser:
        assert send(browser, data, name="a.txt").json()["bytes"] == len(data)
        assert on_disk()[0].read_bytes() == data


def test_what_the_page_says_is_no_command_line(real):
    # what the command line would read as nothing, or as a list, is the owner's word here
    said = send(real, PDF, title="none", source="a, b", tags=["x"]).json()
    assert said["title"] == "none" and files(real)[0]["source"] == "a, b"


def test_what_refuses_a_file_says_so_and_nothing_of_it_stays(real):
    sent(real, PDF, "paper.pdf")
    before = on_disk()
    taken = send(real, PNG, title="PAPER.pdf")
    assert (taken.status, taken.error["code"]) == (409, "LIBRARY_FILE_EXISTS")
    secret = send(real, PNG, title="password=hunter2hunter2")
    assert secret.status == 400 and "hunter2" not in secret.text
    assert on_disk() == before


def test_a_document_shows_another_file_only_when_the_page_says_so(real):
    old = sent(real, PDF, "plan.pdf")
    doc = {"title": "Doc", "kind": "concept", "text": "See ![[plan.pdf]]"}
    real.post(ACME + "documents/new", doc)
    real.post(ACME + f"library/{old}/delete")
    asked = {"files": [{"name": "plan.pdf", "bytes": 9}]}
    (said,) = real.post(ACME + "library/plan", asked).json()["files"]
    assert (said["takes_over"]["id"], said["takes_over"]["by"]) == (old, "1 document")
    assert said["free"] == "plan (2).pdf" and said["title_refused"] is None
    refused = send(real, PNG, title="plan.pdf")
    assert (refused.status, refused.error["code"]) == (409, "LIBRARY_FILE_TITLE_SHOWN")
    new = sent(real, PNG, "a.png", title="plan.pdf", take_over=True)
    real.post(ACME + f"library/{new}/delete")
    back = real.post(ACME + f"library/{old}/restore")
    assert (back.status, back.error["code"]) == (409, "LIBRARY_FILE_TITLE_SHOWN")
    back = real.post(ACME + f"library/{old}/restore", {"take_over": True})
    assert (back.status, back.json()["title"]) == (200, "plan.pdf")
    real.post(ACME + f"library/{old}/delete")
    other = ACME + f"library/{sent(real, PDF * 2, 'b.pdf')}/rename"
    named = real.post(other, {"to": "plan.pdf"})
    assert (named.status, named.error["code"]) == (409, "LIBRARY_FILE_TITLE_SHOWN")
    named = real.post(other, {"to": "plan.pdf", "take_over": True})
    assert (named.status, named.json()["title"]) == (200, "plan.pdf")


class Slow:
    """A page that sends its file a part at a time."""

    def __init__(self, browser: Browser, size: int, **changed: Any) -> None:
        """Say what the file is; with `changed` headers, only those: a refusal comes first."""
        self.con = http.client.HTTPConnection("127.0.0.1", browser.console.port, timeout=30)
        head = b'{"name": "paper.txt"}\n'
        self.con.putrequest("POST", ACME + "library/send", skip_host=True)
        headers = {
            "host": browser.console.host, "cookie": browser.cookie, "content-type": SENT,
            "origin": browser.console.origin, "content-length": str(len(head) + size),
        }  # fmt: skip
        for name, value in (headers | changed).items():
            if value is not None:
                self.con.putheader(name, value)
        self.con.endheaders(None if changed else head)

    def send(self, data: bytes) -> None:
        self.con.send(data)

    def answer(self) -> tuple[int, dict[str, Any]]:
        reply = self.con.getresponse()
        return reply.status, json.loads(reply.read())

    def close(self) -> None:
        self.con.close()


@pytest.fixture
def slow() -> Iterator[Any]:
    pages: list[Slow] = []

    def make(browser: Browser, size: int, **changed: Any) -> Slow:
        pages.append(Slow(browser, size, **changed))
        return pages[-1]

    yield make
    for page in pages:
        page.close()


def coming(size: int) -> None:
    """Wait until so much of a file is in its temp scope: the call takes it as it comes."""
    until(lambda: any(path.stat().st_size >= size for path in on_disk()))


def test_a_file_is_stored_as_it_comes_and_the_level_goes_on_meanwhile(real, slow):
    page = slow(real, 4_000_000)
    page.send(b"a" * 3_000_000)
    coming(1_000_000)
    assert files(real) == []  # it answers, and lists no half file
    page.send(b"a" * 1_000_000)
    status, said = page.answer()
    assert (status, said["bytes"]) == (200, 4_000_000)


def test_a_page_that_goes_leaves_nothing_of_its_file(real, slow):
    page = slow(real, 4_000_000)
    page.send(b"a" * 3_000_000)
    coming(1_000_000)
    page.close()
    until(lambda: not on_disk())
    ((name, status, run),) = until(lambda: [one for one in runs() if one[1] != "running"])
    assert (name, status) == ("docs.library_put", "failed")
    assert "FILE_NOT_SENT" in real.get(f"{ACME}runs/{run}").text
    assert files(real) == []


def test_a_page_that_sends_no_more_is_given_up(acme_and_beta, slow):
    with over_own_sessions(limits=Limits(wait_s=0.5)) as browser:
        page = slow(browser, 4_000_000)
        page.send(b"a" * 2_000_000)
        with pytest.raises((http.client.HTTPException, OSError)):
            page.answer()
        until(lambda: not on_disk())


def test_a_console_that_stops_waits_for_no_file(acme_and_beta, slow):
    with over_own_sessions() as browser:
        slow(browser, 4_000_000).send(b"a" * 3_000_000)
        coming(1_000_000)
        began = time.monotonic()
        browser.console.stop()
    assert time.monotonic() - began < 8  # it gives the calls that run 10 s
    assert on_disk() == []


def test_an_archived_tenant_takes_no_file(real):
    with TenantCommands() as commands:
        commands.dispatch("tenant.archive", name="acme").raise_for_error()
    refused = send(real, PDF)
    assert (refused.status, refused.error["code"]) == (403, "TENANT_ARCHIVED")
    assert on_disk() == []


@pytest.mark.parametrize(
    ("changed", "status", "code"),
    [
        ({"cookie": None}, 403, "NO_TOKEN"),
        ({"origin": "http://evil.example"}, 403, "ANOTHER_SITE"),
        ({"content-type": "application/json"}, 400, "INVALID_REQUEST"),
        ({"content-type": "text/plain"}, 400, "INVALID_REQUEST"),
    ],
)
def test_a_request_that_is_not_the_pages_is_refused_before_its_file(
    real, slow, changed, status, code
):
    refused = slow(real, 4_000_000, **changed).answer()
    assert (refused[0], refused[1]["error"]["code"]) == (status, code)
    assert on_disk() == [] and runs() == []


@pytest.mark.parametrize(
    "body",
    [b"", b"\n", b"no line of JSON", b"[]\nabc", b'{"name": 1', b'{"path": "x"}\nabc',
     b'{"name": "' + b"a" * 70_000, b"{}\nabc"],
)  # fmt: skip
def test_a_body_that_says_nothing_of_a_file_is_refused(real, body):
    refused = real.ask("POST", ACME + "library/send", body, content_type=SENT)
    assert refused.status == 400, refused.text
    # what this address refuses is never what the hint says to send
    assert "application/json" not in refused.error["hint"] and refused.error["hint"]
    assert on_disk() == []


@pytest.mark.parametrize("body", [b"no line of JSON", b'{"name": "a.pdf"}', b"[]\nabc", b"{\nabc"])
def test_a_file_without_its_line_of_json_says_what_to_send(real, body):
    why = real.ask("POST", ACME + "library/send", body, content_type=SENT).error
    assert why["code"] == "INVALID_REQUEST" and "first line" in why["message"]
    assert SENT in why["hint"] and "line end" in why["hint"]


def test_a_link_into_the_console_is_not_kept_with_a_file(real):
    refused = send(real, PDF, source=real.console.link)
    assert refused.error["code"] == "INVALID_REQUEST" and "link" in refused.error["message"]


def test_a_missing_file_comes_back_from_the_page(real):
    id_ = sent(real, PDF, "paper.pdf")
    on_disk()[0].unlink()
    assert files(real)[0]["missing"] is True
    other = send(real, PNG, file=id_)
    assert (other.status, other.error["code"]) == (409, "LIBRARY_FILE_OTHER")
    assert send(real, PDF, file=id_).status == 200
    assert files(real)[0]["missing"] is False


# -- what adding would do ----------------------------------------------------------------------


def test_a_form_asks_first_and_that_is_no_run(real, tmp_path):
    paper = tmp_path / "paper.pdf"
    paper.write_bytes(PDF)
    looked = real.post(ACME + "library/look", {"path": str(paper)}).json()
    assert (looked["name"], looked["bytes"]) == ("paper.pdf", len(PDF))
    asked = {"files": [{"name": "paper.pdf", "bytes": len(PDF)}]}
    said = real.post(ACME + "library/plan", asked).json()
    assert said["files"][0]["title"] == "paper.pdf" and said["most"] > said["asks_above"]
    assert runs() == [] and on_disk() == []
    nowhere = real.post(ACME + "library/look", {"path": str(tmp_path / "none.pdf")})
    assert (nowhere.status, nowhere.error["code"]) == (404, "FILE_NOT_FOUND")


def test_a_file_named_by_its_path_is_added_while_the_page_goes_on(real, tmp_path):
    paper = tmp_path / "paper.pdf"
    paper.write_bytes(PDF)
    call = {"file": str(paper), "title": "Paper", "mode": "move", "once": "k1"}
    begun = real.post(ACME + "library/add", call).json()["started"]
    assert real.post(ACME + "library/add", call).json()["started"] == begun  # sent twice
    added = ended(real, begun)["report"]
    assert (added["title"], added["moved"], paper.exists()) == ("Paper", True, False)
    assert [name for name, *_ in runs()] == ["docs.library_add"]
    again = real.post(ACME + "library/add", {**call, "once": "k2"}).json()["started"]
    assert ended(real, again)["errors"][0]["code"] == "FILE_NOT_FOUND"
    assert real.post(ACME + "library/add", {"file": str(paper)}).status == 400  # nor is it started


def test_a_missing_file_is_given_back_by_its_path(real, tmp_path):
    id_ = sent(real, PDF, "paper.pdf")
    on_disk()[0].unlink()
    paper = tmp_path / "found again.pdf"
    paper.write_bytes(PDF + b"x")
    call = {"path": str(paper), "once": "k1"}
    begun = real.post(f"{ACME}library/{id_}/put-back", call).json()["started"]
    (why,) = ended(real, begun)["errors"]
    assert why["code"] == "LIBRARY_FILE_OTHER" and files(real)[0]["missing"] is True
    paper.write_bytes(PDF)
    call["once"] = "k2"
    ended(real, real.post(f"{ACME}library/{id_}/put-back", call).json()["started"])
    assert files(real)[0]["missing"] is False and paper.exists()


# -- what the page shows -----------------------------------------------------------------------


def test_the_list_has_the_trash_and_who_shows_each_file(real):
    paper, photo = sent(real, PDF, "paper.pdf"), sent(real, PNG, "photo.png")
    doc = real.post(ACME + "documents/new", {"title": "Plan", "text": "See ![[paper.pdf]]."})
    assert real.post(f"{ACME}library/{photo}/delete").status == 200
    said = real.get(ACME + "library").json()
    assert {one["id"]: one["status"] for one in said["files"]} == {
        paper: "active", photo: "trashed",
    }  # fmt: skip
    assert [one["id"] for one in said["uses"][paper]] == [doc.json()["id"]]
    page = real.get(f"{ACME}library/{paper}").json()
    assert (page["title"], page["embed"]) == ("paper.pdf", "![[paper.pdf]]")
    (use,) = page["uses"]
    assert use["places"] == [
        {"before": "See ", "link": "![[paper.pdf]]", "after": ".", "shows": True}
    ]


def test_a_documents_page_asks_what_each_link_shows_and_that_is_no_run(real):
    photo = sent(real, PNG, "photo.png")
    doc = real.post(ACME + "documents/new", {"title": "Plan"}).json()["id"]
    before = runs()
    asked = {"links": ["![[photo.png]]", "![[none.png]]"]}
    said = real.post(f"{ACME}documents/{doc}/shown", asked).json()["shown"]
    assert (said["![[photo.png]]"]["id"], said["![[none.png]]"]) == (photo, None)
    assert runs() == before


def test_the_page_changes_a_file(real):
    paper = sent(real, PDF, "paper.pdf")
    at = f"{ACME}library/{paper}"
    assert real.post(at + "/rename", {"to": "none"}).json()["title"] == "none"
    assert real.post(at + "/source", {"source": "https://example.com/a"}).status == 200
    assert real.get(at).json()["source"] == "https://example.com/a"
    assert real.post(at + "/source", {"source": ""}).status == 200
    assert real.post(at + "/delete").status == 200
    assert real.post(at + "/restore", {"as_": "Back.pdf"}).json()["title"] == "Back.pdf"


def test_a_text_is_given_as_text(real):
    page = sent(real, b"<html><script>alert(1)</script>\n</html>", "page.html")
    reply = real.get(f"{ACME}library/{page}/text")
    assert reply.json()["lines"] == ["<html><script>alert(1)</script>", "</html>"]
    assert reply.headers["Content-Type"].startswith("application/json")


# -- a file goes out ---------------------------------------------------------------------------


def shown(browser: Browser, id_: str, save: bool = False, **changed: Any) -> Reply:
    return browser.get(f"{ACME}library/{id_}/file{'?save=1' if save else ''}", **changed)


def policy(reply: Reply) -> dict[str, str]:
    parts = reply.headers["Content-Security-Policy"].split(";")
    return dict(part.strip().partition(" ")[::2] for part in parts)


def test_a_picture_is_shown_and_nothing_in_it_runs(real):
    photo = sent(real, PNG, "photo.png")
    svg = sent(real, b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>", "a.svg")
    before = len(runs())
    for id_, media in ((photo, "image/png"), (svg, "image/svg+xml")):
        reply = shown(real, id_)
        assert (reply.status, reply.headers["Content-Type"]) == (200, media)
        said = policy(reply)
        assert said["default-src"] == "'none'" and said["sandbox"] == ""
        assert said["frame-ancestors"] == "'none'" and "script-src" not in said
        assert reply.headers["X-Content-Type-Options"] == "nosniff"
        assert reply.headers["Content-Disposition"].startswith("inline")
    assert len(runs()) == before


@pytest.mark.parametrize(
    ("data", "name"), [(b"<html>", "a.html"), (PDF, "a.pdf"), (b"PK\3\4\0\1", "a.zip")]
)
def test_any_other_file_is_only_ever_a_download(real, data, name):
    id_ = sent(real, data, name)
    refused = shown(real, id_)
    assert (refused.status, refused.error["code"]) == (422, "NO_PREVIEW")
    reply = shown(real, id_, save=True)
    assert (reply.status, reply.body) == (200, data)
    assert reply.headers["Content-Type"] == "application/octet-stream"
    assert reply.headers["Content-Disposition"] == f"attachment; filename*=UTF-8''{name}"
    assert "sandbox" in policy(reply)


def test_a_download_has_the_files_own_name(real):
    id_ = sent(real, b"x", 'Größe "1"\r\nSet-Cookie: a.txt', title="A")
    said = shown(real, id_, save=True)
    assert said.headers["Set-Cookie"] is None
    disposition = said.headers["Content-Disposition"]
    assert "Gr%C3%B6%C3%9Fe%20%221%22" in disposition and "\n" not in disposition


def test_a_file_is_given_in_parts(real):
    data = bytes(range(256)) * 10_000
    id_ = sent(real, data, "a.bin")
    whole = shown(real, id_, save=True)
    assert whole.body == data and whole.headers["Accept-Ranges"] == "bytes"
    part = shown(real, id_, save=True, range="bytes=100-199")
    assert (part.status, part.body) == (206, data[100:200])
    assert part.headers["Content-Range"] == f"bytes 100-199/{len(data)}"
    none = shown(real, id_, save=True, range=f"bytes={len(data)}-")
    assert (none.status, none.body) == (416, b"")
    assert none.headers["Content-Range"] == f"bytes */{len(data)}"


@pytest.fixture
def opened(monkeypatch) -> list[IO[bytes]]:
    """Every file that is opened to be given to the page."""
    found, real_open = [], ScopedPath.open

    def noted(self, *args, **kwargs):
        file = real_open(self, *args, **kwargs)
        if kwargs.get("shared"):
            found.append(file)
        return file

    monkeypatch.setattr(ScopedPath, "open", noted)
    return found


def test_a_file_is_closed_once_it_was_given_or_refused(real, opened):
    id_ = sent(real, b"x" * 100, "a.bin")
    asked = [
        shown(real, id_, save=True),
        shown(real, id_, save=True, range="bytes=5-9"),
        shown(real, id_, save=True, range="bytes=100-"),
        shown(real, id_),
        real.get(f"/pdf/acme/{id_}"),
    ]
    assert [reply.status for reply in asked] == [200, 206, 416, 422, 422]
    assert len(opened) >= len(asked)
    until(lambda: all(file.closed for file in opened))


def test_a_browser_that_has_enough_leaves_no_file_open(real, opened):
    id_ = sent(real, b"x" * 30_000_000, "a.bin")
    with closing(socket.create_connection(("127.0.0.1", real.console.port))) as con:
        asked = f"GET {ACME}library/{id_}/file?save=1 HTTP/1.1\r\nHost: {real.console.host}\r\n"
        con.sendall(f"{asked}Cookie: {real.cookie}\r\n\r\n".encode())
        assert con.recv(1000)
    (path,) = on_disk()
    until(lambda: not real.console.answering)  # the request that gave it has ended
    assert opened and all(file.closed for file in opened)
    path.rename(path.with_name("b.bin"))
    assert real.get(ACME + "library").status == 200


def test_a_missing_file_and_one_there_never_was_are_not_found(real):
    id_ = sent(real, PDF, "a.pdf")
    on_disk()[0].unlink()
    for at in (f"{ACME}library/{id_}/file?save=1", f"/pdf/acme/{id_}"):
        gone = real.get(at)
        assert (gone.status, gone.error["code"]) == (404, "LIBRARY_FILE_MISSING")
    assert real.get("/pdf/acme/nothing").status == 404
    assert real.get(f"/pdf/none/{id_}").error["code"] == "LEVEL_NOT_FOUND"


@pytest.mark.parametrize("at", [f"{ACME}library/{{}}/file?save=1", "/pdf/acme/{}"])
def test_a_file_that_is_deleted_as_it_is_given_is_not_found(real, deleted_once_found, at):
    id_ = sent(real, PDF, "a.pdf")
    deleted_once_found("docs.library_open")
    gone = real.get(at.format(id_))
    assert (gone.status, gone.error["code"]) == (404, "LIBRARY_FILE_MISSING")
    assert gone.error["hint"]


# -- a PDF inside the page ---------------------------------------------------------------------


def test_a_pdf_has_an_address_of_its_own_that_the_page_may_frame(real):
    id_ = sent(real, PDF, "report.html")  # whatever its name says
    reply = real.get(f"/pdf/acme/{id_}")
    assert (reply.status, reply.body) == (200, PDF)
    assert reply.headers["Content-Type"] == "application/pdf"
    assert reply.headers["X-Content-Type-Options"] == "nosniff"
    assert reply.headers["Referrer-Policy"] == "no-referrer"
    said = policy(reply)
    assert said["frame-ancestors"] == "'self'" and said["default-src"] == "'none'"
    assert "script-src" not in said
    # and JupyterLab, through a page of the console's: test_labs.py
    origin = real.console.origin
    assert policy(real.get("/"))["frame-src"] == f"{origin}/pdf/ {origin}/lab/"
    assert real.get(f"/pdf/acme/{id_}", cookie=None).status == 403
    assert real.get(f"/pdf/acme/{id_}", sec_fetch_site="cross-site").status == 403
    assert real.post(f"/pdf/acme/{id_}").status == 405


@pytest.mark.parametrize(
    ("data", "name"),
    [(b"<html>", "a.pdf"), (PNG, "a.pdf"), (b"<svg xmlns='x'/>", "a.pdf"), (b"text", "a.pdf")],
)
def test_nothing_else_has_that_address(real, data, name):
    refused = real.get(f"/pdf/acme/{sent(real, data, name)}")
    assert (refused.status, refused.error["code"]) == (422, "NO_PREVIEW")
    assert policy(refused)["frame-ancestors"] == "'none'"


def test_no_other_answer_of_the_console_may_be_framed(real):
    """Every route there is, asked with an id that has a file and with one that has nothing: a new
    one is asked here as well."""
    id_ = sent(real, PNG, "photo.png")
    targets = {"/", "/l/acme/library", "/nothing", "/api/start", "/pdf/acme/", "/pdf/"}
    for route in ROUTES:
        base = {"level": ACME, "tenants": "/api/", "frame": "/pdf/acme/"}[route.of]
        for value in (id_, "nothing"):
            parts = route.path.split("/")
            targets.add(base + "/".join(value if part[0] == "{" else part for part in parts))
    assert len(targets) > len(ROUTES)
    for target in sorted(targets):
        assert policy(real.get(target))["frame-ancestors"] == "'none'", target
    assert [route.path for route in ROUTES if route.of == "frame"] == ["{id}"]
