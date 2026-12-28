"""How main applies the files of a job (`toft.dispatch.apply`): the ones that follow each other in
parts, each part in one run, and everything the call says is what it says of files written one by
one."""

from __future__ import annotations

import signal
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.interrupts import committed
from toft.dispatch import (
    Delivery,
    Handler,
    ModuleSpec,
    Outcome,
    Planner,
    Request,
    apply,
)
from toft.dispatch.dispatcher import cancelled_run
from toft.dispatch.downloads import DownloadInto
from toft.testing import InlineExecutor, inline_session, ok, on_each_move

from .test_downloads import in_scope, runs_of


@dataclass(frozen=True, kw_only=True)
class GetParams(DownloadInto):
    names: tuple[str, ...] = field(metadata={"help": "The files."})
    again: tuple[str, ...] = field(default=(), metadata={"help": "More, after a folder is made."})
    lost: str | None = field(default=None, metadata={"help": "One whose staged file goes."})
    other: str | None = field(default=None, metadata={"help": "A scope for each file too."})
    binds: Mapping[str, Any] = field(default_factory=dict, metadata={"help": "Values."})


class Get(Handler):
    """Download `names`, then make a folder, then download `again`."""

    name = "many.get"
    module = "many"
    params_cls = GetParams
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: GetParams, planner: Planner) -> None:
        planner.download_targets(params, classification=Classification.INTERNAL, level_from="it")
        if params.other:
            planner.defer("storage.write_file", path_under="", path="", scope=params.other)
        if params.again:
            planner.defer("storage.mkdir", scope=params.to_scope, path="between")

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        delivery = Delivery(self.context, request, classification=Classification.INTERNAL)
        for name in (*p.names, None, *p.again):
            if name is None:
                if p.again:
                    self.context.dispatch("storage.mkdir", scope=p.to_scope, path="between")
                continue
            staged = delivery.staging()
            staged.write_bytes(name.encode())
            if p.other:
                copy = delivery.staging()
                copy.write_bytes(name.encode())
                self.context.dispatch(
                    "storage.write_file",
                    scope=p.other,
                    path=name,
                    staged=str(copy.os_path_itself()),
                )
            delivery.put(staged, name)
            if name == p.lost:
                staged.unlink()
        return Outcome(report={"read": len(p.names)})


@pytest.fixture
def s() -> Iterator[Any]:
    with inline_session("t", modules=(ModuleSpec("many", ModuleConfig, (Get,)),)) as opened:
        ok(opened.dispatch("storage.create", scope="pub", classification="internal"))
        yield opened


def get(s: Any, *names: str, **more: Any) -> ExecutionResult:
    return s.dispatch("many.get", names=names, to_scope="pub", **more)


def writes(s: Any, run_id: str) -> list[tuple[str, int]]:
    """Each run that wrote files, and how many it was asked for."""
    found = []
    for run in runs_of(s, run_id):
        if run["operation"] == "storage.write_staged":
            found.append((run["operation"], len(run["params"]["paths"])))
        elif run["operation"] == "storage.write_file":
            found.append((run["operation"], 1))
    return found


NAMES = [f"{n}.csv" for n in range(7)]


def said(res: ExecutionResult) -> list[dict[str, Any]]:
    return [dict(row) for row in res.report["files"]]


@pytest.mark.parametrize(
    ("part", "runs"),
    [(3, [3, 3, 1]), (7, [7]), (100, [7]), (1, [1] * 7)],
)
def test_the_files_are_written_in_parts_and_said_as_one_by_one(s, monkeypatch, part, runs):
    monkeypatch.setattr(apply, "PART", part)
    res = ok(get(s, *NAMES, to_dir="in"))
    assert in_scope() == {f"in/{name}": name for name in NAMES}
    assert [many for _, many in writes(s, res.run_id)] == runs
    assert [operation for operation, _ in writes(s, res.run_id)] == [
        "storage.write_staged" if many > 1 else "storage.write_file" for many in runs
    ]
    monkeypatch.setattr(apply, "PART", 1)
    alone = ok(get(s, *NAMES, to_dir="alone"))
    assert [{**row, "to_dir": ""} for row in said(res)] == [
        {**row, "to_dir": ""} for row in said(alone)
    ]
    assert [r.keys() for r in res.report["effects"]] == [r.keys() for r in alone.report["effects"]]


def test_a_part_holds_no_more_bytes_than_ctrl_c_can_wait_for(s, monkeypatch):
    """Each file is read once for its digest. One that is larger than a part goes alone, as ever."""
    monkeypatch.setattr(apply, "PART_BYTES", 10)
    names = ["aaaa", "bbbb", "cc", "d", "e" * 11, "f", "g" * 9]  # what is in each is its name
    res = ok(get(s, *names))
    assert [many for _, many in writes(s, res.run_id)] == [3, 1, 1, 2]
    assert in_scope() == {name: name for name in names}


def test_another_write_between_them_keeps_its_place(s):
    """The effects apply in order: a part ends before one that is no file's."""
    res = ok(get(s, "a", "b", again=("c", "d")))
    order = [r["operation"] for r in runs_of(s, res.run_id)][1:]
    assert [o for o in order if o in ("storage.write_staged", "storage.mkdir")] == [
        "storage.write_staged", "storage.mkdir", "storage.write_staged",
    ]  # fmt: skip
    assert set(in_scope()) == {"a", "b", "c", "d"}


def test_files_for_two_scopes_go_each_to_its_own(s):
    ok(s.dispatch("storage.create", scope="other"))
    res = ok(get(s, "a", "b", other="other"))
    assert set(in_scope()) == set(in_scope("other")) == {"a", "b"}
    assert [many for _, many in writes(s, res.run_id)] == [1] * 4  # they take turns


@pytest.mark.parametrize("part", [1, 100])
def test_main_writes_no_file_that_the_plan_did_not_grant(s, monkeypatch, part):
    """Whatever the job sends back: here the third file's path leads out of the folder."""
    monkeypatch.setattr(apply, "PART", part)
    send = InlineExecutor.send

    def forged(self: InlineExecutor, ticket: Any, value: Any) -> Any:
        result, value = send(self, ticket, value)
        *before, last = result.effects
        call = replace(last.call, params={**last.call.params, "path": "elsewhere/c"})
        return replace(result, effects=(*before, replace(last, call=call))), value

    monkeypatch.setattr(InlineExecutor, "send", forged)
    res = get(s, "a", "b", "c", to_dir="in")
    assert [e.code for e in res.errors] == ["NOT_GRANTED"]
    assert set(in_scope()) == {"in/a", "in/b"}


@pytest.mark.parametrize("part", [1, 2, 3, 100])
def test_one_that_can_t_be_written_stops_the_rest(s, monkeypatch, capsys, part):
    """Wherever a part ends: the same files are there, and the same is said."""
    monkeypatch.setattr(apply, "PART", part)
    res = get(s, *NAMES, lost="3.csv", again=("later",))
    assert res.status is Status.PARTIAL
    (error,) = res.errors
    assert error.code == "FILE_NOT_FOUND"
    assert set(in_scope()) == set(NAMES[:3])
    assert [row["to_name"] for row in said(res)] == NAMES[:3] and res.report["read"] == 7
    (skipped,) = res.warnings
    assert skipped.code == "EFFECTS_SKIPPED" and skipped.message.startswith("5 later")
    assert "written before" not in capsys.readouterr().err  # nobody stopped it
    assert len(res.report["effects"]) == 3


@pytest.mark.parametrize("part", [1, 100])
def test_one_that_may_not_be_written_ends_the_part_before_it(s, monkeypatch, part):
    """A name that only the job knew, with a value of the call in it."""
    monkeypatch.setattr(apply, "PART", part)
    found = {"a.csv": 0, "b.csv": 0, "c-pw123.csv": 0, "d.csv": 0}
    res = get(s, *found, binds={"x": "pw123"})
    assert [e.code for e in res.errors] == ["VALUE_IN_FILE_NAME"]
    assert set(in_scope()) == {"a.csv", "b.csv"}
    assert [w.code for w in res.warnings] == ["EFFECTS_SKIPPED"]


def test_a_part_whose_first_file_may_not_be_written_writes_none(s):
    res = get(s, "a-pw123.csv", "b.csv", binds={"x": "pw123"})
    assert [e.code for e in res.errors] == ["VALUE_IN_FILE_NAME"] and in_scope() == {}
    assert writes(s, res.run_id) == []


@pytest.mark.parametrize(("part", "there"), [(3, 6), (100, 7), (1, 4)])
def test_ctrl_c_waits_for_the_end_of_a_part_and_says_how_many_files_are_there(
    s, monkeypatch, capsys, part, there
):
    """The press comes as the fifth file is moved. History then says of each file whether it is
    there, as when they are written one by one."""
    monkeypatch.setattr(apply, "PART", part)

    def press(_: str, name: str) -> None:
        if name == "4.csv":
            signal.raise_signal(signal.SIGINT)

    with monkeypatch.context() as moves:
        on_each_move(moves, press)
        with pytest.raises(KeyboardInterrupt) as stop:
            get(s, *NAMES)
    assert set(in_scope()) == set(NAMES[:there])
    assert committed(stop.value) == {"files": there}
    run_id = cancelled_run(stop.value)
    said = f"{there} files were written before Ctrl-C was answered. Which: toft runs show {run_id}"
    assert said in capsys.readouterr().err
    kept = list(runs_of(s, run_id))
    assert kept[0]["status"] == "cancelled"
    if part > 1:
        parts = [r for r in kept if r["operation"] == "storage.write_staged"]
        assert [r["status"] for r in parts] == ["success"] * len(parts)
        assert [name for r in parts for name in r["params"]["paths"]] == NAMES[:there]


def test_ctrl_c_before_any_file_says_nothing_of_files(s, monkeypatch, capsys):
    monkeypatch.setattr(InlineExecutor, "send", lambda *_: signal.raise_signal(signal.SIGINT))
    with pytest.raises(KeyboardInterrupt):
        get(s, *NAMES)
    assert in_scope() == {} and "written before" not in capsys.readouterr().err


def test_history_says_where_each_file_of_a_part_went_and_whence(s):
    res = ok(get(s, "a.csv", "b.csv", to_dir="in"))
    (run,) = [r for r in runs_of(s, res.run_id) if r["operation"] == "storage.write_staged"]
    assert run["params"]["paths"] == ["in/a.csv", "in/b.csv"]
    assert run["params"]["source_names"] == ["a.csv", "b.csv"]
    assert run["result"]["report"] == {"written_count": 2, "skipped_count": 0, "bytes": 10}
