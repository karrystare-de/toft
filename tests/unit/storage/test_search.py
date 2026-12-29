"""storage.search and reading: any scope reads, lakes and module scopes included; a search finds
files by name or text, shows matched lines with their numbers, skips files above the size cap
and never follows a link out of a scope. What can't be opened, named or found is left out and
named: it ends no search."""

from __future__ import annotations

import errno
import os
import sys
import time
from types import SimpleNamespace

import pytest

from toft.contracts import Status
from toft.core.paths import long_form
from toft.core.scoped_paths import ScopedPath
from toft.storage import reading
from toft.testing import act_before

from .conftest import as_, err, ok
from .test_runtime_scopes import RUNTIMES, make_sealed


@pytest.fixture
def tree(d, files):
    ok(d.dispatch("storage.create", scope="work"))
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    (files / "work/raw").mkdir()
    (files / "work/raw/Orders.CSV").write_bytes(b"id,name\n1,Widget\n2,widget pro\n")
    (files / "work/notes.txt").write_bytes(b"nothing here\n")
    (files / "work/blob.bin").write_bytes(b"widget\0\0\0")
    ok(d.dispatch("dataset.write", scope="erp", relative="orders/part-0.parquet"))
    ok(d.dispatch("notes.write", scope="notes", relative="today.md"))
    return files


def search(d, **args):
    return ok(d.dispatch("storage.search", **args))


def test_any_scope_reads_for_anyone_lakes_and_module_scopes_too(d, tree):
    for who in (None, "notes", "dataset"):
        for scope, relative in (("erp", "orders/part-0.parquet"), ("notes", "today.md")):
            args = {"scope": scope, "relative": relative}
            got = d.dispatch("storage.path", **args) if who is None else as_(
                d, who, "storage.path", **args
            )  # fmt: skip
            assert ok(got) and got.value.exists()


def entries(d, scope="work", **params):
    return [e["path"] for e in ok(d.dispatch("storage.entries", scope=scope, **params))["entries"]]


def test_entries_are_a_folder_s_by_their_paths_under_dir(d, tree):
    assert entries(d) == ["blob.bin", "notes.txt", "raw/"]
    assert entries(d, typed="n") == ["notes.txt"]
    assert entries(d, typed="raw/O") == ["raw/Orders.CSV"]
    for top in ("raw", "raw/"):
        assert entries(d, dir=top) == ["Orders.CSV"]
    assert entries(d, dir=".") == entries(d)
    assert entries(d, dir="nope") == entries(d, typed="raw/Orders.CSV/") == []
    assert entries(d, deep=True) == ["blob.bin", "notes.txt", "raw/Orders.CSV"]
    assert entries(d, deep=True, typed="raw/") == ["raw/Orders.CSV"]
    assert entries(d, deep=True, dir="raw") == ["Orders.CSV"]
    (raw,) = ok(d.dispatch("storage.entries", scope="work", typed="ra"))["entries"]
    assert raw == {"path": "raw/", "name": "raw", "kind": "folder"}


def test_entries_are_capped_after_what_is_typed(d, tree, monkeypatch):
    """The cap counts names that fit: in a folder of thousands, typing more still finds one."""
    monkeypatch.setattr(reading, "MAX_ENTRIES", 2)
    for n in range(5):
        (tree / f"work/raw/{n}.csv").write_bytes(b"")
    for deep in (False, True):
        got = ok(d.dispatch("storage.entries", scope="work", typed="raw/", deep=deep))
        assert [e["path"] for e in got["entries"]] == ["raw/0.csv", "raw/1.csv"]
        assert got["truncated"] is True
        assert entries(d, typed="raw/4", deep=deep) == ["raw/4.csv"]


def test_entries_leave_out_links_and_refuse_a_temp_scope(d, tree, tmp_path, link, link_kind):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_bytes(b"1")
    link(tree / "work/out", outside, link_kind)
    assert entries(d) == ["blob.bin", "notes.txt", "raw/"]
    assert entries(d, deep=True) == ["blob.bin", "notes.txt", "raw/Orders.CSV"]
    assert "secret.txt" not in str(d.dispatch("storage.entries", scope="work", typed="out/"))
    made = as_(d, "notes", "storage.temp_create", purpose="test", session=d.session_id)
    held = ok(made)["scope"]
    err(d.dispatch("storage.entries", scope=held), "TEMP_MANAGED")
    err(d.dispatch("storage.entries", scope="work", dir="../x"), "PATH_OUTSIDE_SCOPE")


def test_search_by_name_is_a_glob_or_a_part_in_any_case(d, tree):
    found = search(d, name="*.csv")["matches"]
    assert found == [{"scope": "work", "path": "raw/Orders.CSV", "bytes": 30}]
    assert [m["path"] for m in search(d, name="ORDER")["matches"]] == ["raw/Orders.CSV"]
    lake = search(d, name="PART-")["matches"]  # a lake's files too
    assert [(m["scope"], m["path"]) for m in lake] == [("erp", "orders/part-0.parquet")]
    assert search(d, name="today")["matches"][0]["scope"] == "notes"  # a module's too


def test_search_finds_a_name_and_a_line_without_their_marks(d, tree):
    text = "x = 1\nĐối soát đơn hàng\nđối chiếu"
    (tree / "work/raw/Đơn hàng.txt").write_text(text, "utf-8")
    for name in ("hang don", "ĐƠN hàng", "don*.TXT"):
        assert [m["path"] for m in search(d, name=name)["matches"]] == ["raw/Đơn hàng.txt"], name
    for line in ("doi soat don", "ĐỐI SOÁT"):
        (found,) = search(d, text=line)["matches"]
        assert (found["line"], found["text"]) == (2, "Đối soát đơn hàng")
    assert search(d, text="hang don")["matches"] == []  # a line is looked for as it is typed


def test_search_by_text_shows_lines_with_their_numbers(d, tree):
    report = search(d, text="WIDGET")
    assert report["matches"] == [
        {"scope": "work", "path": "raw/Orders.CSV", "line": 2, "text": "1,Widget"},
        {"scope": "work", "path": "raw/Orders.CSV", "line": 3, "text": "2,widget pro"},
    ]
    assert report["skipped_binary"] == 1 and report["skipped_large"] == 0


def test_a_file_over_the_cap_is_not_searched_for_text(d, tree, monkeypatch):
    monkeypatch.setattr(reading, "TEXT_MAX_BYTES", 20)
    report = search(d, text="widget", scope="work")
    assert report["matches"] == [] and report["skipped_large"] == 1
    assert "20 B" in report["note"]


def test_search_takes_one_scope_a_limit_ages_and_sizes(d, tree):
    assert {m["scope"] for m in search(d, scope="work")["matches"]} == {"work"}
    report = search(d, scope="work", limit=1)
    assert len(report["matches"]) == 1 and report["truncated"] is True
    assert [m["path"] for m in search(d, scope="work", min_bytes=14)["matches"]] == [
        "raw/Orders.CSV"
    ]
    assert [m["path"] for m in search(d, scope="work", max_bytes=9)["matches"]] == ["blob.bin"]
    old = time.time() - 3 * 86400
    os.utime(tree / "work/notes.txt", (old, old))
    assert [m["path"] for m in search(d, scope="work", older_than="2d")["matches"]] == ["notes.txt"]
    assert "notes.txt" not in {m["path"] for m in search(d, newer_than="1d")["matches"]}


@pytest.mark.parametrize(
    "args",
    [{"limit": 0}, {"min_bytes": -1}, {"newer_than": "soon"}, {"older_than": "7"}],
)
def test_search_refuses_what_it_cannot_read(d, tree, args):
    err(d.dispatch("storage.search", **args), "INVALID_PARAMS")


def test_search_of_a_scope_that_is_not_there_has_the_closest(d, tree):
    e = err(d.dispatch("storage.search", scope="wrok"), "SCOPE_NOT_FOUND")
    assert "work" in e.hint


def test_search_never_follows_a_link_out_of_a_scope(d, tree, tmp_path, link, link_kind):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret-widget.txt").write_bytes(b"widget secret\n")
    link(tree / "work/out", outside, link_kind)  # a folder link: never entered
    report = search(d, text="widget", scope="work")
    assert "secret" not in str(report["matches"])
    assert search(d, name="secret")["matches"] == []


def test_a_file_link_is_read_only_when_it_stays_in_its_scope(d, tree, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"widget outside\n")
    try:
        os.symlink(outside, tree / "work/out.txt")
        os.symlink(tree / "work/raw/Orders.CSV", tree / "work/in.txt")
    except OSError:
        pytest.skip("file symlinks need developer mode or admin on Windows")
    report = search(d, text="widget", scope="work")
    assert {m["path"] for m in report["matches"]} == {"raw/Orders.CSV", "in.txt"}
    assert report["skipped_links"] == 1


def test_a_whole_tenant_search_leaves_out_runtimes_naming_one_searches_it(d, tree):
    d.register(RUNTIMES)
    make_sealed(d, tree)
    assert not any(m["scope"].startswith("runtimes/") for m in search(d)["matches"])
    assert search(d, scope="runtimes/dev")["matches"]


def test_a_temp_scope_is_never_searched(d, tree):
    made = as_(d, "notes", "storage.temp_create", purpose="test", session=d.session_id)
    name = ok(made)["scope"]
    err(d.dispatch("storage.search", scope=name), "TEMP_MANAGED")


def test_search_skips_rebuildable_folders(d, tree):
    for skip in (".git", ".venv", "node_modules", "__pycache__"):
        (tree / "work" / skip).mkdir()
        (tree / "work" / skip / "widget.txt").write_bytes(b"widget")
    assert search(d, name="widget")["matches"] == []


# -- what can't be opened, named or found ---------------------------------------------------


@pytest.fixture
def held():
    """Files held open as another program holds them on Windows: `held(path)` shares nothing
    (Excel's), `held(path, "bytes")` locks what is in it (a database's)."""
    if sys.platform != "win32":
        pytest.skip("another system lets everybody read an open file")
    import _winapi
    import msvcrt

    let_go = []

    def hold(path, how="file"):
        if how == "file":
            handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, 0, 0, 3, 0, 0)
            let_go.append(lambda: _winapi.CloseHandle(handle))
        else:
            file = open(path, "r+b")  # noqa: SIM115 - held until the test ends
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 8)
            let_go.append(file.close)

    yield hold
    for close in let_go:
        close()


def left(result):
    """The one warning of a search that went through, and its report."""
    assert result.status is Status.SUCCESS, result.errors
    (warning,) = result.warnings
    assert warning.code == "FILES_LEFT_OUT" and warning.hint
    return dict(result.report), warning


def test_the_command_that_opens_a_closed_folder_is_the_last_that_is_said(d, tree, held, locked):
    """To be copied whole, with nothing behind it."""
    (tree / "work/a").mkdir()
    (tree / "work/z.csv").write_bytes(b"widget, held\n")
    locked(tree / "work/a")
    held(tree / "work/z.csv")
    _, warning = left(d.dispatch("storage.search", text="widget"))
    assert "Close" in warning.hint and warning.hint.endswith('a" /R')


@pytest.mark.parametrize("how", ["file", "bytes"])
def test_a_file_open_in_another_program_ends_no_search(d, tree, held, how):
    (tree / "work/a.csv").write_bytes(b"widget, held\n")
    held(tree / "work/a.csv", how)
    for scope in ("work", None):
        report, warning = left(d.dispatch("storage.search", text="widget", scope=scope))
        assert {m["path"] for m in report["matches"]} == {"raw/Orders.CSV"}
        assert report["left_out"] == 1
        assert "work:a.csv (it is open in another program)" in warning.message
        assert "Close the program" in warning.hint
    # its name and its size are known all the same
    assert [m["path"] for m in search(d, name="a.csv")["matches"]] == ["a.csv"]


def odd_name(folder, name, *, is_folder=False):
    """`name` in `folder` as this system keeps it: on Windows by the long form, which changes
    no name."""
    place = os.path.join(long_form(folder), name)
    if is_folder:
        os.mkdir(place)
        place = os.path.join(place, "in.txt")
    with open(place, "wb") as file:
        file.write(b"widget")


@pytest.mark.parametrize(
    ("name", "is_folder", "why"),
    [
        ("run.", False, "ends in a dot"),
        ("run ", True, "ends in a dot or a space"),
        ("con", False, "reserved"),
        ("e\u0301", True, "composed form"),
        pytest.param(
            "run_10:28.log", False, "holds a character",
            marks=pytest.mark.skipif(os.name == "nt", reason="Windows makes no such name"),
        ),
    ],
)  # fmt: skip
def test_a_name_toft_cant_open_ends_no_search(d, tree, name, is_folder, why):
    odd_name(tree / "work", name, is_folder=is_folder)
    for args in ({"text": "widget"}, {"text": "widget", "scope": "work"}, {"name": "*"}):
        report, warning = left(d.dispatch("storage.search", **args))
        assert "raw/Orders.CSV" in {m["path"] for m in report["matches"]}
        assert report["left_out"] == 1
        assert f"work:{name!r} (its name " in warning.message and why in warning.message
    result = d.dispatch("storage.entries", scope="work", deep=True)
    report, warning = left(result)
    assert [e["path"] for e in report["entries"]] == ["blob.bin", "notes.txt", "raw/Orders.CSV"]
    assert f"work:{name!r}" in warning.message


def test_a_path_past_the_systems_limit_ends_no_search(d, tree, monkeypatch):
    """Windows' default (long paths off): what lies past 260 letters is `not there`."""
    (tree / "work/raw/deep.txt").write_bytes(b"widget")
    look = os.stat

    def stat(path, *args, **kw):
        if os.fspath(path).endswith("deep.txt"):
            exc = OSError(errno.ENAMETOOLONG, "File name too long", os.fspath(path))
            raise exc
        return look(path, *args, **kw)

    with monkeypatch.context() as m:
        m.setattr(reading, "os", SimpleNamespace(**{**vars(os), "stat": stat}))
        report, warning = left(d.dispatch("storage.search", name="*", scope="work"))
        entries = ok(d.dispatch("storage.entries", scope="work", deep=True))["entries"]
    assert [m["path"] for m in report["matches"]] == ["blob.bin", "notes.txt", "raw/Orders.CSV"]
    assert "work:raw/deep.txt (its path is longer than the system allows)" in warning.message
    assert "260" in warning.hint
    assert [e["path"] for e in entries] == ["blob.bin", "notes.txt", "raw/Orders.CSV"]


@pytest.mark.skipif(os.name == "nt", reason="a mode shuts nobody out on Windows")
@pytest.mark.parametrize("place", ["work/raw", "work/notes.txt", "erp"])
def test_what_nobody_may_read_ends_no_search(d, tree, place):
    if os.geteuid() == 0:
        pytest.skip("root may read everything")
    (tree / place).chmod(0)
    try:
        report, warning = left(d.dispatch("storage.search", text="widget"))
    finally:
        (tree / place).chmod(0o700)
    assert "you have no right to read it" in warning.message
    assert report["left_out"] == 1
    assert bool(report["matches"]) == (place != "work/raw")


def test_a_file_that_goes_as_it_is_searched_is_nothing_to_tell_of(d, tree, monkeypatch):
    """Between the look at it and the read. `blob.bin` is the first that is read."""
    act_before(monkeypatch, ScopedPath, "read_bytes", (tree / "work/blob.bin").unlink)
    result = d.dispatch("storage.search", scope="work", text="widget")
    report = ok(result)
    assert {m["path"] for m in report["matches"]} == {"raw/Orders.CSV"}
    assert (report["left_out"], report["skipped_links"]) == (0, 0) and result.warnings == ()


def test_a_file_that_gets_a_second_name_as_it_is_searched_ends_no_search(
    d, tree, monkeypatch, tmp_path
):
    """What a link leads to, or a second name shows, may be nobody's here: it is not read."""
    blob = tree / "work/blob.bin"
    act_before(monkeypatch, ScopedPath, "read_bytes", lambda: os.link(blob, tmp_path / "second"))
    report = search(d, scope="work", text="widget")
    assert {m["path"] for m in report["matches"]} == {"raw/Orders.CSV"}
    assert (report["left_out"], report["skipped_links"]) == (0, 1)


def test_a_link_that_takes_a_folder_s_place_as_it_is_searched_ends_no_search(
    d, tree, monkeypatch, tmp_path, link, link_kind
):
    """The scope was listed, and that folder not yet."""
    raw, outside = tree / "work/raw", tmp_path / "outside"
    (tree / "work/z.txt").write_bytes(b"widget")

    def swap() -> None:
        raw.rename(outside)
        link(raw, outside, kind=link_kind)

    act_before(monkeypatch, ScopedPath, "read_bytes", swap)
    report = search(d, scope="work", text="widget")
    assert [m["path"] for m in report["matches"]] == ["z.txt"]
    assert (report["left_out"], report["skipped_links"]) == (0, 1)


def test_a_warning_counts_all_that_was_left_out_and_names_the_first_few(d, tree):
    for n in range(5):
        odd_name(tree / "work", f"{n}.")
    report, warning = left(d.dispatch("storage.search", name="*", scope="work"))
    assert report["left_out"] == 5
    assert warning.message.startswith("5 files or folders were left out: work:'0.' (its name")
    assert "work:'2.'" in warning.message and "work:'3.'" not in warning.message
    assert warning.message.endswith("and 2 more")
    assert warning.hint.count("Rename what has such a name") == 1  # said once for all


def test_a_deep_tree_is_searched_to_its_end(d, tree):
    folder = tree / "work"
    for _ in range(40):
        folder = folder / "d"
        folder.mkdir()
    (folder / "end.txt").write_bytes(b"widget")
    (found,) = search(d, name="end.txt")["matches"]
    assert found["path"] == "d/" * 40 + "end.txt"
