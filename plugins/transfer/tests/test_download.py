"""transfer.download: the files a name or a pattern matches, each compared with the size the
server says and moved into place by storage; and what a server's odd names, wrong sizes and
broken connections can't do."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import toft_transfer
from toft.contracts import ExecutionResult, Status
from toft.core.classification import Classification
from toft.core.shell import word
from toft.core.tenant import toft_home
from toft.dispatch import files as dispatch_files
from toft.testing import add_profile, failed, fill_disk, inline_session, ok, plan_of
from toft_transfer.server import Entry, Kind, ServerFailed, Trouble

from .conftest import SECRET, SETTINGS, add_sftp
from .fakes import NOON, Node

DATA = bytes(range(256)) * 4


def exports() -> Path:
    return toft_home() / "tenants" / "t" / "files" / "exports"


def written() -> dict[str, bytes]:
    root = exports()
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def temp_files() -> list[Path]:
    return [p for p in toft_home().rglob("temp/scopes/*/*") if p.is_file()]


def download(s, name: str, **params) -> ExecutionResult:
    given = {"to_scope": "exports", "dir": "out", **params}
    return s.dispatch("transfer.download", profile="bank", name=name, **given)


def rows(res: ExecutionResult) -> dict[str, str]:
    """What each file of the report became, by the server's name for it."""
    return {f["source"]: f["action"] for f in res.report.get("files", ())}


@pytest.fixture(autouse=True)
def held(server, bank, out) -> None:
    server.files = {
        "out/orders_1.csv": b"id\n1\n",
        "out/orders_2.csv": b"id\n2\n",
        "out/report.xlsx": DATA,
    }


def test_one_file_with_its_size_and_sha256(s, server):
    res = ok(download(s, "report.xlsx", to_dir="in/{date}"))
    (row,) = res.report["files"]
    assert row == {
        "source": "report.xlsx", "to_scope": "exports", "to_dir": row["to_dir"],
        "to_name": "report.xlsx", "size": len(DATA), "sha256": hashlib.sha256(DATA).hexdigest(),
        "action": "written",
    }  # fmt: skip
    assert written() == {f"{row['to_dir']}/report.xlsx": DATA}
    assert res.classification == "internal" and temp_files() == []
    assert (res.report["matched"], res.report["bytes"]) == (1, len(DATA))
    assert server.steps("folder") == []  # one file's folder need not be listed
    assert server.open_connections == 0


def test_every_file_a_pattern_matches(s, server):
    server.files["out/old/orders_0.csv"] = b"in a folder below: not matched"
    res = ok(download(s, "orders_*.csv", to_name="{stem}_{date}{ext}"))
    assert [f["source"] for f in res.report["files"]] == ["orders_1.csv", "orders_2.csv"]
    assert sorted(written().values()) == [b"id\n1\n", b"id\n2\n"]
    assert all(name.startswith("orders_") and "_2" in name for name in written())
    assert (res.report["matched"], res.report["bytes"]) == (2, 10)


def test_the_plan_grants_one_folder_and_connects_to_nothing(s, server):
    plan = plan_of(
        s, "transfer.download", profile="bank", dir="out", name="*", to_scope="exports", to_dir="in"
    )
    assert plan.features == ("transfer", "transfer[sftp]")
    (grant,) = plan.deferred
    assert (grant.call.operation, grant.path_under) == ("storage.write_file", "in")
    assert server.seen == []


def test_a_level_the_scope_does_not_take_is_refused_before_a_byte(s, server):
    add_profile(
        s, "hr", "sftp", secret=SECRET, settings=SETTINGS, classification="confidential"
    )  # fmt: skip
    call = {"profile": "hr", "dir": "out", "name": "*", "to_scope": "exports"}
    error = failed(s.dispatch("transfer.download", **call), "CLASSIFICATION_BLOCKED")
    assert "profile hr" in error.hint and server.seen == []
    res = ok(s.dispatch("transfer.download", **call, allow_classification="confidential"))
    assert res.classification == Classification.CONFIDENTIAL


# -- a file already there -------------------------------------------------------------------------


def test_fail_lists_the_files_already_there_and_reads_none(s, server):
    ok(download(s, "orders_1.csv"))
    ok(download(s, "report.xlsx"))
    server.seen.clear()
    error = failed(download(s, "orders_1.csv"), "FILE_EXISTS")  # named: known while planning
    assert "orders_1.csv" in error.message and server.seen == []
    error = failed(download(s, "*"), "FILE_EXISTS")
    assert "2 file(s)" in error.message and "orders_1.csv, report.xlsx" in error.message
    assert server.steps("open") == [] and len(written()) == 2


def test_skip_downloads_only_the_rest(s, server):
    ok(download(s, "orders_1.csv"))
    server.files["out/orders_1.csv"] = b"newer"
    server.seen.clear()
    res = ok(download(s, "orders_*", if_exists="skip"))
    assert server.steps("open") == ["out/orders_2.csv"]
    assert rows(res) == {"orders_1.csv": "skipped", "orders_2.csv": "written"}
    assert res.report["bytes"] == 5  # what came
    assert written()["orders_1.csv"] == b"id\n1\n"
    assert set(rows(ok(download(s, "orders_*", if_exists="skip"))).values()) == {"skipped"}


def test_overwrite_replaces_them(s, server):
    ok(download(s, "orders_*"))
    server.files["out/orders_1.csv"] = b"newer"
    res = ok(download(s, "orders_*", if_exists="overwrite"))
    assert {f["action"] for f in res.report["files"]} == {"overwritten"}
    assert written()["orders_1.csv"] == b"newer"


def test_a_dry_run_asks_the_server_nothing_and_writes_nothing(s, server):
    report = ok(download(s, "report.xlsx", to_dir="in", dry_run=True)).report
    assert report["would_write"] == [
        {"source": "report.xlsx", "to_scope": "exports", "to_dir": "in", "to_name": "report.xlsx"}
    ]
    res = ok(download(s, "orders_*.csv", dry_run=True))
    assert res.report["would_write"][0]["to_name"] is None
    (warning,) = res.warnings
    assert warning.code == "FILES_NOT_KNOWN"
    assert f"toft transfer list bank out --name {word('orders_*.csv')}" in warning.hint
    ok(download(s, "report.xlsx"))
    failed(download(s, "report.xlsx", dry_run=True), "FILE_EXISTS")  # as the real one is
    server.seen.clear()
    failed(download(s, "a/b", dry_run=True), "INVALID_PARAMS")
    assert server.seen == []


def test_a_call_in_a_dry_run_fetches_no_secret_and_needs_no_driver(s):
    """Another call's dry run plans this one, whose own params say nothing of it."""
    call = {"profile": "bank", "dir": "out", "name": "*", "to_scope": "exports"}
    real = plan_of(s, "transfer.download", **call)
    assert [a for a in real.answers if a.secret] and "transfer[sftp]" in real.features
    dry = plan_of(s, "transfer.download", dry_run=True, **call)
    assert not [a for a in dry.answers if a.secret] and "transfer[sftp]" not in dry.features


# -- a server's names -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "name", "said"),
    [
        ("..\\..\\win.ini", "win.ini", None),
        ("../../etc/passwd", "passwd", None),
        ("C:\\Users\\x.csv", "x.csv", None),
        ("a:b*c?.csv", "a_b_c_.csv", None),
        ("a\x00b\r\n\x1b.csv", "a_b___.csv", "a?b???.csv"),
        ("end. . ", "end", None),
        ("\u0111\u01a1n.csv", "\u0111\u01a1n.csv", None),
        ("$(calc).csv", "$(calc).csv", None),
    ],
)
def test_a_name_keeps_its_last_part_made_safe(s, server, raw, name, said):
    """The report says the server's own name, with nothing that moves a cursor."""
    server.files = {f"out/{raw}": b"x"}
    server.folders = {"out"}
    if "/" in raw:
        server.extra = [Entry(raw, Kind.FILE, 1, NOON)]
    res = ok(download(s, "*", to_dir="in"))
    assert list(written()) == [f"in/{name}"] and list(rows(res)) == [said or raw]


def test_a_file_called_as_a_pattern_is_named_in_brackets(s, server):
    server.files["out/a[1].csv"] = server.files["out/*.xlsx"] = b"x"
    error = failed(download(s, "a[1].csv"), "REMOTE_NOT_FOUND")
    assert "write `a[[]1].csv`" in error.hint
    ok(download(s, "a[[]1].csv"))
    assert rows(ok(download(s, "*.xlsx"))) == {"*.xlsx": "written", "report.xlsx": "written"}


def test_a_name_that_is_no_utf_8_text_is_a_file_like_the_others(s, server):
    server.files["out/caf\udce9.csv"] = b"id\n1\n"
    server.files["out/caf\udcea.csv"] = b"id\n2\n"
    res = ok(download(s, "caf*.csv"))
    assert rows(res) == {r"caf\xe9.csv": "written", r"caf\xea.csv": "written"}
    assert written() == {"caf_xe9.csv": b"id\n1\n", "caf_xea.csv": b"id\n2\n"}
    json.dumps(res.to_dict()).encode("utf-8")  # as main and the run history keep it
    server.seen.clear()
    one = ok(download(s, r"caf\xe9.csv", to_dir="in"))  # itself, with no listing
    assert rows(one) == {r"caf\xe9.csv": "written"} and "in/caf_xe9.csv" in written()
    assert server.steps("folder") == [] and server.steps("open") == ["out/caf\udce9.csv"]
    failed(download(s, r"caf\xe9.csv", to_dir="in"), "FILE_EXISTS")
    dry = ok(download(s, r"caf\xe9.csv", to_dir="new", dry_run=True)).report["would_write"]
    assert [(w["source"], w["to_name"]) for w in dry] == [(r"caf\xe9.csv", "caf_xe9.csv")]


@pytest.mark.parametrize("raw", ["CON", "nul.csv", "..", ". .", "x" * 256, "COM1.txt", " "])
def test_a_name_that_can_be_no_file_s_is_invalid_name_and_the_rest_come(s, server, raw):
    server.files[f"out/{raw}"] = Node(b"x")
    res = download(s, "*")
    assert res.status is Status.PARTIAL and len(written()) == 3
    (error,) = res.errors
    assert error.code == "INVALID_NAME" and f"`{raw}`" in error.message
    assert "to_name=" in error.hint and len(rows(res)) == 3


def test_two_names_that_are_one_on_windows_are_refused_before_the_first(s, server, monkeypatch):
    monkeypatch.setattr(dispatch_files, "NAMES_FOLD_CASE", True)
    server.files["out/ORDERS_1.csv"] = b"another"
    for if_exists in ("fail", "overwrite", "skip"):
        error = failed(download(s, "*", if_exists=if_exists), "INVALID_PARAMS")
        assert "`ORDERS_1.csv` and `orders_1.csv`" in error.message
    error = failed(download(s, "orders_*", to_name="one.csv"), "INVALID_PARAMS")
    assert "{name}" in error.hint
    assert server.steps("open") == [] and written() == {}


@pytest.mark.parametrize(
    ("asked", "one", "other", "rest"),
    [
        ("a?1.csv", "a:1.csv", "a_1.csv", "a[!:]1.csv"),
        ("*_1.csv", "ORDERS_1.csv", "orders_1.csv", "[!O]*_1.csv"),
        ("orders_*", "orders_1.csv", "orders_1.csv", "orders_[!1].csv"),  # told twice
    ],
)
def test_the_hint_for_two_names_that_are_one_brings_every_file(
    s, server, monkeypatch, asked, one, other, rest
):
    """No to_name of one call can part them, so the hint says to make two."""
    monkeypatch.setattr(dispatch_files, "NAMES_FOLD_CASE", True)
    server.files |= {f"out/{other}": b"other", f"out/{one}": b"one"}
    if one == other:
        server.extra = [Entry(one, Kind.FILE, 3, NOON)]
    hint = failed(download(s, asked), "INVALID_PARAMS").hint
    assert "Give one of them a call of its own: its name, and a to_name no other file has" in hint
    assert "a pattern that leaves it out ([!x] is any character but x)" in hint
    ok(download(s, one, to_name="first.csv"))
    ok(download(s, rest))
    left = {other: b"other"} if one != other else {"orders_2.csv": b"id\n2\n"}
    assert written() == {"first.csv": b"one", **left}


# -- what is not a file ---------------------------------------------------------------------------


def test_a_folder_a_link_and_a_device_are_not_files(s, server):
    server.folders = {"out/dir"}
    server.files["out/link"] = Node(kind=Kind.LINK)
    server.files["out/dev"] = Node(kind=Kind.OTHER)
    for name, what in (("dir", "a folder"), ("link", "a link"), ("dev", "a device")):
        for asked in (name, f"{name[:-1]}[{name[-1]}]"):
            error = failed(download(s, asked), "NOT_A_FILE")
            assert what in error.message and f"out/{name}" in error.message
    res = ok(download(s, "*"))
    assert len(written()) == 3 and [w.code for w in res.warnings] == ["LINKS_LEFT_OUT"]
    assert not {"out/link", "out/dev", "out/dir"} & set(server.steps("open"))


def test_one_that_turns_into_something_else_as_it_is_opened(s, server):
    server.files["out/orders_1.csv"] = Node(b"x", opens_as=Kind.OTHER)
    failed(download(s, "orders_1.csv"), "NOT_A_FILE")
    res = download(s, "orders_*")
    assert res.status is Status.PARTIAL and list(written()) == ["orders_2.csv"]
    server.files["out/orders_1.csv"] = Node(b"x", kind=Kind.UNKNOWN)  # it does not say: read
    ok(download(s, "orders_1.csv"))


def test_no_file_of_that_name_says_what_is_close(s, server):
    error = failed(download(s, "order_1.csv"), "REMOTE_NOT_FOUND")
    assert "Did you mean `orders_1.csv`?" in error.hint and "3 file(s)" in error.hint
    assert "toft transfer list bank out" in error.hint
    failed(download(s, "nope_*"), "REMOTE_NOT_FOUND")
    failed(download(s, "a.csv", dir="gone"), "REMOTE_NOT_FOUND")
    failed(download(s, "*", dir="gone"), "REMOTE_NOT_FOUND")


def test_a_hint_is_worth_no_long_listing(s, server):
    server.extra = [Entry(f"n{i}", Kind.FILE, 1, NOON) for i in range(10_001)]
    server.limits.clear()
    error = failed(download(s, "order_1.csv"), "REMOTE_NOT_FOUND")
    assert "The folder holds" not in error.hint and "Did you mean" not in error.hint
    ((most, seconds),) = server.limits
    assert most <= 10_000 and seconds <= 10


# -- sizes ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("node", "code"),
    [
        (Node(b"0123456789", size=11), "SIZE_MISMATCH"),
        (Node(b"0123456789", size=9), "SIZE_MISMATCH"),
        (Node(b"", size=1), "SIZE_MISMATCH"),
        (Node(b"x", size=0), "SIZE_MISMATCH"),
        (Node(b"x", size=None), "SIZE_UNKNOWN"),
        (Node(b"x", refuses=Trouble.DENIED), "REMOTE_DENIED"),
        (Node(b"x", refuses=Trouble.MISSING), "REMOTE_NOT_FOUND"),
        (Node(b"x", refuses=Trouble.REFUSED), "REMOTE_REFUSED"),
    ],
)
def test_a_file_that_is_not_whole_is_not_kept_and_the_rest_come(s, server, node, code):
    server.files["out/orders_1.csv"] = node
    error = failed(download(s, "orders_1.csv"), code)
    assert "orders_1.csv" in error.message and written() == {} and temp_files() == []
    res = download(s, "*")
    assert res.status is Status.PARTIAL and [e.code for e in res.errors] == [code]
    assert sorted(written()) == ["orders_2.csv", "report.xlsx"] and temp_files() == []
    assert res.report["matched"] == 3 and len(rows(res)) == 2


def test_a_file_that_never_ends_is_left_at_its_size(s, server):
    def forever():
        while True:
            yield b"x" * 1000

    server.files["out/log"] = Node(size=5000, chunks=forever())
    assert "still be being written" in failed(download(s, "log"), "SIZE_MISMATCH").hint
    assert server.sent_bytes <= 6000 and written() == {} and temp_files() == []


def test_nothing_that_comes_is_all_failures(s, server):
    server.files = {f"out/{i}.csv": Node(b"x", size=2) for i in range(30)}
    res = download(s, "*")
    assert res.status is Status.FAILED and written() == {}
    assert len(res.errors) == 21 and res.errors[-1].code == "MORE_FILES_FAILED"
    assert "10 more" in res.errors[-1].message


def test_the_caps_on_files_and_bytes_are_said_before_the_first(s, server):
    server.extra = [Entry(f"{i}.csv", Kind.FILE, 1, NOON) for i in range(1001)]
    error = failed(download(s, "*.csv"), "TOO_MANY_FILES")
    assert "1_000" in error.message and "max_files" in error.hint
    server.extra = [Entry(f"{i}.bin", Kind.FILE, 6 * 1024**3, NOON) for i in range(2)]
    error = failed(download(s, "*.bin"), "TOO_MUCH_DATA")
    assert "12.0 GiB" in error.message and "max_download_bytes" in error.hint
    assert server.steps("open") == []
    # one that says so only once it is open
    server.files["out/big.csv"] = Node(b"x", size=11 * 1024**3)
    failed(download(s, "big.csv"), "TOO_MUCH_DATA")
    assert server.sent_bytes == 0 and written() == {}


def test_the_caps_count_what_is_still_to_come(s, server):
    """A folder larger than a cap comes in several calls: what `skip` leaves is not counted."""
    from toft_transfer.configs import TransferConfig

    server.files = {f"out/{i}.csv": b"12345" for i in range(5)}
    with inline_session(
        tenant="few", modules=(toft_transfer.MODULE,), transfer=TransferConfig(max_files=3)
    ) as few:
        add_sftp(few, "bank")
        ok(few.dispatch("storage.create", scope="exports", classification="internal"))
        failed(download(few, "*", if_exists="skip"), "TOO_MANY_FILES")
        ok(download(few, "[012].csv"))
        res = ok(download(few, "*", if_exists="skip"))
        assert sorted(rows(res).values()) == ["skipped"] * 3 + ["written"] * 2
    with inline_session(
        tenant="small",
        modules=(toft_transfer.MODULE,),
        transfer=TransferConfig(max_download_bytes=15),
    ) as small:
        add_sftp(small, "bank")
        ok(small.dispatch("storage.create", scope="exports", classification="internal"))
        failed(download(small, "*", if_exists="skip"), "TOO_MUCH_DATA")
        ok(download(small, "[012].csv"))
        assert ok(download(small, "*", if_exists="skip")).report["bytes"] == 10


def test_a_file_that_fails_takes_no_room_while_the_others_come(s, server, monkeypatch):
    server.files["out/orders_1.csv"] = Node(b"x" * 50, size=99)
    kept = []

    def chunks():
        kept.extend(temp_files())
        yield b"id"

    server.files["out/orders_2.csv"] = Node(size=2, chunks=chunks())
    assert download(s, "orders_*").status is Status.PARTIAL
    assert len(kept) == 1  # the one being written


# -- a connection that breaks ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("trouble", "code"), [(Trouble.BROKEN, "SFTP_BROKEN"), (Trouble.TIMEOUT, "SFTP_TIMEOUT")]
)
def test_a_connection_lost_half_way_keeps_the_whole_files_and_says_how_to_go_on(
    s, server, trouble, code
):
    server.files["out/orders_2.csv"] = Node(
        size=99, chunks=[b"half", ServerFailed(trouble, "EOFError")]
    )
    res = download(s, "*")
    assert res.status is Status.PARTIAL
    (error,) = res.errors
    assert error.code == code and "1 file(s) came and 2 did not" in error.hint
    assert "--if-exists skip" in error.hint
    assert list(written()) == ["orders_1.csv"] and temp_files() == []
    assert server.steps("open")[-1] == "out/orders_2.csv"  # no other is asked for
    assert server.open_connections == 0
    server.files["out/orders_2.csv"] = b"whole"
    ok(download(s, "*", if_exists="skip"))
    assert len(written()) == 3


def test_a_full_disk_stops_the_call(s, server, monkeypatch):
    fill_disk(monkeypatch, ends="2.part")
    res = download(s, "*")
    assert res.status is Status.PARTIAL and [e.code for e in res.errors] == ["DISK_FULL"]
    assert "orders_2.csv" in res.errors[0].message and "TOFT_HOME" in res.errors[0].hint
    assert list(written()) == ["orders_1.csv"]
