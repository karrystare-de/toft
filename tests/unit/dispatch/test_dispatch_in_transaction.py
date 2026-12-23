"""An operation called while its caller holds a catalog's lock is refused: each operation writes
to catalogs of its own, and every other process that writes to the held one waits meanwhile.
`box` is a test module whose operation calls `box.other` at one point of its transaction."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, ClassVar

import pytest

from toft.contracts import Status
from toft.core.catalog import Catalog
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.testing import failed, inline_session, ok

MARKER = "hunter2-Marker"


class BoxCatalog(Catalog):
    NAME = "box"
    MIGRATIONS = ("CREATE TABLE kept (what TEXT) STRICT",)


class LidCatalog(Catalog):
    NAME = "lid"
    MIGRATIONS = ("CREATE TABLE kept (what TEXT) STRICT",)


@dataclass(frozen=True, kw_only=True)
class BoxParams(Params):
    act: str = ""
    text: str = ""


class Other(Handler):
    name = "box.other"
    module = "box"
    safety_tier = "S1"
    params_cls = BoxParams
    ran: ClassVar[list[str]] = []

    def on_handle(self, request: Request[BoxParams]) -> Outcome:
        self.ran.append(request.params.text)
        return Outcome(report={"id": "kept"})


class Do(Handler):
    name = "box.do"
    module = "box"
    safety_tier = "S1"
    params_cls = BoxParams

    def on_handle(self, request: Request[BoxParams]) -> Outcome:
        getattr(self, request.params.act)(request.params.text)
        return Outcome()

    def other(self, text: str, operation: str = "box.other", **how: Any) -> Any:
        return self.context.dispatch(operation, text=text, **how)

    def box(self) -> BoxCatalog:
        assert self.context.tenant is not None
        return BoxCatalog.for_tenant(self.context.tenant)

    def inside(self, text: str) -> None:
        with self.box() as box, box.transaction():
            box.execute("INSERT INTO kept VALUES ('mine')")
            self.other(text)

    def unread(self, text: str) -> None:
        with self.box() as box, box.transaction():
            box.execute("INSERT INTO kept VALUES ('mine')")
            self.other(text, check=False)  # a failed child is this handler's to handle

    def unknown(self, text: str) -> None:
        with self.box() as box, box.transaction():
            self.other("", operation=text)

    def around(self, text: str) -> None:
        with self.box() as box:
            self.other(text)
            with box.transaction():
                box.execute("INSERT INTO kept VALUES ('mine')")
            self.other(text)
            with pytest.raises(ZeroDivisionError), box.transaction():
                _ = 1 / 0
            self.other(text)

    def inner_done(self, text: str) -> None:
        assert self.context.tenant is not None
        lid = LidCatalog.for_tenant(self.context.tenant)
        with self.box() as box, lid, box.transaction():
            with lid.transaction():
                lid.execute("INSERT INTO kept VALUES ('mine')")
            self.other(text)  # the outer one is held still

    def nested(self, text: str) -> None:
        with self.box() as box, box.transaction():
            with pytest.raises(HandlerError) as e, box.transaction():
                pass
            assert e.value.code == "NESTED_TRANSACTION"
            self.other(text)  # the one it is in is held still

    def beside(self, text: str) -> None:
        """Another thread of the session calls an operation while this one holds the lock."""
        done: list[Any] = []
        with self.box() as box, box.transaction():
            calling = threading.Thread(target=lambda: done.append(self.other(text)))
            calling.start()
            calling.join(60)
        assert [one.ok for one in done] == [True]


BOX = ModuleSpec("box", ModuleConfig, (Do, Other))


@pytest.fixture
def s() -> Iterator[Any]:
    Other.ran.clear()
    with inline_session(modules=(BOX,)) as session:
        yield session


@pytest.mark.parametrize("act", ["inside", "unread", "inner_done", "nested"])
def test_a_call_in_a_transaction_is_refused_and_the_transaction_undone(s, act):
    result = s.dispatch("box.do", act=act, text=MARKER)
    e = failed(result, "DISPATCH_IN_TRANSACTION")
    assert e.category is ErrorCategory.INTERNAL
    assert e.message == "box.do called box.other inside a transaction of box.sqlite"
    assert "before the transaction, or after it" in (e.hint or "")
    assert Other.ran == [] and MARKER not in str(result)
    assert kept() == []
    # history has the run that failed, ended, and none of the call that was refused
    (run,) = ok(s.dispatch("runs.list")).report["runs"]
    assert (run["run_id"], run["operation"], run["status"]) == (result.run_id, "box.do", "failed")


def kept() -> list[str]:
    with BoxCatalog.for_tenant(TenantContext.at(toft_home(), "t")) as box:
        return [row["what"] for row in box.query("SELECT what FROM kept")]


def test_a_name_that_is_no_operation_is_not_repeated(s):
    e = failed(s.dispatch("box.do", act="unknown", text=MARKER), "DISPATCH_IN_TRANSACTION")
    assert e.message == "box.do called another operation inside a transaction of box.sqlite"


def test_a_call_before_or_after_a_transaction_runs_also_one_that_failed(s):
    ok(s.dispatch("box.do", act="around", text="x"))
    assert Other.ran == ["x", "x", "x"]


def test_another_thread_may_call_while_this_one_holds_the_lock(s):
    result = s.dispatch("box.do", act="beside", text="x")
    assert result.status is Status.SUCCESS, result.errors
    assert Other.ran == ["x"]
