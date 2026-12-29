"""files.pack: files and folders of a scope as one zip in a scope, in main, through storage
(ported from debox). A link is never followed, also one swapped in while pack walks or reads;
what pack writes, unpack accepts; and nothing is read before storage has tested the target."""

from __future__ import annotations

import errno
import hashlib
import os
import sys
import threading
import time
import tracemalloc
import zipfile
from pathlib import Path
from typing import Any

import pytest

from toft.core import ids
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch.files import NAMES_FOLD_CASE
from toft.testing import on_each_move
from toft_files import listing, packing
from toft_files.configs import FilesConfig
from toft_files.listing import PACK_HINT

from .files_helpers import (
    CLOSE_IT,
    HIDDEN,
    READ_IT,
    cannot_open,
    capped,
    error,
    failing_look,
    folder,
    never_shown,
    ok,
    put,
    refused,
    temp_scopes,
    tree,
    unpack,
    zipped,
)

SECRET = f"id,name\n1,{HIDDEN}\n".encode()  # a file's content


def pack(s, folder_: str, *names: str, scope: str = "raw", **params):
    """files.pack of `names` in `folder_` of `scope` into `work`."""
    params.setdefault("to_scope", "work")
    return s.dispatch("files.pack", scope=scope, dir=folder_, names=list(names), **params)


def never_read(monkeypatch) -> None:
    """Fail the test if a file named *.csv is opened."""
    real = os.open

    def open_(path, *args, **kwargs):
        if isinstance(path, (str, os.PathLike)) and str(path).endswith(".csv"):
            raise AssertionError("a file was read")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", open_)


def link_folder(target: Path, link: Path) -> None:
    """A link to the folder `target` at `link`: a symlink, or on Windows without the right to
    make one a junction (which is a link too, for pack)."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi

        _winapi.CreateJunction(str(target), str(link))


def listed(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        return z.namelist()


def test_pack_unpack_round_trip(s, work):
    """Files and folders (with everything in them) of `dir` go into one zip, each member at
    its path under `dir`; unpacking it gives the same files back."""
    put(s, "in/a.csv", SECRET)
    put(s, "in/2026/b.csv", b"id\n2\n")
    put(s, "in/2026/12/c.csv", b"id\n3\n")
    put(s, "in/other.csv", b"id\n4\n")
    res = ok(pack(s, "in", "a.csv", "2026"))
    report = res.report
    members = ["a.csv", "2026/12/c.csv", "2026/b.csv"]  # each folder's entries in name order
    assert (report["scope"], report["to_scope"], report["path"]) == ("raw", "work", "in.zip")
    assert report["members"] == members and report["member_count"] == 3
    assert report["member_bytes"] == len(SECRET) + 10
    archive = work / "in.zip"
    assert listed(archive) == members
    assert report["bytes"] == archive.stat().st_size
    assert report["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert report["action"] == "written"
    assert report["classification"] == "internal" == res.classification
    assert "classification_override" not in report and "dry_run" not in report
    assert temp_scopes(s) == []
    never_shown(s, res, HIDDEN)
    ok(s.dispatch("storage.create", scope="back"))
    ok(unpack(s, "in.zip", scope="work", to_scope="back"))
    assert tree(folder(s, "back")) == {
        "a.csv": SECRET,
        "2026/b.csv": b"id\n2\n",
        "2026/12/c.csv": b"id\n3\n",
    }


def test_pack_dry_run_lists_members(s, work):
    put(s, "in/a.csv", SECRET)
    put(s, "in/d/b.csv", b"id\n2\n")
    res = ok(pack(s, "in", "a.csv", "d", dry_run=True, to_name="out.zip"))
    report = res.report
    assert report["members"] == ["a.csv", "d/b.csv"] and report["member_bytes"] == len(SECRET) + 5
    assert report["action"] == "would_write" and report["dry_run"] is True
    assert report["path"] == "out.zip" and "bytes" not in report and "sha256" not in report
    assert tree(work) == {} and temp_scopes(s) == []
    runs = ok(s.dispatch("runs.list", operation="files.pack", where="dry_run=true")).report
    assert len(runs["runs"]) == 1
    never_shown(s, res, HIDDEN)


def test_pack_patterns_and_names(s, work):
    """A pattern takes the files and folders of `dir` it matches, in name order, leaving out
    dotfiles and downloads not finished (`*.part`); a member named twice is packed once."""
    put(s, "in/b.csv", SECRET)
    put(s, "in/a.csv", SECRET)
    put(s, "in/.hidden.csv", SECRET)
    put(s, "in/c.csv.part", SECRET)
    put(s, "in/x.txt", SECRET)
    put(s, "in/d.csv/e.txt", SECRET)  # a folder whose name matches
    res = ok(pack(s, "in", "*.csv", "a.csv", ".hidden.csv"))
    assert res.report["members"] == ["a.csv", "b.csv", "d.csv/e.txt", ".hidden.csv"]
    assert listed(work / "in.zip") == res.report["members"]


def test_a_name_holding_a_bracket_is_unpacked_and_packed(s, work):
    """The file (or folder, for pack) that has exactly the name given wins over a pattern
    reading: what unpack writes, it unpacks again; a pattern still matches; one that matches
    nothing says `[` starts a pattern."""
    inner = zipped({"report [final].csv": SECRET})
    put(s, "in/batch[1].zip", zipped({"inner[1].zip": inner, "report [final].csv": SECRET}))
    ok(unpack(s, "in/batch[1].zip"))
    assert tree(work) == {"inner[1].zip": inner, "report [final].csv": SECRET}
    ok(unpack(s, "inner[1].zip", scope="work", to_dir="out"))
    assert tree(work)["out/report [final].csv"] == SECRET
    put(s, "report a.csv", b"a", scope="work")
    put(s, "report b.csv", b"b", scope="work")
    got = ok(pack(s, ".", "report [final].csv", "inner[1].zip", scope="work", to_scope="raw"))
    assert got.report["members"] == ["report [final].csv", "inner[1].zip"]
    names = ["report [ab].csv"]  # no file has that name: a pattern
    got = ok(pack(s, ".", *names, scope="work", to_scope="raw", to_name="ab.zip"))
    assert got.report["members"] == ["report a.csv", "report b.csv"]
    e = error(pack(s, ".", "report [final].cvs", scope="work", to_scope="raw"))
    assert e.code == "FILE_NOT_FOUND" and "`report [final].csv`" in e.hint
    assert "`[` starts a pattern" in e.hint and "`[[]` matches a literal `[`" in e.hint
    assert temp_scopes(s) == []


def test_pack_a_name_that_matches_nothing_is_not_found(s, work, monkeypatch):
    def unreadable(path: ScopedPath) -> Any:
        raise PermissionError(13, "denied")

    put(s, "in/orders.csv", SECRET)
    e = refused(s, pack(s, "in", "orders.csv", "ordres.csv"), "FILE_NOT_FOUND", work)
    assert "in/ordres.csv" in e.message and "`orders.csv`" in e.hint
    e = refused(s, pack(s, "in", "*.parquet"), "FILE_NOT_FOUND", work)
    assert "in/*.parquet" in e.message
    e = refused(s, pack(s, "nowhere", "a.csv"), "FILE_NOT_FOUND", work)
    assert "no folder nowhere in raw" in e.message
    assert e.hint.startswith("It has no folder `nowhere`. To list ")
    e = refused(s, pack(s, "inn/2026/12", "a.csv"), "FILE_NOT_FOUND", work)
    assert e.hint.startswith("It has no folder `inn`. Did you mean `in`? ")
    with (
        monkeypatch.context() as m
    ):  # what is beside it can't be read: it is not there all the same
        m.setattr(ScopedPath, "iterdir", unreadable)
        e = refused(s, pack(s, "inn", "a.csv"), "FILE_NOT_FOUND", work)
        assert e.hint.startswith("It has no folder `inn`. To list ")
    (folder(s) / "in" / "empty").mkdir()
    e = refused(s, pack(s, "in", "empty"), "FILE_NOT_FOUND", work)
    assert "nothing to pack" in e.message
    e = refused(s, pack(s, "in/orders.csv", "a.csv"), "NOT_A_FOLDER", work)
    assert e.category is ErrorCategory.CONFLICT  # as storage says it
    assert "toft files pack raw in orders.csv --to-scope X" in e.hint
    put(s, "top.csv", SECRET)  # `toft files pack raw top.csv a.csv`: the folder left out
    e = refused(s, pack(s, "top.csv", "a.csv"), "NOT_A_FOLDER", work)
    assert "toft files pack raw . top.csv --to-scope X" in e.hint


@pytest.mark.parametrize("names", [[], [""], ["d/a.csv"], ["d\\a.csv"], [".."], ["."]])
def test_pack_names_are_entries_of_dir(s, work, names):
    put(s, "in/d/a.csv", SECRET)
    e = refused(s, pack(s, "in", *names), "INVALID_PARAMS", work)
    assert "names" in e.message


def test_pack_never_packs_the_archive_into_itself(s, work):
    """Replacing an archive inside the folder being packed leaves the old one out: the
    archive never holds itself."""
    put(s, "a.csv", SECRET)
    put(s, "d/b.csv", SECRET)
    first = ok(pack(s, "", "*", to_scope="raw", to_name="all.zip"))
    assert first.report["members"] == ["a.csv", "d/b.csv"]
    again = ok(pack(s, ".", "*", to_scope="raw", to_name="all.zip", if_exists="overwrite"))
    assert again.report["members"] == ["a.csv", "d/b.csv"]
    assert again.report["action"] == "overwritten"
    assert listed(folder(s) / "all.zip") == ["a.csv", "d/b.csv"]
    inside = ok(pack(s, "", "d", to_scope="raw", to_dir="d", to_name="d.zip"))
    assert inside.report["members"] == ["d/b.csv"]
    again = ok(pack(s, "", "d", to_scope="raw", to_dir="d", to_name="d.zip", if_exists="overwrite"))
    assert again.report["members"] == ["d/b.csv"]
    e = refused(
        s,
        pack(s, "d", "d.zip", to_scope="raw", to_dir="d", if_exists="overwrite"),
        "FILE_NOT_FOUND",
        work,
    )
    assert "nothing to pack" in e.message


def test_pack_skips_links_with_a_warning(s, work):
    """A link (or a Windows junction) is never followed: it is left out, and LINK_SKIPPED
    names it. A file outside what was named never gets into the archive through one."""
    ok(s.dispatch("storage.create", scope="secret"))
    put(s, "x.csv", SECRET, scope="secret")
    put(s, "in/d/a.csv", b"id\n1\n")
    link_folder(folder(s, "secret"), folder(s) / "in" / "d" / "j")
    link_folder(folder(s, "secret"), folder(s) / "in" / "k")
    links = ["in/d/j", "in/k"]
    if sys.platform == "win32":  # a junction says it is a folder: it must still be left out
        import _winapi

        _winapi.CreateJunction(str(folder(s, "secret")), str(folder(s) / "in" / "d" / "jn"))
        links.insert(1, "in/d/jn")
    res = ok(pack(s, "in", "d", "k"))
    assert res.report["members"] == ["d/a.csv"]
    (w,) = res.warnings
    assert w.code == "LINK_SKIPPED"
    assert w.message == f"skipped {len(links)} links (or special files): {', '.join(links)}"
    assert listed(work / "in.zip") == ["d/a.csv"]
    with zipfile.ZipFile(work / "in.zip") as z:
        assert z.read("d/a.csv") == b"id\n1\n"
    e = refused(s, pack(s, "in", "k", to_name="k.zip"), "FILE_NOT_FOUND", work, tree(work))
    assert "nothing to pack" in e.message


def test_pack_makes_zip_archives_only(s, work):
    put(s, "in/a.csv", SECRET)
    for name in ("in.tar.gz", "in.csv", "in"):
        e = refused(s, pack(s, "in", "a.csv", to_name=name), "ARCHIVE_FORMAT_UNSUPPORTED", work)
        assert e.category == ErrorCategory.UNSUPPORTED and ".zip" in e.hint
    e = refused(s, pack(s, "in", "a.csv", to_name="d/in.zip"), "INVALID_PARAMS", work)
    assert "to_dir='orders/2026', to_name='orders.zip'" in e.hint
    refused(s, pack(s, "in", "a.csv", to_name="in?.zip"), "INVALID_NAME", work)
    refused(s, pack(s, "in", "a.csv", to_dir="../up"), "INVALID_PARAMS", work)
    refused(s, pack(s, "../in", "a.csv"), "INVALID_PARAMS", work)
    res = ok(pack(s, "in", "a.csv", to_name="in_{run_id}.ZIP"))
    assert res.report["path"] == f"in_{res.run_id}.ZIP"


def test_pack_default_name(s, work):
    """`<dir's last folder>.zip`, or the scope's last segment's for its top folder."""
    put(s, "in/2026/a.csv", SECRET)
    assert ok(pack(s, "in/2026", "a.csv")).report["path"] == "2026.zip"
    ok(s.dispatch("storage.create", scope="erp/sales"))
    put(s, "b.csv", SECRET, scope="erp/sales")
    assert ok(pack(s, "", "b.csv", scope="erp/sales")).report["path"] == "sales.zip"
    assert ok(pack(s, ".", "in", to_dir="d")).report["path"] == "d/raw.zip"


def test_pack_default_name_is_taken_as_it_is(s, work):
    """A default name is the folder's own, never a template: `orders_{old}` and `{date}`
    zip to `orders_{old}.zip` and `{date}.zip`; a `to_name` given is still filled."""
    put(s, "in/orders_{old}/a.csv", SECRET)
    assert ok(pack(s, "in/orders_{old}", "a.csv")).report["path"] == "orders_{old}.zip"
    put(s, "in/{date}/a.csv", SECRET)
    assert ok(pack(s, "in/{date}", "a.csv")).report["path"] == "{date}.zip"
    res = ok(pack(s, "in/{date}", "a.csv", to_name="x_{run_id}.zip"))
    assert res.report["path"] == f"x_{res.run_id}.zip"
    assert sorted(tree(work)) == ["orders_{old}.zip", f"x_{res.run_id}.zip", "{date}.zip"]


def test_pack_target_that_exists(s, work):
    put(s, "in/a.csv", SECRET)
    (work / "in.zip").write_bytes(b"mine")
    e = refused(s, pack(s, "in", "a.csv"), "FILE_EXISTS", work, {"in.zip": b"mine"})
    assert "in.zip already exists" in e.message
    res = ok(pack(s, "in", "a.csv", if_exists="skip"))
    assert res.report["action"] == "skipped" and res.report["members"] == []
    assert res.report["bytes"] == 4 and tree(work) == {"in.zip": b"mine"}
    assert temp_scopes(s) == []
    dry = ok(pack(s, "in", "a.csv", if_exists="skip", dry_run=True))
    assert dry.report["action"] == "would_skip" and dry.report["members"] == []
    res = ok(pack(s, "in", "a.csv", if_exists="overwrite"))
    assert res.report["action"] == "overwritten" and listed(work / "in.zip") == ["a.csv"]


@pytest.mark.parametrize(
    ("winerror", "hint", "category"),
    [(32, CLOSE_IT, ErrorCategory.RESOURCE), (None, READ_IT, ErrorCategory.PERMISSION)],
    ids=["held-open", "not-readable"],
)
def test_a_file_pack_cannot_read_says_why(s, work, monkeypatch, winerror, hint, category):
    put(s, "in/a.csv", SECRET)
    put(s, "in/b.csv", SECRET)
    cannot_open(monkeypatch, "b.csv", winerror)
    e = refused(s, pack(s, "in", "*"), "FILE_UNREADABLE", work)
    assert (e.category, e.hint) == (category, hint)
    assert e.message == "in/b.csv could not be read (PermissionError)"


def test_pack_from_the_cli(s, work, cli, capsys):
    put(s, "in/a.csv", SECRET)
    put(s, "in/d/b.csv", SECRET)
    code, out, err = cli("files", "pack", "raw", "in", "a.csv", "d", "--to-scope", "work")
    assert code == 0, err
    assert "d/b.csv" in out and HIDDEN not in out
    assert listed(work / "in.zip") == ["a.csv", "d/b.csv"]
    argv = ("files", "pack", "raw", ".", "in", "--to-scope", "work", "--to-name", "all.zip")
    code, out, err = cli(*argv, "--dry-run")
    assert code == 0, err
    assert "in/d/b.csv" in out and not (work / "all.zip").exists()
    with pytest.raises(SystemExit):
        cli("files", "pack", "--help")
    words = " ".join(capsys.readouterr().out.split())  # argparse wraps the help
    assert "skips links, refuses lakes" in words
    # DIR is a positional before the names: its help says so, and how to name the top folder
    assert (
        "The folder inside the scope that holds them; it comes before the names, and . is "
        "the scope's top folder (toft files pack raw . a.csv)."
    ) in words


def test_pack_refuses_a_name_unpack_would_refuse(s, work, monkeypatch):
    """An 86-character CJK name with `.csv` is 262 UTF-8 bytes, past the 255 a name may
    have elsewhere: unpack would refuse the zip, so pack refuses it before any file is
    read."""
    name = "数" * 86 + ".csv"
    try:
        put(s, f"in/{name}", SECRET)
    except OSError:
        pytest.skip("this file system refuses the name itself (255 bytes at most)")
    put(s, "in/a.csv", SECRET)
    never_read(monkeypatch)
    for dry_run in (True, False):
        e = refused(s, pack(s, "in", "*.csv", dry_run=dry_run), "ARCHIVE_UNSAFE_NAME", work)
        assert e.message.startswith("in/数数") and e.hint == PACK_HINT


def test_pack_refuses_a_case_pair(s, work, monkeypatch):
    """Two files one name where case does not matter: only a case-sensitive file system holds
    both, and the zip could not be unpacked on Windows or macOS."""
    put(s, "in/A.csv", SECRET)
    if (folder(s) / "in" / "a.csv").exists():
        pytest.skip("this file system ignores case: it can't hold the pair")
    put(s, "in/a.csv", SECRET)
    never_read(monkeypatch)
    e = refused(s, pack(s, "in", "A.csv", "a.csv"), "ARCHIVE_UNSAFE_MEMBER", work)
    assert "'A.csv' and 'a.csv'" in e.message and e.hint == PACK_HINT


@pytest.mark.skipif(NAMES_FOLD_CASE, reason="a.csv and A.csv are one file here")
def test_a_name_is_the_file_of_that_case(s, work):
    put(s, "in/A.csv", b"id\n1\n")
    put(s, "in/a.csv", b"id\n2\n")
    for name, content in (("A.csv", b"id\n1\n"), ("a.csv", b"id\n2\n")):
        ok(pack(s, "in", name, if_exists="overwrite"))
        with zipfile.ZipFile(work / "in.zip") as z:
            assert z.namelist() == [name] and z.read(name) == content


@pytest.mark.parametrize("folds", [True, False])
def test_a_name_in_another_case_is_that_file_only_where_case_does_not_matter(
    s, work, monkeypatch, folds
):
    monkeypatch.setattr("toft_files.packing.NAMES_FOLD_CASE", folds, raising=False)
    put(s, "in/Orders.csv", SECRET)
    res = pack(s, "in", "orders.csv")
    if folds:
        assert ok(res).report["members"] == ["Orders.csv"]  # by the name it has
    else:
        assert "`Orders.csv`" in refused(s, res, "FILE_NOT_FOUND", work).hint


def test_pack_holds_its_members_to_unpack_s_listing():
    """The listing's rules on pack's side, everywhere: the same codes, pack's hints."""
    cap = FilesConfig().max_unpack_bytes
    with pytest.raises(HandlerError) as caught:
        listing.packable([("A.csv", 1), ("d/x.csv", 1), ("a.csv", 1)], "x.zip", cap)
    assert caught.value.code == "ARCHIVE_UNSAFE_MEMBER" and caught.value.hint == PACK_HINT
    for bad, code in [("con.csv", "ARCHIVE_UNSAFE_NAME"), ("a\\b.csv", "ARCHIVE_UNSAFE_PATH")]:
        with pytest.raises(HandlerError) as caught:
            listing.packable([(bad, 1)], "x.zip", cap)
        assert caught.value.code == code and caught.value.hint == PACK_HINT
    listing.packable([("A.csv", 1), ("d/a.csv", 1)], "x.zip", cap)  # no error


def test_pack_refuses_more_members_than_unpack_takes(s, work, monkeypatch):
    """More than MAX_MEMBERS (patched to 2): refused before a file is read, with a hint
    about splitting."""
    put(s, "in/a.csv", SECRET)
    put(s, "in/b.csv", SECRET)
    put(s, "in/c.csv", SECRET)
    never_read(monkeypatch)
    monkeypatch.setattr(listing, "MAX_MEMBERS", 2)
    e = refused(s, pack(s, "in", "*.csv"), "ARCHIVE_TOO_MANY_MEMBERS", work)
    assert "several zips" in e.hint


def test_pack_refuses_more_bytes_than_unpack_takes(monkeypatch):
    """More than max_unpack_bytes in all: refused before a file is read."""
    never_read(monkeypatch)
    with capped(max_unpack_bytes=2 * len(SECRET)) as small:
        ok(small.dispatch("storage.create", scope="work"))
        target = folder(small, "work")
        for n in "abc":
            put(small, f"in/{n}.csv", SECRET)
        e = refused(small, pack(small, "in", "*.csv"), "ARCHIVE_TOO_LARGE", target)
        assert "several zips" in e.hint and "max_unpack_bytes" in e.hint


def methods(path: Path) -> dict[str, int]:
    with zipfile.ZipFile(path) as z:
        return {i.filename: i.compress_type for i in z.infolist()}


def test_pack_stores_what_deflate_shrinks_more_than_unpack_allows(s, work):
    """A repeated-line CSV deflates over 500:1, which unpack calls a bomb: pack stores it
    (and any file that deflates past 100:1, whatever its size, so the total passes too),
    then unpack takes the zip."""
    lines = b"id,name,amount\n" + b"1,same row every time,10.00\n" * (4 * 2**20 // 28)
    put(s, "in/big.csv", lines)
    put(s, "in/a.csv", SECRET)
    for i in range(3):
        put(s, f"in/zeros/{i}.bin", b"\0" * 2**20)  # each at the limit: the total is a bomb
    res = ok(pack(s, "in", "big.csv", "a.csv", "zeros"))
    assert methods(work / "in.zip") == {
        "big.csv": zipfile.ZIP_STORED,
        "a.csv": zipfile.ZIP_DEFLATED,
        "zeros/0.bin": zipfile.ZIP_STORED,
        "zeros/1.bin": zipfile.ZIP_STORED,
        "zeros/2.bin": zipfile.ZIP_STORED,
    }
    assert res.report["member_count"] == 5
    ok(s.dispatch("storage.create", scope="back"))
    ok(unpack(s, "in.zip", scope="work", to_scope="back"))
    back = folder(s, "back")
    assert (back / "big.csv").read_bytes() == lines and (back / "a.csv").read_bytes() == SECRET


# -- a tree that changes under the walk, or that is no tree of files --------------------------


def link_file(target: Path, link: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("this account can't make a link to a file")


def on_open(monkeypatch, name: str, act) -> None:
    """Run `act` once, right before the file `name` is opened to be packed."""
    real = os.open
    todo = [act]

    def open_(path, *args, **kwargs):
        if todo and isinstance(path, (str, os.PathLike)) and Path(path).name == name:
            todo.pop()()
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", open_)


def once_walked(monkeypatch, act) -> None:
    """Run `act` once the files are known and storage has tested the target, before any file
    is opened: when the call's temp scope is made."""
    from toft.storage.handlers import TempCreate

    real = TempCreate.on_handle

    def on_handle(self, request):
        act()
        return real(self, request)

    monkeypatch.setattr(TempCreate, "on_handle", on_handle)


def left_out(res, *labels: str) -> None:
    (w,) = res.warnings
    assert w.code == "LINK_SKIPPED" and w.message.endswith(f": {', '.join(labels)}")


def test_a_file_swapped_for_another_is_left_out(s, work, monkeypatch):
    """Replaced between the walk and its read: not the file the walk saw, so not packed."""
    put(s, "in/a.csv", SECRET)
    b = put(s, "in/b.csv", b"id\n2\n")
    other = put(s, "elsewhere.csv", b"not walked")
    once_walked(monkeypatch, lambda: os.replace(other, b))
    res = ok(pack(s, "in", "a.csv", "b.csv"))
    assert res.report["members"] == ["a.csv"] and res.report["member_count"] == 1
    assert res.report["member_bytes"] == len(SECRET)
    left_out(res, "in/b.csv")
    assert listed(work / "in.zip") == ["a.csv"]


@pytest.mark.parametrize("when", ["walked", "opened"])
def test_a_link_swapped_in_for_a_file_is_never_read_through(s, work, monkeypatch, tmp_path, when):
    put(s, "in/a.csv", SECRET)
    b = put(s, "in/b.csv", b"id\n2\n")
    outside = tmp_path / "x.csv"
    outside.write_bytes(b"theirs")
    link_file(outside, tmp_path / "probe")

    def swap() -> None:
        b.unlink()
        b.symlink_to(outside)

    if when == "walked":
        once_walked(monkeypatch, swap)
    else:
        on_open(monkeypatch, "b.csv", swap)
    res = ok(pack(s, "in", "a.csv", "b.csv"))
    left_out(res, "in/b.csv")
    assert tree(work) and listed(work / "in.zip") == ["a.csv"]


@pytest.mark.parametrize("where", ["outside", "inside"])
def test_a_link_swapped_in_for_a_folder_is_never_walked_through(
    s, work, monkeypatch, tmp_path, where
):
    """A folder already walked becomes a link, or a junction, to another holding a file of the
    same name: out of the scope (refused), or in it (not where the walk saw the file)."""
    put(s, "in/a.csv", SECRET)
    d = put(s, "in/d/b.csv", b"id\n2\n").parent
    away = tmp_path / "away" if where == "outside" else folder(s) / "away"
    away.mkdir()

    def swap() -> None:
        os.replace(d / "b.csv", away / "b.csv")  # the very file the walk saw
        d.rmdir()
        link_folder(away, d)

    once_walked(monkeypatch, swap)
    res = ok(pack(s, "in", "a.csv", "d"))
    left_out(res, "in/d/b.csv")
    assert listed(work / "in.zip") == ["a.csv"]


@pytest.mark.parametrize("where", ["outside", "inside"])
def test_a_link_swapped_in_as_its_folder_is_listed_is_never_followed(
    s, work, monkeypatch, tmp_path, where
):
    """Between the look that says `d` is a folder and its listing."""
    put(s, "in/a.csv", SECRET)
    d = folder(s) / "in" / "d"
    d.mkdir()
    away = tmp_path / "away" if where == "outside" else folder(s) / "away"
    away.mkdir()
    (away / "theirs.csv").write_bytes(b"theirs")
    real, todo = os.lstat, [True]

    def lstat(path, *args, **kwargs):
        found = real(path, *args, **kwargs)
        if todo and Path(path) == d:
            todo.pop()
            d.rmdir()
            link_folder(away, d)
        return found

    monkeypatch.setattr(os, "lstat", lstat)
    res = ok(pack(s, "in", "a.csv", "d"))
    assert not todo and res.report["members"] == ["a.csv"]
    left_out(res, "in/d")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="a FIFO is POSIX's")
def test_a_fifo_is_never_read(s, work, monkeypatch):
    """In the tree it is left out; one swapped in for a file must not make pack wait for a
    writer that never comes."""
    put(s, "in/a.csv", SECRET)
    b = put(s, "in/b.csv", b"id\n2\n")
    os.mkfifo(folder(s) / "in" / "pipe")
    left_out(ok(pack(s, "in", "*", "pipe", to_name="one.zip")), "in/pipe")
    (folder(s) / "in" / "pipe").unlink()

    waited = []

    def write_nothing() -> None:  # lets a reader that waits go on, so this test ends
        waited.append(True)
        os.close(os.open(b, os.O_WRONLY | os.O_NONBLOCK))

    def swap() -> None:
        b.unlink()
        os.mkfifo(b)

    once_walked(monkeypatch, swap)
    late = threading.Timer(20, write_nothing)
    late.start()
    try:
        res = ok(pack(s, "in", "a.csv", "b.csv"))
    finally:
        late.cancel()
        late.join()
    assert not waited
    left_out(res, "in/b.csv")


@pytest.mark.parametrize("change", ["grows", "shrinks"])
def test_a_file_that_changes_while_it_is_packed_is_refused(s, work, monkeypatch, change):
    """Pack copies exactly the bytes it measured (and held to unpack's rules): a file that
    grows or shrinks meanwhile is FILE_CHANGED, and no zip is written."""
    path = put(s, "in/a.csv", SECRET)
    put(s, "in/b.csv", SECRET)
    size = len(SECRET) * 3 if change == "grows" else 3
    once_walked(monkeypatch, lambda: os.truncate(path, size))
    e = refused(s, pack(s, "in", "a.csv", "b.csv"), "FILE_CHANGED", work)
    assert e.category is ErrorCategory.CONFLICT and "in/a.csv" in e.message
    assert e.hint == "Pack again once nothing is writing to it."


@pytest.mark.parametrize("still_open", [True, False])
def test_a_file_rewritten_in_place_as_it_is_packed_is_refused(s, work, monkeypatch, still_open):
    """As many bytes as before, so only its modified time says it: half of the old file and
    half of the new are no file anyone wrote."""
    path = put(s, "in/a.csv", SECRET)
    os.utime(path, (1_700_000_000, 1_700_000_000))
    real, writing = zipfile.ZipFile.open, []

    def open_(archive, *args, **kwargs):  # pack has opened the file, and copies it next
        writing.append(os.open(path, os.O_RDWR))
        os.write(writing[0], b"x" * len(SECRET))
        if not still_open:
            os.close(writing[0])
        return real(archive, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", open_)
    try:
        e = refused(s, pack(s, "in", "a.csv"), "FILE_CHANGED", work)
    finally:
        if still_open:
            os.close(writing[0])
    assert len(writing) == 1 and e.message == "in/a.csv changed while it was packed"


@pytest.mark.parametrize("ago_s", [0, 3600])
def test_a_file_written_to_within_a_tick_of_the_clock_is_never_packed_torn(
    s, work, monkeypatch, ago_s
):
    """Saved, opened by pack, and saved again halfway through: the disk's clock had not moved on,
    so its time is the same. Only a file that was saved just before is read once more."""
    old, new = (os.urandom(packing.CHUNK) * 2 for _ in range(2))
    path = put(s, "in/a.bin", old)
    then = time.time_ns() - ago_s * 1_000_000_000
    os.utime(path, ns=(then, then))
    real_open, real_read, real_crc = zipfile.ZipFile.open, packing._read, packing._crc
    copying, again = [], []

    def open_(archive, *args, **kwargs):  # what is read from now on goes into the zip
        copying.append(True)
        return real_open(archive, *args, **kwargs)

    def read(source, *args):
        chunk = real_read(source, *args)
        if copying and not ago_s:
            copying.clear()
            path.write_bytes(new)
            os.utime(path, ns=(then, then))
        return chunk

    monkeypatch.setattr(zipfile.ZipFile, "open", open_)
    monkeypatch.setattr(packing, "_read", read)
    monkeypatch.setattr(packing, "_crc", lambda *args: again.append(True) or real_crc(*args))
    if ago_s and os.name != "nt":  # when a file changed last can't be set: so the clock is
        clock = time.time_ns
        monkeypatch.setattr(ids, "_last", ids._last)  # the next test's ids are of the real time
        monkeypatch.setattr(time, "time_ns", lambda: clock() + ago_s * 1_000_000_000)
    if ago_s:
        ok(pack(s, "in", "a.bin"))
        assert not again
    else:
        e = refused(s, pack(s, "in", "a.bin"), "FILE_CHANGED", work)
        assert again and e.message == "in/a.bin changed while it was packed"


def test_a_file_gone_once_it_was_walked_is_said(s, work, monkeypatch):
    path = put(s, "in/a.csv", SECRET)
    once_walked(monkeypatch, path.unlink)
    e = refused(s, pack(s, "in", "a.csv"), "FILE_UNREADABLE", work)
    assert e.message == "in/a.csv could not be read (FileNotFoundError)"


def test_a_hard_linked_file_is_refused(s, work, tmp_path, monkeypatch):
    """Its other name may be in another tenant's folder: refused as a read refuses it, before
    anything is read."""
    put(s, "in/a.csv", SECRET)
    os.link(put(s, "in/d/b.csv", SECRET), tmp_path / "other.csv")
    never_read(monkeypatch)
    e = refused(s, pack(s, "in", "*"), "HARD_LINKED_FILE", work)
    assert e.category is ErrorCategory.PERMISSION
    assert e.message == (
        "1 file has other names (hard links), so toft can't tell whose it is: in/d/b.csv"
    )


def test_hard_linked_files_are_named_and_counted(s, work, tmp_path, monkeypatch):
    """An environment uv or pnpm made holds thousands: one refusal says how many."""
    for i in range(12):
        os.link(put(s, f"in/d/{i:02}.py", SECRET), tmp_path / f"{i}.py")
    put(s, "in/d/own.csv", SECRET)
    never_read(monkeypatch)
    e = refused(s, pack(s, "in", "d"), "HARD_LINKED_FILE", work)
    first = ", ".join(f"in/d/{i:02}.py" for i in range(10))
    assert e.message == (
        "12 files have other names (hard links), so toft can't tell whose they are: "
        f"{first} and 2 more"
    )
    assert e.hint == (
        "Copy them to plain files (copies, not links) and pack those, or leave them out of `names`."
    )


def test_a_deep_tree_is_walked_without_recursion(s, work):
    """Forty folders deep in a Python that allows few more calls: the walk keeps its own
    stack."""
    deep = "d/" + "x/" * 40 + "a.csv"
    put(s, f"in/{deep}", SECRET)
    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(200)
    try:
        res = pack(s, "in", "d")
    finally:
        sys.setrecursionlimit(limit)
    assert ok(res).report["members"] == [deep]


@pytest.mark.parametrize("name", ["a.csv.", "b.csv ", "con.csv"])
def test_a_name_windows_keeps_only_whole_is_refused(s, work, monkeypatch, name):
    """A file a program made under a name Windows drops or reserves: unpack would refuse it,
    and toft can't open it, so pack refuses it before any read."""
    put(s, "in/a.csv", SECRET)
    path = folder(s) / "in" / name
    whole = Path("\\\\?\\" + str(path)) if sys.platform == "win32" else path
    whole.write_bytes(SECRET)
    never_read(monkeypatch)
    try:
        e = refused(s, pack(s, "in", "*"), "ARCHIVE_UNSAFE_NAME", work)
    finally:
        whole.unlink()
    assert e.message.startswith(f"in/{name}: ") and e.hint == PACK_HINT


def test_a_folder_of_too_many_files_stops_the_walk(s, work, monkeypatch):
    """10,002 files (4 here): refused as soon as they are found, whatever else is there."""
    monkeypatch.setattr(listing, "MAX_MEMBERS", 2)
    for i in range(9):
        put(s, f"in/{i}.csv", SECRET)
    looked = []
    real = os.lstat
    monkeypatch.setattr(os, "lstat", lambda p, *a, **k: looked.append(str(p)) or real(p, *a, **k))
    e = refused(s, pack(s, "in", "*"), "ARCHIVE_TOO_MANY_MEMBERS", work)
    assert e.message == "in.zip holds more than 2 members" and "several zips" in e.hint
    assert not [p for p in looked if p.endswith("5.csv")]


def test_a_large_file_is_copied_a_chunk_at_a_time(s, work):
    """64 MiB that do not compress take a few MiB of memory."""
    path = put(s, "in/big.bin", b"")
    with path.open("wb") as f:
        for _ in range(64):
            f.write(os.urandom(2**20))
    tracemalloc.start()
    try:
        ok(pack(s, "in", "big.bin"))
        _, most = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert most < 16 * 2**20


# -- where it goes ------------------------------------------------------------------------------


def test_a_lake_is_neither_packed_nor_packed_into(s, work):
    """A lake's files are its tables' versions: refused as the scope packed; as the target,
    storage refuses to write into one."""
    ok(s.dispatch("storage.create", scope="lakes/sales", kind="lake"))
    put(s, "t/part-0.parquet", SECRET, scope="lakes/sales")
    e = refused(s, pack(s, "t", "*", scope="lakes/sales"), "LAKE_FILES_REFUSED", work)
    assert "lakes/sales is a lake" in e.message
    put(s, "in/a.csv", SECRET)
    lake = folder(s, "lakes/sales")
    before = tree(lake)
    refused(s, pack(s, "in", "a.csv", to_scope="lakes/sales"), "LAKE_READ_ONLY", lake, before)


def test_the_zip_is_as_strict_as_the_files_scope(s, work):
    """A laxer target takes it only with allow_classification, recorded as the override."""
    ok(s.dispatch("storage.create", scope="hr", classification="restricted"))
    put(s, "in/pay.csv", SECRET, scope="hr")
    e = refused(s, pack(s, "in", "*", scope="hr"), "CLASSIFICATION_BLOCKED", work)
    assert "restricted" in e.message and "--allow-classification restricted" in e.hint
    res = ok(pack(s, "in", "*", scope="hr", allow_classification="restricted"))
    assert res.report["classification"] == "restricted" == res.classification
    assert res.report["classification_override"] == {
        "value": "restricted",
        "scope": "internal",
        "allowed": "restricted",
    }


def test_a_zip_whose_path_is_too_long_is_named(s, work, monkeypatch):
    """The part file beside it has a short name: the move into place is what is refused."""
    put(s, "in/a.csv", SECRET)

    def too_long(source, target):
        raise OSError(errno.ENAMETOOLONG, "File name too long")

    on_each_move(monkeypatch, too_long)
    e = refused(s, pack(s, "in", "a.csv"), "PATH_TOO_LONG", work)
    assert e.category == ErrorCategory.RESOURCE and "in.zip" in e.message
    assert "LongPathsEnabled" in e.hint


def test_a_full_disk_while_packing_is_disk_full(s, work, full_disk):
    put(s, "in/a.csv", SECRET)
    full_disk()
    e = refused(s, pack(s, "in", "a.csv"), "DISK_FULL", work)
    assert e.category == ErrorCategory.RESOURCE and "in.zip" in e.message


def test_a_dry_run_makes_no_temp_scope(s, work, temps_made):
    put(s, "in/a.csv", SECRET)
    ok(pack(s, "in", "a.csv", dry_run=True))
    ok(pack(s, "in", "a.csv"))
    ok(pack(s, "in", "a.csv", if_exists="skip"))
    assert len(temps_made) == 1  # the real call's


def test_a_file_whose_path_is_too_long_is_never_left_out_without_a_word(s, work, monkeypatch):
    """With long paths off, Windows says such a file is not there."""
    put(s, "in/a.csv", SECRET)
    put(s, "in/d/b.csv", SECRET)
    gone = FileNotFoundError(errno.ENOENT, "The system cannot find the path specified")
    gone.winerror = 3
    failing_look(monkeypatch, "b.csv", gone)
    monkeypatch.setattr("toft.core.paths._takes_long_paths", lambda: False)
    monkeypatch.setattr("toft.core.paths.MAX_PATH", 10)
    never_read(monkeypatch)
    e = refused(s, pack(s, "in", "a.csv", "d"), "PATH_TOO_LONG", work)
    assert e.category is ErrorCategory.RESOURCE and e.message.startswith("in/d/b.csv: ")
    assert "LongPathsEnabled" in e.hint


def test_a_file_the_walk_may_not_look_at_is_named(s, work, monkeypatch):
    put(s, "in/a.csv", SECRET)
    denied = PermissionError(errno.EACCES, "Permission denied", str(work / "in/a.csv"))
    failing_look(monkeypatch, "a.csv", denied)  # the system names what it won't look at
    e = refused(s, pack(s, "in", "*"), "FILE_UNREADABLE", work)
    assert e.message == "in/a.csv could not be read (PermissionError)" and e.hint == READ_IT


def test_a_file_deleted_as_pack_walks_is_not_packed(s, work, monkeypatch):
    put(s, "in/a.csv", SECRET)
    put(s, "in/b.csv", SECRET)
    failing_look(monkeypatch, "b.csv", FileNotFoundError(errno.ENOENT, "gone"))
    assert ok(pack(s, "in", "*")).report["members"] == ["a.csv"]
