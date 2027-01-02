"""Screen 26, Tools: a kit as a zip for another computer (ticket 154). What a page is told of the
zips, how it has one made and stopped, and how the browser saves one."""

from __future__ import annotations

import io
import json
import threading
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import IO, Any

import pytest
from toft_kit import downloads

from toft.console.screens import base
from toft.console.transfers import Going
from toft.contracts import ExecutionResult
from toft.core.errors import ErrorCategory
from toft.core.locks import LockFolder, unlock
from toft.core.tenant import toft_home
from toft.dispatch import programs
from toft.session import Session, TenantCommands
from toft.testing import clock_at

from .conftest import Browser, Setup, failed, result
from .test_commands import ended

ACME = "/api/levels/acme/"
ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
ROW = {
    "id": ID, "kit": "csvdoctor", "size": "box", "system": "windows",
    "file": "csvdoctor-box-windows.zip", "bytes": 27_000_000, "weighs": "25.7 MiB",
    "run": r".\run.cmd", "made_at": "2027-01-02T09:00:00+01:00", "last_day": "2027-01-09",
}  # fmt: skip
MAKING = {
    "kit": "csvdoctor", "size": "box", "system": "windows", "run_id": "R1", "step": "downloading",
    "parts": [{"part": "uv", "system": "windows", "bytes": 9, "state": "coming", "got": 3}],
}  # fmt: skip


def ask_for(browser: Browser, once: str = "a", **said: Any) -> Any:
    return browser.post(ACME + "zips", {"kit": "csvdoctor", "size": "slim", "once": once} | said)


# -- what there is, and what is made ---------------------------------------------------------------


def test_a_page_reads_the_zips_that_toft_has_and_that_is_no_run(start):
    up = start({"toolkit.zips": {"zips": [ROW]}})
    assert up.browser.get(ACME + "zips").json() == {"zips": [ROW], "making": None, "warnings": []}
    assert up.calls == [("read", "toolkit.zips", {})]


@pytest.mark.parametrize("waits", [True, False])
def test_it_says_whether_this_console_can_stop_what_is_made(start, monkeypatch, waits):
    # a terminal's is stopped there: its process alone has the program that downloads
    monkeypatch.setattr(programs, "waiting", lambda run_id: waits and run_id == "R1")
    up = start({"toolkit.zips": {"zips": [], "making": MAKING}})
    said = up.browser.get(ACME + "zips").json()
    assert said["making"] == {**MAKING, "can_cancel": waits}


def test_the_sizes_of_a_kit_are_asked_for_beside_the_page(start):
    sizes = {"kit": "csvdoctor", "sizes": [{"size": "slim", "system": None, "bytes": 9}]}
    up = start({"toolkit.zip_sizes": sizes})
    assert up.browser.get(ACME + "kits/csvdoctor/sizes").json() == {**sizes, "warnings": []}
    assert up.calls == [("read", "toolkit.zip_sizes", {"name": "csvdoctor"})]


@pytest.mark.parametrize(
    ("path", "operation"),
    [
        ("kits/csvdoctor/sizes", "toolkit.zip_sizes"),
        (f"zips/{ID}", "toolkit.zip_open"),
        (f"zips/{ID}/file", "toolkit.zip_open"),
    ],
)
def test_no_other_page_waits_while_files_are_read(start, path, operation):
    """The sizes ask git, and the hash of a zip is taken over all of it: 45 MiB and more."""
    begun, go = threading.Event(), threading.Event()

    def slow(session: Any, **_: Any) -> ExecutionResult:
        begun.set()
        assert go.wait(30)
        return failed(operation, "ZIP_NOT_FOUND", ErrorCategory.NOT_FOUND)

    up = start({operation: slow, "toolkit.zips": {"zips": [ROW]}})
    with ThreadPoolExecutor(1) as beside:
        asked = beside.submit(up.browser.get, ACME + path)
        try:
            assert begun.wait(30)
            assert up.browser.get(ACME + "zips").json()["zips"] == [ROW]
            assert not asked.done()
        finally:
            go.set()
        assert asked.result(30).status == 404


# -- one is made -----------------------------------------------------------------------------------


@pytest.fixture
def slow(start) -> Iterator[tuple[Setup, threading.Event]]:
    """A console whose zips wait until the event is set."""
    go = threading.Event()

    def made(session: Any, **params: Any) -> ExecutionResult:
        assert go.wait(30)
        return result("toolkit.zip", {**ROW, "already": False})

    yield start({"toolkit.zip": made}), go
    go.set()


def test_a_zip_is_started_and_the_page_waits_for_nothing(slow):
    up, go = slow
    first = ask_for(up.browser, size="box", system="windows").json()["started"]
    assert up.browser.get(f"{ACME}started/{first}").json()["ended"] is False
    go.set()
    assert ended(up.browser, first)["report"]["file"] == ROW["file"]
    calls = [params for _, name, params in up.calls if name == "toolkit.zip"]
    assert calls == [{"name": "csvdoctor", "size": "box", "system": "windows"}]


def test_two_pages_that_ask_for_the_same_zip_have_it_made_once(slow):
    up, _ = slow
    first = ask_for(up.browser, size="box", system="linux").json()["started"]
    assert ask_for(up.browser, size="box", system="linux").json()["started"] == first
    other = ask_for(up.browser, once="b", size="box", system="linux")
    assert other.json()["started"] == first
    for n, said in enumerate(({"system": "windows"}, {"size": "package"}, {"kit": "jsonflatten"})):
        differs = {"size": "box", "system": "linux"} | said
        assert ask_for(up.browser, once=f"c{n}", **differs).json()["started"] != first
    assert ask_for(up.browser, once="").status == 400


# -- over toft's own toolkit -----------------------------------------------------------------------


def make(browser: Browser, **said: Any) -> dict[str, Any]:
    done = ended(browser, ask_for(browser, **said).json()["started"])
    assert done["status"] == "success", done["errors"]
    return done["report"]


def runs() -> list[str]:
    with Session("acme", record=False, runs=False) as s:
        found = s.dispatch("runs.list", limit=100).raise_for_error().report["runs"]
    return [one["operation"] for one in found]


def test_the_browser_saves_it_under_its_own_name_and_reading_it_is_no_run(real):
    made = make(real)
    there = real.get(ACME + "zips").json()
    assert [one["id"] for one in there["zips"]] == [made["id"]] and there["making"] is None
    at = f"{ACME}zips/{made['id']}"
    assert real.get(at).json() | {"warnings": []} == {
        "id": made["id"], "name": "csvdoctor-slim.zip", "bytes": made["bytes"],
        "media": "application/zip", "warnings": [],
    }  # fmt: skip
    saved = real.get(at + "/file")
    assert saved.status == 200 and len(saved.body) == made["bytes"]
    named = saved.headers["Content-Disposition"]
    assert named == "attachment; filename*=UTF-8''csvdoctor-slim.zip"
    assert "sandbox" in saved.headers["Content-Security-Policy"]
    with zipfile.ZipFile(io.BytesIO(saved.body)) as z:
        assert "csvdoctor/csvdoctor.py" in z.namelist() and z.testzip() is None
    assert real.get(at + "/file", range="bytes=0-1").body == b"PK"
    assert runs() == ["toolkit.zip"]


def test_a_zip_goes_to_the_page_of_this_console_alone(real):
    at = f"{ACME}zips/{make(real)['id']}"
    refused = real.get(at + "/file", cookie=None)
    assert (refused.status, refused.error["code"]) == (403, "NO_TOKEN")
    for path in (ACME + "zips", at + "/delete"):
        # no body: it is refused before one is read, and Windows resets a connection with bytes left
        refused = real.ask("POST", path, origin="http://evil.example")
        assert (refused.status, refused.error["code"]) == (403, "ANOTHER_SITE")
    assert len(real.get(ACME + "zips").json()["zips"]) == 1


def test_one_is_deleted_early_and_its_address_gives_nothing_any_more(real):
    at = f"{ACME}zips/{make(real)['id']}"
    gone = real.post(at + "/delete").json()
    assert (gone["file"], gone["kit"]) == ("csvdoctor-slim.zip", "csvdoctor")
    assert real.get(ACME + "zips").json()["zips"] == []
    for path in (at, at + "/file"):
        refused = real.get(path)
        assert (refused.status, refused.error["code"]) == (404, "ZIP_NOT_FOUND")
    assert runs() == ["toolkit.zip_delete", "toolkit.zip"]


def test_one_that_something_changed_is_not_saved(real):
    made = make(real)
    (path,) = (toft_home() / "tenants" / "acme").rglob(made["file"])
    path.write_bytes(b"x" * made["bytes"])
    for at in (f"zips/{made['id']}", f"zips/{made['id']}/file"):
        refused = real.get(ACME + at)
        assert (refused.status, refused.error["code"]) == (409, "ZIP_NOT_WHOLE")
        assert "toft toolkit zip csvdoctor" in refused.error["hint"]
    assert make(real, once="b")["already"] is False


def test_one_can_be_deleted_while_the_browser_saves_it(real, monkeypatch):
    made = make(real)
    (path,) = (toft_home() / "tenants" / "acme").rglob(made["file"])

    def given(opened: IO[bytes], *args: Any, **how: Any) -> Going:
        path.unlink()  # Windows refuses it while the file is open, but for one that shares it
        return Going(opened, *args, **how)

    monkeypatch.setattr(base, "Going", given)
    saved = real.get(f"{ACME}zips/{made['id']}/file")
    assert saved.status == 200 and len(saved.body) == made["bytes"] and not path.exists()


def test_one_that_is_deleted_as_it_is_given_is_not_found(real, deleted_once_found):
    id_ = make(real)["id"]
    deleted_once_found("toolkit.zip_open")
    gone = real.get(f"{ACME}zips/{id_}/file")
    assert (gone.status, gone.error["code"]) == (404, "ZIP_NOT_FOUND") and gone.error["hint"]


def test_after_its_seven_days_it_is_there_no_more(real):
    with clock_at(datetime(2027, 1, 4, 9, 30).astimezone()) as clock:
        at = f"{ACME}zips/{make(real)['id']}/file"
        clock.move(days=7)
        assert real.get(at).status == 200
        clock.move(days=1)
        assert real.get(at).error["code"] == "ZIP_NOT_FOUND"
        assert real.get(ACME + "zips").json()["zips"] == []


def test_an_archived_level_makes_none_and_still_gives_what_it_has(real):
    id_ = make(real)["id"]
    with TenantCommands() as commands:
        commands.dispatch("tenant.archive", name="acme").raise_for_error()
    done = ended(real, ask_for(real, once="b", size="package").json()["started"])
    assert [one["code"] for one in done["errors"]] == ["TENANT_ARCHIVED"]
    assert real.get(ACME + "kits/csvdoctor/sizes").status == 200
    assert real.get(f"{ACME}zips/{id_}/file").status == 200
    refused = real.post(f"{ACME}zips/{id_}/delete")
    assert (refused.status, refused.error["code"]) == (403, "TENANT_ARCHIVED")


def test_a_kit_that_is_not_there_is_named_by_the_closest_one(real):
    refused = real.get(ACME + "kits/csvdocter/sizes")
    assert refused.status == 404 and "csvdoctor" in refused.error["hint"]


def test_what_a_toft_of_before_makes_is_seen_and_stopped_where_it_was_started(real):
    """A terminal's zip that began before an update: its word does not name the run."""
    before = {name: said for name, said in MAKING.items() if name != "run_id"}
    make(real)  # the toolkit has a folder there
    with Session("acme", record=False, runs=False) as s:
        its = Path(s.dispatch("storage.path", scope="toolkit").raise_for_error().report["path"])
        gate = LockFolder.of(s.context, "toolkit", "zips").take_gate()
    assert gate is not None
    try:
        (its / "cache").mkdir(parents=True)
        word = json.dumps({"schema_version": 1, **before})
        (its / "cache" / "making.json").write_text(word, encoding="utf-8")
        said = real.get(ACME + "zips")
    finally:
        unlock(gate)
    assert said.status == 200, said.error
    assert said.json()["making"] == {**before, "run_id": None, "can_cancel": False}


@pytest.fixture
def held_download(monkeypatch) -> Iterator[Callable[[], bool]]:
    """uv's releases, on 127.0.0.1: half of an archive comes, and the rest never does. What this
    gives waits for that half."""
    half, go = threading.Event(), threading.Event()

    class Answers(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", "2000")
            self.end_headers()
            self.wfile.write(b"u" * 1000)
            half.set()
            go.wait(60)

        def log_message(self, *args: Any) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Answers) as up:
        up.daemon_threads = True
        threading.Thread(target=up.serve_forever, daemon=True).start()
        monkeypatch.setattr(downloads, "UV_RELEASES", f"http://127.0.0.1:{up.server_port}")
        yield lambda: half.wait(30)
        go.set()
        up.shutdown()


def test_toft_stops_what_it_downloads_for_a_page(real, held_download):
    said = ask_for(real, size="box", system="linux").json()["started"]
    assert held_download()
    making = real.get(ACME + "zips").json()["making"]
    assert (making["kit"], making["size"], making["can_cancel"]) == ("csvdoctor", "box", True)
    assert real.post(f"{ACME}runs/{making['run_id']}/cancel").json()["status"] == "cancelled"
    done = ended(real, said)
    assert done["status"] == "cancelled"
    there = real.get(ACME + "zips").json()
    assert there["zips"] == [] and there["making"] is None
