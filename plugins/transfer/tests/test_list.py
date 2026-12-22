"""transfer.list: what a folder on the server holds, by name or pattern, and what a hostile
server's listing can't do."""

from __future__ import annotations

import pytest

from toft.testing import failed, ok, plan_of
from toft_transfer.server import Entry, Kind, Trouble

from .conftest import add_sftp
from .fakes import NOON, Node


def names(res) -> list[str]:
    return [f["name"] for f in ok(res).report["files"]]


def listing(s, **params):
    return s.dispatch("transfer.list", profile="bank", **params)


@pytest.fixture(autouse=True)
def held(server, bank) -> None:
    server.files = {
        "out/orders_1.csv": b"id\n1\n",
        "out/orders_2.csv": b"id\n2\n",
        "out/Notes.txt": b"",
        "out/old/orders_0.csv": b"",
        "/srv/drop/x.csv": b"x",
        "top.csv": b"t",
    }


def test_a_folder_s_files_with_their_size_and_time_and_its_folders(s, server):
    server.folders = {"out/old", "out/2026"}
    report = ok(listing(s, dir="out")).report
    assert report["files"][0] == {
        "name": "Notes.txt",
        "bytes": 0,
        "modified": "2026-12-02T12:00:00Z",
    }
    assert [f["name"] for f in report["files"]] == ["Notes.txt", "orders_1.csv", "orders_2.csv"]
    assert report["folders"] == ["2026", "old"] and report["matched"] == 3
    assert server.steps("open") == [] and server.open_connections == 0


def test_where_a_folder_starts(s, server):
    assert names(listing(s)) == ["top.csv"]  # the login's own folder
    assert names(listing(s, dir="/srv/drop/")) == ["x.csv"]
    add_sftp(s, "based", base_dir="out")
    assert names(s.dispatch("transfer.list", profile="based")) == [
        "Notes.txt", "orders_1.csv", "orders_2.csv",
    ]  # fmt: skip
    assert names(s.dispatch("transfer.list", profile="based", dir="old")) == ["orders_0.csv"]
    assert names(s.dispatch("transfer.list", profile="based", dir="/srv/drop")) == ["x.csv"]
    assert server.steps("folder") == [".", "/srv/drop", "out", "out/old", "/srv/drop"]


def test_a_name_or_a_pattern_keeps_what_it_matches_in_its_own_case(s, server):
    assert names(listing(s, dir="out", name="orders_*.csv")) == ["orders_1.csv", "orders_2.csv"]
    assert names(listing(s, dir="out", name="orders_[1].csv")) == ["orders_1.csv"]
    assert names(listing(s, dir="out", name="Notes.txt")) == ["Notes.txt"]
    res = ok(listing(s, dir="out", name="notes.txt"))
    assert res.report["files"] == []
    (warning,) = res.warnings
    assert warning.code == "NOTHING_MATCHES" and "Did you mean `Notes.txt`?" in warning.hint


def test_a_file_whose_name_holds_a_wildcard_hides_no_other(s, server):
    """`*`, `?` and `[` are always a pattern; [*] is the character itself."""
    server.files["out/*.csv"] = server.files["out/a[1].csv"] = b""
    everything = ["*.csv", "a[1].csv", "orders_1.csv", "orders_2.csv"]
    assert names(listing(s, dir="out", name="*.csv")) == everything
    assert names(listing(s, dir="out", name="[*].csv")) == ["*.csv"]
    assert names(listing(s, dir="out", name="a[[]1].csv")) == ["a[1].csv"]
    res = ok(listing(s, dir="out", name="a[1].csv"))
    assert res.report["files"] == [] and "write `a[[]1].csv`" in res.warnings[0].hint


def test_a_byte_that_is_no_utf_8_is_shown_and_given_as_x_and_its_digits(s, server):
    odd = ("out/caf\udce9.csv", "out/caf\udcea.csv", "out/caf\u00e9.csv", "ann\udce9e/x.csv")
    server.files = dict.fromkeys(odd, b"1")
    assert names(listing(s, dir="out")) == ["caf\u00e9.csv", r"caf\xe9.csv", r"caf\xea.csv"]
    assert names(listing(s, dir="out", name=r"caf\xE9.csv")) == [r"caf\xe9.csv"]
    assert len(names(listing(s, dir="out", name="caf?.csv"))) == 3
    assert names(listing(s, dir=r"ann\xe9e")) == ["x.csv"]
    # the bytes of a whole character are that character
    assert names(listing(s, dir="out", name=r"caf\xc3\xa9.csv")) == ["caf\u00e9.csv"]
    add_sftp(s, "based", base_dir=r"ann\xe9e")
    assert names(s.dispatch("transfer.list", profile="based")) == ["x.csv"]
    for bad in ({"name": "caf\udce9.csv"}, {"dir": "caf\udce9"}, {"dir": "\ud800"}):
        error = failed(listing(s, **bad), "INVALID_PARAMS")
        assert r"\xe9" in error.hint


def test_links_and_devices_are_named_in_a_warning_never_followed(s, server):
    server.files["out/latest.csv"] = Node(kind=Kind.LINK)
    server.files["out/tty"] = Node(kind=Kind.OTHER)
    res = ok(listing(s, dir="out"))
    assert "latest.csv" not in str(res.report)
    (warning,) = res.warnings
    assert warning.code == "LINKS_LEFT_OUT" and "latest.csv, tty" in warning.message


def test_a_folder_that_is_not_there_or_not_to_be_read(s, server):
    error = failed(listing(s, dir="nope"), "REMOTE_NOT_FOUND")
    assert "`nope`" in error.message and "toft transfer list bank" in error.hint
    server.fails["folder"] = Trouble.DENIED
    assert "'ann'" in failed(listing(s, dir="out"), "REMOTE_DENIED").message


@pytest.mark.parametrize(
    ("kind", "files", "folders"), [(Kind.FILE, 1503, 0), (Kind.FOLDER, 3, 1500)]
)
def test_a_long_listing_is_shortened_and_says_so(s, server, kind, files, folders):
    server.extra = [Entry(f"n{i:04}", kind, 1, NOON) for i in range(1500)]
    res = ok(listing(s, dir="out"))
    assert res.report["matched"] == files and len(res.report["files"]) == min(files, 1000)
    assert len(res.report["folders"]) == min(folders, 1000)
    (warning,) = res.warnings
    assert warning.code == "LIST_SHORTENED" and "--name" in warning.hint
    assert f"{files:_} file(s) and {folders:_} folder(s)" in warning.message


def test_a_listing_past_its_caps_is_refused(s, server):
    server.extra = [Entry(f"n{i}", Kind.FILE) for i in range(200_001)]
    error = failed(listing(s, dir="out"), "TOO_MANY_NAMES")
    assert "200_000" in error.message and "max_names" in error.hint
    server.fails["folder"] = Trouble.TOO_LONG
    error = failed(listing(s, dir="out"), "SFTP_TIMEOUT")
    assert "600 seconds" in error.message and "max_list_s" in error.hint


def test_what_an_entry_leaves_out_or_lies_about_is_shown_as_not_known(s, server):
    server.extra = [
        Entry("a", Kind.UNKNOWN, None, None),
        Entry("b", Kind.FILE, 2**64 - 1, 2**32 - 1),
        Entry("far", Kind.FILE, 1, 2**60),
        Entry("c\x1b\r\u202e.csv", Kind.FILE, 1, NOON),
    ]
    rows = {f["name"]: f for f in ok(listing(s, dir="out")).report["files"]}
    assert rows["a"] == {"name": "a", "bytes": None, "modified": None}
    assert rows["b"]["modified"] == "2106-02-07T06:28:15Z"
    assert rows["far"]["modified"] is None  # a time no calendar has
    assert "c???.csv" in rows  # nothing that moves a cursor, and the pattern that matches it
    assert names(listing(s, dir="out", name="c???.csv")) == ["c???.csv"]


@pytest.mark.parametrize(
    ("params", "says"),
    [
        ({"dir": "C:/Program Files/Git/out"}, "Git Bash"),
        ({"dir": "out\nx"}, "control"),
        ({"dir": "out", "name": "a/b.csv"}, "dir="),
        ({"dir": "out", "name": ""}, "pattern"),
        ({"dir": "out", "name": ".."}, "pattern"),
        ({"dir": "out", "name": "a\x00b"}, "pattern"),
    ],
)
def test_a_folder_or_name_no_server_has_is_refused_while_planning(s, server, params, says):
    error = failed(listing(s, **params), "INVALID_PARAMS")
    assert says in error.message + error.hint and server.seen == []


def test_the_list_is_a_job_of_the_profile_s_feature(s, server):
    assert plan_of(s, "transfer.list", profile="bank").features == ("transfer", "transfer[sftp]")
    assert server.seen == []
