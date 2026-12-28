"""What every `download` shares (`toft.dispatch.downloads`) on a test plugin whose file's name
is known only in the job: what the plan can refuse, and what a dry run says."""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import IO, Any, ClassVar

import pytest

from toft import modules
from toft.contracts import Status
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import (
    Handler,
    HandlerContext,
    ModuleSpec,
    Outcome,
    Planner,
    Request,
    downloads,
    files,
)
from toft.dispatch.dispatcher import Dispatcher, NullRunStore
from toft.dispatch.downloads import (
    Delivery,
    Downloading,
    DownloadInto,
    fixed_name,
    is_part_name,
    shown,
    would_download,
    would_write,
)
from toft.session import Session
from toft.testing import finish_left_jobs, inline_session, killed_mid_job, ok, plan_of

LEVEL = Classification.INTERNAL


@dataclass(frozen=True, kw_only=True)
class GetParams(DownloadInto):
    calls_it: str = field(default="", metadata={"help": "What the source calls the file."})


class Get(Handler):
    name = "box.download"
    module = "box"
    params_cls = GetParams
    safety_tier = "S1"
    runs_in = "runtime"
    got: ClassVar[int] = 0

    @classmethod
    def plan(cls, params: GetParams, planner: Planner) -> None:
        sources = ("file",) if fixed_name(params) else ()
        planner.download_targets(params, classification=LEVEL, sources=sources)

    def on_handle(self, request: Request) -> Outcome:
        p: GetParams = request.params
        if p.dry_run:
            return Outcome(report={"would_write": would_write(request, [None])})
        delivery = Delivery(self.context, request, classification=LEVEL)
        name = delivery.named(p.calls_it)
        staged = delivery.staging()
        with staged.open("wb") as sink:
            sink.write(b"a")
        delivery.put(staged, name)
        Get.got += 1
        return Outcome()


@dataclass(frozen=True)
class There:
    """A file as the source says it: its name, and its size (10 bytes unless it has another)."""

    name: str
    size: int | None = 10
    of: str = ""


@dataclass(frozen=True, kw_only=True)
class GetAllParams(DownloadInto):
    profile: str = "crm"
    calls_them: tuple[str, ...] = field(default=(), metadata={"help": "The source's names."})
    of: tuple[str, ...] = field(default=(), metadata={"help": "What each is part of."})
    lost: tuple[str, ...] = field(default=(), metadata={"help": "Codes of what can't be listed."})
    fails: Mapping[str, str] = field(default_factory=dict, metadata={"help": "A name, a code."})
    own_call: str | None = field(default=None, metadata={"help": "How one is asked for alone."})

    def each(self) -> list[tuple[str, str]]:
        return list(zip(self.calls_them, self.of or ("",) * len(self.calls_them), strict=True))


def _of(file: There) -> str:
    return file.of


def _told(file: There) -> str:
    return f"{file.name} of {file.of}" if file.of else file.name


class GetAll(Handler):
    """A source that says in the job which files there are, as a remote folder does. It says
    nothing of the size of a file called `odd`, which is 10 bytes like the others."""

    name = "box.download_all"
    module = "box"
    params_cls = GetAllParams
    safety_tier = "S1"
    runs_in = "runtime"
    got: ClassVar[list[str]] = []
    rooms: ClassVar[list[int]] = []

    @classmethod
    def plan(cls, params: GetAllParams, planner: Planner) -> None:
        planner.download_targets(params, classification=LEVEL)

    def on_handle(self, request: Request) -> Outcome:
        p: GetAllParams = request.params
        if p.dry_run:
            return would_download(request, p.calls_them, "the box")
        done = Downloading(
            Delivery(self.context, request, classification=LEVEL),
            profile="crm",
            max_files=40,
            max_bytes=400,
            last=("GONE",),
        )

        def read(file: There, sink: IO[bytes], room: int) -> int:
            GetAll.rooms.append(room)
            if file.name in p.fails:
                raise HandlerError(ErrorCategory.EXTERNAL, p.fails[file.name], file.name, "Fix it.")
            GetAll.got.append(file.name)
            return sink.write(b"0123456789")

        there = [There(n, None if n == "odd" else 10, of) for n, of in p.each()]
        lost = [HandlerError(ErrorCategory.EXTERNAL, c, "can't be listed", "-") for c in p.lost]
        alone = p.own_call and (lambda file: str(p.own_call).format(file.name))
        done.take(there, read, label=_of, told=_told, own_call=alone or None, lost=lost)
        return done.outcome({"profile": "crm"}, LEVEL)


@dataclass(frozen=True, kw_only=True)
class GetNamedParams(DownloadInto):
    named: tuple[str, ...] = field(default=(), metadata={"help": "The files, known to the plan."})
    found: tuple[str, ...] = field(default=(), metadata={"help": "Those only the job learns of."})
    binds: Mapping[str, Any] = field(default_factory=dict, metadata={"help": "Its values."})
    staged_as: str | None = field(default=None, metadata={"help": "Where the job stages them."})
    apart: bool = field(default=False, metadata={"help": "A `Delivery` for each file."})


class GetNamed(Handler):
    """A source that is asked for files by name and given values, as a database is. What it holds
    in each is the file's own name, so a test sees whose rows a file got. It brings the last one
    first."""

    name = "box.download_named"
    module = "box"
    params_cls = GetNamedParams
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: GetNamedParams, planner: Planner) -> None:
        planner.download_targets(params, classification=LEVEL, sources=params.named)

    def on_handle(self, request: Request) -> Outcome:
        p: GetNamedParams = request.params
        delivery = Delivery(self.context, request, classification=LEVEL)
        for name in reversed((*p.named, *p.found)):
            if p.apart:
                delivery = Delivery(self.context, request, classification=LEVEL)
            staged = delivery.staging()
            if p.staged_as is not None:
                staged = files.staging_file(request, p.staged_as)
            with staged.open("wb") as sink:
                sink.write(name.encode())
            delivery.put(staged, name)
        return Outcome()


@dataclass(frozen=True, kw_only=True)
class GetTwiceParams(Params):
    first: tuple[str, ...] = field(metadata={"help": "The files of the first download."})
    second: tuple[str, ...] = field(metadata={"help": "The files of the second."})
    to_dir: str = field(default="", metadata={"help": "The folder both write into."})


class GetTwice(Handler):
    """One job that runs two downloads, each given the values 1 and 2."""

    name = "box.download_twice"
    module = "box"
    params_cls = GetTwiceParams
    safety_tier = "S1"
    runs_in = "runtime"

    @staticmethod
    def calls(p: GetTwiceParams) -> list[dict[str, Any]]:
        rest = {"to_scope": "pub", "to_dir": p.to_dir, "binds": {"x": 1, "y": 2}}
        return [{"named": named, **rest} for named in (p.first, p.second)]

    @classmethod
    def plan(cls, params: GetTwiceParams, planner: Planner) -> None:
        for call in cls.calls(params):
            planner.child("box.download_named", **call)

    def on_handle(self, request: Request) -> Outcome:
        for call in self.calls(request.params):
            self.context.dispatch("box.download_named", **call)
        return Outcome()


class GetGiven(Handler):
    """A job that gives a download a value which stands in none of its own params."""

    name = "box.download_given"
    module = "box"
    params_cls = Params
    safety_tier = "S1"
    runs_in = "runtime"
    value: ClassVar[str] = "Zx9pw"
    calls: ClassVar[str] = "box.download_named"
    given: ClassVar[dict[str, Any]] = {
        "to_scope": "pub",
        "to_dir": f"in-{value}",
        "to_name": f"o-{value}.csv",
        "named": ("q.csv",),
        "binds": {"x": value},
        "if_exists": "overwrite",
    }

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        planner.child(cls.calls, **cls.given)

    def on_handle(self, request: Request) -> Outcome:
        self.context.dispatch(self.calls, **self.given)
        return Outcome()


class GetDeep(GetGiven):
    """And one that runs that one: the value is its child's child's."""

    name = "box.download_deep"
    calls = GetGiven.name
    given: ClassVar[dict[str, Any]] = {}


BOX = (Get, GetAll, GetNamed, GetTwice, GetGiven, GetDeep)


@pytest.fixture
def s(monkeypatch) -> Iterator[Session]:
    monkeypatch.setattr(modules, "MODULES", modules.MANAGING, raising=False)
    monkeypatch.setattr(Get, "got", 0)
    monkeypatch.setattr(GetAll, "got", [])
    monkeypatch.setattr(GetAll, "rooms", [])
    with inline_session(modules=(ModuleSpec("box", ModuleConfig, BOX),)) as session:
        session.dispatch("storage.create", scope="pub", classification="internal").raise_for_error()
        yield session


def get(s, **params):
    return s.dispatch("box.download", to_scope="pub", **params)


def written(res) -> list[tuple[str, str]]:
    assert res.status is Status.SUCCESS, res.errors
    return [(f["to_name"], f["source"]) for f in res.report["files"]]


@pytest.mark.parametrize(
    ("to_name", "fixed"),
    [
        (None, False), ("a.csv", True), ("a_{date}_{run_id}.csv", True), ("{stem}.csv", False),
        ("a{ext}", False), ("x_{name}", False),
    ],
)  # fmt: skip
def test_a_name_is_fixed_when_the_source_s_own_is_no_part_of_it(to_name, fixed):
    assert fixed_name(GetParams(to_scope="pub", to_name=to_name)) is fixed


def test_a_dry_run_says_where_each_file_would_go(s):
    res = get(s, to_dir="d/{date}", to_name="a.csv", dry_run=True)
    (row,) = res.report["would_write"]
    assert (row["source"], row["to_scope"], row["to_name"]) == (None, "pub", "a.csv")
    assert row["to_dir"].startswith("d/2") and "{" not in row["to_dir"]
    # the source's own name is known once it is asked: nothing is said that may not come true
    (row,) = get(s, to_name="{stem}.txt", dry_run=True).report["would_write"]
    assert row["to_name"] is None


def test_a_file_already_there_is_refused_while_planning_when_the_call_names_it(s):
    assert written(get(s, calls_it="b.csv", to_name="a.csv")) == [("a.csv", "b.csv")]
    (error,) = get(s, calls_it="b.csv", to_name="a.csv").errors
    assert error.code == "FILE_EXISTS" and Get.got == 1
    with pytest.raises(Exception, match="already exist"):
        plan_of(s, "box.download", to_scope="pub", to_name="a.csv")


def test_what_the_source_calls_a_file_is_made_safe_or_refused(s):
    assert written(get(s, calls_it="../x:y.csv")) == [("x_y.csv", "x_y.csv")]
    # a byte that is no UTF-8 (surrogateescape) can be in no file's name here, nor in JSON
    assert written(get(s, calls_it="caf\udce9.csv")) == [("caf_xe9.csv", "caf_xe9.csv")]
    (error,) = get(s, calls_it="CON").errors
    assert error.code == "INVALID_NAME" and "to_name='" in error.hint
    # it is only told when the call names the file, so one that is no name stops nothing
    assert written(get(s, calls_it="CON", to_name="z.csv")) == [("z.csv", "file")]


def test_a_level_above_the_scope_s_is_allowed_by_the_call_alone(s):
    s.dispatch("storage.create", scope="open", classification="public").raise_for_error()
    (error,) = s.dispatch("box.download", to_scope="open", calls_it="a").errors
    assert error.code == "CLASSIFICATION_BLOCKED"
    call = {"to_scope": "open", "calls_it": "a", "allow_classification": "internal"}
    assert s.dispatch("box.download", **call).ok


# -- several files, named in the job --------------------------------------------------------------


def get_all(s, *names: str, **params):
    return s.dispatch("box.download_all", to_scope="pub", calls_them=names, **params)


def held(name: str, folder: str = "") -> bytes:
    return (toft_home() / "tenants" / "t" / "files" / "pub" / folder / name).read_bytes()


def test_files_already_there_are_refused_together_before_the_first_is_read(s):
    written(get_all(s, "a.csv", "c.csv", to_dir="in"))
    GetAll.got.clear()
    (error,) = get_all(s, "a.csv", "b.csv", "c.csv", to_dir="in").errors
    assert error.code == "FILE_EXISTS" and GetAll.got == []
    assert "2 file(s)" in error.message and "in/a.csv, in/c.csv" in error.message
    assert "--if-exists skip" in error.hint
    assert [n for n, _ in written(get_all(s, "a.csv", "b.csv"))] == ["a.csv", "b.csv"]  # elsewhere


def test_skip_leaves_what_is_there_and_reads_only_the_rest(s):
    written(get_all(s, "a.csv", to_name="x_{name}"))
    GetAll.got.clear()
    res = get_all(s, "a.csv", "b.csv", to_name="x_{name}", if_exists="skip")
    assert written(res) == [("x_a.csv", "a.csv"), ("x_b.csv", "b.csv")] and GetAll.got == ["b.csv"]
    kept, came = res.report["files"]
    # storage's row for a file it skips, but for the SHA-256: the file is not read
    same = {**came, "source": "a.csv", "to_name": "x_a.csv", "action": "skipped"}
    assert kept == {**same, "sha256": None}
    assert came["action"] == "written" and res.report["bytes"] == 10
    assert get_all(s, "a.csv", "b.csv", to_name="x_{name}", if_exists="skip").ok
    assert GetAll.got == ["b.csv"]


def test_overwrite_reads_and_replaces_what_is_there(s):
    written(get_all(s, "a.csv", to_name="x.csv"))
    res = get_all(s, "b.csv", to_name="x.csv", if_exists="overwrite")
    assert [f["action"] for f in res.report["files"]] == ["overwritten"]
    assert held("x.csv") == b"0123456789"


@pytest.mark.parametrize("if_exists", ["fail", "overwrite", "skip"])
def test_two_files_of_one_name_are_refused_before_the_first_is_read(s, if_exists):
    (error,) = get_all(s, "a.csv", "b.csv", to_name="one.csv", if_exists=if_exists).errors
    assert error.code == "INVALID_PARAMS" and GetAll.got == []
    assert "`a.csv` and `b.csv`" in error.message and "{name}" in error.hint


@pytest.mark.parametrize(
    "names", [("Day.csv", "x.csv", "day.CSV"), ("a:1.csv", "x.csv", "a_1.csv")]
)
def test_two_names_no_to_name_can_part_are_told_how_to_come(s, monkeypatch, names):
    """The source's names are the ones told; its {name} would give both one name again."""
    monkeypatch.setattr(files, "NAMES_FOLD_CASE", True)
    for to_name in (None, "new_{stem}{ext}"):
        (error,) = get_all(s, *names, to_name=to_name).errors
        assert f"`{names[0]}` and `{names[2]}`" in error.message
        assert "{name}" not in error.hint and "call of its own" in error.hint
    # two that can be no file's name are refused for the one to_name, not for their own
    (error,) = get_all(s, "CON", "AUX", to_name="one.csv").errors
    assert error.code == "INVALID_PARAMS" and "`CON` and `AUX`" in error.message
    assert GetAll.got == []


def test_a_dry_run_says_the_source_s_name_and_that_nothing_was_asked(s):
    report = ok(get_all(s, "b:c.csv", dry_run=True)).report
    assert [(w["source"], w["to_name"]) for w in report["would_write"]] == [("b:c.csv", "b_c.csv")]
    assert "the box was asked nothing" in report["note"]


@pytest.mark.skipif(files.NAMES_FOLD_CASE, reason="here the two names are one file")
def test_names_that_differ_in_case_are_two_files_where_the_file_system_keeps_them_apart(s):
    assert len(written(get_all(s, "Day.csv", "day.CSV"))) == 2


def test_a_long_list_of_files_already_there_is_cut_and_counted():
    there = [f"in/{n:04}.csv" for n in range(1500)]
    with pytest.raises(HandlerError, match=r"1500 file\(s\).*in/0000\.csv.* and \d+ more") as e:
        downloads.refuse_existing("raw", there)
    assert e.value.code == "FILE_EXISTS" and len(e.value.message) < 1000


# -- one after another ----------------------------------------------------------------------------


def codes(res) -> list[str]:
    return [e.code for e in res.errors]


def test_a_file_that_fails_does_not_stop_the_others_unless_it_is_alone(s):
    res = get_all(s, "a", "b", "c", fails={"b": "DENIED"})
    assert res.status is Status.PARTIAL and codes(res) == ["DENIED"]
    assert GetAll.got == ["a", "c"] and (res.report["matched"], res.report["bytes"]) == (3, 20)
    assert [f["to_name"] for f in res.report["files"]] == ["a", "c"]
    alone = get_all(s, "b", fails={"b": "DENIED"})
    assert alone.status is Status.FAILED and codes(alone) == ["DENIED"]
    none = get_all(s, "b", "d", fails={"b": "DENIED", "d": "DENIED"})
    assert none.status is Status.FAILED and codes(none) == ["DENIED", "DENIED"]
    # one that is there and one that fails: something of the call is done
    res = get_all(s, "a", "b", fails={"b": "DENIED"}, if_exists="skip")
    assert res.status is Status.PARTIAL


@pytest.mark.parametrize("code", ["GONE", "DISK_FULL", "TOO_MUCH_DATA"])
def test_after_what_leaves_no_way_for_another_none_is_asked_for(s, code):
    res = get_all(s, "a", "b", "c", "d", fails={"c": code})
    assert res.status is Status.PARTIAL and codes(res) == [code] and GetAll.got == ["a", "b"]
    (error,) = res.errors
    assert "2 file(s) came and 2 did not" in error.hint and "--if-exists skip" in error.hint
    assert codes(get_all(s, "a", "b", "c", "d", if_exists="skip")) == []
    assert GetAll.got == ["a", "b", "c", "d"]


def test_what_stopped_the_call_is_told_after_many_that_failed(s):
    fails = {f"{n}": "DENIED" for n in range(30)}
    res = get_all(s, *fails, "gone", "a", fails={**fails, "gone": "GONE"})
    assert res.status is Status.FAILED and GetAll.got == []
    assert codes(res) == ["DENIED"] * 19 + ["GONE", "MORE_FILES_FAILED"]
    assert "11 more" in res.errors[-1].message


def test_the_limits_are_the_call_s_not_each_file_s(s):
    (error,) = get_all(s, *(f"{n}" for n in range(41))).errors
    assert error.code == "TOO_MANY_FILES" and "41" in error.message
    assert "box config's `max_files`" in error.hint and "'crm'" in error.message
    ok = get_all(s, *(f"{n}" for n in range(3)), "odd")
    assert ok.status is Status.SUCCESS and GetAll.rooms == [400, 390, 380, 370]


def test_a_thousand_kept_files_are_shown_and_the_rest_counted(s, monkeypatch):
    monkeypatch.setattr(downloads, "SHOWN_ROWS", 3)
    names = [f"{n}.csv" for n in range(5)]
    ok(get_all(s, *names))
    res = ok(get_all(s, *names, "new.csv", if_exists="skip"))
    assert [f["to_name"] for f in res.report["files"]] == [*names[:3], "new.csv"]
    assert res.report["matched"] == 6
    (warning,) = res.warnings
    assert warning.code == "LIST_SHORTENED" and "5 file(s)" in warning.message
    assert not ok(get_all(s, *names[:3], if_exists="skip")).warnings


def test_a_name_that_can_be_no_file_s_says_which_and_the_others_come(s):
    res = get_all(s, "a", "CON", "\x1b[2Jnul.csv")
    assert codes(res) == ["INVALID_NAME"] and GetAll.got == ["a", "\x1b[2Jnul.csv"]
    assert "`CON`" in res.errors[0].message
    assert [f["source"] for f in res.report["files"]] == ["a", "?[2Jnul.csv"]
    # `to_name` in the same call would be every file's
    assert "call of its own" in res.errors[0].hint and "to_name='" in res.errors[0].hint
    assert written(get_all(s, "CON", to_name="orders.csv")) == [("orders.csv", "CON")]
    res = get_all(s, "a.csv", "CON", own_call="ask for {} alone", to_dir="b")
    assert [e.hint for e in res.errors] == ["ask for CON alone"]


def test_a_source_s_name_is_shown_with_nothing_that_moves_a_cursor():
    assert shown("a\x1b[2J\u202eb\r\n.csv") == "a?[2J?b??.csv"
    assert shown("đơn hàng 1.csv") == "đơn hàng 1.csv"
    assert shown("caf\udce9.csv") == "caf\\xe9.csv" and shown("\ud800") == "?"


# -- one name, two files ---------------------------------------------------------------------------


def test_files_of_one_name_are_told_apart_by_what_they_are_part_of(s):
    """As two messages that each hold an `invoice.pdf`: `skip` takes neither for the other."""
    res = get_all(s, "a.csv", of=("m1",))
    assert written(res) == [("a_m1.csv", "a.csv of m1")]
    res = get_all(s, "a.csv", "a.csv", "b", of=("m1", "m2", "m2"), if_exists="skip")
    assert [f["to_name"] for f in res.report["files"]] == ["a_m1.csv", "a_m2.csv", "b_m2"]
    assert [f["action"] for f in res.report["files"]] == ["skipped", "written", "written"]
    assert res.report["files"][0]["source"] == "a.csv of m1"
    assert written(get_all(s, "a.csv", of=("m1",), to_name="{stem}-x{ext}", to_dir="in")) == [
        ("a_m1-x.csv", "a.csv of m1")
    ]


def test_a_label_makes_no_unusable_name_usable(s):
    res = get_all(s, "ok.csv", "CON.csv", "", "x" * 254, of=("m1",) * 4)
    assert codes(res) == ["INVALID_NAME"] * 3 and GetAll.got == ["ok.csv"]
    assert "`CON.csv of m1`" in res.errors[0].message


def test_what_can_t_be_listed_fails_beside_the_files_that_come(s):
    res = get_all(s, "a", lost=("DENIED",))
    assert res.status is Status.PARTIAL and codes(res) == ["DENIED"] and GetAll.got == ["a"]
    assert res.report["matched"] == 1
    res = get_all(s, "b", lost=("DENIED",), fails={"b": "BAD"})
    assert res.status is Status.FAILED and codes(res) == ["DENIED", "BAD"]
    res = get_all(s, lost=("DENIED",))
    assert res.status is Status.FAILED and codes(res) == ["DENIED"]


# -- a value of the call in a file's name ----------------------------------------------------------


def get_named(s, *named: str, **params):
    return s.dispatch("box.download_named", to_scope="pub", named=named, **params)


def in_scope(scope: str = "pub") -> dict[str, str]:
    """Every file in the scope, by its path there, and what is in it."""
    top = toft_home() / "tenants" / "t" / "files" / scope
    return {p.relative_to(top).as_posix(): p.read_text() for p in top.rglob("*") if p.is_file()}


def test_two_names_alike_but_for_a_value_each_keep_their_own_rows(s):
    """`a-1.csv` and `a-2.csv` are one text once `1` and `2` are taken out of them, and so are the
    names they are staged under."""
    names = ("a-1.csv", "a-2.csv", "a-3.csv")
    res = ok(get_named(s, *names, to_dir="in-1", binds={"x": 1, "y": 2, "z": 3}))
    assert in_scope() == {f"in-1/{name}": name for name in names}
    assert [f["to_name"] for f in res.report["files"]] == ["a-3.csv", "a-2.csv", "a-1.csv"]


def test_a_name_only_the_job_knows_may_stand_beside_a_value(s):
    """In its folder's name, which the plan knew, and in where the job staged it."""
    values = {"day": "2026-12-26", "n": 1, "word": "part", "tenant": "tenants"}
    ok(get_named(s, found=("b.csv",), to_dir="in/2026-12-26", binds=values))
    assert in_scope() == {"in/2026-12-26/b.csv": "b.csv"}


@pytest.mark.parametrize(
    ("found", "to_dir", "value", "shown"),
    [
        ("b-pw123.csv", "", "pw123", "b-<redacted>.csv"),
        ("b-1.csv", "in-1", 1, "in-1/b-<redacted>.csv"),
        # it begins in the folder's name and ends in the file's
        ("pw123.csv", "in", "in/pw123", "<redacted>.csv"),
    ],
)
def test_a_value_in_a_name_only_the_job_knows_keeps_the_file_out(s, found, to_dir, value, shown):
    res = get_named(s, "a.csv", found=(found,), to_dir=to_dir, binds={"x": value})
    (error,) = res.errors
    assert error.code == "VALUE_IN_FILE_NAME" and f"`{shown}`" in error.message
    assert "--to-name" in error.hint and "plan()" not in error.hint
    assert [w.code for w in res.warnings] == ["EFFECTS_SKIPPED"] and in_scope() == {}
    assert found not in repr((res.errors, res.warnings, dict(res.report)))


def test_a_value_in_the_name_a_job_staged_a_file_under_keeps_it_out(s):
    """That name is the job's own word too. It goes into no history, and the person is told that
    the plugin has to mend it: another `to_name` changes nothing."""
    (error,) = get_named(s, "a.csv", staged_as="b-pw123.part", binds={"x": "pw123"}).errors
    assert error.code == "VALUE_IN_FILE_NAME" and "`a.csv`" in error.message
    assert "--to-name" not in error.hint and "Delivery.staging()" in error.hint
    assert in_scope() == {}


def test_a_name_of_the_job_s_own_like_toft_s_is_not_toft_s(s):
    """The call's run id is in the name `Delivery` gives, which no source knows."""
    (error,) = get_named(s, "a.csv", staged_as="download-7.part", binds={"x": 7}).errors
    assert error.code == "VALUE_IN_FILE_NAME" and in_scope() == {}


def test_a_call_main_did_not_plan_stages_nothing():
    """As every helper of a planned call says it (`files.staging_file`)."""
    request = Request(new_id(), "box.download_named", GetNamedParams(to_scope="pub"))
    none = Dispatcher(None, {}, NullRunStore())
    context = HandlerContext(None, ModuleConfig(), "box", none)
    delivery = Delivery(context, request, classification=LEVEL)
    with pytest.raises(HandlerError) as caught:
        delivery.staging()
    assert caught.value.code == "NOT_PLANNED"


@pytest.mark.parametrize("folder", ["", "in"])
def test_two_downloads_of_one_job_each_keep_their_own_files(s, folder):
    """Both number their files from 1, and all of them wait in the job's one temp folder until it
    ends: the second's rows were written to the first's name. Here with names that are one text
    without a value of the call's, too."""
    first, second = ("a-1.csv", "b.csv"), ("a-2.csv", "c.csv")
    ok(s.dispatch("box.download_twice", first=first, second=second, to_dir=folder))
    top = f"{folder}/" if folder else ""
    assert in_scope() == {f"{top}{name}": name for name in (*first, *second)}


def test_two_deliveries_of_one_handler_each_keep_their_own_files(s):
    """Each numbers its files from 1 as well."""
    ok(get_named(s, "a.csv", "b.csv", apart=True))
    assert in_scope() == {"a.csv": "a.csv", "b.csv": "b.csv"}


def runs_of(s, run_id: str) -> Iterator[dict]:
    """The run `run_id` and each one under it, as history has them."""
    run = dict(ok(s.dispatch("runs.show", run_id=run_id)).report)
    yield run
    for child in run["children"]:
        yield from runs_of(s, child["run_id"])


def writes_of(s, run_id: str) -> list[dict]:
    return [run for run in runs_of(s, run_id) if run["operation"] == "storage.write_file"]


@pytest.mark.parametrize("if_exists", ["fail", "overwrite"])
@pytest.mark.parametrize(
    ("to_dir", "to_name"), [("in", "orders_{date}.csv"), ("in/{date}", "orders.csv")]
)
def test_history_does_not_say_which_value_stands_in_a_file_s_name(s, to_dir, to_name, if_exists):
    """`orders_<redacted>.csv` beside a `to_name` of `orders_{date}.csv` would: the value is the
    day. So would `in/<redacted>`, and the words of a refusal. The person is told the name."""
    today = datetime.now()
    days = {"a": f"{today:%Y-%m-%d}", "b": f"{today + timedelta(days=1):%Y-%m-%d}", "n": 1}
    where = {"to_dir": to_dir, "to_name": to_name, "if_exists": if_exists, "binds": days}
    first = ok(get_named(s, "x", **where))
    (written,) = in_scope()
    assert written.endswith(first.report["files"][0]["to_name"]) and "redacted" not in written
    (write,) = writes_of(s, first.run_id)
    assert (write["params"]["path"], write["params"]["staged"]) == ("<redacted>", "<redacted>")
    again = get_named(s, "x", **where)
    assert [(e.code, written in e.message) for e in again.errors] == (
        [("FILE_EXISTS", True)] if if_exists == "fail" else []
    )
    for run in (*runs_of(s, first.run_id), *runs_of(s, again.run_id)):
        kept = json.dumps(run).replace(to_name, "").replace(to_dir, "")
        assert "orders" not in kept and "in/" not in kept, run["operation"]


def test_history_does_not_say_which_value_stands_in_a_name_only_the_job_knew(s):
    """`b-<redacted>.csv` beside `{stem}-{date}{ext}` would. The person is told it."""
    to_name = "{stem}-{date}{ext}"
    today = {"x": f"{datetime.now():%Y-%m-%d}"}
    res = get_named(s, "x", to_name=to_name, found=("b.csv",), binds=today)
    (error,) = res.errors
    assert error.code == "VALUE_IN_FILE_NAME" and "`b-<redacted>.csv` is made" in error.message
    for run in runs_of(s, res.run_id):
        assert "b-" not in json.dumps(run), run["operation"]


def test_history_shows_a_file_s_name_no_value_stands_in(s):
    res = ok(get_named(s, "orders.csv", binds={"x": "elsewhere"}))
    (write,) = writes_of(s, res.run_id)
    assert write["params"]["path"] == "orders.csv"
    assert is_part_name(Path(write["params"]["staged"]).name, res.run_id)


def records_of(text: str) -> list[str]:
    """What toft keeps that holds `text`: history, the sessions, a job's result, a log."""
    top = toft_home() / "tenants" / "t"
    kept = [p for p in top.rglob("*") if p.is_file() and "files" not in p.relative_to(top).parts]
    assert any(p.name.startswith("runs.sqlite") for p in kept)
    return [p.name for p in kept if p.suffix != ".lock" and text.encode() in p.read_bytes()]


@pytest.mark.parametrize("operation", [GetGiven.name, GetDeep.name])
def test_a_value_only_a_child_is_given_is_the_call_s_secret(s, operation):
    """The plan asks where the file goes before the child runs, and a job's record is written
    before it too."""
    ok(s.dispatch(operation))
    assert in_scope() == {"in-Zx9pw/o-Zx9pw.csv": "q.csv"}
    assert records_of("Zx9pw") == []


@pytest.mark.parametrize("operation", [GetGiven.name, GetDeep.name])
def test_a_job_whose_child_is_given_a_value_ends_with_main(s, operation):
    """As one that was given it itself: its record would hold the file's name."""
    killed_mid_job(s, operation)
    assert records_of("Zx9pw") == []
    (left,) = finish_left_jobs(s)
    assert left["status"] == "failed" and "files" not in left and in_scope() == {}
    assert records_of("Zx9pw") == []
