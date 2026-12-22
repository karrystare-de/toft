"""files.unpack: a zip's or tar's members into a scope, in main, through storage (ported from
debox). Archives come from outside toft, so every hostile case (a path out of its folder, a
link, a bomb, a lying header, a name Windows refuses, two names that differ only in case) is
refused before anything is written, the call's temp scope goes on every path, and no message
shows a member's content."""

from __future__ import annotations

import errno
import gzip
import io
import os
import shlex
import struct
import sys
import tarfile
import time
import zipfile
import zlib
from pathlib import Path

import pytest

import toft_files
from toft.contracts import Status
from toft.core.errors import ErrorCategory
from toft.core.names import WINDOWS_NAME_RULE
from toft.core.scoped_paths import HeldFolder
from toft.testing import held_open, on_each_move
from toft_files import archives, listing

from .files_helpers import (
    BROKEN_TARS,
    CLOSE_IT,
    HIDDEN,
    READ_IT,
    cannot_open,
    capped,
    children,
    error,
    folder,
    never_shown,
    ok,
    put,
    refused,
    tarred,
    temp_scopes,
    three_tar,
    tree,
    unpack,
    zipped,
)

SECRET = f"id,name\n1,{HIDDEN}\n".encode()  # a member's content


@pytest.fixture
def work(s):
    ok(s.dispatch("storage.create", scope="work"))
    return folder(s, "work")


def test_show_and_unpack_know_one_list_of_archives():
    """One TARS, one BROKEN: show looks inside every archive unpack unpacks."""
    from toft_files import showing

    assert not hasattr(showing, "TARS") and not hasattr(showing, "ARCHIVE_ERRORS")
    for ext in archives.TARS:
        assert showing.kind_by_name(f"a{ext}") == "tar" == archives.kind_of(f"a{ext.upper()}")
    assert {".tbz2", ".txz"} <= set(archives.TARS)


def test_one_ratio_rule_for_archives_and_workbooks():
    """A member over 1 MiB that unpacks to more than 100 times its packed size is a bomb,
    in an archive and in a workbook alike; a smaller one never is."""
    from toft_files.types.excel import package

    assert (listing.RATIO, listing.SMALL) == (100, 2**20)
    assert not listing.expands_too_much(listing.SMALL, 0)  # small: never a bomb
    assert listing.expands_too_much(listing.SMALL + 1, 0)
    assert not listing.expands_too_much(100 * 2**20, 2**20)  # exactly 100 times
    assert listing.expands_too_much(100 * 2**20 + 1, 2**20)
    assert package.expands_too_much is listing.expands_too_much


def test_unpack_writes_each_member_through_storage(s, work):
    put(s, "in/batch.zip", zipped({"a.csv": SECRET, "2026/b.csv": b"id\n2\n", "empty/": b""}))
    res = ok(unpack(s, "in/batch.zip", to_dir="drop"))
    assert tree(work) == {"drop/2026/b.csv": b"id\n2\n", "drop/a.csv": SECRET}
    report = res.report
    assert (report["scope"], report["path"], report["to_scope"]) == ("raw", "in/batch.zip", "work")
    assert report["written"] == ["drop/a.csv", "drop/2026/b.csv"] and report["skipped"] == []
    assert report["member_count"] == 2 and report["bytes"] == len(SECRET) + 5
    assert "members" not in report  # pack's `members` is a list; a count is `member_count`
    assert report["classification"] == "internal" == res.classification
    assert "classification_override" not in report and "dry_run" not in report
    # storage checked every target, then moved the members into place: two child runs
    runs = ok(s.dispatch("runs.list", operation="storage.write_file", all=True)).report["runs"]
    assert [r["operation"] for r in runs] == ["storage.write_files"] * 2  # a name prefix
    assert {r["parent"] for r in runs} == {res.run_id}
    # their params keep how many names, never the names (`unrecorded`, as secrets are kept out)
    shown = [ok(s.dispatch("runs.show", run_id=r["run_id"])).report for r in runs]
    assert [r["params"]["names"] for r in shown] == ["<2 not recorded>"] * 2
    assert "a.csv" not in str(shown)
    assert temp_scopes(s) == []
    never_shown(s, res, HIDDEN)


def test_a_big_unpack_makes_as_many_child_runs_as_a_small_one(s, work):
    """Storage checks and writes every member in two calls, so a 10,000-member archive
    makes as many child runs as a 2-member one (300 here)."""
    put(s, "in/two.zip", zipped({"a.csv": SECRET, "d/b.csv": b"b"}))
    put(s, "in/many.zip", zipped({f"d{i % 7}/m{i}.csv": b"x" for i in range(300)}))
    small, big = ok(unpack(s, "in/two.zip")), ok(unpack(s, "in/many.zip"))
    assert big.report["member_count"] == 300 and len(tree(work)) == 302
    assert children(s, big.run_id) == children(s, small.run_id)
    assert children(s, big.run_id).count("storage.write_files") == 2


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("../evil.csv", "leads out of its folder"),
        ("/abs.csv", "is an absolute path"),
        ("C:/x.csv", "names a drive"),
        ("a\\..\\b.csv", "holds a backslash"),
    ],
)
def test_unpack_zip_slip_refused(s, work, name, why):
    put(s, "in/slip.tar", tarred({"ok.csv": SECRET, name: SECRET}, "w"))
    e = refused(s, unpack(s, "in/slip.tar"), "ARCHIVE_UNSAFE_PATH", work)
    assert f"in/slip.tar: member {name!r} {why}" in e.message
    assert e.category == ErrorCategory.INVALID_INPUT and "relative" in e.hint
    put(s, "in/slip.zip", zipped_as({"ok.csv": SECRET, name: SECRET}))
    e = refused(s, unpack(s, "in/slip.zip"), "ARCHIVE_UNSAFE_PATH", work)
    assert f"in/slip.zip: member {name!r} {why}" in e.message
    leaf = name.replace("\\", "/").rsplit("/", 1)[-1]
    home = Path(os.environ["TOFT_HOME"])
    assert not list(home.rglob(leaf)) and not list(home.rglob("ok.csv"))


def zipped_as(members: dict[str, bytes]) -> bytes:
    """A zip that holds `members` under their names as given: Python's zipfile ends a name at
    a NUL, and turns a backslash into / on Windows, as it writes one too."""
    plain = {name: name.replace("\\", "#").replace("\0", "%") for name in members}
    data = zipped({plain[name]: content for name, content in members.items()})
    for name, stood_in in plain.items():
        data = data.replace(stood_in.encode(), name.encode())
    return data


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("a\\b.txt", "ARCHIVE_UNSAFE_PATH"),
        ("d\\", "ARCHIVE_UNSAFE_PATH"),
        ("a.txt\0evil", "ARCHIVE_UNSAFE_NAME"),
        ("a\0/../../x", "ARCHIVE_UNSAFE_PATH"),
    ],
)
def test_a_zip_name_is_looked_at_as_the_archive_gives_it(s, work, name, code):
    """zipfile repairs a name before toft sees it (a backslash is / on Windows, and a NUL ends
    the name): refused, as in a tar, never written under another name."""
    put(s, "in/odd.zip", zipped_as({"ok.csv": SECRET, name: SECRET}))
    e = refused(s, unpack(s, "in/odd.zip"), code, work)
    assert f"member {name!r}" in e.message
    listed = ok(s.dispatch("files.show", scope="raw", dir="in", name="odd.zip")).report["members"]
    assert [m["name"] for m in listed] == ["ok.csv", name]


@pytest.mark.parametrize("name", ["é\\b.txt", "é.txt"])
def test_a_name_in_a_zip_s_unicode_field_is_looked_at_too(s, work, name):
    """Info-ZIP gives a name again as UTF-8 in an extra field, which zipfile takes in place of
    the directory's: one it would change is refused, and any other is the member's name."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        info = zipfile.ZipInfo("x.txt")
        said = struct.pack("<BL", 1, zlib.crc32(b"x.txt")) + name.encode()
        info.extra = struct.pack("<HH", 0x7075, len(said)) + said
        z.writestr(info, SECRET)
    put(s, "in/up.zip", buffer.getvalue())
    if "\\" in name:
        e = refused(s, unpack(s, "in/up.zip"), "ARCHIVE_UNSAFE_PATH", work)
        assert f"member {name!r}" in e.message
    else:
        assert ok(unpack(s, "in/up.zip")).report["written"] == [name]


def test_a_zip_s_folder_that_holds_bytes_is_refused(s, work):
    """Folders are not written, so what one holds would be dropped without a word."""
    put(s, "in/full.zip", zipped({"a.csv": SECRET, "d/": SECRET, "e/": b""}))
    e = refused(s, unpack(s, "in/full.zip"), "ARCHIVE_UNSAFE_MEMBER", work)
    assert f"member 'd/' is marked as a folder and holds {len(SECRET)} B" in e.message
    listed = ok(s.dispatch("files.show", scope="raw", dir="in", name="full.zip")).report["members"]
    assert listed == [{"name": n, "bytes": len(SECRET)} for n in ("a.csv", "d/")]


@pytest.mark.parametrize("name", ["a//b.csv", "", "d/./", "."])
def test_unpack_empty_segments_refused(s, work, name):
    """A member with an empty folder name, or none at all, names no file in a folder."""
    put(s, "in/odd.tar", tarred({"ok.csv": SECRET, name: SECRET}, "w"))
    refused(s, unpack(s, "in/odd.tar"), "ARCHIVE_UNSAFE_PATH", work)


def test_unpack_a_leading_dot_folder_is_the_archive_s_top(s, work):
    """`tar -czf x.tgz .` lists ./a.csv: the `.` folder is where the archive starts."""
    put(s, "in/dot.tgz", tarred({"./": None, "./a.csv": SECRET, "./d/./b.csv": b"b"}))
    assert ok(unpack(s, "in/dot.tgz")).report["written"] == ["a.csv", "d/b.csv"]
    assert tree(work) == {"a.csv": SECRET, "d/b.csv": b"b"}


def test_unpack_links_refused(s, work):
    for kind, mode in ((tarfile.SYMTYPE, "w"), (tarfile.LNKTYPE, "w:gz")):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode=mode) as t:
            t.addfile(tarfile.TarInfo("a.csv"), io.BytesIO(b""))
            link = tarfile.TarInfo("etc")
            link.type, link.linkname = kind, "/etc/passwd"
            t.addfile(link)
        put(s, "in/link.tgz", buffer.getvalue())
        e = refused(s, unpack(s, "in/link.tgz"), "ARCHIVE_UNSAFE_MEMBER", work)
        assert "'etc'" in e.message and "link" in e.message
    for kind in (tarfile.FIFOTYPE, tarfile.CHRTYPE, tarfile.BLKTYPE):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as t:
            special = tarfile.TarInfo("dev")
            special.type = kind
            t.addfile(special)
        put(s, "in/dev.tar", buffer.getvalue())
        e = refused(s, unpack(s, "in/dev.tar"), "ARCHIVE_UNSAFE_MEMBER", work)
        assert "'dev'" in e.message and "special file" in e.message
    info = zipfile.ZipInfo("ln")
    info.external_attr = 0o120777 << 16  # a symlink, as Unix zip stores one
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("a.csv", SECRET)
        z.writestr(info, "/etc/passwd")
    put(s, "in/link.zip", buffer.getvalue())
    e = refused(s, unpack(s, "in/link.zip"), "ARCHIVE_UNSAFE_MEMBER", work)
    assert "'ln'" in e.message and "copy the file" in e.hint.lower()


def test_unpack_bomb_and_size_limit():
    """A member that expands far more than data does is a bomb, also under a limit it
    passes too (raising the limit would not help); members past the limit are too large."""
    with capped(max_unpack_bytes=10) as small:
        ok(small.dispatch("storage.create", scope="work"))
        work = folder(small, "work")
        put(small, "in/bomb.zip", zipped({"zeros.bin": b"\0" * (5 * 2**20), "a.csv": SECRET}))
        e = refused(small, unpack(small, "in/bomb.zip"), "ARCHIVE_BOMB", work)
        assert "'zeros.bin'" in e.message and "5.0 MiB" in e.message
        assert "100 times" in e.message and "max_unpack_bytes" not in e.hint
        put(small, "in/big.zip", zipped({"a.txt": "more than ten bytes " + HIDDEN}))
        e = refused(small, unpack(small, "in/big.zip"), "ARCHIVE_TOO_LARGE", work)
        assert "10 B" in e.message and "FilesConfig(max_unpack_bytes=" in e.hint


def test_unpack_size_limit(monkeypatch):
    """The members' declared sizes count together, and a tar's listing stops as soon as
    they pass the limit: nothing past it is read. Exactly the limit unpacks."""
    with capped(max_unpack_bytes=12) as small:
        ok(small.dispatch("storage.create", scope="work"))
        work = folder(small, "work")
        put(small, "in/two.zip", zipped({"a.txt": b"123456", "b.txt": b"1234567"}))
        refused(small, unpack(small, "in/two.zip"), "ARCHIVE_TOO_LARGE", work)
        members = {f"{n}.txt": b"123456" for n in "abcde"}
        put(small, "in/many.tar", tarred(members, "w"))
        listed: list[str] = []
        real = tarfile.TarFile.next

        def next_(self):
            info = real(self)
            if info is not None:
                listed.append(info.name)
            return info

        monkeypatch.setattr(tarfile.TarFile, "next", next_)
        refused(small, unpack(small, "in/many.tar"), "ARCHIVE_TOO_LARGE", work)
        assert set(listed) == {"a.txt", "b.txt", "c.txt"}  # 18 bytes past 12: no further
        put(small, "in/fits.tar", tarred({"a.txt": b"123456", "b.txt": b"123456"}, "w"))
        assert ok(unpack(small, "in/fits.tar")).report["bytes"] == 12


def test_unpack_a_compressed_tar_bomb(s, work):
    """A tar's members have no packed size of their own: the declared total is held to the
    rule against the archive's own size."""
    put(s, "in/bomb.tar.gz", tarred({"a.csv": SECRET, "zeros.bin": b"\0" * (5 * 2**20)}))
    e = refused(s, unpack(s, "in/bomb.tar.gz"), "ARCHIVE_BOMB", work)
    assert "in/bomb.tar.gz unpacks to" in e.message and "100 times" in e.message
    put(s, "in/fine.tar.gz", tarred({"a.csv": SECRET, "b.bin": os.urandom(3 * 2**20)}))
    assert ok(unpack(s, "in/fine.tar.gz")).report["member_count"] == 2


def test_unpack_encrypted_unsupported(s, work):
    data = bytearray(zipped({"a.csv": SECRET}))
    for sig, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):  # the flag in both headers
        data[data.find(sig) + at] |= 1
    put(s, "in/enc.zip", bytes(data))
    e = refused(s, unpack(s, "in/enc.zip"), "ARCHIVE_ENCRYPTED", work)
    assert e.category == ErrorCategory.UNSUPPORTED and "'a.csv'" in e.message
    assert "password" in e.hint


def test_unpack_a_compression_zipfile_does_not_read_is_unsupported(s, work):
    data = bytearray(zipped({"a.csv": SECRET}, zipfile.ZIP_STORED))
    for sig, at in ((b"PK\x03\x04", 8), (b"PK\x01\x02", 10)):  # the method: 9 is deflate64
        data[data.find(sig) + at] = 9
    put(s, "in/d64.zip", bytes(data))
    e = refused(s, unpack(s, "in/d64.zip"), "ARCHIVE_FORMAT_UNSUPPORTED", work)
    assert e.category == ErrorCategory.UNSUPPORTED and "'a.csv'" in e.message


def no_lzma(monkeypatch) -> None:
    """A Python built without lzma (its `_lzma` module): importing it fails."""
    monkeypatch.setitem(sys.modules, "lzma", None)
    monkeypatch.setitem(sys.modules, "_lzma", None)


def test_the_plugin_loads_without_lzma(monkeypatch):
    """lzma is imported only where an xz archive is opened: each module on the archives'
    path loads on a Python without it (as its own copy, the real one left alone)."""
    import importlib.util

    no_lzma(monkeypatch)
    with pytest.raises(ImportError):
        import lzma  # noqa: F401 - the seam works
    folder_ = Path(toft_files.__file__).parent
    for name in ("archives", "showing", "packing", "handlers"):
        spec = importlib.util.spec_from_file_location(f"nolzma_{name}", folder_ / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, spec.name, module)  # dataclasses look it up
        spec.loader.exec_module(module)  # raises if the module imports lzma


@pytest.mark.parametrize("name", ["in/a.tar.xz", "in/a.txz", "in/a.tar"])  # xz inside .tar too
def test_an_xz_tar_without_lzma_is_unsupported(s, work, monkeypatch, name):
    """Without lzma an xz tar can't be read: ARCHIVE_FORMAT_UNSUPPORTED, saying why and
    what to do, from unpack and show alike; nothing is written."""
    put(s, name, tarred({"a.csv": SECRET}, "w:xz"))
    put(s, "in/b.tgz", tarred({"b.csv": SECRET}))
    no_lzma(monkeypatch)
    for res in (
        unpack(s, name),
        unpack(s, name, dry_run=True),
        s.dispatch("files.show", scope="raw", dir="in", name=name.rpartition("/")[2]),
    ):
        e = refused(s, res, "ARCHIVE_FORMAT_UNSUPPORTED", work)
        assert e.category == ErrorCategory.UNSUPPORTED
        assert e.message == f"{name} is compressed with xz, and this Python was built without lzma"
        assert "with lzma" in e.hint and "7-Zip" in e.hint
    assert ok(unpack(s, "in/b.tgz")).report["written"] == ["b.csv"]  # gzip needs no lzma


def test_a_zip_member_compressed_with_lzma_without_lzma_is_unsupported(s, work, monkeypatch):
    put(s, "in/x.zip", zipped({"a.csv": SECRET}, zipfile.ZIP_LZMA))
    no_lzma(monkeypatch)
    e = refused(s, unpack(s, "in/x.zip"), "ARCHIVE_FORMAT_UNSUPPORTED", work)
    assert e.category == ErrorCategory.UNSUPPORTED and "'a.csv'" in e.message
    assert "(method 14)" in e.message


@pytest.mark.parametrize(
    "name",
    ["con.csv", "aux/a.csv", "a?.csv", "b.csv.", "x/lpt1"]
    + ["com0.csv", "LPT0/a.csv", "com¹.csv", "lpt³", "CONIN$", "d/conout$.csv", "clock$.txt"],
)
def test_unpack_windows_reserved_name_refused(s, work, name):
    """Names are refused, never rewritten: a reserved name, a character or an ending
    Windows does not allow, in the file's name or a folder's."""
    put(s, "in/names.zip", zipped({"ok.csv": SECRET, name: SECRET}))
    e = refused(s, unpack(s, "in/names.zip"), "ARCHIVE_UNSAFE_NAME", work)
    assert repr(name) in e.message and "Rename" in e.hint


def test_unpack_case_duplicates_refused(s, work):
    """Two members that are one file where case does not matter (Windows, macOS) are
    refused on every system, as are a name twice and a name that is a file and a folder."""
    cases = (
        {"A.csv": SECRET, "a.csv": SECRET},
        {"Dir/a.csv": SECRET, "dir/A.csv": SECRET},
        {"x": SECRET, "x/y.csv": SECRET},
        {"x/y.csv": SECRET, "X": SECRET},
    )
    for members in cases:
        put(s, "in/dup.zip", zipped(members))
        e = refused(s, unpack(s, "in/dup.zip"), "ARCHIVE_UNSAFE_MEMBER", work)
        assert all(repr(n) in e.message for n in members), (members, e.message)
    put(s, "in/dot.zip", zipped({"./a.csv": SECRET, "a.csv": SECRET}))  # one path, two names
    e = refused(s, unpack(s, "in/dot.zip"), "ARCHIVE_UNSAFE_MEMBER", work)
    assert e.message == "in/dot.zip has './a.csv' and 'a.csv', which are one path"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z, pytest.warns(UserWarning, match="Duplicate name"):
        z.writestr("a.csv", SECRET)
        z.writestr("a.csv", SECRET)
    put(s, "in/twice.zip", buffer.getvalue())
    e = refused(s, unpack(s, "in/twice.zip"), "ARCHIVE_UNSAFE_MEMBER", work)
    assert "'a.csv' twice" in e.message


@pytest.mark.parametrize(
    "members",
    [
        ["café.csv", "café.csv"],  # é as one character (NFC) and as e and a mark (NFD)
        ["CAFÉ.csv", "café.csv"],  # and in another case
        ["résumé/a.csv", "x.csv", "résumé/a.csv"],  # in a folder's name
    ],
    ids=["nfc-nfd", "nfc-nfd-case", "folder"],
)
def test_unpack_names_alike_in_another_normal_form_are_refused(s, work, members):
    """macOS (APFS) holds `é` written as one character and as `e` and a combining mark as
    one name: two members that differ only so are one file there, and refused on every
    system, as names that differ only in case are."""
    put(s, "in/nf.zip", zipped(dict.fromkeys(members, SECRET)))
    for res in (unpack(s, "in/nf.zip"), unpack(s, "in/nf.zip", dry_run=True)):
        e = refused(s, res, "ARCHIVE_UNSAFE_MEMBER", work)
        assert e.message == (
            f"in/nf.zip has {members[0]!r} and {members[-1]!r}, one file where an accent "
            "written two ways is one name (macOS)"
        )


@pytest.mark.parametrize(
    ("name", "mode"),
    [
        ("b.tar", "w"),
        ("b.tgz", "w:gz"),
        ("b.tar.gz", "w:gz"),
        ("b.tar.bz2", "w:bz2"),
        ("b.tbz2", "w:bz2"),
        ("b.tbz", "w:bz2"),
        ("b.TAR.XZ", "w:xz"),
        ("b.txz", "w:xz"),
    ],
)
def test_unpack_tar_round_trip(s, work, name, mode):
    """Every tar the formats name; empty folders are skipped and a nested archive is written
    as the file it is, never unpacked."""
    inner = zipped({"deep.csv": b"x\n1\n"})
    members = {"data": None, "data/a.csv": SECRET, "data/sub/b.csv": b"b", "empty": None}
    put(s, f"in/{name}", tarred({**members, "inner.zip": inner}, mode))
    res = ok(unpack(s, f"in/{name}"))
    assert tree(work) == {"data/a.csv": SECRET, "data/sub/b.csv": b"b", "inner.zip": inner}
    assert res.report["member_count"] == 3 and not (work / "empty").exists()


def test_a_zip_s_total_is_held_to_the_ratio(s, work):
    """Members of exactly 1 MiB of zeros each pass the per-member rule (a member over 1 MiB
    is judged), but together they unpack to far more than 100 times the zip: a bomb."""
    ones = {f"z{i}.bin": b"\0" * listing.SMALL for i in range(3)}
    put(s, "in/many.zip", zipped(ones))
    e = refused(s, unpack(s, "in/many.zip"), "ARCHIVE_BOMB", work)
    assert e.message.startswith("in/many.zip unpacks to 2.0 MiB from ")  # stops at the 2nd
    assert "more than 100 times" in e.message


@pytest.mark.parametrize("gz", [False, True], ids=["tar", "tar.gz"])
@pytest.mark.parametrize("shape", BROKEN_TARS)
def test_a_tar_that_does_not_end_as_a_tar_is_corrupt(s, work, shape, gz):
    """tarfile stops without a word at a header it can't read: whatever follows the last
    member must be the end's zero blocks (one is enough), or the tar is broken and nothing
    is written."""
    data = shape(three_tar(SECRET))
    name = "in/bad.tar.gz" if gz else "in/bad.tar"
    put(s, name, gzip.compress(data) if gz else data)
    e = refused(s, unpack(s, name), "ARCHIVE_CORRUPT", work)
    assert e.message.startswith(f"{name} could not be read") and "part way" in e.hint


@pytest.mark.parametrize(
    ("suffix", "mode"), [(".tar", "w"), (".tgz", "w:gz"), (".tbz2", "w:bz2"), (".txz", "w:xz")]
)
@pytest.mark.parametrize("size", ["-100000000", "-1", "-512"])
@pytest.mark.parametrize("python", ["this one", "before 3.12.12"])
def test_a_negative_tar_size_is_corrupt(s, work, monkeypatch, size, suffix, mode, python):
    """A pax header that says a member's size is negative is ARCHIVE_CORRUPT, to unpack and
    to show, whatever tarfile does with it: Python 3.12.10 follows it back (re-listing a
    member, or reading the next one from the wrong place), later ones list nothing."""
    if python != "this one":  # its rounding of a size to whole blocks, which refused none

        def blocks(self: tarfile.TarInfo, count: int) -> int:
            return -(-count // tarfile.BLOCKSIZE) * tarfile.BLOCKSIZE

        monkeypatch.setattr(tarfile.TarInfo, "_block", blocks)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode=mode, format=tarfile.PAX_FORMAT) as t:
        neg = tarfile.TarInfo("neg.csv")
        neg.pax_headers = {"size": size}
        t.addfile(neg, io.BytesIO(b""))
        big = tarfile.TarInfo("big.csv")
        big.size = len(SECRET)
        t.addfile(big, io.BytesIO(SECRET))
    put(s, f"in/neg{suffix}", buffer.getvalue())
    refused(s, unpack(s, f"in/neg{suffix}"), "ARCHIVE_CORRUPT", work)
    shown_ = ok(s.dispatch("files.show", scope="raw", dir="in", name=f"neg{suffix}"))
    assert [w.code for w in shown_.warnings] == ["ARCHIVE_CORRUPT"]
    assert "members_total" not in shown_.report


@pytest.mark.parametrize("before", [0, 1], ids=["the only member", "the last of two"])
@pytest.mark.parametrize("gz", [False, True], ids=["tar", "tar.gz"])
def test_a_tar_never_loses_its_last_member_to_a_bad_size(s, work, before, gz):
    """tarfile stops without a word at a size it refuses, once it is past the member: the
    tar's end follows, and the member is missing."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz" if gz else "w", format=tarfile.PAX_FORMAT) as t:
        for i in range(before + 1):
            info = tarfile.TarInfo(f"m{i}.csv")
            info.size = len(SECRET)
            info.pax_headers = {"size": "-512"} if i == before else {}
            t.addfile(info, io.BytesIO(SECRET))
    name = "neg.tar.gz" if gz else "neg.tar"
    put(s, f"in/{name}", buffer.getvalue())
    e = refused(s, unpack(s, f"in/{name}"), "ARCHIVE_CORRUPT", work)
    assert f"m{before}.csv" in e.message or "past " in e.message
    shown_ = ok(s.dispatch("files.show", scope="raw", dir="in", name=name))
    assert [w.code for w in shown_.warnings] == ["ARCHIVE_CORRUPT"]
    assert "members_total" not in shown_.report


def test_one_zero_block_ends_a_tar(s, work):
    """GNU tar accepts a tar that ends in a single zero block, and so does unpack."""
    put(s, "in/short-end.tar", three_tar(SECRET)[:3072] + b"\0" * 512)
    res = ok(unpack(s, "in/short-end.tar"))
    assert res.report["written"] == ["a.csv", "b.csv", "c.csv"]


def never_extracted(monkeypatch) -> None:
    """Fail the test if a member is copied out of the archive."""

    def extract(*args, **kwargs):
        raise AssertionError("a member was extracted")

    monkeypatch.setattr(archives.Archive, "extract", extract)


def test_unpack_dry_run_writes_nothing(s, work, monkeypatch):
    put(s, "in/batch.zip", zipped({"a.csv": SECRET, "d/b.csv": b"b", "c.csv": b"c"}))
    (work / "c.csv").write_bytes(b"old")
    never_extracted(monkeypatch)
    res = ok(unpack(s, "in/batch.zip", if_exists="skip", dry_run=True))
    report = res.report
    assert report["written"] == ["a.csv", "d/b.csv"] and report["skipped"] == ["c.csv"]
    assert report["member_count"] == 3 and report["bytes"] == len(SECRET) + 1
    assert report["dry_run"] is True
    assert tree(work) == {"c.csv": b"old"} and temp_scopes(s) == []
    e = refused(s, unpack(s, "in/batch.zip", dry_run=True), "FILE_EXISTS", work, tree(work))
    assert "c.csv" in e.message and "--if-exists" in e.hint
    dry = s.dispatch("runs.list", operation="files.unpack", all=True, where="dry_run=true")
    assert [r["run_id"] for r in ok(dry).report["runs"]] == [res.run_id]


def test_an_existing_target_fails_before_any_member_is_written(s, work, monkeypatch):
    """One target of many exists: storage's check of every target refuses it before a
    member is extracted, let alone written."""
    put(s, "in/batch.zip", zipped({"a.csv": SECRET, "b.csv": SECRET, "c.csv": SECRET}))
    (work / "b.csv").write_bytes(b"mine")
    with monkeypatch.context() as m:
        never_extracted(m)
        e = refused(s, unpack(s, "in/batch.zip"), "FILE_EXISTS", work, {"b.csv": b"mine"})
    assert "b.csv already exists" in e.message
    res = ok(unpack(s, "in/batch.zip", if_exists="skip"))
    assert res.report["written"] == ["a.csv", "c.csv"] and res.report["skipped"] == ["b.csv"]
    assert tree(work) == {"a.csv": SECRET, "b.csv": b"mine", "c.csv": SECRET}
    res = ok(unpack(s, "in/batch.zip", if_exists="overwrite"))
    assert res.report["written"] == ["a.csv", "b.csv", "c.csv"]
    assert (work / "b.csv").read_bytes() == SECRET


@pytest.mark.parametrize("dry_run", [False, True], ids=["real", "dry"])
def test_an_existing_target_says_how_to_unpack_anyway(s, work, dry_run):
    """A member keeps its path, so it can't take a free name: FILE_EXISTS says `--to-dir`,
    then storage's own hint: `--if-exists`, or an empty folder. A folder in a member's place
    takes no `--if-exists`: move it, or unpack elsewhere."""
    put(s, "in/batch.zip", zipped({"a.csv": SECRET, "b.csv": SECRET}))
    (work / "b.csv").write_bytes(b"mine")
    e = refused(s, unpack(s, "in/batch.zip", dry_run=dry_run), "FILE_EXISTS", work, tree(work))
    assert e.message == "b.csv already exists in scope 'work'"
    assert e.hint.startswith(
        "Unpack into another folder with --to-dir FOLDER; or: Pass --if-exists overwrite "
        "(if_exists='overwrite') to replace it, --if-exists skip to keep it, or write into an "
        "empty folder. (child run "
    )
    assert "free name" not in e.hint
    (work / "b.csv").unlink()
    (work / "b.csv").mkdir()
    for if_exists in ("fail", "overwrite", "skip"):
        res = unpack(s, "in/batch.zip", dry_run=dry_run, if_exists=if_exists)
        e = refused(s, res, "FILE_EXISTS", work, tree(work))
        assert e.message == "b.csv already exists in scope 'work' as a folder"
        assert e.hint.startswith(
            "Unpack into another folder with --to-dir FOLDER; or: Write into an empty folder, "
            "or move what is there out of the way first. (child run "
        )


@pytest.mark.parametrize("to_dir", ["out/", "out//"])
def test_a_to_dir_ending_in_a_slash_is_the_same_folder(s, work, monkeypatch, to_dir):
    """`out/` and `out//` are `out`: a member storage skips is not counted, extracted or
    written again, and is listed once."""
    put(s, "in/batch.zip", zipped({"a.csv": SECRET, "d/b.csv": b"b"}))
    (work / "out").mkdir()
    (work / "out" / "a.csv").write_bytes(b"mine")
    dry = ok(unpack(s, "in/batch.zip", to_dir=to_dir, if_exists="skip", dry_run=True)).report
    assert (dry["written"], dry["skipped"], dry["bytes"]) == (["out/d/b.csv"], ["out/a.csv"], 1)
    extracted: list[str] = []
    real = archives.Archive.extract

    def extract(self, members, folder_):
        extracted.extend(m.path for m in members)
        return real(self, members, folder_)

    monkeypatch.setattr(archives.Archive, "extract", extract)
    got = ok(unpack(s, "in/batch.zip", to_dir=to_dir, if_exists="skip")).report
    assert extracted == ["d/b.csv"]
    assert (got["written"], got["skipped"], got["bytes"]) == (["out/d/b.csv"], ["out/a.csv"], 1)
    assert tree(work / "out") == {"a.csv": b"mine", "d/b.csv": b"b"}
    extracted.clear()  # every member there now: nothing extracted, each listed once
    got = ok(unpack(s, "in/batch.zip", to_dir=to_dir, if_exists="skip")).report
    assert extracted == [] and got["written"] == []
    assert got["skipped"] == ["out/a.csv", "out/d/b.csv"]


def test_a_member_through_a_file_fails_before_any_member_is_written(s, work):
    (work / "d").write_bytes(b"a file")
    put(s, "in/batch.zip", zipped({"a.csv": SECRET, "d/b.csv": SECRET}))
    refused(s, unpack(s, "in/batch.zip"), "NOT_A_FOLDER", work, {"d": b"a file"})


def test_a_write_failure_mid_way_is_partial(s, work, monkeypatch):
    """Storage cannot move the second member into place (Windows refuses a file another
    program holds open): the first stays written, listed, and the hint says how to trash
    it; nothing is deleted on its own."""
    put(s, "in/batch.zip", zipped({"a.csv": SECRET, "b.csv": SECRET, "c.csv": SECRET}))

    def busy(source, target):
        if target == "b.csv":
            raise held_open()

    on_each_move(monkeypatch, busy)
    res = unpack(s, "in/batch.zip", to_dir="d")
    assert res.status is Status.PARTIAL
    assert res.report["written"] == ["d/a.csv"] and res.report["bytes"] == len(SECRET)
    (e,) = res.errors
    assert (e.code, e.category) == ("RESOURCE_BUSY", ErrorCategory.RESOURCE)
    assert "b.csv" in e.message and "Trash them with toft storage trash work PATH" in e.hint
    assert "--if-exists skip" in e.hint
    assert tree(work) == {"d/a.csv": SECRET} and temp_scopes(s) == []
    never_shown(s, res, HIDDEN)
    # the first member's write fails: nothing was written, so the call failed
    put(s, "in/b.zip", zipped({"b.csv": SECRET, "c.csv": SECRET}))
    e = refused(s, unpack(s, "in/b.zip", to_dir="d"), "RESOURCE_BUSY", work, tree(work))
    assert "Trash them" not in e.hint


def test_a_file_that_comes_while_members_are_moved_in_is_never_replaced(s, work, monkeypatch):
    """The reviewer's race: a user saves a file while a large archive unpacks."""
    put(s, "in/batch.zip", zipped({"a.csv": SECRET, "b.csv": SECRET, "c.csv": SECRET}))

    def user(source, target):
        if target == "a.csv":
            (work / "c.csv").write_bytes(b"my own notes")

    on_each_move(monkeypatch, user)
    res = unpack(s, "in/batch.zip")
    assert res.status is Status.PARTIAL and res.report["written"] == ["a.csv", "b.csv"]
    assert res.errors[0].code == "FILE_EXISTS" and "c.csv" in res.errors[0].message
    assert tree(work) == {"a.csv": SECRET, "b.csv": SECRET, "c.csv": b"my own notes"}


def copying_fails(monkeypatch, exc: OSError) -> None:
    """Every member's copy in the temp scope fails to be made, with `exc`."""

    def create(self, name):
        raise exc

    monkeypatch.setattr(HeldFolder, "create", create)


def test_a_full_disk_while_copying_out_is_disk_full(s, work, monkeypatch):
    """The temp scope's disk fills up while a member is copied out: DISK_FULL naming the
    member, nothing written, and the temp scope goes."""
    put(s, "in/a.zip", zipped({"a.csv": SECRET}))
    copying_fails(monkeypatch, OSError(errno.ENOSPC, "No space left on device"))
    e = refused(s, unpack(s, "in/a.zip"), "DISK_FULL", work)
    assert e.category == ErrorCategory.RESOURCE and "a.csv" in e.message


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(zipped({}), id="an-empty-zip"),
        pytest.param(zipped({"empty/": b"", "d/e/": b""}), id="folders-only"),
        pytest.param(tarred({"empty": None}, "w"), id="a-tar-of-a-folder"),
    ],
)
@pytest.mark.parametrize("dry_run", [False, True])
def test_an_archive_with_no_files_is_a_warning(s, work, data, dry_run):
    """Nothing to write is no error, but it is said: ARCHIVE_EMPTY, and no storage call."""
    put(s, "in/empty.zip" if data[:2] == b"PK" else "in/empty.tar", data)
    name = "in/empty.zip" if data[:2] == b"PK" else "in/empty.tar"
    res = ok(unpack(s, name, dry_run=dry_run))
    assert [(w.code, w.message) for w in res.warnings] == [
        ("ARCHIVE_EMPTY", "the archive holds no files; nothing was written")
    ]
    assert res.warnings[0].hint
    assert res.report["member_count"] == 0 and res.report["written"] == []
    assert tree(work) == {} and temp_scopes(s) == []
    assert "storage.write_files" not in children(s, res.run_id)


def test_the_command_a_hint_gives_runs(s, work, cli):
    """Its file's name needs quotes in a shell."""
    put(s, "in/no files.zip", zipped({}))
    (w,) = ok(unpack(s, "in/no files.zip")).warnings
    said, _, command = w.hint.partition("toft ")
    assert said == "See what it lists: "
    code, _, err = cli(*shlex.split(command))
    assert code == 0, err


def test_unpack_takes_the_archive_s_level(s, work):
    """Each member is written at the archive's level: a laxer scope takes it only with
    allow_classification, recorded as the override."""
    ok(s.dispatch("storage.create", scope="hr", classification="restricted"))
    ok(s.dispatch("storage.mark", scope="work", classification="public"))
    put(s, "pay.zip", zipped({"a.csv": SECRET, "b.csv": SECRET}), scope="hr")
    e = refused(s, unpack(s, "pay.zip", scope="hr"), "CLASSIFICATION_BLOCKED", work)
    assert "restricted" in e.message and "--allow-classification restricted" in e.hint
    res = ok(unpack(s, "pay.zip", scope="hr", allow_classification="restricted"))
    assert res.report["classification"] == "restricted" == res.classification
    assert res.report["classification_override"] == {
        "value": "restricted",
        "scope": "public",
        "allowed": "restricted",
    }
    assert tree(work) == {"a.csv": SECRET, "b.csv": SECRET}


def test_unpack_refuses_what_is_not_an_archive(s, work):
    put(s, "in/a.csv", SECRET)
    e = refused(s, unpack(s, "in/a.csv"), "NOT_AN_ARCHIVE", work)
    assert ".tar.bz2" in e.hint and ".zip" in e.hint
    for name in ("in/broken.zip", "in/broken.tar.gz"):
        put(s, name, b"PK\x03\x04 " + HIDDEN.encode())
        e = refused(s, unpack(s, name), "ARCHIVE_CORRUPT", work)
        assert e.message.startswith(f"{name} could not be read (")
    put(s, "in/cut.tgz", tarred({"a.csv": SECRET * 1000})[:-200])
    refused(s, unpack(s, "in/cut.tgz"), "ARCHIVE_CORRUPT", work)
    put(s, "in/batch.zip", zipped({"a.csv": SECRET}))
    e = refused(s, unpack(s, "in/batchh.zip"), "FILE_NOT_FOUND", work)
    assert "`batch.zip`" in e.hint
    refused(s, unpack(s, "in/*.zip"), "INVALID_PARAMS", work)
    put(s, "in/d.zip/x.csv", SECRET)
    refused(s, unpack(s, "in/d.zip"), "NOT_A_FILE", work)
    e = refused(s, unpack(s, "in/batch.zip", to_dir="../up"), "INVALID_PARAMS", work)
    assert "to_dir" in e.message
    refused(s, unpack(s, "in/batch.zip", to_scope="nowhere"), "SCOPE_NOT_FOUND", work)


@pytest.mark.parametrize(
    ("winerror", "hint", "category"),
    [(32, CLOSE_IT, ErrorCategory.RESOURCE), (None, READ_IT, ErrorCategory.PERMISSION)],
    ids=["held-open", "not-readable"],
)
def test_an_archive_that_cannot_be_opened_says_why(s, work, monkeypatch, winerror, hint, category):
    put(s, "in/a.zip", zipped({"a.csv": SECRET}))
    cannot_open(monkeypatch, "a.zip", winerror)
    e = refused(s, unpack(s, "in/a.zip"), "ARCHIVE_UNREADABLE", work)
    assert (e.category, e.hint) == (category, hint)
    assert e.message == "in/a.zip could not be read (PermissionError)"


def test_unpack_from_the_cli(s, work, cli, capsys):
    put(s, "in/batch.zip", zipped({"a.csv": SECRET}))
    code, out, err = cli("files", "unpack", "raw", "in/batch.zip", "--to-scope", "work")
    assert code == 0, err
    assert "a.csv" in out and HIDDEN not in out
    argv = ("files", "unpack", "raw", "in/batch.zip", "--to-scope", "work", "--to-dir", "d")
    code, out, err = cli(*argv, "--dry-run")
    assert code == 0, err
    assert "d/a.csv" in out and tree(work) == {"a.csv": SECRET}
    with pytest.raises(SystemExit):
        cli("files", "unpack", "--help")
    words = " ".join(capsys.readouterr().out.split())  # argparse wraps the help
    assert "refuses links, unsafe paths, bombs and lakes" in words


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' file names")
def test_unpack_a_name_windows_ignores_the_case_of(s, work):
    """On Windows the target scope already holding A.csv is a.csv's file too."""
    (work / "A.csv").write_bytes(b"mine")
    put(s, "in/a.zip", zipped({"a.csv": SECRET}))
    refused(s, unpack(s, "in/a.zip"), "FILE_EXISTS", work, {"A.csv": b"mine"})


# -- attacks, made for real ---------------------------------------------------------------------


@pytest.mark.parametrize("name", ["//server/share/x.csv", "\\\\server\\share\\x.csv", "C:x.csv"])
def test_a_share_or_a_drive_s_own_folder_is_outside(s, work, name):
    put(s, "in/slip.tar", tarred({"ok.csv": SECRET, name: SECRET}, "w"))
    refused(s, unpack(s, "in/slip.tar"), "ARCHIVE_UNSAFE_PATH", work)
    put(s, "in/slip.zip", zipped({"ok.csv": SECRET, name: SECRET}))
    refused(s, unpack(s, "in/slip.zip"), "ARCHIVE_UNSAFE_PATH", work)


@pytest.mark.parametrize("name", ["a.csv:evil", "a\x1b[2J.csv", "a.csv ", "d./a.csv", "a\nb.csv"])
def test_a_name_that_is_another_file_s_or_no_text_is_refused(s, work, name):
    """A stream of another file (`a.csv:evil`), control characters, and what Windows drops: the
    message shows none of it as it is."""
    put(s, "in/odd.tar", tarred({"ok.csv": SECRET, name: SECRET}, "w"))
    e = refused(s, unpack(s, "in/odd.tar"), "ARCHIVE_UNSAFE_NAME", work)
    assert e.message.isprintable() and WINDOWS_NAME_RULE in e.hint


def test_a_name_that_is_no_utf_8_is_refused(s, work):
    put(s, "in/latin.tar", tarred({"caf\udce9.csv": SECRET}, "w"))
    e = refused(s, unpack(s, "in/latin.tar"), "ARCHIVE_UNSAFE_NAME", work)
    assert "caf\\udce9.csv" in e.message


def test_the_same_path_written_two_ways_is_one_file(s, work):
    put(s, "in/two.tar", tarred({"a.csv": SECRET, "./a.csv": b"later"}, "w"))
    e = refused(s, unpack(s, "in/two.tar"), "ARCHIVE_UNSAFE_MEMBER", work)
    assert "'a.csv' and './a.csv'" in e.message


def in_headers(data: bytes, name: bytes, change: dict[int, bytes]) -> bytes:
    """A zip with fields of `name`'s two headers changed: by their offset in the local one
    (the directory's are 2 bytes further)."""
    out = bytearray(data)
    for signature, at in ((b"PK\x03\x04", 30), (b"PK\x01\x02", 46)):
        start = 0
        while (start := data.find(signature, start)) >= 0:
            if data[start + at : start + at + len(name)] == name:
                for offset, value in change.items():
                    field = start + offset + (at == 46) * 2
                    out[field : field + len(value)] = value
            start += 4
    return bytes(out)


@pytest.mark.parametrize("method", archives.ZIP_METHODS)
def test_a_header_that_lies_about_a_member_s_size(s, work, method):
    """The bytes are counted as they are copied: a member that holds more than its header
    declares stops there, whatever the archive says its checksum is."""
    whole = zipped({"a.csv": SECRET, "b.txt": b"x" * 1000}, method)
    for declared, word in ((10, "more"), (5_000, "less")):
        for crc in ({}, {14: struct.pack("<I", zlib.crc32(b"x" * 10))}):
            lie = in_headers(whole, b"b.txt", {22: struct.pack("<I", declared), **crc})
            put(s, "in/liar.zip", lie)
            res = unpack(s, "in/liar.zip")
            if crc:  # the checksum lies too, and is read first when it all fits one chunk
                assert error(res).code in ("ARCHIVE_SIZE_MISMATCH", "ARCHIVE_CORRUPT")
                assert tree(work) == {} and temp_scopes(s) == []
                continue
            e = refused(s, res, "ARCHIVE_SIZE_MISMATCH", work)
            said = "10 B" if declared == 10 else "4.9 KiB"
            assert f"'b.txt' holds {word} than the {said} its header declares" in e.message


def test_a_member_whose_checksum_is_wrong_is_corrupt(s, work):
    data = zipped({"a.csv": SECRET, "b.txt": b"x" * 1000})
    put(s, "in/bad.zip", in_headers(data, b"b.txt", {14: b"\0\0\0\0"}))
    e = refused(s, unpack(s, "in/bad.zip"), "ARCHIVE_CORRUPT", work)
    assert "'b.txt'" in e.message and "BadZipFile" in e.message


def test_a_flat_bomb_whose_members_share_their_data(s, work):
    """Members that all point at the same bytes (the 46 MB zip that unpacks to 4.5 PB): each
    is small enough on its own, and together they are far more than the archive."""
    one = zipped({"m000.bin": bytes(900_000)})
    end = one.rfind(b"PK\x05\x06")
    entry = one[one.find(b"PK\x01\x02") : end]
    entries = b"".join(entry.replace(b"m000", f"m{i:03}".encode()) for i in range(500))
    start = end - len(entry)
    record = struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, 500, 500, len(entries), start, 0)
    put(s, "in/flat.zip", one[:start] + entries + record)
    e = refused(s, unpack(s, "in/flat.zip"), "ARCHIVE_BOMB", work)
    assert "more than 100 times" in e.message


def test_a_nested_bomb_is_a_file_until_it_is_unpacked_itself(s, work):
    """An archive inside an archive is written as it is, never opened: each layer is one
    call, held to the rules on its own."""
    data = zipped({"zeros.bin": bytes(5 * 2**20)})
    for depth in range(3):
        data = zipped({f"layer{depth}.zip": data, "a.csv": SECRET})
    put(s, "in/nested.zip", data)
    ok(unpack(s, "in/nested.zip", to_dir="2"))
    ok(unpack(s, "2/layer2.zip", scope="work", to_dir="1"))
    ok(unpack(s, "1/layer1.zip", scope="work", to_dir="0"))
    before = tree(work)
    assert len(before) == 6 and "zeros.bin" not in str(sorted(before))
    refused(s, unpack(s, "0/layer0.zip", scope="work"), "ARCHIVE_BOMB", work, before)


def pax(size: int, body: bytes) -> bytes:
    """A pax header block that says it is `size` bytes long, and `body` after it."""
    info = tarfile.TarInfo("PaxHeader")
    info.type, info.size = tarfile.XHDTYPE, size
    return info.tobuf(tarfile.USTAR_FORMAT) + body


def test_a_tar_header_that_asks_for_gigabytes_is_not_read_whole(s, work):
    """tarfile reads a pax header (or a long name) into memory whole, whatever its size: one
    of 64 MiB, in 64 KiB of gzip, stops after the first MiB."""
    tar = pax(64 * 2**20, bytes(64 * 2**20)) + three_tar(SECRET)
    put(s, "in/header.tgz", gzip.compress(tar))
    e = refused(s, unpack(s, "in/header.tgz"), "ARCHIVE_BOMB", work)
    assert "its listing alone" in e.message
    # one that says 8 GiB and holds nothing is only broken
    put(s, "in/short.tar", pax(8 * 2**30 - 1, b""))
    refused(s, unpack(s, "in/short.tar"), "ARCHIVE_CORRUPT", work)


def test_a_chain_of_tar_headers_is_corrupt(s, work):
    """A pax header before a pax header, 5,000 deep: tarfile calls itself for each."""
    put(s, "in/chain.tar", pax(0, b"") * 5_000 + three_tar(SECRET))
    refused(s, unpack(s, "in/chain.tar"), "ARCHIVE_CORRUPT", work)


def test_ten_thousand_and_one_members_are_too_many(s, work, monkeypatch):
    """Refused from the zip's directory, whatever its end record says, before zipfile makes an
    object of any; a tar's listing stops at the 10,001st. 10,000 are taken."""
    assert listing.MAX_MEMBERS == 10_000
    names = {f"d{i % 50}/m{i}.csv": b"" for i in range(10_001)}
    data = bytearray(zipped(names, zipfile.ZIP_STORED))
    end = data.rfind(b"PK\x05\x06")
    data[end + 8 : end + 12] = b"\x01\x00\x01\x00"  # "one member"
    put(s, "in/many.zip", bytes(data))
    put(s, "in/many.tar", tarred(names, "w"))
    made = []
    real = zipfile.ZipInfo.__init__
    monkeypatch.setattr(
        zipfile.ZipInfo, "__init__", lambda self, *a, **k: made.append(1) or real(self, *a, **k)
    )
    started = time.perf_counter()
    for name in ("in/many.zip", "in/many.tar"):
        e = refused(s, unpack(s, name), "ARCHIVE_TOO_MANY_MEMBERS", work)
        assert "more than 10,000 members" in e.message
    assert made == [] and time.perf_counter() - started < 30
    names.popitem()
    put(s, "in/most.zip", zipped(names))
    assert ok(unpack(s, "in/most.zip", dry_run=True)).report["member_count"] == 10_000


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("/".join(["d"] * 101) + "/a.csv", "more than 100 folders deep"),
        ("/".join(["n" * 200] * 25), "longer than 4,096 bytes"),
    ],
    ids=["deep", "long"],
)
def test_a_path_no_system_takes_is_refused(s, work, name, why):
    put(s, "in/deep.zip", zipped({"ok.csv": SECRET, name: SECRET}))
    e = refused(s, unpack(s, "in/deep.zip"), "ARCHIVE_UNSAFE_PATH", work)
    assert why in e.message and len(e.message) < 400


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' short names")
def test_a_member_named_as_another_s_short_name_overwrites_nothing(s, work):
    """`ABCDEF~1.CSV` is `abcdefghij.csv` on a disk that gives short names: the second is
    refused, or, on a disk that gives none, a file of its own."""
    put(s, "in/short.zip", zipped({"abcdefghij.csv": SECRET, "ABCDEF~1.CSV": b"later"}))
    res = unpack(s, "in/short.zip")
    if res.status is Status.SUCCESS:
        assert tree(work) == {"abcdefghij.csv": SECRET, "ABCDEF~1.CSV": b"later"}
    else:
        refused(s, res, "ARCHIVE_UNSAFE_MEMBER", work)


def test_a_member_past_the_path_limit(s, work, monkeypatch):
    """Windows' long paths off, faked on every system as Windows says it (206)."""
    put(s, "in/deep.zip", zipped({"a.csv": SECRET}))
    exc = OSError(errno.ENAMETOOLONG, "The filename or extension is too long")
    exc.winerror = 206
    copying_fails(monkeypatch, exc)
    e = refused(s, unpack(s, "in/deep.zip"), "PATH_TOO_LONG", work)
    assert "'a.csv' can't be copied out" in e.message and "LongPathsEnabled" in e.hint


# -- where it goes ------------------------------------------------------------------------------


def test_a_lake_is_neither_unpacked_into_nor_from(s, work, monkeypatch):
    """Refused before the archive is opened: a lake's files are its tables' versions."""
    ok(s.dispatch("storage.create", scope="lakes/sales", kind="lake"))
    put(s, "in/batch.zip", zipped({"a.csv": SECRET}))
    put(s, "orders/batch.zip", zipped({"a.csv": SECRET}), scope="lakes/sales")
    lake = folder(s, "lakes/sales")
    before = sorted(lake.rglob("*"))
    cannot_open(monkeypatch, "batch.zip", None)  # a read would fail with another code
    e = refused(s, unpack(s, "in/batch.zip", to_scope="lakes/sales"), "LAKE_FILES_REFUSED", work)
    assert "lakes/sales is a lake" in e.message and "toft files fetch-all" in e.hint
    assert sorted(lake.rglob("*")) == before
    res = unpack(s, "orders/batch.zip", scope="lakes/sales")
    e = refused(s, res, "LAKE_FILES_REFUSED", work)
    assert "dataset fetch-all" in e.hint


def test_a_dry_run_makes_no_temp_scope(s, work, temps_made):
    put(s, "in/batch.zip", zipped({"a.csv": SECRET}))
    ok(unpack(s, "in/batch.zip", dry_run=True))
    ok(unpack(s, "in/batch.zip"))
    assert len(temps_made) == 1  # the real call's
    ok(unpack(s, "in/batch.zip", if_exists="skip"))  # nothing to write: none either
    assert len(temps_made) == 1


def test_an_archive_may_be_replaced_by_a_member_of_its_own_name(s):
    """It is closed before storage moves the members into place."""
    inner = zipped({"a.csv": SECRET})
    put(s, "batch.zip", zipped({"batch.zip": inner}))
    ok(unpack(s, "batch.zip", to_scope="raw", if_exists="overwrite"))
    assert tree(folder(s)) == {"batch.zip": inner}
