"""storage.browse: what is in a folder of a scope, folders first, each with its size and when it
changed. It reaches nothing outside the scope, follows a link only to a place inside it, and lists
what it can't open as that, so one bad entry breaks only itself. `storage.show --size` sizes a
scope the same way."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import browsing
from toft.storage.catalog import StorageCatalog

from .conftest import as_, err, ok
from .test_paths import BAD_NAMES, ESCAPES

WHEN = 1_790_000_000  # 2026-09-21T14:13:20 UTC


@pytest.fixture
def work(d, files) -> Path:
    ok(d.dispatch("storage.create", scope="work"))
    folder = files / "work"
    (folder / "raw/2026").mkdir(parents=True)
    (folder / "Archive").mkdir()
    for name, text in (
        ("notes.txt", b"nothing"),
        ("B.csv", b"id\n"),
        (".env", b""),
        ("a.csv", b"i"),
    ):
        (folder / name).write_bytes(text)
        os.utime(folder / name, (WHEN, WHEN))
    return folder


def browse(d, scope="work", **params):
    return ok(d.dispatch("storage.browse", scope=scope, **params))


def names(d, scope="work", **params) -> list[str]:
    return [e["name"] for e in browse(d, scope, **params)["entries"]]


def test_a_folder_lists_its_folders_first_then_its_files_by_name_in_any_case(d, work):
    got = browse(d)
    assert [(e["name"], e["kind"], e["bytes"]) for e in got["entries"]] == [
        ("Archive", "folder", None),
        ("raw", "folder", None),
        (".env", "file", 0),
        ("a.csv", "file", 1),
        ("B.csv", "file", 3),
        ("notes.txt", "file", 7),
    ]
    assert got["entries"][3]["modified"] == "2026-09-21T14:13:20.000+00:00"
    assert (got["scope"], got["dir"], got["total"], got["more"]) == ("work", "", 6, False)


def test_a_folder_says_how_many_entries_it_has_and_a_file_does_not(d, work, link, monkeypatch):
    link(work / "latest", work / "raw")
    assert [(e["name"], e["entries"]) for e in browse(d)["entries"]][:3] == [
        ("Archive", 0), ("raw", 1), (".env", None),
    ]  # fmt: skip
    assert {e["name"]: e["entries"] for e in browse(d)["entries"]}["latest"] is None
    for n in range(5):
        (work / f"Archive/{n}").write_bytes(b"")
    monkeypatch.setattr(browsing, "COUNTED", 4)  # a folder of millions is counted no further
    assert browse(d, name="archive")["entries"][0]["entries"] == 4


def test_a_folder_in_it_is_listed_by_its_path_whichever_slashes_it_has(d, work):
    (work / "raw/2026/x.csv").write_bytes(b"1")
    for dir in ("raw/2026", "raw\\2026", "./raw//2026/"):
        got = browse(d, dir=dir)
        assert (got["dir"], [e["name"] for e in got["entries"]]) == ("raw/2026", ["x.csv"])
    assert names(d, dir="raw") == ["2026"] and names(d, dir="Archive") == []


def test_a_large_folder_is_listed_a_part_at_a_time_and_by_part_of_a_name(d, work):
    for n in range(120):
        (work / f"raw/f{n:03}.csv").write_bytes(b"")
    first = browse(d, dir="raw", limit=50)
    assert (len(first["entries"]), first["total"], first["more"]) == (50, 121, True)
    more = browse(d, dir="raw", limit=100)
    assert more["entries"][:50] == first["entries"]
    found = browse(d, dir="raw", name="F11", limit=5)
    assert [e["name"] for e in found["entries"]] == [f"f11{n}.csv" for n in range(5)]
    assert (found["total"], found["more"]) == (10, True)
    assert names(d, dir="raw", name="*9.csv", limit=3) == ["f009.csv", "f019.csv", "f029.csv"]
    for limit in (0, -1, browsing.MOST + 1):
        err(d.dispatch("storage.browse", scope="work", limit=limit), "INVALID_PARAMS")


@pytest.mark.parametrize("dir", ESCAPES)
def test_every_path_that_leaves_the_scope_is_refused(d, work, dir):
    err(d.dispatch("storage.browse", scope="work", dir=dir), "PATH_OUTSIDE_SCOPE")


@pytest.mark.parametrize("dir", [*BAD_NAMES, "raw\0", "x" * 300, "raw /2026"])
def test_a_name_no_file_may_have_is_refused(d, work, dir):
    error = err(d.dispatch("storage.browse", scope="work", dir=dir), "INVALID_NAME")
    assert dir not in error.message + error.hint


def test_what_is_not_there_or_no_folder_says_so(d, work):
    error = err(d.dispatch("storage.browse", scope="work", dir="rav"), "FILE_NOT_FOUND")
    assert "`raw`" in error.hint
    err(d.dispatch("storage.browse", scope="work", dir="a.csv"), "NOT_A_FOLDER")
    err(d.dispatch("storage.browse", scope="work", dir="a.csv/x"), "FILE_NOT_FOUND")
    err(d.dispatch("storage.browse", scope="nope"), "SCOPE_NOT_FOUND")
    for scope in ("../beta", "C:/x", "..", "beta/../work"):
        err(d.dispatch("storage.browse", scope=scope), "INVALID_NAME")


def test_a_scope_whose_folder_is_gone_says_so_and_how_to_go_on(d, files):
    ok(d.dispatch("storage.create", scope="work"))
    (files / "work").rmdir()
    error = err(d.dispatch("storage.browse", scope="work"), "SCOPE_FOLDER_MISSING")
    assert "toft storage trash work" in error.hint
    shown = d.dispatch("storage.show", scope="work", size=True)
    assert ok(shown)["bytes"] == 0
    assert [w.code for w in shown.warnings] == ["SCOPE_FOLDER_MISSING"]


def test_a_link_that_leads_out_is_listed_as_one_and_never_entered(
    d, work, tmp_path, link, link_kind
):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"marker")
    link(work / "out", outside, link_kind)
    (row,) = [e for e in browse(d)["entries"] if e["name"] == "out"]
    assert (row["kind"], row["bytes"]) == ("link", None)
    result = d.dispatch("storage.browse", scope="work", dir="out")
    err(result, "PATH_OUTSIDE_SCOPE")
    assert "secret" not in str(result) and str(outside) not in str(result)
    assert ok(d.dispatch("storage.show", scope="work", size=True))["bytes"] < 1000


def test_a_link_is_followed_only_to_a_place_in_the_scope_and_never_counted(
    d, work, link, link_kind
):
    before = ok(d.dispatch("storage.show", scope="work", size=True))["bytes"]
    (work / "raw/2026/big.csv").write_bytes(b"x" * 5000)
    link(work / "latest", work / "raw/2026", link_kind)
    (entry,) = browse(d, name="latest")["entries"]
    assert (entry["kind"], entry["bytes"]) == ("link", None)
    assert names(d, dir="latest") == ["big.csv"]  # as every operation takes such a path
    counted = ok(d.dispatch("storage.show", scope="work", size=True))["bytes"]
    assert before + 5000 <= counted < before + 10_000  # once: not by the link too
    trashed = ok(d.dispatch("storage.trash", scope="work", path="latest"))
    assert trashed["bytes"] < 5000 and (work / "raw/2026/big.csv").exists()


def test_a_file_that_is_being_written_shows_what_is_in_it(d, work):
    """Windows keeps the size in the folder's entry as it was until the file is closed."""
    with (work / "import.csv").open("wb", buffering=0) as writing:
        writing.write(b"x" * 5000)
        (entry,) = browse(d, name="import")["entries"]
        assert entry["bytes"] == 5000


def test_a_scope_whose_own_folder_is_a_link_is_refused(d, files, home, link, link_kind):
    ok(d.dispatch("storage.create", scope="work"))
    (files / "work").rmdir()
    beta = home / "tenants/beta/files"
    beta.mkdir(parents=True, exist_ok=True)
    (beta / "plan.txt").write_bytes(b"1")
    link(files / "work", beta, link_kind)
    err(d.dispatch("storage.browse", scope="work"), "PATH_OUTSIDE_SCOPE")
    err(d.dispatch("storage.show", scope="work", size=True), "PATH_OUTSIDE_SCOPE")


def test_a_temp_scope_is_listed_and_shown_never_browsed(d, work):
    made = as_(d, "notes", "storage.temp_create", purpose="test", session=d.session_id)
    err(d.dispatch("storage.browse", scope=ok(made)["scope"]), "TEMP_MANAGED")


def test_every_other_kind_is_browsed_by_anyone(d, files):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(d.dispatch("dataset.write", scope="erp", relative="orders/part-0.parquet"))
    ok(d.dispatch("notes.write", scope="notes", relative="today.md"))
    assert names(d, "erp") == ["orders", "lake.toml"]
    assert names(d, "notes") == ["today.md"]


def test_names_are_given_as_they_are(d, work):
    odd = ["é.txt", "a\u202egnp.exe", "'; rm -rf ~; '", "n" * 246 + ".txt"]
    odd += ["<img src=x onerror=alert(1)>"] if sys.platform != "win32" else []
    for name in odd:
        (work / "Archive" / name).write_bytes(b"")
    assert sorted(names(d, dir="Archive")) == sorted(odd)


def test_a_name_toft_cannot_open_is_listed_with_why(d, work):
    decomposed = "e\u0301t"  # as macOS writes it
    (work / "raw" / decomposed).mkdir()
    (row,) = [e for e in browse(d, dir="raw")["entries"] if e["name"] == decomposed]
    assert row["kind"] == "folder" and "NFC" in row["why"]
    (plain,) = [e for e in browse(d, dir="raw")["entries"] if e["name"] == "2026"]
    assert plain["why"] is None


def test_a_folder_the_disk_fails_to_list_says_so_too(d, work, locked):
    locked(work / "raw", OSError, 5)
    error = err(d.dispatch("storage.browse", scope="work", dir="raw"), "FOLDER_UNREADABLE")
    assert "elsewhere" not in str(error)


def test_a_folder_that_cannot_be_read_says_so_and_its_size_is_what_the_rest_takes(d, work, locked):
    (work / "raw/2026/x.csv").write_bytes(b"12345")
    locked(work / "raw/2026")
    (shut,) = browse(d, dir="raw")["entries"]
    assert (shut["name"], shut["entries"]) == ("2026", None)
    error = err(d.dispatch("storage.browse", scope="work", dir="raw/2026"), "FOLDER_UNREADABLE")
    assert "elsewhere" not in str(error)
    shown = d.dispatch("storage.show", scope="work", size=True)
    assert ok(shown)["bytes"] == 11 and shown.report["unread"] == 1
    assert [w.code for w in shown.warnings] == ["SIZE_INCOMPLETE"]
    assert "elsewhere" not in str(shown.warnings)


def test_a_size_holds_no_catalog(d, work, monkeypatch):
    """While a scope's bytes are counted, which may take minutes, no catalog is open, and
    another call changes it."""
    open_now, seen = [], []
    real, enter, leave = os.scandir, StorageCatalog.__enter__, StorageCatalog.__exit__
    monkeypatch.setattr(StorageCatalog, "__enter__", lambda c: open_now.append(c) or enter(c))
    monkeypatch.setattr(StorageCatalog, "__exit__", lambda c, *e: open_now.remove(c) or leave(c))

    def scandir(path):
        if not seen and Path(path).name == "raw":
            seen.append(list(open_now))
            ok(d.dispatch("storage.create", scope="meanwhile"))
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    assert ok(d.dispatch("storage.show", scope="work", size=True))["bytes"] == 11
    assert seen == [[]]


# -- all that a place holds ------------------------------------------------------------------------


def contents(d, path="", scope="work") -> dict:
    return ok(d.read("storage.contents", scope=scope, path=path))


def test_a_place_holds_all_that_is_below_it_as_it_is_now(d, work):
    (work / "raw/2026/x.csv").write_bytes(b"12345")
    os.utime(work / "raw/2026/x.csv", ns=(WHEN, WHEN * 10**9 + 7 * 10**6))
    said = contents(d, "raw")
    assert (said["kind"], said["more"]) == ("folder", False)
    assert said["scope_id"] == ok(d.dispatch("storage.show", scope="work"))["id"]
    assert said["held"] == {
        "2026": ("folder", 0, 0),
        "2026/x.csv": ("file", 5, WHEN * 10**9 + 7 * 10**6),  # a change in the same second, too
    }
    assert contents(d, "raw/2026/x.csv")["held"] == {"": said["held"]["2026/x.csv"]}
    whole = contents(d)["held"]
    assert {"notes.txt", "raw", "raw/2026/x.csv", "Archive", ".env"} <= set(whole)


def test_a_link_in_it_is_itself_and_never_entered(d, work, tmp_path, link, link_kind):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"marker")
    link(work / "raw/out", outside, link_kind)
    held = contents(d, "raw")["held"]
    assert held["out"][0] == "link" and "secret" not in str(held)
    alone = contents(d, "raw/out")
    assert alone["kind"] == "link" and alone["held"] == {"": held["out"]}


def test_more_than_one_look_takes_in_is_said_and_not_a_part_of_it(d, work, monkeypatch):
    (work / "raw/2026/x.csv").write_bytes(b"1")
    monkeypatch.setattr(browsing, "LOOKED_THROUGH", 2)
    assert contents(d, "raw")["more"] is False
    (work / "raw/2026/y.csv").write_bytes(b"1")
    said = contents(d, "raw")
    assert (said["more"], said["held"], said["looked_through"]) == (True, None, 2)


def test_what_can_not_be_looked_through_says_so(d, work, locked):
    error = err(d.read("storage.contents", scope="work", path="rav"), "FILE_NOT_FOUND")
    assert "`raw`" in error.hint
    err(d.read("storage.contents", scope="work", path="../x"), "PATH_OUTSIDE_SCOPE")
    err(d.read("storage.contents", scope="nope"), "SCOPE_NOT_FOUND")
    locked(work / "raw/2026")
    err(d.read("storage.contents", scope="work"), "FOLDER_UNREADABLE")


def test_browsing_reads_personal_from_a_tenant_and_makes_nothing_there(home):
    personal = TenantContext.at(home, "personal", read_only=True)
    with Dispatcher(personal, {}, NullRunStore()) as d:
        d.register(STORAGE)
        err(d.read("storage.browse", scope="work"), "SCOPE_NOT_FOUND")
        assert ok(d.read("storage.list")) == {"scopes": []}
        assert ok(d.read("storage.trash_list")) == {"trash": [], "trash_days": 7}
    assert not (home / "personal/catalogs/storage.sqlite").exists()
