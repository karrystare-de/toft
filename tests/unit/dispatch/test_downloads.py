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
from toft.dispatch import Handler, ModuleSpec, Outcome, Planner, Request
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


@pytest.fixture
def s(monkeypatch) -> Iterator[Session]:
    monkeypatch.setattr(modules, "MODULES", modules.MANAGING, raising=False)
    monkeypatch.setattr(Get, "got", 0)
    with inline_session(modules=(ModuleSpec("box", ModuleConfig, (Get,)),)) as session:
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
