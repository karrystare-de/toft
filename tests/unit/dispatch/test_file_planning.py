"""The planner's file helpers (`resolve_source`, `stage`, `download_targets`,
`fetch_targets`), planned directly and run through the whole ticket path: a test plugin, `dl`,
downloads files through a folder grant and reads one from outside toft. Storage is toft's
own."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import sys
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from toft.contracts import ErrorCategory, Status
from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import OutsidePath
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import (
    Dispatcher,
    Handler,
    HandlerContext,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Plan,
    Planner,
    Request,
)
from toft.dispatch import files as files_module
from toft.dispatch import planner as planner_module
from toft.dispatch.files import (
    FileSource,
    FileTarget,
    planned_name,
    planned_path,
    staged_file,
    staged_name,
)
from toft.modules import MANAGING
from toft.session import Session, TenantCommands
from toft.testing import inline_session, without_runtimes

FOLDERS: list[str] = []  # what each download_targets returned
STAGED: list[str] = []  # what each stage returned
PLANS: list[Plan] = []  # each plan as its hook left it
ANSWERS: list[Any] = []  # what each resolve_source returned
# a time just before midnight, east of UTC: its date is not the runtime's, nor UTC's
EVE = datetime(2026, 12, 7, 23, 59, 59, tzinfo=timezone(timedelta(hours=7)))


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    for kept in (FOLDERS, STAGED, PLANS, ANSWERS):
        kept.clear()
    monkeypatch.setattr(planner_module, "_local_now", lambda: EVE)


# -- the test plugin, `dl` --------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class GetParams(FileTarget):
    names: tuple[str, ...] = field(default=("a.csv",), metadata={"help": "The source's files."})
    level: Classification = field(
        default=Classification.INTERNAL, metadata={"help": "The source's level."}
    )
    allow_classification: Classification | None = field(
        default=None, metadata={"help": "Let the target take data up to this level."}
    )
    twist: dict[str, Any] = field(
        default_factory=dict, metadata={"help": "What each write changes, to widen its grant."}
    )
    known: bool = field(
        default=False, metadata={"help": "Name the files to the plan (its `sources`)."}
    )


class Get(Handler):
    """Download the source's files into the target, one write each through a folder grant."""

    name = "dl.get"
    module = "dl"
    params_cls = GetParams
    safety_tier = "S1"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: GetParams, planner: Planner) -> None:
        sources = params.names if params.known else ()
        FOLDERS.append(
            planner.download_targets(params, classification=params.level, sources=sources)
        )
        PLANS.append(planner.finish())

    def on_handle(self, request: Request) -> Outcome:
        p: GetParams = request.params
        if p.dry_run:
            return Outcome(report={"would": [planned_path(p, request, n) for n in p.names]})
        for index, name in enumerate(p.names):  # each staged under a name of its own
            staged = self.context.tenant.temp / f"{index}_{planned_name(p, request, name)}"
            staged.write_bytes(f"rows of {name}".encode())
            self.context.dispatch(
                "storage.write_file",
                **{
                    "scope": p.to_scope,
                    "path": planned_path(p, request, name),
                    "staged": str(staged),
                    "if_exists": p.if_exists,
                    "classification": p.level,
                    "allow_classification": p.allow_classification,
                    "source_name": name,  # where it came from, for the call's files rows
                    **p.twist,
                },
            )
        return Outcome(report={"downloaded": len(p.names)})


@dataclass(frozen=True, kw_only=True)
class ReadParams(FileSource):
    dry_run: bool = field(default=False, metadata={"help": "Plan it, read nothing."})


class Read(Handler):
    """Read one file: from a scope (resolved while planning), or from outside (staged)."""

    name = "dl.read"
    module = "dl"
    params_cls = ReadParams
    safety_tier = "S0"
    runs_in = "runtime"

    @classmethod
    def plan(cls, params: ReadParams, planner: Planner) -> None:
        ANSWERS.append(planner.resolve_source(params))
        if params.outside is not None:
            STAGED.append(planner.stage(params.outside))
        PLANS.append(planner.finish())

    def on_handle(self, request: Request) -> Outcome:
        p: ReadParams = request.params
        if p.outside is None:
            where = self.context.dispatch(
                "storage.path", scope=p.scope, relative=f"{p.dir}/{p.name}"
            )
            return Outcome(report={"relative": where.report["relative"]})
        staged = staged_file(request, p.outside)  # found from its own params: no raw path
        text = staged.read_text(encoding="utf-8") if staged.is_file() else None
        return Outcome(report={"text": text, "staged": staged.relative})


DL = ModuleSpec("dl", ModuleConfig, (Get, Read))


# -- a direct planner: the executor's context, as an executor plans with it ------------------


class Lend(Handler):
    """Give back this module's own context: the one an executor plans with."""

    name = "exec.lend"
    module = "exec"
    params_cls = Params
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(value=self.context)


EXEC = ModuleSpec("exec", ModuleConfig, (Lend,), executor=lambda context: None)


class Lends(Lend):
    """The same, from a module that provides no executor."""

    name = "lender.lend"
    module = "lender"


LENDER = ModuleSpec("lender", ModuleConfig, (Lends,))


@pytest.fixture
def d() -> Iterator[Dispatcher]:
    TenantCommands().dispatch("tenant.create", name="acme").raise_for_error()
    dispatcher = Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore())
    for spec in (*without_runtimes(MANAGING), EXEC, DL):  # EXEC stands in for its executor
        dispatcher.register(spec)
    dispatcher.dispatch("storage.create", scope="pub").raise_for_error()
    yield dispatcher
    dispatcher.close()


def executor_context(d: Dispatcher) -> HandlerContext:
    return d.dispatch("exec.lend").value


def temp_scope(d: Dispatcher) -> str:
    """A temp scope made for the executor's module, as each runtime call gets one: its folder."""
    made = executor_context(d).dispatch("storage.temp_create", purpose="t", session=d.session_id)
    return made.report["path"]


def planner(d: Dispatcher, **kw: Any) -> Planner:
    kw.setdefault("temp_scope", temp_scope(d))
    return d.planner_for(executor_context(d), "dl", run_id="R1", **kw)


def refused(call) -> HandlerError:
    with pytest.raises(HandlerError) as raised:
        call()
    assert raised.value.hint, f"{raised.value.code} has no hint"
    return raised.value


@pytest.fixture
def outside(tmp_path) -> Path:
    """A file outside TOFT_HOME."""
    (tmp_path / "drop").mkdir()
    path = tmp_path / "drop" / "in.csv"
    path.write_bytes(b"id\n1\n")
    return path


def bound(path: Path | str) -> OutsidePath:
    """An outside path as the Dispatcher binds `outside` for tenant acme."""
    return OutsidePath(path).bound(toft_home(), "acme", "outside")


# -- download_targets ------------------------------------------------------------------------


def test_download_targets_grants_one_write_per_file_under_the_filled_folder(d):
    params = GetParams(to_scope="pub", to_dir="in/{date}/{run_id}", if_exists="overwrite")
    plan = planner(d).plan(Get, params)
    assert FOLDERS == ["in/2026-12-07/R1"]  # the plan's date, though it is already the 8th in UTC
    (grant,) = plan.deferred
    assert grant.path_under == "in/2026-12-07/R1" and grant.call.operation == "storage.write_file"
    assert grant.call.module == "dl"
    expected = {"scope": "pub", "if_exists": "overwrite", "classification": "internal"}
    assert expected.items() <= grant.call.params.items()
    assert grant.call.params["allow_classification"] is None
    assert [a.call.operation for a in plan.answers] == ["storage.show", "storage.path"]


def _write_there(d: Dispatcher, path: str) -> None:
    file = toft_home() / "tenants" / "acme" / "files" / "pub" / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text("there", encoding="utf-8")


def test_files_named_to_the_plan_that_are_there_are_file_exists_listing_each(d):
    _write_there(d, "in/a.csv")
    _write_there(d, "in/c.csv")
    params = GetParams(to_scope="pub", to_dir="in", names=("a.csv", "b.csv", "c.csv"), known=True)
    e = refused(lambda: planner(d).plan(Get, params))
    assert (e.code, e.category) == ("FILE_EXISTS", ErrorCategory.CONFLICT)
    assert "2 file(s)" in e.message and "in/a.csv, in/c.csv" in e.message
    assert "--if-exists overwrite" in e.hint
    for if_exists in ("overwrite", "skip"):  # each says what to do with them
        planner(d).plan(Get, dataclasses.replace(params, if_exists=if_exists))
    planner(d).plan(Get, dataclasses.replace(params, known=False))  # storage checks each


@pytest.mark.parametrize(
    ("names", "to_name", "folds"),
    [
        (("a.csv", "d/a.csv"), None, False),  # one name once made safe: its last segment
        (("a.csv", "b.csv"), "{run_id}.csv", False),  # a to_name with no source in it
        (("a.csv", "A.CSV"), None, True),  # one file where names fold case
    ],
)
def test_files_named_to_the_plan_that_share_a_name_are_invalid_params(
    d, monkeypatch, names, to_name, folds
):
    monkeypatch.setattr(files_module, "NAMES_FOLD_CASE", folds)
    params = GetParams(to_scope="pub", names=names, to_name=to_name, known=True)
    e = refused(lambda: planner(d).plan(Get, params))
    assert e.code == "INVALID_PARAMS" and "files 1 and 2" in e.message
    assert "to_name" in e.hint


def test_files_that_differ_in_case_are_two_where_names_keep_case(d, monkeypatch):
    monkeypatch.setattr(files_module, "NAMES_FOLD_CASE", False)
    planner(d).plan(Get, GetParams(to_scope="pub", names=("a.csv", "A.csv"), known=True))


def test_the_grant_carries_the_sources_level_and_the_calls_allowance(d):
    params = GetParams(to_scope="pub", level="confidential", allow_classification="restricted")
    (grant,) = planner(d).plan(Get, params).deferred
    assert grant.call.params["classification"] == "confidential"
    assert grant.call.params["allow_classification"] == "restricted"


def test_a_target_scope_that_does_not_exist_is_scope_not_found_naming_storage_create(d):
    e = refused(lambda: planner(d).plan(Get, GetParams(to_scope="nope")))
    assert e.code == "SCOPE_NOT_FOUND" and "toft storage create nope" in e.hint


@pytest.mark.parametrize("to_dir", ["..", "in/../..", "a\\..", "C:/x", "/abs", "in/{date}/../.."])
def test_a_to_dir_no_grant_can_match_is_invalid_params(d, to_dir):
    e = refused(lambda: planner(d).plan(Get, GetParams(to_scope="pub", to_dir=to_dir)))
    assert e.code == "INVALID_PARAMS" and "to_dir" in e.message


@pytest.mark.parametrize("to_dir", ["con/x", "in/a:b", "in/x."])
def test_a_to_dir_safe_name_would_change_is_invalid_name(d, to_dir):
    e = refused(lambda: planner(d).plan(Get, GetParams(to_scope="pub", to_dir=to_dir)))
    assert e.code == "INVALID_NAME" and "to_dir" in e.message


NFD_LONG = unicodedata.normalize("NFD", "\u00e9" * 100)  # 300 bytes, 200 once composed


@pytest.mark.parametrize("folder", [NFD_LONG, "a\\b", "..", "con/x", "ab:c", "./x//y/"])
def test_a_folder_grant_and_a_to_dir_follow_one_folder_rule(d, folder):
    """`defer(path_under=)` and `download_targets` read a folder by the one rule: storage's."""

    def code(call) -> str | None:
        try:
            call()
        except HandlerError as exc:
            return exc.code
        return None

    grant = code(lambda: planner(d).defer("storage.write_file", scope="pub", path="x",
                                         path_under=folder))  # fmt: skip
    target = code(lambda: planner(d).plan(Get, GetParams(to_scope="pub", to_dir=folder)))
    assert grant == target


@pytest.mark.parametrize(
    ("to_name", "code"),
    [("sub/a.csv", "INVALID_PARAMS"), ("a:b.csv", "INVALID_NAME"), ("CON.csv", "INVALID_NAME"),
     ("", "INVALID_NAME"), ("a.csv.", "INVALID_NAME")],
)  # fmt: skip
def test_a_callers_to_name_that_is_not_a_plain_name_is_refused_while_planning(d, to_name, code):
    """Refused with a hint before any job runs, never written under another name."""
    params = GetParams(to_scope="pub", to_dir="in", to_name=to_name)
    e = refused(lambda: planner(d).plan(Get, params))
    assert e.code == code and "to_name" in e.message
    assert FOLDERS == []  # the plan stopped before it granted anything


def test_an_unknown_placeholder_in_to_dir_or_to_name_is_refused_while_planning(d):
    e = refused(lambda: planner(d).plan(Get, GetParams(to_scope="pub", to_dir="in/{when}")))
    assert e.code == "INVALID_PARAMS" and "{date}" in e.hint
    e = refused(lambda: planner(d).plan(Get, GetParams(to_scope="pub", to_name="{stme}.csv")))
    assert e.code == "INVALID_PARAMS" and "{stem}" in e.hint


@pytest.mark.parametrize("how", ["params", "planner", "explain"])
def test_a_dry_run_or_explain_defers_nothing(d, how):
    params = GetParams(to_scope="pub", to_dir="in", dry_run=how == "params")
    kw = {"dry_run": how == "planner", "explain": how == "explain"}
    plan = planner(d, **kw).plan(Get, params)
    assert plan.deferred == () and FOLDERS == ["in"]


# -- stage -----------------------------------------------------------------------------------


def test_stage_copies_the_outside_file_into_the_calls_temp_scope_now(d, outside):
    temp = temp_scope(d)
    plan = planner(d, temp_scope=temp).plan(Read, ReadParams(outside=bound(outside)))
    assert STAGED == ["in.csv"] and ANSWERS == [None]
    assert (Path(temp) / "in.csv").read_text(encoding="utf-8") == "id\n1\n"
    assert plan.deferred == ()  # the copy is done: nothing is left to grant


@pytest.mark.parametrize("how", ["dry_run", "explain"])
def test_stage_copies_nothing_in_a_dry_run_or_explain(d, outside, how):
    temp = temp_scope(d)
    planner(d, temp_scope=temp, **{how: True}).plan(Read, ReadParams(outside=bound(outside)))
    assert STAGED == ["in.csv"] and os.listdir(temp) == []


def test_stage_refuses_a_folder_and_a_missing_file_even_in_a_dry_run(d, outside, tmp_path):
    for dry_run in (False, True):
        e = refused(lambda dry=dry_run: planner(d, dry_run=dry).stage(bound(outside.parent)))
        assert e.code == "OUTSIDE_NOT_A_FILE" and "copy-in" in e.hint
        e = refused(lambda dry=dry_run: planner(d, dry_run=dry).stage(bound(tmp_path / "gone.csv")))
        assert (e.code, e.category) == ("FILE_NOT_FOUND", ErrorCategory.NOT_FOUND)


def test_explain_binds_an_outside_path_as_a_call_does(d, outside, tmp_path):
    """Explain plans the call a top-level call would get: its outside path bound first, so
    one in another tenant is OTHER_TENANT_PATH there too, a folder OUTSIDE_NOT_A_FILE, and a
    file is planned without being copied."""
    from toft.dispatch.calls import explain_plan

    STAGED.clear()
    other = toft_home() / "tenants" / "other" / "a.csv"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"id\n1\n")
    context = executor_context(d)
    e = refused(lambda: explain_plan(context, "dl.read", {"outside": str(other)}))
    assert e.code == "OTHER_TENANT_PATH"
    e = refused(lambda: explain_plan(context, "dl.read", {"outside": str(outside.parent)}))
    assert e.code == "OUTSIDE_NOT_A_FILE"
    explain_plan(context, "dl.read", {"outside": str(outside)})
    assert STAGED == ["in.csv"]


def test_a_missing_outside_file_named_like_scope_path_says_how_to_read_a_scopes_file(d):
    e = refused(lambda: planner(d).stage(bound("raw:2026/a.csv")))
    assert e.code == "FILE_NOT_FOUND" and "SCOPE DIR/NAME" in e.hint


def test_an_outside_file_named_like_scope_path_is_staged_under_a_safe_name(
    d, tmp_path, monkeypatch
):
    if os.name == "nt":
        pytest.skip("Windows has no file named raw:a.csv: the colon opens a stream")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "raw:a.csv").write_text("outside", encoding="utf-8")
    temp = temp_scope(d)
    # never read in scope `raw`, and kept under a name storage takes on every system
    assert planner(d, temp_scope=temp).stage(bound("raw:a.csv")) == "raw_a.csv"
    assert (Path(temp) / "raw_a.csv").read_text(encoding="utf-8") == "outside"


def test_a_dry_run_names_the_file_as_it_would_be_staged(d, tmp_path):
    if os.name == "nt":
        pytest.skip("Windows has no file named a:b.csv: the colon opens a stream")
    (tmp_path / "a:b.csv").write_text("x", encoding="utf-8")
    temp = temp_scope(d)
    assert planner(d, temp_scope=temp, dry_run=True).stage(bound(tmp_path / "a:b.csv")) == "a_b.csv"
    assert os.listdir(temp) == []


def test_stage_without_a_temp_scope_is_stage_without_temp(d, outside):
    e = refused(lambda: planner(d, temp_scope=None).stage(bound(outside)))
    assert (e.code, e.category) == ("STAGE_WITHOUT_TEMP", ErrorCategory.INVALID_INPUT)


def test_stage_names_the_file_as_staged_name_does(d, outside):
    assert planner(d).stage(bound(outside)) == staged_name(bound(outside)) == "in.csv"


@pytest.mark.parametrize("change", ["rewritten", "replaced", "grown"])
def test_a_file_that_changes_while_it_is_staged_is_source_changed(d, outside, monkeypatch, change):
    """Its identity, size and change time are compared before and after the copy: a torn
    copy is never read."""
    real = Dispatcher.dispatch_child

    def meanwhile(self, context, operation, value=None, **params):
        done = real(self, context, operation, value, **params)
        if operation == "storage.copy_in":
            if change == "replaced":
                outside.unlink()
            text = "id\n1\n2\n" if change == "grown" else "id\n9\n"
            outside.write_text(text, encoding="utf-8")
            later = outside.stat().st_mtime_ns + 5_000_000_000
            os.utime(outside, ns=(later, later))
        return done

    monkeypatch.setattr(Dispatcher, "dispatch_child", meanwhile)
    e = refused(lambda: planner(d).stage(bound(outside)))
    assert (e.code, e.category) == ("SOURCE_CHANGED", ErrorCategory.CONFLICT)
    assert str(outside) not in f"{e.message} {e.hint}"


def test_a_file_saved_twice_within_a_step_of_its_disk_s_clock_is_source_changed(
    d, outside, monkeypatch, coarse_disk
):
    """Its size and its time are as they were, on a disk that keeps times in whole seconds."""
    coarse_disk.save(outside, b"id\n1\n")
    real = Dispatcher.dispatch_child

    def meanwhile(self, context, operation, value=None, **params):
        if operation == "storage.copy_in":
            coarse_disk.save(outside, b"id\n2\n")
        return real(self, context, operation, value, **params)

    monkeypatch.setattr(Dispatcher, "dispatch_child", meanwhile)
    assert refused(lambda: planner(d).stage(bound(outside))).code == "SOURCE_CHANGED"


@pytest.mark.parametrize("change", ["another file", "cut and put back"])
def test_a_change_that_its_size_and_time_hide_is_source_changed(
    d, outside, tmp_path, monkeypatch, change
):
    """As a program does that swaps a file for one with the same time, or puts the time back: the
    file's identity tells the one, and the size of the copy the other."""
    was = outside.stat()
    text, times = outside.read_bytes(), (was.st_atime_ns, was.st_mtime_ns)
    real = Dispatcher.dispatch_child

    def meanwhile(self, context, operation, value=None, **params):
        if operation != "storage.copy_in":
            return real(self, context, operation, value, **params)
        if change == "another file":
            other = tmp_path / "other"
            other.write_bytes(text[::-1])
            os.replace(other, outside)
        else:
            outside.write_bytes(text[:2])
        done = real(self, context, operation, value, **params)
        if change == "cut and put back":
            outside.write_bytes(text)
        os.utime(outside, ns=times)
        assert (outside.stat().st_size, outside.stat().st_mtime_ns) == (len(text), was.st_mtime_ns)
        return done

    monkeypatch.setattr(Dispatcher, "dispatch_child", meanwhile)
    assert refused(lambda: planner(d).stage(bound(outside))).code == "SOURCE_CHANGED"


def test_files_that_were_saved_a_moment_ago_are_waited_for_once(d, tmp_path, coarse_disk):
    plan = planner(d)
    files = [tmp_path / f"{n}.csv" for n in range(5)]
    for file in files:
        coarse_disk.save(file, b"id\n1\n")
    assert [plan.stage(bound(file)) for file in files] == [file.name for file in files]
    assert coarse_disk.waited == [1.5]


def test_stage_with_no_executor_is_no_executor(outside):
    TenantCommands().dispatch("tenant.create", name="acme").raise_for_error()
    bare = Dispatcher(TenantContext.at(toft_home(), "acme"), {}, NullRunStore())
    for spec in (*without_runtimes(MANAGING), LENDER, DL):  # no module provides an executor
        bare.register(spec)
    context = bare.dispatch("lender.lend").value
    lone = Planner(context, contexts=lambda module: context, run_id="R1", temp_scope="t1")
    e = refused(lambda: lone.stage(bound(outside)))
    assert (e.code, e.category) == ("NO_EXECUTOR", ErrorCategory.UNSUPPORTED)
    # the Dispatcher's own refusal, with its hint: no extra that does not exist
    assert "toft.init()" in e.hint and "uv sync" not in e.hint
    bare.close()


# -- fetch_targets ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ToLake:
    to: str | None
    mode: str = "append"
    keys: tuple[str, ...] = ()
    allow_classification: Classification | None = None


def test_fetch_targets_plans_a_dataset_write_child_with_the_rows_level(d, lake_module):
    d.register(lake_module)
    planned = planner(d)
    target = ToLake("sales.orders", "merge", ("id",), Classification.RESTRICTED)
    planned.fetch_targets(target, classification=Classification.CONFIDENTIAL)
    (child,) = planned.finish().children
    assert (child.module, child.operation) == ("dl", "dataset.write")
    assert json.loads(json.dumps(dict(child.params))) == {  # as the ticket carries it
        "table": "sales.orders",
        "mode": "merge",
        "keys": ["id"],
        "allow_classification": "restricted",
        "classification": "confidential",
        "level_from": None,
    }


def test_fetch_targets_without_to_plans_nothing_and_with_no_dataset_is_needs_dataset(d):
    planned = planner(d)
    planned.fetch_targets(ToLake(None))
    assert planned.finish().children == ()
    e = refused(lambda: planned.fetch_targets(ToLake("sales.orders")))
    assert (e.code, e.category) == ("NEEDS_DATASET", ErrorCategory.UNSUPPORTED)


# -- resolve_source --------------------------------------------------------------------------


def test_a_scopes_file_is_resolved_through_storage_while_planning(d):
    plan = planner(d).plan(Read, ReadParams(scope="pub", dir="2026/12", name="orders.csv"))
    (answer,) = plan.answers
    assert answer.call.operation == "storage.path"
    assert answer.call.params["relative"] == "2026/12/orders.csv"
    assert ANSWERS[0]["relative"] == "2026/12/orders.csv" and ANSWERS[0]["scope"] == "pub"
    assert STAGED == []


def test_a_file_in_the_scopes_own_folder_is_resolved_by_its_name(d):
    planner(d).plan(Read, ReadParams(scope="pub", name="orders.csv"))
    assert ANSWERS[0]["relative"] == "orders.csv"
    planner(d).plan(Read, ReadParams(scope="pub", name="orders_*.csv"))
    assert ANSWERS[1]["relative"] == ""  # a pattern: the scope's own folder


def test_a_pattern_is_resolved_as_its_folder(d):
    planner(d).plan(Read, ReadParams(scope="pub", dir="2026", name="orders_*.csv"))
    assert ANSWERS[0]["relative"] == "2026"


def test_a_file_in_a_scope_that_does_not_exist_is_refused_while_planning(d):
    e = refused(lambda: planner(d).plan(Read, ReadParams(scope="nope", name="a.csv")))
    assert e.code == "SCOPE_NOT_FOUND"


def test_a_source_that_names_no_file_is_refused_while_planning(d):
    e = refused(lambda: planner(d).plan(Read, ReadParams(scope="pub")))
    assert e.code == "INVALID_PARAMS"


def test_a_scope_folder_linked_into_another_tenant_is_refused_while_planning(d, link, link_kind):
    TenantCommands().dispatch("tenant.create", name="beta").raise_for_error()
    theirs = toft_home() / "tenants" / "beta" / "files"
    (theirs / "x.csv").write_text("beta's", encoding="utf-8")
    link(toft_home() / "tenants" / "acme" / "files" / "pub" / "door", theirs, link_kind)
    e = refused(lambda: planner(d).plan(Read, ReadParams(scope="pub", dir="door", name="x.csv")))
    assert e.code == "PATH_OUTSIDE_SCOPE" and PLANS == []


def test_a_hard_linked_scope_file_is_refused_while_planning(d):
    """A file in a scope with another name in another tenant's folder: refused before any
    runtime starts, as reading it would be."""
    TenantCommands().dispatch("tenant.create", name="beta").raise_for_error()
    theirs = toft_home() / "tenants" / "beta" / "files" / "x.csv"
    theirs.write_text("beta's", encoding="utf-8")
    os.link(theirs, toft_home() / "tenants" / "acme" / "files" / "pub" / "x.csv")
    e = refused(lambda: planner(d).plan(Read, ReadParams(scope="pub", name="x.csv")))
    assert (e.code, e.category) == ("HARD_LINKED_FILE", ErrorCategory.PERMISSION)
    assert PLANS == []


@pytest.mark.parametrize("dry_run", [False, True])
def test_a_to_dir_already_linked_into_another_tenant_is_refused_while_planning(
    d, link, link_kind, dry_run
):
    TenantCommands().dispatch("tenant.create", name="beta").raise_for_error()
    theirs = toft_home() / "tenants" / "beta" / "files"
    link(toft_home() / "tenants" / "acme" / "files" / "pub" / "door", theirs, link_kind)
    params = GetParams(to_scope="pub", to_dir="door/{date}", dry_run=dry_run)
    e = refused(lambda: planner(d).plan(Get, params))
    assert e.code == "PATH_OUTSIDE_SCOPE" and FOLDERS == [] and PLANS == []


@pytest.mark.parametrize("name", ["../x.csv", "a/../../x.csv"])
def test_a_dir_that_leaves_the_scope_is_refused_by_storage_while_planning(d, name):
    folder, _, leaf = name.rpartition("/")
    e = refused(lambda: planner(d).plan(Read, ReadParams(scope="pub", dir=folder, name=leaf)))
    assert e.code == "PATH_OUTSIDE_SCOPE"


# -- through the whole ticket path ------------------------------------------------------------


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=(DL,)) as session:
        session.dispatch("storage.create", scope="pub").raise_for_error()
        yield session


def pub() -> Path:
    return toft_home() / "tenants" / "t" / "files" / "pub"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_a_download_writes_each_file_under_the_planned_folder_and_lists_them(s):
    res = s.dispatch("dl.get", to_scope="pub", to_dir="in/{date}", names=["a.csv", "b:c.csv"])
    assert res.status is Status.SUCCESS, res.errors
    assert res.report["files"] == [
        {
            "source": "a.csv",
            "to_scope": "pub",
            "to_dir": "in/2026-12-07",
            "to_name": "a.csv",
            "size": len("rows of a.csv"),
            "sha256": sha("rows of a.csv"),
            "action": "written",
        },
        {
            "source": "b:c.csv",  # where it came from; staged and written under its safe name
            "to_scope": "pub",
            "to_dir": "in/2026-12-07",
            "to_name": "b_c.csv",
            "size": len("rows of b:c.csv"),
            "sha256": sha("rows of b:c.csv"),
            "action": "written",
        },
    ]
    assert (pub() / "in/2026-12-07/b_c.csv").read_text(encoding="utf-8") == "rows of b:c.csv"


def test_a_folder_planned_just_before_midnight_is_the_one_written_after_it(s, monkeypatch):
    # main planned at EVE; the runtime's own clock has long passed midnight
    res = s.dispatch("dl.get", to_scope="pub", to_dir="{date}", to_name="{stem}_{date}{ext}")
    assert res.status is Status.SUCCESS, res.errors
    (row,) = res.report["files"]
    assert (row["to_dir"], row["to_name"]) == ("2026-12-07", "a_2026-12-07.csv")


def test_if_exists_is_storages_rule_for_every_file(s):
    first = s.dispatch("dl.get", to_scope="pub", to_dir="in")
    assert first.status is Status.SUCCESS, first.errors
    again = s.dispatch("dl.get", to_scope="pub", to_dir="in")
    assert again.status is Status.PARTIAL and again.errors[0].code == "FILE_EXISTS"
    assert "files" not in again.report  # nothing was written
    skipped = s.dispatch("dl.get", to_scope="pub", to_dir="in", if_exists="skip")
    assert [r["action"] for r in skipped.report["files"]] == ["skipped"]
    over = s.dispatch("dl.get", to_scope="pub", to_dir="in", if_exists="overwrite")
    assert [r["action"] for r in over.report["files"]] == ["overwritten"]


def test_storages_gate_rules_on_the_planned_level_in_main(s):
    res = s.dispatch("dl.get", to_scope="pub", to_dir="in", level="confidential")
    assert res.errors[0].code == "CLASSIFICATION_BLOCKED"
    assert not (pub() / "in/a.csv").exists()
    allowed = s.dispatch(
        "dl.get",
        to_scope="pub",
        to_dir="in",
        level="confidential",
        allow_classification="confidential",
    )
    assert allowed.status is Status.SUCCESS, allowed.errors
    assert allowed.report["files"][0]["action"] == "written"


@pytest.mark.parametrize(
    "twist",
    [
        {"path": "elsewhere/a.csv"},  # outside the folder
        {"path": "in"},  # the folder itself
        {"path": "in/../a.csv"},
        {"scope": "other"},
        {"if_exists": "overwrite"},
        {"classification": "public"},  # a lower level than planned
        {"allow_classification": "restricted"},
        {"dry_run": True},
    ],
)
def test_a_write_can_never_widen_its_folder_grant(s, twist):
    s.dispatch("storage.create", scope="other").raise_for_error()
    res = s.dispatch("dl.get", to_scope="pub", to_dir="in", twist=twist)
    assert res.status is Status.FAILED and res.errors[0].code == "NOT_GRANTED", res.errors
    assert not (pub() / "elsewhere").exists() and not (pub() / "in").exists()


@pytest.mark.parametrize(
    ("names", "to_name"), [(["a.csv", "b.csv"], "out.csv"), (["out.csv", "out.csv"], None)]
)
def test_two_files_of_one_call_with_one_name_fail_by_default(s, names, to_name):
    res = s.dispatch("dl.get", to_scope="pub", to_dir="in", names=names, to_name=to_name)
    assert res.status is Status.FAILED
    (error,) = res.errors
    assert (error.code, error.category) == ("FILE_EXISTS", ErrorCategory.CONFLICT)
    assert "this call" in error.message and "to_name=" in error.hint
    assert "overwrite" in error.hint and "skip" in error.hint
    assert (pub() / "in/out.csv").read_text(encoding="utf-8") == f"rows of {names[0]}"


@pytest.mark.parametrize(("rule", "kept"), [("overwrite", "b.csv"), ("skip", "a.csv")])
def test_two_files_of_one_call_with_one_name_follow_if_exists(s, rule, kept):
    """overwrite: the later file wins; skip: the first is kept."""
    res = s.dispatch(
        "dl.get", to_scope="pub", to_dir="in", to_name="out.csv", names=["a.csv", "b.csv"],
        if_exists=rule,
    )  # fmt: skip
    assert res.errors == (), res.errors
    second = "overwritten" if rule == "overwrite" else "skipped"
    actions = [(r["source"], r["action"]) for r in res.report["files"]]
    assert actions == [("a.csv", "written"), ("b.csv", second)]
    assert (pub() / "in/out.csv").read_text(encoding="utf-8") == f"rows of {kept}"


@pytest.mark.skipif(sys.platform == "linux", reason="Linux keeps Report.csv and report.csv apart")
@pytest.mark.parametrize("rule", ["fail", "overwrite", "skip"])
def test_names_that_differ_only_in_case_are_one_file_handled_by_if_exists(s, rule):
    res = s.dispatch(
        "dl.get", to_scope="pub", to_dir="in", names=["Report.csv", "report.csv"], if_exists=rule
    )
    if rule == "fail":
        assert [e.code for e in res.errors] == ["FILE_EXISTS"]
        return
    assert res.errors == (), res.errors
    (only,) = os.listdir(pub() / "in")
    kept = "report.csv" if rule == "overwrite" else "Report.csv"
    assert (pub() / "in" / only).read_text(encoding="utf-8") == f"rows of {kept}"


def test_a_dry_run_download_writes_nothing(s):
    res = s.dispatch("dl.get", to_scope="pub", to_dir="in/{date}", dry_run=True)
    assert res.status is Status.SUCCESS, res.errors
    assert res.report["would"] == ["in/2026-12-07/a.csv"] and "files" not in res.report
    assert not (pub() / "in").exists()


def test_a_later_call_gets_no_write_from_an_earlier_calls_grant(s):
    first = s.dispatch("dl.get", to_scope="pub", to_dir="in/{run_id}")
    assert first.status is Status.SUCCESS
    earlier = first.report["files"][0]["to_dir"]
    res = s.dispatch(
        "dl.get", to_scope="pub", to_dir="in/{run_id}", twist={"path": f"{earlier}/b.csv"}
    )
    assert res.errors[0].code == "NOT_GRANTED"
    assert sorted(os.listdir(pub() / earlier)) == ["a.csv"]


def test_an_outside_file_is_staged_and_read_in_the_runtime(s, outside):
    res = s.dispatch("dl.read", outside=str(outside))
    assert res.status is Status.SUCCESS, res.errors
    assert res.report["text"] == "id\n1\n"


def test_the_job_finds_a_file_staged_under_a_safe_name_from_its_own_params(s, outside):
    """`in.csv:hidden` (a stream of in.csv on Windows, a plain name elsewhere) is staged as
    `in.csv_hidden`; the job finds it with `staged_file`, never a path of its own."""
    hidden = Path(f"{outside}:hidden")
    with open(hidden, "w", encoding="utf-8") as f:
        f.write("hidden rows")
    res = s.dispatch("dl.read", outside=str(hidden))
    assert res.status is Status.SUCCESS, res.errors
    assert res.report == {"text": "hidden rows", "staged": "in.csv_hidden"}


def test_an_outside_file_is_never_staged_in_a_dry_run(s, outside):
    res = s.dispatch("dl.read", outside=str(outside), dry_run=True)
    assert res.status is Status.SUCCESS and res.report["text"] is None


def test_a_scopes_file_is_read_by_its_scope_and_name(s):
    res = s.dispatch("dl.read", scope="pub", dir="2026", name="a.csv")
    assert res.status is Status.SUCCESS, res.errors
    assert res.report["relative"] == "2026/a.csv"


# -- what an outside path may not reach, refused before anything is staged -----------------


def staged_nothing(res) -> bool:
    return res.status is Status.FAILED and not STAGED and not PLANS


def test_an_outside_path_in_toft_home_is_refused_before_it_is_staged(s):
    secret = toft_home() / "tenants" / "t" / "files" / "pub" / "x.csv"
    secret.write_text("toft's", encoding="utf-8")
    res = s.dispatch("dl.read", outside=str(secret))
    assert res.errors[0].code == "INSIDE_TOFT_HOME" and staged_nothing(res)


def test_an_outside_path_in_another_tenant_is_refused_before_it_is_staged(s):
    TenantCommands().dispatch("tenant.create", name="beta").raise_for_error()
    theirs = toft_home() / "tenants" / "beta" / "files" / "x.csv"
    theirs.write_text("beta's", encoding="utf-8")
    res = s.dispatch("dl.read", outside=str(theirs))
    assert res.errors[0].code == "OTHER_TENANT_PATH" and staged_nothing(res)


def test_an_outside_path_through_a_link_into_toft_home_is_refused(s, tmp_path, link, link_kind):
    link(tmp_path / "door", toft_home() / "tenants" / "t" / "files", link_kind)
    (toft_home() / "tenants" / "t" / "files" / "x.csv").write_text("toft's", encoding="utf-8")
    res = s.dispatch("dl.read", outside=str(tmp_path / "door" / "x.csv"))
    assert res.errors[0].code == "INSIDE_TOFT_HOME" and staged_nothing(res)


def test_an_outside_hard_link_to_a_tenants_file_is_refused(s, tmp_path):
    theirs = toft_home() / "tenants" / "t" / "files" / "pub" / "x.csv"
    theirs.write_text("toft's", encoding="utf-8")
    try:
        os.link(theirs, tmp_path / "twin.csv")
    except OSError:
        pytest.skip("this volume makes no hard links")
    res = s.dispatch("dl.read", outside=str(tmp_path / "twin.csv"))
    assert res.errors[0].code == "HARD_LINKED_FILE" and staged_nothing(res)
