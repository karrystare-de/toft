"""storage.write_files: many staged files into a scope in one hidden call. Every target is
tested before the first write, exactly as write_file tests one, so a refusal writes nothing;
a failure once a file is written is PARTIAL and leaves what was written, named."""

from __future__ import annotations

import errno
import json
import os
import sys
from pathlib import Path

import pytest

import toft
from toft.contracts import Status
from toft.core.names import WINDOWS_NAME_RULE
from toft.core.paths import LONG_PATHS_HINT
from toft.testing import held_open, on_each_move

from .conftest import as_, err, ok, on_windows

CASE_BLIND = sys.platform in ("win32", "darwin")


@pytest.fixture
def work(d, files) -> Path:
    ok(d.dispatch("storage.create", scope="work"))
    return files / "work"


def stage(d, entries: dict[str, bytes]) -> Path:
    """The folder of a new temp scope of the session, holding `entries` at their names, as
    unpack leaves it."""
    made = ok(as_(d, "notes", "storage.temp_create", purpose="test", session=d.session_id))
    folder = Path(made["path"])
    for name, data in entries.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
    return folder


def write(d, names, **args):
    if isinstance(args.get("staged"), Path):
        args["staged"] = str(args["staged"])
    return as_(d, "notes", "storage.write_files", **{"scope": "work", "names": list(names), **args})


def tree(folder: Path) -> dict[str, bytes]:
    return {
        p.relative_to(folder).as_posix(): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def test_moves_each_staged_file_into_place(d, work):
    staged = stage(d, {"a.csv": b"aa", "d/b.csv": b"bbb"})
    got = ok(write(d, ["a.csv", "d/b.csv"], dir="in", staged=staged))
    assert got == {
        "scope": "work",
        "written": ["in/a.csv", "in/d/b.csv"],
        "skipped": [],
        "written_count": 2,
        "skipped_count": 0,
        "bytes": 5,
        "dry_run": False,
    }
    assert tree(work) == {"in/a.csv": b"aa", "in/d/b.csv": b"bbb"}
    assert tree(staged) == {}  # moved, not copied
    assert sorted(os.listdir(work / "in")) == ["a.csv", "d"]  # and nothing beside them


def test_dir_is_a_folder_in_the_scope(d, work):
    staged = stage(d, {"a.csv": b"aa"})
    got = ok(write(d, ["a.csv"], dir="2026//q3/", staged=staged))
    assert got["written"] == ["2026/q3/a.csv"] and tree(work) == {"2026/q3/a.csv": b"aa"}
    for dir_, code in (("../up", "PATH_OUTSIDE_SCOPE"), ("C:/x", "PATH_OUTSIDE_SCOPE"),
                       ("a?", "INVALID_NAME")):  # fmt: skip
        err(write(d, ["a.csv"], dir=dir_, dry_run=True), code)


# -- every target first --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("existing", "code", "said"),
    [
        ("in/d/b.csv", "FILE_EXISTS", "in/d/b.csv already exists in scope 'work'"),
        ("in/d", "NOT_A_FOLDER", "in/d/b.csv: d is a file"),
    ],
)
@pytest.mark.parametrize("dry_run", [False, True])
def test_the_last_target_refused_writes_nothing(d, work, existing, code, said, dry_run):
    (work / existing).parent.mkdir(parents=True, exist_ok=True)
    (work / existing).write_bytes(b"old")
    staged = stage(d, {"a.csv": b"aa", "d/b.csv": b"bbb"})
    e = err(write(d, ["a.csv", "d/b.csv"], dir="in", staged=staged, dry_run=dry_run), code)
    assert e.message.startswith(said)
    assert tree(work) == {existing: b"old"}
    assert tree(staged) == {"a.csv": b"aa", "d/b.csv": b"bbb"}


@pytest.mark.parametrize("dry_run", [False, True])
def test_an_existing_target_says_if_exists_or_an_empty_folder(d, work, dry_run):
    """Many files at their own paths can't take free names, as write_file's one file can. A
    folder in a file's place takes no `if_exists`: it is moved, or the files go elsewhere."""
    (work / "a.csv").write_bytes(b"old")
    (work / "b.csv").mkdir()
    e = err(write(d, ["a.csv"], staged=stage(d, {"a.csv": b"x"}), dry_run=dry_run), "FILE_EXISTS")
    assert e.hint.startswith(
        "Pass --if-exists overwrite (if_exists='overwrite') to replace it, --if-exists skip to "
        "keep it, or write into an empty folder."
    )
    assert "free name" not in e.hint
    for how in ("fail", "overwrite", "skip"):
        staged = stage(d, {"b.csv": b"x"})
        res = write(d, ["b.csv"], staged=staged, dry_run=dry_run, if_exists=how)
        e = err(res, "FILE_EXISTS")
        assert e.message == "b.csv already exists in scope 'work' as a folder"
        assert e.hint.startswith("Write into an empty folder, or move what is there out of the")
    assert tree(work) == {"a.csv": b"old"}


BAD_NAMES = ["b.csv:stream", "b?.csv", "a\x00b.csv", "nul", "con.csv", "COM0.txt", "b.csv.",
             "b.csv ", "d./x.csv", "lpt¹/x.csv", "a\\b.csv", "...", "x" * 256]  # fmt: skip


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("name", BAD_NAMES)
def test_a_name_windows_refuses_or_changes_is_invalid_first(d, work, name, dry_run):
    staged = stage(d, {"a.csv": b"aa"})
    for scope in ("work", "nowhere"):  # tested before anything else, as write_file does
        res = write(d, ["a.csv", name], scope=scope, staged=staged, dry_run=dry_run)
        e = err(res, "INVALID_NAME")
        assert e.message.startswith("file 2: ") and WINDOWS_NAME_RULE in e.hint
        assert name not in e.message  # what was given may be anything: its place instead
    assert tree(work) == {} and tree(staged) == {"a.csv": b"aa"}


@pytest.mark.parametrize("name", ["/abs.csv", "C:/x.csv", "C:x.csv", "../x.csv", "d/../../x.csv"])
@pytest.mark.parametrize("dir_", ["", "in"])
def test_a_name_out_of_its_folder_writes_nothing(d, work, name, dir_):
    staged = stage(d, {"a.csv": b"aa", "x.csv": b"x"})
    e = err(write(d, ["a.csv", name], dir=dir_, staged=staged), "PATH_OUTSIDE_SCOPE")
    assert e.message.startswith("file 2: ")
    assert tree(work) == {} and set(tree(staged)) == {"a.csv", "x.csv"}


@pytest.mark.parametrize("name", ["", ".", "./", "//"])
def test_a_name_of_no_file_is_refused(d, work, name):
    staged = stage(d, {"a.csv": b"aa"})
    code = "PATH_OUTSIDE_SCOPE" if name == "//" else "INVALID_PARAMS"
    err(write(d, ["a.csv", name], staged=staged), code)
    assert tree(work) == {}


@pytest.mark.parametrize(
    ("names", "said"),
    [
        (["a.csv", "./a.csv"], "files 1 and 2 are one file: a.csv"),
        (["caf\u00e9.csv", "cafe\u0301.csv"], "files 1 and 2 are one file: caf\u00e9.csv"),
        (["x", "b.csv", "x/a.csv"], "file 1 is x, which file 3 needs as a folder"),
        (["x/y/a.csv", "x"], "file 2 is x, which file 1 needs as a folder"),
    ],
)
def test_two_names_for_one_place_are_refused(d, work, names, said):
    e = err(write(d, names, dry_run=True), "INVALID_PARAMS")
    assert e.message == said
    assert tree(work) == {}


@pytest.mark.skipif(not CASE_BLIND, reason="only Windows and macOS ignore a name's case")
def test_names_that_differ_only_in_case_are_one_file_there(d, work):
    e = err(write(d, ["a.csv", "A.CSV"], dry_run=True), "INVALID_PARAMS")
    assert "files 1 and 2 are one file" in e.message


def test_two_ways_to_one_folder_are_one_file(d, work, link):
    """A link inside the scope that stays in it: a file through it is the file it leads to."""
    (work / "real").mkdir()
    link(work / "also", work / "real")
    e = err(write(d, ["real/a.csv", "also/a.csv"], dry_run=True), "INVALID_PARAMS")
    assert "files 1 and 2 are one file" in e.message


# -- what write_file refuses ---------------------------------------------------------------


@pytest.mark.parametrize("dry_run", [False, True])
def test_a_lake_a_modules_scope_and_a_runtime_are_refused(d, files, dry_run):
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(as_(d, "dataset", "storage.show", scope="erp"))
    before = tree(files)
    staged = stage(d, {"a.csv": b"aa"})
    err(write(d, ["a.csv"], scope="erp", staged=staged, dry_run=dry_run), "LAKE_READ_ONLY")
    err(write(d, ["a.csv"], scope="nowhere", staged=staged, dry_run=dry_run), "SCOPE_NOT_FOUND")
    err(write(d, ["a.csv"], scope="runtimes", staged=staged, dry_run=dry_run), "SCOPE_NOT_FOUND")
    temp = staged.name
    err(write(d, ["a.csv"], scope=temp, staged=staged, dry_run=dry_run), "TEMP_MANAGED")
    assert tree(files) == before


def test_another_modules_scope_is_owned(d, files):
    ok(as_(d, "notes", "storage.path", scope="notes", relative="a.md", write=True))
    res = as_(d, "dataset", "storage.write_files", scope="notes", names=["b.md"], dry_run=True)
    assert "notes" in err(res, "SCOPE_OWNED").hint


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("if_exists", ["fail", "overwrite", "skip"])
def test_a_link_out_of_the_scope_writes_nothing(d, work, tmp_path, link, link_kind, dry_run,
                                                if_exists):  # fmt: skip
    outside = tmp_path / "outside"
    outside.mkdir()
    link(work / "out", outside, link_kind)
    staged = stage(d, {"a.csv": b"aa", "out/b.csv": b"bbb", "out2": b"x"})
    res = write(d, ["a.csv", "out/b.csv"], staged=staged, dry_run=dry_run, if_exists=if_exists)
    e = err(res, "PATH_OUTSIDE_SCOPE")
    assert e.message.startswith("out/b.csv: ")
    err(write(d, ["a.csv", "out"], dry_run=True, if_exists=if_exists), "PATH_OUTSIDE_SCOPE")
    assert not (work / "a.csv").exists() and os.listdir(outside) == []


def test_the_level_is_tested_and_an_override_recorded(d, work):
    ok(d.dispatch("storage.mark", scope="work", classification="public"))
    staged = stage(d, {"a.csv": b"aa"})
    args = {"staged": staged, "classification": "confidential"}
    for dry_run in (False, True):
        e = err(write(d, ["a.csv"], **args, dry_run=dry_run), "CLASSIFICATION_BLOCKED")
        assert "public" in e.message and "confidential" in e.hint
    assert tree(work) == {}
    got = ok(write(d, ["a.csv"], **args, allow_classification="confidential"))
    assert got["classification_override"] == {
        "value": "confidential", "scope": "public", "allowed": "confidential",
    }  # fmt: skip


# -- what is there -------------------------------------------------------------------------


def test_a_dry_run_says_what_each_write_would_do(d, work):
    (work / "keep.csv").write_bytes(b"old")
    got = ok(write(d, ["a.csv", "keep.csv"], if_exists="skip", dry_run=True))  # nothing staged
    assert got == {
        "scope": "work",
        "written": ["a.csv"],
        "skipped": ["keep.csv"],
        "written_count": 1,
        "skipped_count": 1,
        "actions": {"a.csv": "would_write", "keep.csv": "would_skip"},
        "dry_run": True,
    }
    got = ok(write(d, ["keep.csv"], if_exists="overwrite", dry_run=True))
    assert got["actions"] == {"keep.csv": "would_overwrite"} and got["written"] == ["keep.csv"]
    assert tree(work) == {"keep.csv": b"old"}


def test_skip_keeps_a_file_and_needs_no_staged_copy_of_it(d, work):
    (work / "keep.csv").write_bytes(b"old")
    staged = stage(d, {"a.csv": b"aa"})
    got = ok(write(d, ["a.csv", "keep.csv"], staged=staged, if_exists="skip"))
    assert (got["written"], got["skipped"], got["bytes"]) == (["a.csv"], ["keep.csv"], 2)
    assert tree(work) == {"a.csv": b"aa", "keep.csv": b"old"}


def test_overwrite_replaces(d, work):
    (work / "a.csv").write_bytes(b"old")
    got = ok(write(d, ["a.csv"], staged=stage(d, {"a.csv": b"new!"}), if_exists="overwrite"))
    assert got["written"] == ["a.csv"] and tree(work) == {"a.csv": b"new!"}


@on_windows
@pytest.mark.parametrize("dry_run", [False, True])
def test_with_a_read_only_file_there_nothing_is_written(d, work, dry_run):
    old = work / "b.csv"
    old.write_bytes(b"mine")
    old.chmod(0o400)
    try:
        staged = stage(d, {"a.csv": b"new", "b.csv": b"new"})
        res = write(d, ["a.csv", "b.csv"], staged=staged, if_exists="overwrite", dry_run=dry_run)
        e = err(res, "FILE_READ_ONLY")
        assert "b.csv" in e.message and f'attrib -r "{old}"' in e.hint
        assert tree(work) == {"b.csv": b"mine"}
        ok(write(d, ["a.csv", "b.csv"], staged=staged, if_exists="skip", dry_run=dry_run))
        assert old.read_bytes() == b"mine"
    finally:
        old.chmod(0o600)


@on_windows
@pytest.mark.parametrize("dry_run", [False, True])
def test_many_read_only_files_are_named_at_once(d, work, dry_run):
    names = [f"b/{n:02}.csv" for n in range(12)]
    (work / "in/b").mkdir(parents=True)
    for name in names:
        (work / "in" / name).write_bytes(b"mine")
        (work / "in" / name).chmod(0o400)
    before = tree(work)
    try:
        staged = stage(d, dict.fromkeys(["a.csv", *names], b"new"))
        res = write(
            d, ["a.csv", *names], dir="in", staged=staged, if_exists="overwrite", dry_run=dry_run
        )
        e = err(res, "FILE_READ_ONLY")
        first = ", ".join(f"in/{name}" for name in names[:10])
        assert e.message == (
            f"12 files in scope 'work' are read-only, and stay as they are: {first} and 2 more"
        )
        assert f'attrib -r "{work / "in/b"}\\*" /s' in e.hint and "--if-exists skip" in e.hint
        assert tree(work) == before
    finally:
        for name in names:
            (work / "in" / name).chmod(0o600)


# -- staged files --------------------------------------------------------------------------


def test_staged_is_needed_to_write_and_is_a_modules(d, work):
    e = err(write(d, ["a.csv"]), "INVALID_PARAMS")
    assert "staged" in e.message and "dry_run" in e.hint
    res = d.dispatch("storage.write_files", scope="work", names=["a"], staged="x")
    err(res, "INVALID_PARAMS")


def test_staged_comes_only_from_a_temp_scope_of_the_session(d, home, work, tmp_path):
    (tmp_path / "a.csv").write_bytes(b"x")
    staged = stage(d, {"a.csv": b"aa", "sub/b.csv": b"b"})
    for folder in (tmp_path, work, staged.parent, staged / "a.csv", staged / "missing", home):
        err(write(d, ["a.csv"], staged=folder), "NOT_STAGED")
    assert ok(write(d, ["b.csv"], staged=staged / "sub"))["written"] == ["b.csv"]
    assert tree(work) == {"b.csv": b"b"} and (tmp_path / "a.csv").exists()


def test_a_staged_file_missing_or_not_a_file_writes_nothing(d, work):
    staged = stage(d, {"a.csv": b"aa", "d/x.csv": b"x"})
    e = err(write(d, ["a.csv", "gone.csv"], staged=staged), "FILE_NOT_FOUND")
    assert e.message.startswith("gone.csv: ")
    err(write(d, ["a.csv", "d"], staged=staged), "NOT_STAGED")
    assert tree(work) == {} and set(tree(staged)) == {"a.csv", "d/x.csv"}


def test_a_staged_link_writes_nothing(d, work, tmp_path, link):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "s.csv").write_bytes(b"theirs")
    staged = stage(d, {"a.csv": b"aa"})
    link(staged / "out", outside)
    err(write(d, ["a.csv", "out/s.csv"], staged=staged), "NOT_STAGED")
    assert tree(work) == {} and (outside / "s.csv").exists()


# -- failures while writing ----------------------------------------------------------------


def failing_on(monkeypatch, place: Path, exc: OSError) -> None:
    """Moving a file to `place` fails with `exc`; every other move works."""

    def fail(source: str, target: str) -> None:
        if target == place.name:
            raise exc

    on_each_move(monkeypatch, fail)


def comes_before(monkeypatch, moved: str, path: Path) -> None:
    """Someone writes `path` just before the file `moved` is moved into place."""

    def write(source: str, target: str) -> None:
        if target == moved and not path.exists():
            path.write_bytes(b"theirs")

    on_each_move(monkeypatch, write)


@pytest.mark.parametrize("how", ["fail", "skip"])
@pytest.mark.parametrize("before", ["a.csv", "b.csv"])  # long before its move, or just before
def test_a_file_that_came_since_the_test_is_never_replaced(d, work, monkeypatch, how, before):
    """Every target is tested before the first write, and 5,000 files take seconds to move:
    a file someone wrote meanwhile stays, and the call says so."""
    staged = stage(d, {"a.csv": b"aa", "b.csv": b"bbb", "c.csv": b"c"})
    comes_before(monkeypatch, before, work / "b.csv")
    res = write(d, ["a.csv", "b.csv", "c.csv"], staged=staged, if_exists=how)
    assert tree(work) == {"a.csv": b"aa", "b.csv": b"theirs"}
    assert res.status is Status.PARTIAL and res.report["written"] == ["a.csv"]
    (issue,) = res.errors
    assert (issue.code, issue.category) == ("FILE_EXISTS", "CONFLICT")
    assert issue.message == "b.csv already exists in scope 'work'; 1 file before it was written"
    assert issue.hint.startswith("Trash them with toft storage trash work PATH")
    assert issue.hint.endswith(
        "--if-exists skip (if_exists='skip'), which keeps that file as it is"
    )


@pytest.mark.parametrize("how", ["fail", "skip"])
def test_one_that_came_before_the_first_move_fails_the_call(d, work, monkeypatch, how):
    comes_before(monkeypatch, "a.csv", work / "a.csv")
    staged = stage(d, {"a.csv": b"aa", "b.csv": b"bbb"})
    e = err(write(d, ["a.csv", "b.csv"], staged=staged, if_exists=how), "FILE_EXISTS")
    assert e.message == "a.csv already exists in scope 'work'"
    assert tree(work) == {"a.csv": b"theirs"} and len(tree(staged)) == 2


def test_overwrite_replaces_one_that_came_meanwhile(d, work, monkeypatch):
    staged = stage(d, {"a.csv": b"aa", "b.csv": b"bbb"})
    comes_before(monkeypatch, "a.csv", work / "b.csv")
    ok(write(d, ["a.csv", "b.csv"], staged=staged, if_exists="overwrite"))
    assert tree(work) == {"a.csv": b"aa", "b.csv": b"bbb"}


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("how", ["fail", "skip", "overwrite"])
def test_a_link_that_leads_nowhere_is_in_the_way(d, work, link, how, dry_run):
    """Nothing is there to read or keep, and the move would drop the link: refused first."""
    link(work / "b.csv", work / "gone.csv")
    staged = stage(d, {"a.csv": b"aa", "b.csv": b"bbb"})
    res = write(d, ["a.csv", "b.csv"], staged=staged, if_exists=how, dry_run=dry_run)
    e = err(res, "FILE_EXISTS")
    assert e.message == "b.csv already exists in scope 'work' as a link that leads nowhere"
    assert os.listdir(work) == ["b.csv"]


@pytest.mark.parametrize(
    ("how", "again"), [("fail", "skip"), ("skip", "skip"), ("overwrite", "overwrite")]
)
def test_the_hint_of_a_partial_call_names_the_rule_that_finishes_it(
    d, work, monkeypatch, how, again
):
    """After `overwrite`, `skip` would keep the old b.csv and say success."""
    if how == "overwrite":
        (work / "b.csv").write_bytes(b"old")
    staged = stage(d, {"a.csv": b"aa", "b.csv": b"bbb"})
    with monkeypatch.context() as m:
        failing_on(m, work / "b.csv", held_open())
        (issue,) = write(d, ["a.csv", "b.csv"], staged=staged, if_exists=how).errors
    assert f"run the call again with --if-exists {again} (if_exists='{again}')" in issue.hint
    other = {"skip": "overwrite", "overwrite": "skip"}[again]
    assert f"--if-exists {other}" not in issue.hint
    staged = stage(d, {"a.csv": b"aa", "b.csv": b"bbb"})
    ok(write(d, ["a.csv", "b.csv"], staged=staged, if_exists=again))
    assert tree(work) == {"a.csv": b"aa", "b.csv": b"bbb"}


def test_a_failure_after_the_first_write_is_partial(d, work, monkeypatch):
    """What was written stays, named in `written`, for the person to keep or trash."""
    staged = stage(d, {"a.csv": b"aa", "b.csv": b"bbb", "c.csv": b"c"})
    failing_on(monkeypatch, work / "b.csv", held_open())
    res = write(d, ["a.csv", "b.csv", "c.csv"], staged=staged)
    assert res.status is Status.PARTIAL
    assert res.report["written"] == ["a.csv"] and res.report["written_count"] == 1
    assert res.report["bytes"] == 2
    (issue,) = res.errors
    assert issue.code == "RESOURCE_BUSY" and issue.category == "RESOURCE"
    assert "b.csv" in issue.message and issue.message.endswith("; 1 file before it was written")
    assert issue.hint.startswith("Trash them with toft storage trash work PATH")
    assert "--if-exists skip" in issue.hint
    assert tree(work) == {"a.csv": b"aa"}


@pytest.mark.parametrize(
    ("number", "code"), [(errno.ENOSPC, "DISK_FULL"), (errno.EIO, "WRITE_FAILED")]
)
def test_the_systems_own_words_are_never_shown(d, work, monkeypatch, number, code):
    staged = stage(d, {"a.csv": b"aa", "b.csv": b"bbb"})
    failing_on(monkeypatch, work / "b.csv", OSError(number, "hunter2 said the system"))
    res = write(d, ["a.csv", "b.csv"], staged=staged)
    (issue,) = res.errors
    assert issue.code == code and issue.message.startswith("b.csv could not be written")
    assert "hunter2" not in issue.message + issue.hint


def test_a_failure_on_the_first_write_fails(d, work, monkeypatch):
    failing_on(monkeypatch, work / "a.csv", held_open())
    err(write(d, ["in/a.csv"], staged=stage(d, {"in/a.csv": b"a"})), "RESOURCE_BUSY")
    assert os.listdir(work) == []  # the folder made for it is gone too


def test_a_path_too_long_is_path_too_long(d, work, monkeypatch):
    failing_on(monkeypatch, work / "a.csv", OSError(errno.ENAMETOOLONG, "File name too long"))
    e = err(write(d, ["in/a.csv"], staged=stage(d, {"in/a.csv": b"a"})), "PATH_TOO_LONG")
    assert e.category == "RESOURCE" and LONG_PATHS_HINT in e.hint
    assert os.listdir(work) == []


# -- in run history, on the CLI and the facade ----------------------------------------------


def test_run_history_keeps_how_many_names_never_the_names(create):
    create("acme")
    with toft.init(tenant="acme") as s:
        ok(s.dispatch("storage.create", scope="work"))
        names = ["hunter2.csv", "d/b.csv"]
        res = s.dispatch("storage.write_files", scope="work", names=names, dry_run=True)
        assert ok(res)["written"] == names
        shown = ok(s.dispatch("runs.show", run_id=res.run_id))
        assert shown["params"]["names"] == "<2 not recorded>"
        assert "hunter2" not in json.dumps(shown)
        kept = json.dumps(shown)
        assert '"written_count": 2' in kept and '"dry_run": true' in kept
        assert "write_files" not in dir(s.storage)


def test_the_cli_never_offers_it(home, capsys):
    from toft.cli import main

    with pytest.raises(SystemExit):
        main(["storage", "--help"])
    assert "write-files" not in capsys.readouterr().out
