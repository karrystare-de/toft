"""What every `download` shares (`toft.dispatch.downloads`) on a test plugin whose file's name
is known only in the job: what the plan can refuse, and what a dry run says."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import ClassVar

import pytest

from toft import modules
from toft.contracts import Status
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Planner, Request, downloads, files
from toft.dispatch.downloads import Delivery, DownloadInto, fixed_name, source_name, would_write
from toft.session import Session
from toft.testing import inline_session, plan_of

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
        name = source_name(p, p.calls_it)
        delivery = Delivery(self.context, request, classification=LEVEL)
        staged = delivery.staging()
        with staged.open("wb") as sink:
            sink.write(b"a")
        delivery.put(staged, name)
        Get.got += 1
        return Outcome()


@dataclass(frozen=True, kw_only=True)
class GetAllParams(DownloadInto):
    calls_them: tuple[str, ...] = field(default=(), metadata={"help": "The source's names."})


class GetAll(Handler):
    """A source that says in the job which files there are, as a remote folder does."""

    name = "box.download_all"
    module = "box"
    params_cls = GetAllParams
    safety_tier = "S1"
    runs_in = "runtime"
    got: ClassVar[list[str]] = []

    @classmethod
    def plan(cls, params: GetAllParams, planner: Planner) -> None:
        planner.download_targets(params, classification=LEVEL)

    def on_handle(self, request: Request) -> Outcome:
        delivery = Delivery(self.context, request, classification=LEVEL)
        names = [source_name(request.params, n) for n in request.params.calls_them]
        there = delivery.already_there(names)
        for name in names:
            if name in there:
                continue
            staged = delivery.staging()
            with staged.open("wb") as sink:
                sink.write(name.encode())
            delivery.put(staged, name)
            GetAll.got.append(name)
        return Outcome(report={"skipped": sorted(there)})


@pytest.fixture
def s(monkeypatch) -> Iterator[Session]:
    monkeypatch.setattr(modules, "MODULES", modules.MANAGING, raising=False)
    monkeypatch.setattr(Get, "got", 0)
    monkeypatch.setattr(GetAll, "got", [])
    with inline_session(modules=(ModuleSpec("box", ModuleConfig, (Get, GetAll)),)) as session:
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
    assert written(res) == [("x_b.csv", "b.csv")] and GetAll.got == ["b.csv"]
    assert res.report["skipped"] == ["a.csv"]
    assert get_all(s, "a.csv", "b.csv", to_name="x_{name}", if_exists="skip").ok
    assert GetAll.got == ["b.csv"]


def test_overwrite_reads_and_replaces_what_is_there(s):
    written(get_all(s, "a.csv", to_name="x.csv"))
    res = get_all(s, "b.csv", to_name="x.csv", if_exists="overwrite")
    assert [f["action"] for f in res.report["files"]] == ["overwritten"] and held(
        "x.csv"
    ) == b"b.csv"


@pytest.mark.parametrize("if_exists", ["fail", "overwrite", "skip"])
def test_two_files_of_one_name_are_refused_before_the_first_is_read(s, monkeypatch, if_exists):
    monkeypatch.setattr(files, "NAMES_FOLD_CASE", True)
    for names, to_name in (
        (("Day.csv", "x.csv", "day.CSV"), None),
        (("a.csv", "b.csv"), "one.csv"),
    ):
        (error,) = get_all(s, *names, to_name=to_name, if_exists=if_exists).errors
        assert error.code == "INVALID_PARAMS" and GetAll.got == []
        assert names[0] in error.message and names[-1] in error.message
        assert "{name}" in error.hint


@pytest.mark.skipif(files.NAMES_FOLD_CASE, reason="here the two names are one file")
def test_names_that_differ_in_case_are_two_files_where_the_file_system_keeps_them_apart(s):
    assert len(written(get_all(s, "Day.csv", "day.CSV"))) == 2


def test_a_long_list_of_files_already_there_is_cut_and_counted():
    there = [f"in/{n:04}.csv" for n in range(1500)]
    with pytest.raises(HandlerError, match=r"1500 file\(s\).*in/0000\.csv.* and \d+ more") as e:
        downloads.refuse_existing("raw", there)
    assert e.value.code == "FILE_EXISTS" and len(e.value.message) < 1000
