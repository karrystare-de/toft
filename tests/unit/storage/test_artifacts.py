"""Every scope storage makes is an artifact: `create` registers it (`scope`, `project` or
`lake`), `rename` and `move` rename it, `trash` archives it, `mark` keeps its level and
purpose, and a module's own scope is registered when it is made (ticket 13, criterion 7).
Registering comes second: when it fails, the scope is undone, and when the undo fails too
the scope stays with an ARTIFACT_MISSING warning."""

from __future__ import annotations

import itertools
import sys
import traceback
from collections.abc import Callable, Iterator
from pathlib import Path
from types import CodeType

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.catalog import _Transaction
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.storage import MODULE as STORAGE
from toft.storage import handlers, registration
from toft.storage.catalog import StorageCatalog
from toft.testing import ctrl_c_at

from .conftest import DATASET, NOTES, err, ok, on_windows


@pytest.fixture
def d(home) -> Iterator[Dispatcher]:
    """A Dispatcher on acme with storage, artifacts, notes and dataset."""
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        for spec in (STORAGE, ARTIFACTS, NOTES, DATASET):
            d.register(spec)
        yield d


def artifact(d: Dispatcher, ref: str) -> dict:
    return ok(d.dispatch("artifacts.get", id=ref))


def scope_id(home: Path, name: str) -> str:
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        row = cat.scope(name)
        assert row is not None
        return row.id


@pytest.mark.parametrize(("kind", "type_"), [("folder", "scope"), ("project", "project"),
                                             ("lake", "lake")])  # fmt: skip
def test_create_registers_the_scope_under_its_own_id(d, home, kind, type_):
    created = d.dispatch(
        "storage.create", scope="work/q3", kind=kind, classification="internal",
        purpose="Quarter three",
    )  # fmt: skip
    assert created.ok, created.errors
    sid = scope_id(home, "work/q3")
    assert created.artifacts == (sid,)  # the run touched it
    got = artifact(d, sid)
    assert (got["type"], got["name"], got["module"]) == (type_, "work/q3", "storage")
    assert (got["classification"], got["description"]) == ("internal", "Quarter three")
    assert got["made_in"] == "main" and got["status"] == "active"


def test_rename_and_move_rename_its_artifact(d, home):
    ok(d.dispatch("storage.create", scope="work/q3"))
    sid = scope_id(home, "work/q3")
    renamed = d.dispatch("storage.rename", scope="work/q3", new="q4")
    assert renamed.ok and renamed.artifacts == (sid,)
    assert artifact(d, sid)["name"] == "work/q4"
    ok(d.dispatch("storage.move", scope="work/q4", under="done"))
    assert artifact(d, sid)["name"] == "done/q4"
    ok(d.dispatch("storage.rename", scope="done/q4", new="q5", dry_run=True))
    assert artifact(d, sid)["name"] == "done/q4"  # a dry run changes nothing


def test_trash_archives_its_artifact_and_frees_the_name(d, home):
    ok(d.dispatch("storage.create", scope="work"))
    old = scope_id(home, "work")
    ok(d.dispatch("storage.trash", scope="work", dry_run=True))
    assert artifact(d, old)["status"] == "active"
    ok(d.dispatch("storage.trash", scope="work"))
    assert artifact(d, old)["status"] == "archived"
    ok(d.dispatch("storage.create", scope="work"))  # the name is free again
    assert artifact(d, scope_id(home, "work"))["status"] == "active"


def test_mark_keeps_its_level_and_purpose(d, home):
    ok(d.dispatch("storage.create", scope="work"))
    ok(d.dispatch("storage.mark", scope="work", classification="restricted", purpose="Audit"))
    got = artifact(d, scope_id(home, "work"))
    assert (got["classification"], got["description"]) == ("restricted", "Audit")
    ok(d.dispatch("storage.mark", scope="work", classification="", purpose=""))
    got = artifact(d, scope_id(home, "work"))
    assert (got["classification"], got["description"]) == (None, None)


def test_a_module_s_own_scope_is_registered_when_it_is_made(d, home):
    ok(d.dispatch("notes.write", scope="notes", relative="a.md"))
    sid = scope_id(home, "notes")
    got = artifact(d, sid)
    assert (got["type"], got["name"]) == ("scope", "notes")
    ok(d.dispatch("notes.write", scope="notes", relative="b.md"))  # made once, registered once
    assert len(ok(d.dispatch("artifacts.find", type="scope"))["artifacts"]) == 1


@pytest.mark.parametrize("held", [False, pytest.param(True, marks=on_windows)])
def test_a_failed_registration_undoes_the_scope(d, home, held, request):
    """A scope renamed while its artifact was not (a crash between the two) holds the old
    name: making a scope of that name again is refused, and leaves nothing behind, also while a
    scanner looks at what was just made."""
    ok(d.dispatch("storage.create", scope="a", kind="lake"))
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        cat.changed("a", {"name": "b"})  # the scope moved on, its artifact did not
    (home / "tenants/acme/files/a").rename(home / "tenants/acme/files/b")
    if held:
        request.getfixturevalue("scanner")
    e = err(d.dispatch("storage.create", scope="a", kind="lake", alias="a2"), "ARTIFACT_EXISTS")
    assert "set_status" in e.hint  # what holds the name, and how to free it
    err(d.dispatch("storage.show", scope="a"), "SCOPE_NOT_FOUND")
    assert not (home / "tenants/acme/files/a").exists()  # the folder and lake.toml went too


def test_a_name_an_orphaned_artifact_holds_is_taken_over(d, home):
    """A scope that went while its artifact stayed active (a crash between the two): its
    artifact is archived when a new scope takes the name."""
    ok(d.dispatch("storage.create", scope="work"))
    gone = scope_id(home, "work")
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        cat.removed("work")
    created = d.dispatch("storage.create", scope="work")
    assert created.ok, created.errors
    assert artifact(d, gone)["status"] == "archived"
    assert artifact(d, scope_id(home, "work"))["status"] == "active"


def test_when_the_undo_fails_too_the_scope_stays_with_artifact_missing(d, home, monkeypatch):
    ok(d.dispatch("storage.create", scope="a"))
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        cat.changed("a", {"name": "b"})
    (home / "tenants/acme/files/a").rename(home / "tenants/acme/files/b")

    def busy(self, name):
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "storage.sqlite is busy")

    monkeypatch.setattr(StorageCatalog, "removed", busy)
    created = d.dispatch("storage.create", scope="a")
    assert created.ok and ok(d.dispatch("storage.show", scope="a"))["name"] == "a"
    (warning,) = created.warnings
    assert warning.code == "ARTIFACT_MISSING" and "ARTIFACT_EXISTS" in warning.message
    assert "toft artifacts doctor --repair" in warning.hint


def test_an_artifact_update_that_fails_is_a_warning_doctor_fixes(d, home):
    """A rename whose artifact can't follow (an orphaned artifact holds the new name): the
    scope is renamed, and the warning says the artifact is out of step and how to fix it."""
    ok(d.dispatch("storage.create", scope="work"))
    ok(d.dispatch("storage.create", scope="other"))
    other = scope_id(home, "other")
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat:
        cat.removed("work")  # gone, while its artifact stayed active
    (home / "tenants/acme/files/work").rmdir()
    renamed = d.dispatch("storage.rename", scope="other", new="work")
    assert renamed.ok, renamed.errors
    (warning,) = renamed.warnings
    assert warning.code == "ARTIFACT_STALE" and "ARTIFACT_EXISTS" in warning.message
    assert "toft artifacts doctor --repair" in warning.hint
    assert artifact(d, other)["name"] == "other"
    ok(d.dispatch("artifacts.doctor", repair=True))
    assert artifact(d, other)["name"] == "work"


def test_list_says_each_scope_s_artifact_type(d, home):
    for scope, kind in (("f", "folder"), ("p", "project"), ("l", "lake")):
        ok(d.dispatch("storage.create", scope=scope, kind=kind))
    rows = ok(d.dispatch("storage.list"))["scopes"]
    assert {r["name"]: r["artifact_type"] for r in rows} == {"f": "scope", "p": "project",
                                                             "l": "lake"}  # fmt: skip


class _NoDispatch:
    """A handler's context through which nothing may be dispatched."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def dispatch(self, operation: str, /, **params: object) -> None:
        self.calls.append(operation)
        raise AssertionError(f"{operation} dispatched for a scope that is no artifact")


@pytest.mark.parametrize("kind", ["runtime", "store"])
def test_a_scope_of_a_kind_with_no_artifact_type_registers_nothing(d, home, kind):
    """toft's own scopes (a runtime, its store) are no artifacts: making, changing or
    trashing one never reaches the artifacts module, and nothing is undone."""
    from toft.core.ids import new_id
    from toft.storage import registration, scopes
    from toft.storage.catalog import ScopeRow, now

    tenant = TenantContext.at(home, "acme")
    at = now()
    row = ScopeRow(
        id=new_id(), name=f"runtimes/{kind}", kind=kind, status="open", alias=None,
        classification=None, purpose=None, owner="runtimes", created_at=at, updated_at=at,
    )  # fmt: skip
    context = _NoDispatch()
    with StorageCatalog.for_tenant(tenant) as cat:
        cat.add(row)  # the catalog takes the kind; no operation makes one yet
        assert row.artifact_type is None
        assert registration.created(context, cat, tenant, row, scopes.Made()) == ()
        assert registration.module_scope_made(context, row) == ()
        assert registration.changed(context, row, {"name": "runtimes/other"}) == ()
        assert registration.trashed(context, row) == ()
        assert cat.scope(row.name) is not None  # kept: nothing failed, nothing undone
    assert context.calls == []
    assert ok(d.dispatch("artifacts.find", status="all"))["artifacts"] == []


def pressed_once_committed(work: CodeType, call: Callable[[int], object]) -> Iterator[int]:
    """`call(n)` for n = 0, 1, ..., each stopped by a Ctrl-C at another step after storage's commit
    in the handler's `work`: at each of storage's own, as what else runs there is a whole call of
    the artifacts module. Gives each n once its call has ended."""
    for n in itertools.count():
        steps, there = itertools.count(), []

        def at(n=n, steps=steps, there=there) -> bool:
            here = sys._getframe(3)
            if not there:
                if here.f_code is _Transaction._leave.__code__:
                    there.extend(f for f, _ in traceback.walk_stack(here) if f.f_code is work)
                return False
            return Path(here.f_code.co_filename).parent.name == "storage" and next(steps) == n

        with ctrl_c_at(at) as got:
            call(n)
        yield n
        if not got.pressed:
            return


def test_a_scope_whose_making_was_stopped_has_its_artifact(d, home):
    """Once its row was committed it stayed without one, and no search found it, until somebody
    ran `toft artifacts doctor --repair`."""

    def create(n: int) -> None:
        d.dispatch("storage.create", scope=f"s{n}", kind="lake")

    for n in pressed_once_committed(handlers.Create.on_handle.__code__, create):
        assert artifact(d, scope_id(home, f"s{n}"))["name"] == f"s{n}"
    assert n > 10


def test_a_second_ctrl_c_waits_until_the_artifact_is_there(d, home, monkeypatch):
    def stopped(*_: object) -> None:
        raise KeyboardInterrupt

    def at() -> bool:
        return sys._getframe(3).f_code is registration.sync.__code__

    monkeypatch.setattr(registration, "created", stopped)
    with ctrl_c_at(at) as got:
        d.dispatch("storage.create", scope="erp", kind="lake")
    assert got.pressed and artifact(d, scope_id(home, "erp"))["name"] == "erp"


def test_a_scope_whose_mark_was_stopped_has_an_artifact_that_says_the_same(d, home):
    ok(d.dispatch("storage.create", scope="erp", classification="internal"))
    sid, levels = scope_id(home, "erp"), ("confidential", "internal")

    def mark(n: int) -> None:
        level = levels[n % 2]
        d.dispatch("storage.mark", scope="erp", classification=level, purpose=f"p{n}")

    for n in pressed_once_committed(handlers.Mark.on_handle.__code__, mark):
        got, row = artifact(d, sid), ok(d.dispatch("storage.show", scope="erp"))
        assert (got["classification"], got["description"]) == (levels[n % 2], f"p{n}")
        assert (row["classification"], row["purpose"]) == (levels[n % 2], f"p{n}")
    assert n > 10


def test_a_mark_that_was_stopped_before_its_commit_leaves_the_artifact_s_own_words(d, home):
    """The artifact may say more than the scope by then (`toft artifacts describe`)."""
    ok(d.dispatch("storage.create", scope="erp", purpose="Orders"))
    sid = scope_id(home, "erp")
    ok(d.dispatch("artifacts.describe", id=sid, text="Orders since 2020"))

    def at() -> bool:
        return sys._getframe(3).f_code is StorageCatalog.changed.__code__

    with ctrl_c_at(at) as got:
        d.dispatch("storage.mark", scope="erp", purpose="Offers")
    assert got.pressed and artifact(d, sid)["description"] == "Orders since 2020"
    assert ok(d.dispatch("storage.show", scope="erp"))["purpose"] == "Orders"


def test_a_module_s_own_scope_whose_making_was_stopped_has_its_artifact(d, home):
    ok(d.dispatch("storage.list"))

    def at() -> bool:
        return sys._getframe(3).f_code is registration.module_scope_made.__code__

    with ctrl_c_at(at) as got:
        d.dispatch("notes.write", scope="notes", relative="a.txt")
    assert got.pressed
    assert artifact(d, scope_id(home, "notes"))["name"] == "notes"
