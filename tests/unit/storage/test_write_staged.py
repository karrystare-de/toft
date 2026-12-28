"""storage.write_staged: the files a job staged, a part of them in one hidden call. Each is written
as write_file writes one, in order, and says what write_file says of it; the first that can't be
written ends the call, which keeps the ones before it."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.params import sanitize
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch.handler import without_child_run
from toft.storage.catalog import StorageCatalog
from toft.storage.writing_many import WriteStaged, WriteStagedParams
from toft.testing import on_each_move

from .conftest import as_, err, ok


@pytest.fixture
def work(d, files) -> Path:
    ok(d.dispatch("storage.create", scope="work", classification="internal"))
    return files / "work"


def staged(d, *data: bytes) -> list[Path]:
    """A new temp scope's files, one for each of `data`, named as `Delivery` leaves them: by no
    name of the source's."""
    made = ok(as_(d, "notes", "storage.temp_create", purpose="test", session=d.session_id))
    found = [Path(made["path"]) / f"{n}.part" for n in range(len(data))]
    for path, content in zip(found, data, strict=True):
        path.write_bytes(content)
    return found


def write(d, given: dict[str, bytes], **more: Any) -> ExecutionResult:
    return put(d, list(given), staged(d, *given.values()), **more)


def put(d, paths: list[str], sources: list[Path], **more: Any) -> ExecutionResult:
    names = {"paths": paths, "staged": [str(p) for p in sources]}
    return as_(d, "notes", "storage.write_staged", **{"scope": "work", **names, **more})


def held(work: Path) -> dict[str, bytes]:
    return {p.relative_to(work).as_posix(): p.read_bytes() for p in work.rglob("*") if p.is_file()}


ABC = {"a.csv": b"1", "in/b.csv": b"22", "in/deep/c.csv": b"333"}


def test_each_file_is_in_place_and_said_as_write_file_says_it(d, work):
    done = ok(write(d, ABC))
    assert held(work) == ABC
    assert (done["written_count"], done["skipped_count"], done["bytes"]) == (3, 0, 6)
    one = [write_one(d, f"alone/{path}", data) for path, data in ABC.items()]
    for said, alone in zip(done["files"], one, strict=True):
        assert said.keys() == alone.keys()
        changed = {"path", "rel_path"}
        assert {k: said[k] for k in said.keys() - changed} == {
            k: alone[k] for k in alone.keys() - changed
        }
    assert [f["rel_path"] for f in done["files"]] == list(ABC)
    assert [Path(f["path"]).read_bytes() for f in done["files"]] == list(ABC.values())


def write_one(d, path: str, data: bytes, **more: Any) -> dict[str, Any]:
    (source,) = staged(d, data)
    given = {"scope": "work", "path": path, "staged": str(source), **more}
    return dict(ok(as_(d, "notes", "storage.write_file", **given)))


@pytest.mark.parametrize(
    ("rule", "action", "holds"), [("skip", "skipped", b"old"), ("overwrite", "overwritten", b"22")]
)
def test_if_exists_rules_each_file(d, work, rule, action, holds):
    (work / "in").mkdir()
    (work / "in/b.csv").write_bytes(b"old")
    done = ok(write(d, ABC, if_exists=rule))
    assert [f["action"] for f in done["files"]] == ["written", action, "written"]
    assert held(work) == {**ABC, "in/b.csv": holds}
    assert done["files"][1]["size"] == len(holds)  # of a skipped one, what is there
    assert done["skipped_count"] == (rule == "skip")
    assert done["bytes"] == (4 if rule == "skip" else 6)  # of what was written


def alone_after(d, path: str, **more: Any) -> tuple[str, str, str]:
    """What write_file says of a file that it refuses at `path`."""
    (source,) = staged(d, b"22")
    given = {"scope": "work", "path": path, "staged": str(source), **more}
    (error,) = as_(d, "notes", "storage.write_file", **given).errors
    return error.code, error.message, without_child_run(error.hint)


def a_file_there(work: Path) -> None:
    (work / "in").mkdir()
    (work / "in/b.csv").write_bytes(b"old")


def a_folder_there(work: Path) -> None:
    (work / "in/b.csv").mkdir(parents=True)


def a_file_above(work: Path) -> None:
    (work / "in").write_bytes(b"a file")


@pytest.mark.parametrize(
    ("before", "path", "code"),
    [
        (a_file_there, "in/b.csv", "FILE_EXISTS"),
        (a_folder_there, "in/b.csv", "FILE_EXISTS"),
        (a_file_above, "in/b.csv", "NOT_A_FOLDER"),
        (None, "in/b.csv.", "INVALID_NAME"),
        (None, "../b.csv", "PATH_OUTSIDE_SCOPE"),
        (None, "", "INVALID_PARAMS"),
    ],
)
def test_the_first_that_is_refused_ends_it_in_write_file_s_words(d, work, before, path, code):
    if before:
        before(work)
    was = held(work)
    done = write(d, {"a.csv": b"1", path: b"22", "z.csv": b"333"})
    assert done.status is Status.PARTIAL
    assert held(work) == {**was, "a.csv": b"1"}
    assert [f["rel_path"] for f in done.report["files"]] == ["a.csv"]
    (error,) = done.errors
    assert (error.code, error.message, error.hint) == alone_after(d, path)
    assert error.code == code


def test_when_the_first_is_refused_nothing_is_written(d, work):
    a_file_there(work)
    err(write(d, {"in/b.csv": b"22", "a.csv": b"1"}), "FILE_EXISTS")
    assert held(work) == {"in/b.csv": b"old"}


@pytest.mark.parametrize("rule", ["fail", "skip", "overwrite"])
@pytest.mark.parametrize("second", ["a.csv", "./a.csv", "linked/a.csv", "A.CSV"])
def test_two_for_one_place_are_ruled_in_order(d, work, link, rule, second):
    """The second meets the first one's file, as with two calls of write_file."""
    if second == "A.CSV" and sys.platform not in ("win32", "darwin"):
        pytest.skip("two files here")
    if second == "linked/a.csv":
        link(work / "linked", work)
    done = put(d, ["a.csv", second], staged(d, b"first", b"second"), if_exists=rule)
    said = [f["action"] for f in done.report["files"]]
    after = {"fail": ["written"], "skip": ["written", "skipped"],
             "overwrite": ["written", "overwritten"]}  # fmt: skip
    assert said == after[rule]
    assert [e.code for e in done.errors] == (["FILE_EXISTS"] if rule == "fail" else [])
    assert (work / "a.csv").read_bytes() == (b"second" if rule == "overwrite" else b"first")


@pytest.mark.parametrize(
    ("paths", "code"), [(("a", "a/b"), "NOT_A_FOLDER"), (("a/b", "a"), "FILE_EXISTS")]
)
def test_a_file_where_another_needs_a_folder_is_refused_as_write_file_does(d, work, paths, code):
    done = write(d, dict.fromkeys(paths, b"1"), if_exists="overwrite")
    assert [e.code for e in done.errors] == [code] and [*held(work)] == [paths[0]]


def test_the_level_is_held_to_the_scope_s_for_all_of_them(d, work):
    err(write(d, ABC, classification="restricted"), "CLASSIFICATION_BLOCKED")
    assert held(work) == {}
    let = {"classification": "restricted", "allow_classification": "restricted"}
    done = ok(write(d, ABC, **let))
    alone = write_one(d, "alone.csv", b"1", **let)
    assert {json.dumps(f["classification_override"]) for f in done["files"]} == {
        json.dumps(alone["classification_override"])
    }


@pytest.mark.parametrize("scope", ["gone", "lake"])
def test_who_may_write_there_is_write_file_s_rule(d, work, scope):
    ok(d.dispatch("storage.create", scope="lake", kind="lake"))
    sources = staged(d, b"1", b"2")
    many = put(d, ["a", "b"], sources, scope=scope)
    one = as_(d, "notes", "storage.write_file", scope=scope, path="a", staged=str(sources[0]))
    assert many.status is Status.FAILED
    assert [(e.code, e.message) for e in many.errors] == [(e.code, e.message) for e in one.errors]


def test_a_staged_file_must_be_the_session_s_own_and_a_file(d, work, tmp_path, link):
    (tmp_path / "mine.csv").write_bytes(b"mine")
    good, gone, folder, led = staged(d, b"1", b"2", b"3", b"4")
    gone.unlink()
    folder.unlink()
    folder.mkdir()
    led.unlink()
    link(led, tmp_path)
    for source, code in (
        (tmp_path / "mine.csv", "NOT_STAGED"),
        (gone, "FILE_NOT_FOUND"),
        (folder, "NOT_STAGED"),
        (led, "NOT_STAGED"),
        (led / "mine.csv", "NOT_STAGED"),
        (good.parent, "NOT_STAGED"),
    ):
        err(put(d, ["x.csv"], [source]), code)
    assert held(work) == {} and (tmp_path / "mine.csv").read_bytes() == b"mine"


def test_a_staged_file_with_another_name_elsewhere_is_no_file_of_the_job_s(d, work, tmp_path):
    first, second = staged(d, b"1", b"2")
    second.unlink()
    (tmp_path / "theirs").write_bytes(b"theirs")
    os.link(tmp_path / "theirs", second)
    done = put(d, ["a", "b"], [first, second])
    assert [e.code for e in done.errors] == ["HARD_LINKED_FILE"] and held(work) == {"a": b"1"}


def test_as_many_places_as_files(d, work):
    err(put(d, ["a", "b"], staged(d, b"1")), "INVALID_PARAMS")
    err(put(d, [], []), "INVALID_PARAMS")


def test_one_that_came_meanwhile_is_never_replaced(d, work, monkeypatch):
    def came(_: str, name: str) -> None:
        if name == "b.csv":
            (work / "in/b.csv").write_bytes(b"theirs")

    on_each_move(monkeypatch, came)
    done = write(d, ABC)
    assert [e.code for e in done.errors] == ["FILE_EXISTS"]
    assert held(work) == {"a.csv": b"1", "in/b.csv": b"theirs"}


@pytest.mark.parametrize("comes", [True, False], ids=["comes", "goes"])
@pytest.mark.parametrize("rule", ["fail", "skip", "overwrite"])
def test_what_comes_or_goes_before_a_file_s_turn_is_ruled_as_write_file_would(
    d, work, monkeypatch, rule, comes
):
    """Somebody makes `b.csv`, or takes it away, just before the file ahead of it is moved."""
    theirs = work / "b.csv"
    if not comes:
        theirs.write_bytes(b"theirs")

    def meanwhile(_: str, name: str) -> None:
        if name == "a.csv":
            theirs.write_bytes(b"theirs") if comes else theirs.unlink()

    ours = {"a.csv": b"1", "b.csv": b"22", "c.csv": b"333"}
    with monkeypatch.context() as moves:
        on_each_move(moves, meanwhile)
        res = write(d, ours, if_exists=rule)
    if comes and rule == "fail":
        assert [e.code for e in res.errors] == ["FILE_EXISTS"] and "b.csv" in res.errors[0].message
        assert held(work) == {"a.csv": b"1", "b.csv": b"theirs"}
        return
    done = ok(res)
    action = {"skip": "skipped", "overwrite": "overwritten"}[rule] if comes else "written"
    assert [f["action"] for f in done["files"]] == ["written", action, "written"]
    kept = action == "skipped"
    assert held(work) == ours | ({"b.csv": b"theirs"} if kept else {})
    assert (done["written_count"], done["skipped_count"]) == ((2, 1) if kept else (3, 0))
    assert done["files"][1]["size"] == (6 if kept else 2)


def test_the_system_s_own_words_are_never_shown(d, work, monkeypatch):
    def full(_: str, name: str) -> None:
        if name == "b.csv":
            raise OSError(28, "No space left on device", "C:/secret/place")

    on_each_move(monkeypatch, full)
    done = write(d, ABC)
    (error,) = done.errors
    assert error.code == "DISK_FULL" and "in/b.csv" in error.message
    assert "secret" not in f"{error}" and held(work) == {"a.csv": b"1"}
    assert not (work / "in").exists()  # the folder made for it goes again


def moves_kept(scope: str) -> dict[str, Any]:
    with StorageCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as catalog:
        return json.loads(catalog.temp(scope).moving or "{}")


def ends_before(name: str) -> Callable[[str, str], None]:
    def end(_: str, target: str) -> None:
        if target == name:
            raise KeyboardInterrupt

    return end


def test_a_call_that_is_killed_leaves_a_note_that_write_file_reads(d, work, monkeypatch):
    """The session that goes on with the job asks for each file by itself: what was moved is told,
    and never called missing or in the way; what was not is moved then."""
    sources = staged(d, *ABC.values())
    with monkeypatch.context() as patched:
        on_each_move(patched, ends_before("c.csv"))
        with pytest.raises(KeyboardInterrupt):
            put(d, list(ABC), sources)
    assert held(work) == {"a.csv": b"1", "in/b.csv": b"22"}
    assert [*moves_kept(sources[0].parent.name)["each"]] == [s.name for s in sources]
    (work / "a.csv").write_bytes(b"the owner's, since")
    for path, source in zip(ABC, sources, strict=True):
        given = {"scope": "work", "path": path, "staged": str(source)}
        said = ok(as_(d, "notes", "storage.write_file", **given))
        assert (said["action"], said["size"]) == ("written", len(ABC[path]))
    assert held(work) == {**ABC, "a.csv": b"the owner's, since"}


def test_a_part_goes_on_where_a_session_that_died_stopped(d, work, monkeypatch):
    """However many die in it: each finds what all before it moved."""
    sources = staged(d, *ABC.values())
    for last in ("b.csv", "c.csv", "c.csv"):
        with monkeypatch.context() as patched:
            on_each_move(patched, ends_before(last))
            with pytest.raises(KeyboardInterrupt):
                put(d, list(ABC), sources)
    (work / "a.csv").unlink()  # by the owner, since
    done = ok(put(d, list(ABC), sources))
    assert [f["action"] for f in done["files"]] == ["written"] * 3
    assert [f["size"] for f in done["files"]] == [1, 2, 3] and done["bytes"] == 6
    assert held(work) == {path: data for path, data in ABC.items() if path != "a.csv"}


def test_the_note_is_for_the_place_it_was_moved_to(d, work, monkeypatch):
    sources = staged(d, *ABC.values())
    with monkeypatch.context() as patched:
        on_each_move(patched, ends_before("c.csv"))
        with pytest.raises(KeyboardInterrupt):
            put(d, list(ABC), sources)
    given = {"scope": "work", "path": "elsewhere.csv", "staged": str(sources[0])}
    err(as_(d, "notes", "storage.write_file", **given), "FILE_NOT_FOUND")
    err(put(d, ["elsewhere.csv"], sources[:1]), "FILE_NOT_FOUND")


def test_run_history_keeps_where_each_went_and_from_where():
    """The call's own run keeps no row for each file, so this is where history says it."""
    names = ("out/a", None, "out/c")
    given = WriteStagedParams(scope="work", paths=tuple(ABC), staged=("x",) * 3, source_names=names)
    kept = sanitize(given)
    assert (list(kept["paths"]), list(kept["source_names"])) == ([*ABC], [*names])
    assert WriteStaged.history_keys == ("written_count", "skipped_count", "bytes")


def test_the_cli_and_the_facades_never_offer_it():
    assert WriteStaged.hidden and WriteStaged.child_only
