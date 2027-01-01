"""A kit through toft: its files found by storage, its outputs written in the call's temp scope
and moved into place, in main and in a job alike."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

from toft.api import Item
from toft.contracts import Status
from toft.dispatch import Handler
from toft.session import operations
from toft.testing import clock_at, plan_of
from toft_toolkit import placing
from toft_toolkit.module import module_of

from .toolkit_helpers import (
    as_json,
    error,
    folder,
    left_nothing,
    make_kit,
    ok,
    put,
    temp_scopes,
    tree,
)

UPPER = """
def beside(given):
    return given["file"].with_suffix(".log")


@dataclass(frozen=True, kw_only=True)
class Params:
    file: Path = field(metadata={"file": "input", "positional": True, "help": "the text file"})
    out: Path = field(metadata={"file": "output", "help": "the copy"})
    log: Path = field(metadata={"file": "output", "by_hand": beside})
    times: int = field(default=1, metadata={"range": (1, 5), "help": "how often"})
    force: bool = False


def process(config, params):
    text = params.file.read_text(encoding="utf-8")
    params.out.write_text(text.upper() * params.times, encoding="utf-8")
    params.log.write_text("done", encoding="utf-8")
    return {"file": str(params.file), "output": str(params.out), "chars": len(text),
            "files": 2, "warnings": [f"read {params.file.name}"]}
"""
NEVER = UPPER.replace("    text = params", "    raise SystemError('it ran')\n    text = params")

FAR = ["segno>=1.6,<2"]  # a package main has not
# where a kit runs: in main, or as a job for what it needs
PLACES = pytest.mark.parametrize("needs", [[], FAR], ids=["main", "job"])


@PLACES
def test_a_kit_reads_a_scopes_file_and_its_outputs_are_moved_into_a_scope(kits, start, needs):
    make_kit(kits, "upper", UPPER, dependencies=needs, interface="writes = true")
    s = start()
    put(s, "in/a.txt", "abc")

    asked = {"scope": "raw", "dir": "in", "name": "a.txt", "times": 2}
    target = {"to_scope": "work", "to_dir": "out", "to_name": "{stem}_big.txt"}
    res = ok(s.dispatch("toolkit.upper", **asked, **target))

    assert tree(folder(s, "work")) == {"out/a.log": "done", "out/a_big.txt": "ABCABC"}
    report = dict(res.report)
    assert report["file"] == "raw:in/a.txt" and report["output"] == "work:out/a_big.txt"
    assert (report["chars"], report["kit_files"], report["file_count"]) == (3, 2, 2)
    assert report["warnings"] == ["read a.txt"]
    assert [w.code for w in res.warnings] == ["KIT_WARNINGS"]
    rows = [(r["to_scope"], r["to_dir"], r["to_name"], r["action"]) for r in report["files"]]
    assert sorted(rows) == [
        ("work", "out", "a.log", "written"),
        ("work", "out", "a_big.txt", "written"),
    ]
    assert report["classification"] == "internal" == res.classification
    left_nothing(s)


@PLACES
def test_a_kit_reads_a_file_outside_toft(kits, start, tmp_path, needs):
    make_kit(kits, "upper", UPPER, dependencies=needs, interface="writes = true")
    s = start()
    given = tmp_path / "FOLDER-OUTSIDE" / "mine.txt"
    given.parent.mkdir()
    given.write_text("abc", encoding="utf-8")

    res = ok(s.dispatch("toolkit.upper", outside=str(given), to_scope="work", to_name="o.txt"))
    assert res.report["file"] == "mine.txt"
    assert "FOLDER-OUTSIDE" not in as_json(res)
    assert tree(folder(s, "work")) == {"mine.log": "done", "o.txt": "ABC"}


def test_a_jobs_plan_has_the_kits_feature_and_one_folder_grant(kits, start):
    make_kit(kits, "upper", UPPER, dependencies=FAR, interface="writes = true")
    s = start()
    put(s, "a.txt", "abc")
    asked = {"scope": "raw", "name": "a.txt", "to_scope": "work", "to_dir": "o", "to_name": "b"}
    plan = plan_of(s, "toolkit.upper", **asked)

    assert set(plan.features) >= {"toolkit", "toolkit[upper]"}
    (grant,) = plan.deferred
    assert (grant.call.operation, grant.path_under) == ("storage.write_file", "o")
    assert plan_of(s, "toolkit.upper", dry_run=True, **asked).deferred == ()


def test_an_operation_is_what_its_file_says(kits):
    make_kit(kits, "upper", UPPER, interface="writes = true")
    make_kit(kits, "far", UPPER, dependencies=FAR, interface="writes = true")
    make_kit(kits, "look", "class Params: pass")
    ops = {o.name: o for o in operations([module_of(kits)])}

    assert (ops["toolkit.upper"].safety_tier, ops["toolkit.upper"].runs_in) == ("S1", "main")
    assert (ops["toolkit.far"].safety_tier, ops["toolkit.far"].runs_in) == ("S1", "runtime")
    assert (ops["toolkit.look"].safety_tier, ops["toolkit.look"].runs_in) == ("S0", "main")


@PLACES
def test_a_dry_run_says_what_it_would_write_and_runs_nothing(kits, start, needs):
    make_kit(kits, "upper", NEVER, dependencies=needs, interface="writes = true")
    s = start()
    put(s, "a.txt", "abc")
    asked = {"scope": "raw", "name": "a.txt", "to_scope": "work", "to_name": "b.txt"}

    res = ok(s.dispatch("toolkit.upper", dry_run=True, **asked))
    assert [r["to_name"] for r in res.report["would_write"]] == ["b.txt", "a.log"]
    assert res.report["dry_run"] is True and tree(folder(s, "work")) == {}
    put(s, "b.txt", "mine", scope="work")
    error(s.dispatch("toolkit.upper", dry_run=True, **asked), "FILE_EXISTS")


REFUSED = [
    ({"scope": "raw", "name": "none.txt"}, "FILE_NOT_FOUND"),
    ({"scope": "raw", "name": "*.txt"}, "INVALID_PARAMS"),
    ({"scope": "raw", "name": "in"}, "NOT_A_FILE"),
    ({"scope": "raw"}, "INVALID_PARAMS"),
    ({}, "INVALID_PARAMS"),
    ({"scope": "raw", "dir": "../work", "name": "a.txt"}, "PATH_OUTSIDE_SCOPE"),
    ({"outside": "no/such/file.txt"}, "FILE_NOT_FOUND"),
    ({"scope": "raw", "name": "a.txt", "times": "six"}, "INVALID_PARAMS"),
    ({"scope": "raw", "name": "a.txt", "to_name": "../x"}, "INVALID_PARAMS"),
    ({"scope": "raw", "name": "a.txt", "to_name": "CON"}, "INVALID_NAME"),
    ({"scope": "raw", "name": "a.txt", "to_dir": "../.."}, "INVALID_PARAMS"),
    ({"scope": "raw", "name": "a.txt", "to_scope": "nowhere"}, "SCOPE_NOT_FOUND"),
    ({"scope": "raw", "name": "a.txt", "to_name": "there.txt"}, "FILE_EXISTS"),
]


@PLACES
def test_what_a_call_may_not_ask_is_refused_before_the_kit_runs(kits, start, needs):
    make_kit(kits, "upper", NEVER, dependencies=needs, interface="writes = true")
    s = start()
    put(s, "a.txt", "abc")
    put(s, "in/b.txt", "abc")
    put(s, "there.txt", "mine", scope="work")
    for given, code in REFUSED:  # in one session: opening one is most of a call's time
        asked = {"to_scope": "work", "to_name": "o.txt", **given}
        res = s.dispatch("toolkit.upper", **asked)
        assert [e.code for e in res.errors] == [code], given
        assert tree(folder(s, "work")) == {"there.txt": "mine"} and temp_scopes(s) == [], given


@PLACES
def test_if_exists_decides_over_what_is_there(kits, start, needs):
    make_kit(kits, "upper", UPPER, dependencies=needs, interface="writes = true")
    s = start()
    put(s, "a.txt", "abc")
    put(s, "o.txt", "mine", scope="work")
    asked = {"scope": "raw", "name": "a.txt", "to_scope": "work", "to_name": "o.txt"}

    kept = ok(s.dispatch("toolkit.upper", if_exists="skip", **asked)).report
    assert tree(folder(s, "work")) == {"o.txt": "mine", "a.log": "done"}
    actions = {r["to_name"]: r["action"] for r in kept["files"]}
    assert actions == {"o.txt": "skipped", "a.log": "written"}
    ok(s.dispatch("toolkit.upper", if_exists="overwrite", **asked))
    assert tree(folder(s, "work"))["o.txt"] == "ABC"


@PLACES
def test_the_inputs_level_goes_to_what_is_written(kits, start, needs):
    make_kit(kits, "upper", UPPER, dependencies=needs, interface="writes = true")
    s = start()
    ok(s.dispatch("storage.create", scope="secretive", classification="confidential"))
    ok(s.dispatch("storage.create", scope="open", classification="public"))
    put(s, "a.txt", "abc", scope="secretive")
    asked = {"scope": "secretive", "name": "a.txt", "to_scope": "open", "to_name": "o.txt"}

    e = error(s.dispatch("toolkit.upper", **asked), "CLASSIFICATION_BLOCKED")
    assert not needs or "secretive:a.txt, which the kit reads" in e.hint  # a plan knows it
    assert tree(folder(s, "open")) == {}
    res = ok(s.dispatch("toolkit.upper", allow_classification="confidential", **asked))
    assert res.classification == "confidential" == res.report["classification"]


@PLACES
def test_a_lake_is_neither_read_nor_written(kits, start, needs):
    make_kit(kits, "upper", UPPER, dependencies=needs, interface="writes = true")
    s = start()
    ok(s.dispatch("storage.create", scope="lake", kind="lake", alias="lk"))
    put(s, "a.txt", "abc")
    there = {"scope": "raw", "name": "a.txt", "to_name": "o.txt"}
    error(s.dispatch("toolkit.upper", to_scope="lake", **there), "LAKE_FILES_REFUSED")
    read = {"scope": "lake", "name": "a.txt", "to_name": "o.txt"}
    error(s.dispatch("toolkit.upper", to_scope="work", **read), "LAKE_FILES_REFUSED")


JOIN = """
@dataclass(frozen=True, kw_only=True)
class Params:
    word: Literal["and", "or"] = field(metadata={"positional": True})
    parts: tuple[Path, ...] = field(default=(), metadata={"file": "input", "positional": True})
    layout: Path | None = field(default=None, metadata={"file": "input"})
    out: Path | None = field(default=None, metadata={"file": "output"})
    folder: Path | None = field(default=None, metadata={"file": "output_dir"})


def process(config, params):
    texts = [p.read_text(encoding="utf-8") for p in params.parts]
    joined = f" {params.word} ".join(texts)
    if params.out is not None:
        params.out.write_text(joined, encoding="utf-8")
    elif params.folder is not None:
        for i, text in enumerate(texts):
            (params.folder / f"part{i}.txt").write_text(text, encoding="utf-8")
    return {"joined": joined, "layout": params.layout and params.layout.name}
"""


@PLACES
def test_a_kit_reads_several_files_from_scopes_and_outside(kits, start, tmp_path, needs):
    make_kit(kits, "join", JOIN, dependencies=needs, interface="writes = true")
    s = start()
    put(s, "a.txt", "a")
    put(s, "d/b.txt", "b", scope="work")
    (tmp_path / "c.txt").write_text("c", encoding="utf-8")
    asked = {"word": "and", "parts": ["raw:a.txt", "work:d/b.txt", str(tmp_path / "c.txt")]}

    # the first file it reads one of is named as every read's is
    res = ok(s.dispatch("toolkit.join", scope="raw", name="a.txt", **asked))
    assert (res.report["joined"], res.report["layout"]) == ("a and b and c", "a.txt")
    assert "files" not in res.report  # it was told of no place to write

    ok(s.dispatch("toolkit.join", to_scope="work", to_name="all.txt", **asked))
    ok(s.dispatch("toolkit.join", to_scope="work", to_dir="each", **asked))
    ok(s.dispatch("toolkit.join", to_scope="work", to_dir="named", to_name="{stem}.md", **asked))
    assert tree(folder(s, "work")) == {
        "all.txt": "a and b and c",
        "d/b.txt": "b",
        "each/part0.txt": "a",
        "each/part1.txt": "b",
        "each/part2.txt": "c",
        "named/a.md": "a and b and c",
    }


@PLACES
def test_a_second_input_without_its_scope_says_how_to_name_one(
    kits, start, tmp_path, monkeypatch, needs
):
    make_kit(kits, "join", JOIN, dependencies=needs, interface="writes = true")
    s = start()
    put(s, "a.txt", "a")
    monkeypatch.chdir(tmp_path)
    parts = ["raw:a.txt", "b.txt"]
    e = error(s.dispatch("toolkit.join", word="and", parts=parts), "FILE_NOT_FOUND")
    assert "`parts 2`" in e.message and "b.txt" not in e.message
    assert "SCOPE:DIR/NAME" in e.hint and "outside toft" in e.hint


@PLACES
def test_a_file_with_another_name_is_refused(kits, start, tmp_path, needs):
    """A hard link: writing one name changes what the other holds."""
    make_kit(kits, "join", JOIN, dependencies=needs, interface="writes = true")
    s = start()
    os.link(put(s, "a.txt", "a"), tmp_path / "twin.txt")
    for given in ("raw:a.txt", str(tmp_path / "twin.txt")):
        e = error(s.dispatch("toolkit.join", word="and", parts=[given]), "HARD_LINKED_FILE")
        assert "twin.txt" not in e.message


def test_two_outside_files_of_one_name_are_refused_in_a_job_alone(kits, start, tmp_path):
    """A job reads copies in one folder; in main each is read where it is."""
    make_kit(kits, "join", JOIN, interface="writes = true")
    make_kit(kits, "far", JOIN, dependencies=FAR, interface="writes = true")
    s = start()
    for name, text in (("one", "a"), ("two", "b")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "x.txt").write_text(text, encoding="utf-8")
    parts = [str(tmp_path / "one" / "x.txt"), str(tmp_path / "two" / "x.txt")]

    assert ok(s.dispatch("toolkit.join", word="or", parts=parts)).report["joined"] == "a or b"
    e = error(s.dispatch("toolkit.far", word="or", parts=parts), "INVALID_PARAMS")
    assert "both called x.txt" in e.message
    twice = ok(s.dispatch("toolkit.far", word="or", parts=[parts[0], parts[0]]))
    assert twice.report["joined"] == "a or a"


def test_a_target_without_a_scope_is_refused(kits, start):
    make_kit(kits, "join", JOIN, interface="writes = true")
    e = error(start().dispatch("toolkit.join", word="or", to_name="x.txt"), "INVALID_PARAMS")
    assert "to_scope" in e.message


FIX = """
def beside(given):
    return given["file"].parent


@dataclass(frozen=True, kw_only=True)
class Params:
    file: Path = field(metadata={"file": "input", "positional": True})
    fix: bool = False
    out: Path = field(metadata={"file": "output_dir", "by_hand": beside})
    force: bool = False


ERRORS = (
    ("PROBLEMS_FOUND", 1, "Broken rows were found.", "Run again with --fix for a repaired copy."),
    ("EMPTY", 2, "The file is empty.", ""),
)


def process(config, params):
    text = params.file.read_text(encoding="utf-8")
    if not text:
        raise UtilError("EMPTY", 2, f"{params.file} is empty.", "Set FIX_FILE in .env.")
    if not params.fix:
        raise UtilError("PROBLEMS_FOUND", 1, f"{params.file}: row hunter2 is broken.",
                        "Add --fix.", result={"broken": ["hunter2"]})
    (params.out / f"{params.file.stem}.fixed.csv").write_text(text, encoding="utf-8")
    return {"fixed": 1, "folder": str(params.out)}
"""


@PLACES
def test_a_kit_that_writes_when_told_to_writes_when_the_call_names_a_scope(kits, start, needs):
    make_kit(kits, "fixer", FIX, dependencies=needs, interface='writes = "fix"')
    s = start()
    source = put(s, "a.csv", "1,hunter2")
    asked = {"scope": "raw", "name": "a.csv"}

    res = s.dispatch("toolkit.fixer", **asked)  # findings, and nothing to write
    assert res.status is Status.PARTIAL and res.report["broken"] == ["hunter2"]
    (e,) = res.errors
    assert (e.code, e.message) == ("PROBLEMS_FOUND", "kit fixer: Broken rows were found")
    assert "Run again with --to-scope SCOPE for a repaired copy." in e.hint
    assert res.report["said"] == "raw:a.csv: row hunter2 is broken."
    assert tree(source.parent) == {"a.csv": "1,hunter2"}  # nothing next to the input

    done = ok(s.dispatch("toolkit.fixer", to_scope="work", to_dir="d", **asked))
    assert done.report["folder"] == "work:d"
    assert tree(folder(s, "work")) == {"d/a.fixed.csv": "1,hunter2"}
    left_nothing(s, "hunter2")


@PLACES
def test_a_kits_own_error_keeps_its_code_and_what_is_always_true_of_it(kits, start, needs):
    make_kit(kits, "fixer", FIX, dependencies=needs, interface='writes = "fix"')
    s = start()
    put(s, "nothing.csv", "")
    res = s.dispatch("toolkit.fixer", scope="raw", name="nothing.csv")

    e = error(res, "EMPTY")
    assert e.message == "kit fixer: The file is empty"
    assert ".env" not in e.hint and "toft toolkit fixer --help" in e.hint
    assert res.report["said"] == "raw:nothing.csv is empty."


@pytest.mark.parametrize(
    ("needs", "fix"),
    [([], "uv sync --all-packages --extra all"), (FAR, "toft runtimes reset")],
    ids=["main", "job"],
)
@pytest.mark.parametrize("code", ["DRIVER_MISSING", "DRIVER_LOAD_FAILED"])
def test_a_package_the_kit_could_not_load_says_how_to_install_it_again(
    kits, start, needs, fix, code
):
    """The kits' shared block raises it, so no kit's own table has it."""
    script = f"""
@dataclass(frozen=True, kw_only=True)
class Params:
    pass


def process(config, params):
    raise UtilError("{code}", 4, "The segno package is not installed.", "Run with `uv run`.")
"""
    make_kit(kits, "codes", script, dependencies=needs, interface="")
    res = start().dispatch("toolkit.codes")
    e = error(res, code)
    assert "a package it needs" in e.message and "segno" not in e.message
    assert fix in e.hint and "--help" not in e.hint
    assert res.report["said"] == "The segno package is not installed."


@PLACES
def test_a_field_that_holds_data_is_not_kept_in_run_history(kits, start, needs):
    script = """
@dataclass(frozen=True, kw_only=True)
class Params:
    lines: tuple[str, ...] = field(default=(), metadata={"unrecorded": True})


def process(config, params):
    return {"count": len(params.lines)}
"""
    make_kit(kits, "count", script, dependencies=needs, interface="")
    s = start()
    res = ok(s.dispatch("toolkit.count", lines=["MARKER-VALUE-1", "b"]))
    assert res.report["count"] == 2
    run = ok(s.dispatch("runs.show", run_id=res.run_id)).report
    assert "MARKER-VALUE-1" not in repr(run) and "2" in repr(run["params"]["lines"])


def tricky(body: str) -> str:
    """A kit that does in its output folder, `out`, what `body` says."""
    lines = "\n".join("    " + line for line in body.splitlines())
    return f"""
@dataclass(frozen=True, kw_only=True)
class Params:
    folder: Path = field(metadata={{"file": "output_dir", "by_hand": lambda given: Path(".")}})


def process(config, params):
    out = params.folder
{lines}
    return {{}}
"""


THREE = "[(out / n).write_text(n) for n in ('a.txt', 'b.txt', 'c.txt')]"


@PLACES
def test_a_name_only_the_kit_knew_is_refused_before_anything_is_placed(kits, start, needs):
    make_kit(kits, "tricky", tricky(THREE), dependencies=needs, interface="writes = true")
    s = start()
    put(s, "b.txt", "there", scope="work")
    e = error(s.dispatch("toolkit.tricky", to_scope="work"), "FILE_EXISTS")
    assert "b.txt" in e.message
    assert tree(folder(s, "work")) == {"b.txt": "there"} and temp_scopes(s) == []


@PLACES
def test_what_a_kit_wrote_before_its_findings_is_kept(kits, start, needs):
    body = f"{THREE}\nraise UtilError('ODD', 1, 'one is odd', result={{'odd': 1}})"
    make_kit(kits, "tricky", tricky(body), dependencies=needs, interface="writes = true")
    s = start()
    res = s.dispatch("toolkit.tricky", to_scope="work")
    assert res.status is Status.PARTIAL and [e.code for e in res.errors] == ["ODD"]
    assert (res.report["odd"], res.report["file_count"], len(res.report["files"])) == (1, 3, 3)
    assert set(tree(folder(s, "work"))) == {"a.txt", "b.txt", "c.txt"}


@PLACES
def test_files_written_with_no_scope_to_go_to_are_said(kits, start, needs):
    script = FIX.replace(
        "    if not params.fix:", "    (params.out / 'x').write_text('')\n    if 0:"
    )
    make_kit(kits, "fixer", script, dependencies=needs, interface='writes = "fix"')
    s = start()
    put(s, "a.csv", "1")
    res = ok(s.dispatch("toolkit.fixer", scope="raw", name="a.csv"))
    (warning,) = res.warnings
    assert warning.code == "FILES_NOT_KEPT" and "2 file(s)" in warning.message
    assert "--to-scope SCOPE" in warning.hint and "files" not in res.report
    assert temp_scopes(s) == []


@PLACES
def test_more_files_than_one_call_moves_are_refused(kits, start, needs, monkeypatch):
    monkeypatch.setattr(placing, "MAX_FILES", 2)
    make_kit(kits, "tricky", tricky(THREE), dependencies=needs, interface="writes = true")
    s = start()
    e = error(s.dispatch("toolkit.tricky", to_scope="work"), "KIT_OUTPUT_REFUSED")
    assert "more than 2 files" in e.message
    assert tree(folder(s, "work")) == {} and temp_scopes(s) == []


def makes(body: str, folder: Path, name: str) -> bool:
    """Whether this system makes what `body` makes, and calls it `name`: asked of the system
    itself, so a test skips for it and never for a guard toft lost."""
    out = folder / "probe" / "out"
    out.mkdir(parents=True)
    try:
        exec(body, {"out": out, "os": os, "__file__": __file__})
    except (OSError, AttributeError, NotImplementedError):  # no such call, or no right to it
        return False
    return name in os.listdir(out)


@PLACES
@pytest.mark.parametrize(
    ("body", "name", "said"),
    [
        ("os.symlink(__file__, out / 'l')", "l", "is a link"),
        ("os.mkfifo(out / 'pipe')", "pipe", "is no regular file"),
        ("open(out / 'hunter2 ', 'w').close()", "hunter2 ", "has a name that ends in a dot or a"),
        ("open(out / 'CON.txt', 'w').close()", "CON.txt", "has a name that is a Windows reserved"),
        ("open(out / 'e\\u0301.txt', 'w').close()", "e\u0301.txt", "is not in composed form"),
        ("(out / 'in').mkdir(); open(out / 'in' / 'e\\u0301', 'w').close()", "in", "composed form"),
    ],
)
def test_what_storage_would_not_take_is_refused_whole(
    kits, start, needs, body, name, said, tmp_path
):
    """None of the kit's files is kept; history says the file by its place, as a name may come
    from the data, and the report by its name."""
    if not makes(body, tmp_path, name):
        pytest.skip(f"this system makes no {name!r}")
    script = tricky(f"(out / 'fine.txt').write_text('ok')\n{body}")
    make_kit(kits, "tricky", script, dependencies=needs, interface="writes = true")
    s = start()

    res = s.dispatch("toolkit.tricky", to_scope="work")
    e = error(res, "KIT_OUTPUT_REFUSED")
    assert said in e.message and "hunter2" not in e.message
    assert res.report["file"] == (name if name != "in" else "in/e\u0301")
    assert "`file`" in e.hint
    assert tree(folder(s, "work")) == {} and temp_scopes(s) == []
    left_nothing(s, "hunter2")


@PLACES
def test_a_name_with_a_colon_is_refused(kits, start, needs):
    """On Windows it makes no file of that name: `a:b` is a part of a file `a`, which every
    copy of `a` leaves behind."""
    script = tricky("(out / 'a.txt').write_text('1')\nopen(out / 'a.txt:b', 'w').close()")
    make_kit(kits, "tricky", script, dependencies=needs, interface="writes = true")
    s = start()
    res = s.dispatch("toolkit.tricky", to_scope="work")
    e = error(res, "KIT_OUTPUT_REFUSED")
    windows = sys.platform == "win32"
    assert ("a name with a `:`" if windows else "a character no file name may hold") in e.message
    assert res.report["file"] == ("a.txt" if windows else "a.txt:b")
    assert tree(folder(s, "work")) == {}


@PLACES
@pytest.mark.parametrize("body", ["(out / '..' / 'x.txt').write_text('hunter2')",
                                  "(out / '..' / 'kitty').mkdir()"])  # fmt: skip
def test_what_a_kit_writes_beside_its_folder_is_refused(kits, start, needs, body):
    script = tricky(f"(out / 'fine.txt').write_text('ok')\n{body}")
    make_kit(kits, "tricky", script, dependencies=needs, interface="writes = true")
    s = start()
    e = error(s.dispatch("toolkit.tricky", to_scope="work"), "KIT_OUTPUT_REFUSED")
    assert "wrote 1 file(s) outside the folder it was given" in e.message
    assert tree(folder(s, "work")) == {} and temp_scopes(s) == []


@PLACES
def test_an_output_that_is_its_input_by_another_name_is_refused(kits, start, needs):
    """Writing to one would change the other."""
    script = FIX.replace(
        "    (params.out /", "    os.link(str(params.file), params.out / 'l')\n    (params.out /"
    )
    assert script != FIX
    make_kit(kits, "fixer", script, dependencies=needs, interface='writes = "fix"')
    s = start()
    source = put(s, "a.csv", "1")
    res = s.dispatch("toolkit.fixer", scope="raw", name="a.csv", to_scope="work")
    e = error(res, "KIT_OUTPUT_REFUSED")
    assert "is a hard link" in e.message and res.report["file"] == "l"
    assert tree(folder(s, "work")) == {} and tree(source.parent) == {"a.csv": "1"}
    assert source.stat().st_nlink == 1


@PLACES
def test_two_files_that_are_one_are_refused(kits, start, needs):
    script = tricky("(out / 'a.txt').write_text('1')\n(out / 'b.txt').write_text('2')")
    make_kit(kits, "tricky", script, dependencies=needs, interface="writes = true")
    s = start()
    e = error(s.dispatch("toolkit.tricky", to_scope="work", to_name="x.txt"), "INVALID_PARAMS")
    assert "would both be written as x.txt" in e.message
    assert tree(folder(s, "work")) == {}


@PLACES
def test_a_kit_that_writes_next_to_its_input_is_refused(kits, start, needs):
    script = FIX.replace("(params.out /", "(params.file.parent /")
    make_kit(kits, "fixer", script, dependencies=needs, interface='writes = "fix"')
    s = start()
    source = put(s, "a.csv", "1")
    asked = {"scope": "raw", "name": "a.csv", "to_scope": "work"}
    error(s.dispatch("toolkit.fixer", **asked), "KIT_OUTPUT_REFUSED")
    assert tree(source.parent) == {"a.csv": "1"}


@PLACES
@pytest.mark.parametrize("raised", ["ValueError('hunter2')", "SystemExit('hunter2')"])
def test_anything_else_a_kit_raises_is_named_by_its_type(kits, start, needs, raised):
    script = tricky(f"raise {raised}")
    make_kit(kits, "tricky", script, dependencies=needs, interface="writes = true")
    s = start()
    e = error(s.dispatch("toolkit.tricky", to_scope="work"), "KIT_FAILED")
    assert raised.partition("(")[0] in e.message and "line " in e.message
    # standalone it says no more than the type, so the hint does not send there
    assert "toolkit/utils/tricky/tricky.py" in e.hint and "uv run" not in e.hint
    left_nothing(s, "hunter2")


@PLACES
def test_a_stop_from_the_keyboard_leaves_no_temp_scope(kits, start, needs):
    script = tricky("(out / 'a').write_text('1')\nraise KeyboardInterrupt")
    make_kit(kits, "tricky", script, dependencies=needs, interface="writes = true")
    s = start()
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("toolkit.tricky", to_scope="work")
    assert tree(folder(s, "work")) == {} and temp_scopes(s) == []


@PLACES
def test_a_disk_the_kit_filled_is_said_and_leaves_no_part_of_a_file(kits, start, needs):
    """toft moves a kit's files into place, on one disk, so only the kit's own writes fill it."""
    script = tricky("(out / 'a').write_text('MARKER')\nraise OSError(28, 'No space left', 'x')")
    make_kit(kits, "tricky", script, dependencies=needs, interface="writes = true")
    s = start()
    e = error(s.dispatch("toolkit.tricky", to_scope="work"), "DISK_FULL")
    assert "tricky" in e.message and tree(folder(s, "work")) == {}
    left_nothing(s, "No space left", "MARKER")


ODD = """
@dataclass(frozen=True, kw_only=True)
class Params:
    pass


def process(config, params):
    deep = []
    for _ in range(200):
        deep = [deep]
    return {"nan": float("nan"), 1: Path("a"), "set": {1}, "none": None, "deep": deep,
            "said": "mine", "classification": "public"}
"""


@PLACES
def test_a_facade_gives_a_kits_report_as_an_item(kits, start, needs):
    """Also one that is a list of records alone, so a kit's report is always read one way."""
    script = """
@dataclass(frozen=True, kw_only=True)
class Params:
    pass


def process(config, params):
    return {"rows": [{"a": 1}, {"a": 2}]}
"""
    make_kit(kits, "rows", script, dependencies=needs, interface="")
    found = start().toolkit.rows()
    assert type(found) is Item and found["rows"] == [{"a": 1}, {"a": 2}]


def test_a_result_no_json_holds_is_told_as_text(kits, start):
    make_kit(kits, "odd", ODD)
    report = ok(start().dispatch("toolkit.odd")).report
    assert (report["nan"], report["1"], report["set"], report["none"]) == ("nan", "a", [1], None)
    assert (report["kit_said"], report["kit_classification"]) == ("mine", "public")
    assert report["classification"] == "internal"


def test_a_process_that_returns_nothing_is_the_kits_fault(kits, start):
    make_kit(kits, "none", "@dataclass\nclass Params: pass\n\ndef process(config, params): pass")
    assert "process" in error(start().dispatch("toolkit.none"), "KIT_BROKEN").message


# -- a value of the call in a file's name ----------------------------------------------------------

LOOK = """
@dataclass(frozen=True, kw_only=True)
class Params:
    file: Path = field(metadata={"file": "input", "positional": True})
    values: tuple[str, ...] = field(default=(), metadata={"help": "What to look for."})
    out: Path = field(metadata={"file": "output"})


def process(config, params):
    params.out.write_text(params.file.read_text(encoding="utf-8"), encoding="utf-8")
    return {"files": 1}
"""


HALVED = LOOK.replace('"output"', '"output_dir"').replace(
    'params.out.write_text(params.file.read_text(encoding="utf-8"), encoding="utf-8")', "BODY"
)


def looked(kits, start, needs, value, **target):
    make_kit(kits, "look", LOOK, dependencies=needs, interface="writes = true")
    s = start()
    put(s, "a.txt", "abc")
    asked = {"scope": "raw", "name": "a.txt", "values": (value,), "to_scope": "work"}
    return s, lambda: s.dispatch("toolkit.look", **asked, **target)


@PLACES
@pytest.mark.parametrize(
    ("value", "to_name"), [("7", "orders-7.txt"), ("out", "a.txt"), ("kit", "{stem}.txt")]
)
def test_a_value_may_stand_in_a_name_the_plan_knew_and_in_where_the_kit_wrote(
    kits, start, needs, value, to_name
):
    """`out` is the folder toft gives the kit to write in, and `kit-...` the one it is in."""
    s, look = looked(kits, start, needs, value, to_dir="d", to_name=to_name)
    ok(look())
    assert tree(folder(s, "work")) == {f"d/{to_name.format(stem='a')}": "abc"}


@PLACES
@pytest.mark.parametrize(
    ("to_dir", "to_name", "beside"),
    [("made", "looked_{date}.txt", "looked_"), ("made/{date}", "looked.txt", "made/")],
)
def test_history_does_not_say_which_value_stands_in_a_kit_s_file_s_name(
    kits, start, needs, to_dir, to_name, beside
):
    """The words `beside` it would, as the template is in history too. The day is the owner's."""
    five_past = datetime(2031, 5, 6, 0, 5)  # the computer's own time: in UTC maybe the 5th
    with clock_at(five_past):
        s, look = looked(kits, start, needs, "2031-05-06", to_dir=to_dir, to_name=to_name)
        ok(look())
        there = f"{to_dir}/{to_name}".replace("{date}", "2031-05-06")
        assert there in error(look(), "FILE_EXISTS").message
        runs = ok(s.dispatch("runs.list", all=True, limit=50)).report["runs"]
        shown = [ok(s.dispatch("runs.show", run_id=run["run_id"])).report for run in runs]
    for report in shown:
        kept = json.dumps(report, default=dict)
        said = kept.replace(to_name, "").replace(to_dir, "")
        assert beside not in said, report["operation"]


@PLACES
def test_a_kit_s_file_has_the_day_its_call_was_made_when_midnight_passes_meanwhile(
    kits, start, needs, monkeypatch
):
    with clock_at(datetime(2031, 5, 6, 23, 59, 59)) as clock:  # the computer's own time
        s, look = looked(kits, start, needs, "7", to_dir="{date}", to_name="{date}.txt")
        monkeypatch.setattr(Handler, "on_init", lambda self, context: clock.move(seconds=2))
        ok(look())
        assert clock.at.day == 7
    assert tree(folder(s, "work")) == {"2031-05-06/2031-05-06.txt": "abc"}


def test_a_value_in_a_name_only_the_kit_knew_keeps_the_file_out(kits, start):
    """Nobody blames a source, as the kit named the file."""
    body = HALVED.replace("BODY", "(params.out / f'half-{params.values[0]}.txt').write_text('x')")
    make_kit(kits, "halves", body, dependencies=FAR, interface="writes = true")
    s = start()
    put(s, "a.txt", "abc")
    asked = {"scope": "raw", "name": "a.txt", "values": ("77",), "to_scope": "work"}
    (said,) = s.dispatch("toolkit.halves", **asked).errors
    assert (
        said.code == "VALUE_IN_FILE_NAME"
        and "`half-<redacted>.txt`" in said.message
        and "source" not in said.message
    )
    assert "only the job knew" in said.message and tree(folder(s, "work")) == {}
