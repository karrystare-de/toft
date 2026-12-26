"""storage.search and reading: any scope reads, lakes and module scopes included; a search finds
files by name or text, shows matched lines with their numbers, skips files above the size cap
and never follows a link out of a scope."""

from __future__ import annotations

import os
import time

import pytest

from toft.storage import reading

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
