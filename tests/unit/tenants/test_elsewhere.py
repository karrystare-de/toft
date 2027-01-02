"""Whether another level has a thing, by its id (`tenant.elsewhere`): the one question that a call
in one tenant may ask of another (the design, "Parcels"), and how little the answer says."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing, contextmanager
from pathlib import Path

import pytest

from toft.core import catalog
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.level_swap import JOURNAL, RESTORE
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.session import Session
from toft.testing import failed, inline_session, ok, tenant_command


class Asks(Handler):
    """Ask, as the parcel plugin does."""

    name, module, safety_tier = "asker.asks", "asker", "S0"

    def on_handle(self, request: Request) -> Outcome:
        ids = list(request.value)
        return Outcome(report=self.context.read("tenant.elsewhere", ids=ids).report)


class AsksItself(Handler):
    """Ask past the tenants module."""

    name, module, safety_tier = "asker.itself", "asker", "S0"

    def on_handle(self, request: Request) -> Outcome:
        codes: list[str] = []

        def ask() -> None:
            try:
                self.context.elsewhere(["X"])
            except HandlerError as exc:
                codes.append(exc.code)

        ask()
        thread = threading.Thread(target=ask)
        thread.start()
        thread.join()
        return Outcome(report={"codes": codes})


ASKER = ModuleSpec("asker", ModuleConfig, (Asks, AsksItself))


def opened(level: str) -> Session:
    return inline_session(level, modules=(ASKER,))


def kept(level: str, title: str = "Zq7 merger") -> str:
    """A document of `level`, made if need be, by its id."""
    with opened(level) as s:
        return str(ok(s.dispatch("docs.new", title=title, text="x")).report["id"])


def asked(level: str, *ids: str) -> dict[str, object]:
    with opened(level) as s:
        return dict(ok(s.dispatch("asker.asks", value=ids)).report)


def files(level: str) -> dict[str, bytes]:
    """Each but the two that SQLite keeps beside a catalog for as long as somebody reads it."""
    root = toft_home() / "tenants" / level
    kept = [p for p in root.rglob("*") if p.is_file() and not p.name.endswith(("-shm", "-wal"))]
    return {str(p.relative_to(root)): p.read_bytes() for p in kept}


def test_a_level_learns_which_ids_another_has_and_nothing_else():
    here, there, mine = kept("acme"), kept("beta"), kept("personal", "a note")

    assert asked("acme", here, there, mine, new_id()) == {"ids": sorted([there, mine]), "unread": 0}
    assert asked("beta", here, there) == {"ids": [here], "unread": 0}
    assert asked("personal", here, mine) == {"ids": [here], "unread": 0}
    assert asked("acme") == {"ids": [], "unread": 0}


def test_nothing_is_written_there_and_an_archived_one_is_asked_too():
    there = kept("beta")
    kept("acme")
    tenant_command("tenant.archive", name="beta")
    before = files("beta")

    assert asked("acme", there) == {"ids": [there], "unread": 0}

    assert files("beta") == before


def older(catalog: Path) -> None:
    with closing(sqlite3.connect(catalog)) as con:
        con.execute("PRAGMA user_version = 1")
        con.commit()


def broken(catalog: Path) -> None:
    catalog.write_bytes(b"no catalog at all" * 400)


def missing(catalog: Path) -> None:
    catalog.parent.parent.rename(catalog.parents[3] / "moved away")


@pytest.mark.parametrize(
    ("harm", "unread"), [(older, 0), (broken, 1), (missing, 1)], ids=["older", "broken", "missing"]
)
def test_a_level_that_can_t_be_read_is_counted_and_an_older_one_is_read(
    harm: Callable[[Path], None], unread: int
):
    kept("acme")
    there = kept("beta")
    harm(toft_home() / "tenants" / "beta" / "catalogs" / "artifacts.sqlite")

    assert asked("acme", there) == {"ids": [] if unread else [there], "unread": unread}


@contextmanager
def restoring(root: Path) -> Iterator[None]:
    journal = root / RESTORE / JOURNAL
    journal.parent.mkdir()
    journal.write_text("{}", encoding="utf-8")
    yield


@contextmanager
def locked(root: Path) -> Iterator[None]:
    with closing(sqlite3.connect(root / "catalogs" / "artifacts.sqlite")) as con:
        con.execute("PRAGMA locking_mode = EXCLUSIVE")
        con.execute("BEGIN EXCLUSIVE")
        yield


@pytest.mark.parametrize(
    ("held", "code"), [(restoring, "LEVEL_BEING_RESTORED"), (locked, "CATALOG_BUSY")]
)
def test_one_that_can_be_asked_in_a_moment_is_no_answer_and_isn_t_named(
    held: Callable[[Path], AbstractContextManager[None]], code: str, monkeypatch
):
    monkeypatch.setattr(catalog, "BUSY_TIMEOUT_MS", 50)
    kept("acme")
    there = kept("beta")
    with held(toft_home() / "tenants" / "beta"), opened("acme") as s:
        error = failed(s.dispatch("asker.asks", value=[there]), code)
        runs = ok(s.dispatch("runs.list")).report

    assert "beta" not in f"{error.message} {error.hint} {runs}"


def test_a_process_that_is_held_to_its_tenant_learns_it_too(monkeypatch):
    """A notebook's kernel is: it may not open the other tenant, and this is no way to."""
    kept("acme")
    there = kept("beta")
    monkeypatch.setenv("TOFT_TENANT", "acme")

    assert asked("acme", there) == {"ids": [there], "unread": 0}


def test_only_the_tenants_module_asks_and_only_for_another_module():
    kept("acme")
    with opened("acme") as s:
        codes = ok(s.dispatch("asker.itself")).report["codes"]
        assert codes == ["GATEWAY_OWNED"] * 2
        failed(s.dispatch("tenant.elsewhere", ids=["X"]), "CHILD_ONLY")
