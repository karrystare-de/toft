"""`toft.dispatch.calls.TempScopes`: a runtime call's temp scope, held by the call and by the
value read from it, given back when the last holder lets go. A released value or batch only
queues its scope or file (a finalizer can run anywhere); `drain`, at a safe point, gives them
back. The context here stands in for storage's temp operations (`storage.temp_create`,
`storage.temp_discard`)."""

from __future__ import annotations

import gc
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest

from toft.contracts import ExecutionResult, Issue, Status
from toft.dispatch.calls import Temp, TempScopes
from toft.dispatch.handler import Outcome
from toft.dispatch.values import write_value


class Storage:
    """A context whose `dispatch` makes and discards temp scopes under `root`, as storage
    does; `kept` names scopes whose discard storage refuses (TEMP_NOT_REMOVED)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.dispatcher = SimpleNamespace(session_id="01SESSION")
        self.discarded: list[str] = []
        self.kept: set[str] = set()

    def dispatch(self, operation: str, *, check: bool = True, **params: Any) -> ExecutionResult:
        if operation == "storage.temp_create":
            scope = f"t{len(list(self.root.iterdir()))}"
            (self.root / scope).mkdir()
            return result(operation, {"scope": scope, "path": str(self.root / scope)})
        assert operation == "storage.temp_discard" and check is False
        if params["scope"] in self.kept:
            warning = Issue("TEMP_NOT_REMOVED", "a file is open", "The sweep tries again.")
            return result(operation, {}, warnings=(warning,))
        shutil.rmtree(self.root / params["scope"])
        self.discarded.append(params["scope"])
        return result(operation, {})


def result(operation: str, report: dict[str, Any], **more: Any) -> ExecutionResult:
    return ExecutionResult(
        run_id="01RUN", operation=operation, status=Status.SUCCESS, report=report, **more
    )


CALL = SimpleNamespace(request=SimpleNamespace(operation="echo.fetch_all", run_id="01RUN"))


@pytest.fixture
def storage(tmp_path) -> Storage:
    return Storage(tmp_path)


@pytest.fixture
def scopes(storage) -> TempScopes:
    return TempScopes(storage)  # type: ignore[arg-type]


def value_in(temp: Temp, rows: int = 3) -> str:
    """A value file the "runtime" wrote into the scope: its name."""
    return write_value(pa.table({"id": list(range(rows))}), temp.scoped(writable=True))


def test_a_call_holds_its_scope_and_gives_it_back_when_it_ends(scopes, storage):
    temp = scopes.make(CALL)  # type: ignore[arg-type]
    assert temp.path.is_dir() and scopes.holds(temp) == 1
    assert scopes.let_go(temp) is None
    assert storage.discarded == [temp.scope] and scopes.holds(temp) == 0


def test_a_value_holds_the_scope_until_it_is_released_and_drained(scopes, storage):
    temp = scopes.make(CALL)  # type: ignore[arg-type]
    report = {"rows": 3}
    got = scopes.value_of(Outcome(report=report), temp, value_in(temp))
    assert got.value.column("id").to_pylist() == [0, 1, 2] and got.report == report
    assert scopes.holds(temp) == 2
    assert scopes.let_go(temp) is None  # the call ended: the value still holds it
    assert storage.discarded == [] and scopes.holds(temp) == 1
    del got
    gc.collect()
    assert storage.discarded == [] and scopes.holds(temp) == 1  # released: only queued
    scopes.drain()  # a safe point
    assert storage.discarded == [temp.scope] and not temp.path.exists()


def test_a_value_released_on_another_thread_is_only_queued(scopes, storage):
    temp = scopes.make(CALL)  # type: ignore[arg-type]
    box = [scopes.value_of(Outcome(), temp, value_in(temp)).value]
    scopes.let_go(temp)
    elsewhere = threading.Thread(target=box.clear)
    elsewhere.start()
    elsewhere.join(10)
    gc.collect()
    assert storage.discarded == []
    scopes.drain()
    assert storage.discarded == [temp.scope]


def test_a_call_without_a_value_or_an_unreadable_one_holds_nothing_more(scopes, storage):
    temp = scopes.make(CALL)  # type: ignore[arg-type]
    plain = Outcome(report={"text": "hi"})
    assert scopes.value_of(plain, temp, None) is plain and scopes.holds(temp) == 1
    (temp.path / "value-bad.arrow").write_bytes(b"not arrow at all")
    applied = Outcome(report={"text": "hi"}, artifacts=("echo:kept",))
    failed = scopes.value_of(applied, temp, "value-bad.arrow")
    assert failed.status is Status.FAILED and failed.value is None
    assert [e.code for e in failed.errors] == ["VALUE_UNREADABLE"]
    assert failed.report == {"text": "hi"} and failed.artifacts == ("echo:kept",)  # kept
    outside = scopes.value_of(applied, temp, "../value-x.arrow")
    assert [e.code for e in outside.errors] == ["VALUE_NOT_IN_TEMP"]
    assert scopes.holds(temp) == 1  # a value it could not read holds nothing
    scopes.let_go(temp)
    assert storage.discarded == [temp.scope]


def test_a_batch_does_not_hold_the_scope_and_its_file_goes_once_released(scopes, storage):
    temp = scopes.make(CALL)  # type: ignore[arg-type]
    name = value_in(temp)
    batch = scopes.batch(temp, name)
    assert batch.num_rows == 3 and scopes.holds(temp) == 1 and scopes.batch(temp, None) is None
    del batch
    gc.collect()
    assert (temp.path / name).is_file()  # released: only queued
    scopes.drain()
    assert not (temp.path / name).exists() and temp.path.is_dir()  # the scope stays the call's
    scopes.let_go(temp)
    assert storage.discarded == [temp.scope]


def test_a_scope_storage_cannot_remove_is_a_warning(scopes, storage):
    temp = scopes.make(CALL)  # type: ignore[arg-type]
    storage.kept.add(temp.scope)
    problem = scopes.let_go(temp)
    assert problem is not None and problem.code == "TEMP_NOT_REMOVED" and problem.hint


def test_once_closed_the_sessions_sweep_takes_what_is_left(scopes, storage):
    temp = scopes.make(CALL)  # type: ignore[arg-type]
    value = scopes.value_of(Outcome(), temp, value_in(temp)).value
    scopes.let_go(temp)
    scopes.close()  # main's Dispatcher is closing
    del value
    gc.collect()
    scopes.drain()  # nothing was queued once closed
    assert storage.discarded == [] and temp.path.is_dir()
    other = scopes.make(CALL)  # type: ignore[arg-type]
    assert scopes.let_go(other) is None and storage.discarded == []  # left to the sweep
