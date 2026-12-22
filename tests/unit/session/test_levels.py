"""Levels: a tenant session reads personal and never changes it; a personal session reaches
no tenant."""

from __future__ import annotations

from pathlib import Path

import pytest

import toft
from toft import modules
from toft.contracts import ErrorCategory, ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext
from toft.dispatch import ModuleSpec, RunLog, RunStart
from toft.session import Session

from .conftest import MANAGING, PROBE


def fails(result: ExecutionResult, code: str) -> None:
    assert not result.ok and result.errors[0].code == code, result.errors
    assert result.errors[0].hint


@pytest.fixture
def personal_note(home) -> Path:
    note = home / "tenants" / "personal" / "files" / "mine.md"
    note.write_text("kept from job to job", encoding="utf-8")
    return note


# -- a tenant session reads personal ----------------------------------------------------------


def test_a_tenant_session_reads_personal(home, personal_note):
    s = toft.init()
    seen = s.personal.probe.look()
    assert (seen["tenant"], seen["read_only"]) == ("personal", True)
    assert "files/mine.md" in seen["found"]
    assert toft.personal.probe.look() == seen  # toft.personal is the same level
    assert s.personal.dispatch("probe.look").report == seen
    assert s.probe.look()["tenant"] == "acme"  # a plain call is the tenant's own


@pytest.mark.parametrize("operation", ["probe.change", "probe.drop"])
def test_a_tenant_session_never_changes_personal(home, operation):
    s = toft.init()
    result = s.personal.dispatch(operation)
    fails(result, "PERSONAL_READ_ONLY")
    e = result.errors[0]
    assert e.category is ErrorCategory.PERMISSION and operation in e.message
    assert 'toft.init(tenant="personal")' in e.hint and "promote" in e.hint
    with pytest.raises(HandlerError) as raised:
        toft.personal.probe.change()
    assert raised.value.code == "PERSONAL_READ_ONLY"
    assert not (home / "tenants" / "personal" / "files" / "changed.txt").exists()
    assert s.probe.change() == {"wrote": "changed.txt"}  # its own tenant it changes
    assert (home / "tenants" / "acme" / "files" / "changed.txt").exists()


def test_a_child_call_from_personal_cannot_change_it_either(home):
    reached = toft.init().personal.probe.reach()
    assert reached["change"] == "PERSONAL_READ_ONLY"
    assert reached["look"]["tenant"] == "personal"
    assert reached["tenants"] == "TENANT_COMMAND_IN_TENANT"


def test_a_tenant_session_records_nothing_in_personals_catalogs(home):
    s = toft.init()
    s.personal.probe.look()
    s.personal.sessions.list()
    s.personal.dispatch("probe.change")
    catalogs = home / "tenants" / "personal" / "catalogs"
    assert not (catalogs / "sessions.sqlite").exists()  # the session is acme's, not personal's


def listing(folder: Path) -> set[str]:
    return {p.name for p in folder.iterdir()}


def test_reading_personal_s_catalog_keeps_its_bytes_and_adds_only_wal_and_shm(home):
    """Personal's own sessions are in its catalog; a tenant session reads them and the file
    stays byte for byte the same, an older schema included. SQLite may leave the WAL file's
    `-wal` and `-shm` beside it, and nothing else."""
    from toft.session import Session
    from toft.sessions.catalog import SessionsCatalog

    mine = Session("personal")  # kept apart: it does not fix the process's tenant
    catalogs = home / "tenants" / "personal" / "catalogs"
    path = catalogs / "sessions.sqlite"
    before, files = path.read_bytes(), listing(catalogs)
    assert files == {"sessions.sqlite"}
    s = toft.init()
    (row,) = s.personal.sessions.list()
    assert (row["token"], row["tenant"], row["current"]) == (mine.token, "personal", False)
    assert path.read_bytes() == before
    assert files <= listing(catalogs) <= files | {"sessions.sqlite-wal", "sessions.sqlite-shm"}

    newer = (*SessionsCatalog.MIGRATIONS, "ALTER TABLE sessions ADD COLUMN later TEXT")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(SessionsCatalog, "MIGRATIONS", newer)
        fails(s.personal.dispatch("sessions.list"), "CATALOG_OUTDATED")
    assert path.read_bytes() == before
    mine.close()


def test_a_handler_that_opens_personal_s_catalog_itself_cannot_write_it(home):
    """Read-only holds for a catalog a handler builds from its tenant's paths, not only for
    one opened with `for_tenant`."""
    from toft.session import Session

    with Session("personal") as mine:  # kept apart: personal writes its own catalog
        assert mine.probe.note(text="mine").result.ok
    path = home / "tenants" / "personal" / "catalogs" / "probe.sqlite"
    before = path.read_bytes()
    s = toft.init()
    for how in ("catalog_path", "root"):
        fails(s.personal.dispatch("probe.note", text="sneaked", how=how), "CATALOG_READ_ONLY")
    assert path.read_bytes() == before
    assert s.probe.note(text="acme's").result.ok  # acme's own catalog it writes


def test_without_personal_a_read_of_it_is_not_found(home):
    from toft.core.tenant import TenantCatalog

    with TenantCatalog.at(home) as catalog:  # a home whose personal went missing
        catalog.execute("DELETE FROM tenants WHERE name = 'personal'")
    s = toft.init()
    result = s.personal.dispatch("probe.look")
    fails(result, "TENANT_NOT_FOUND")
    assert "acme" in result.errors[0].hint
    assert s.probe.look().result.ok  # the session itself works on


class Store:
    """A run store that keeps the operations it is told of, and no log."""

    max_log_bytes = 0

    def __init__(self) -> None:
        self.operations: list[str] = []

    def started(self, run: RunStart) -> None:
        self.operations.append(run.operation)

    def finished(self, result: ExecutionResult, *, log: RunLog | None = None) -> None:
        pass

    def cancelled(self, run_id: str, reason: str, *, log: RunLog | None = None) -> None:
        pass


@pytest.fixture
def stores(monkeypatch) -> dict[str, Store]:
    """A module that keeps run history, one store per tenant it is asked for."""
    made: dict[str, Store] = {}

    def store_for(tenant: TenantContext, config: ModuleConfig) -> Store:
        return made.setdefault(tenant.name, Store())

    history = ModuleSpec("history", ModuleConfig, (), run_store=store_for)
    monkeypatch.setattr(modules, "MODULES", (*MANAGING, PROBE, history), raising=False)
    return made


def test_a_read_of_personal_is_recorded_in_the_tenants_history_never_personals(home, stores):
    s = toft.init()
    s.personal.probe.look()
    s.probe.look()
    assert set(stores) == {"acme"}
    assert [op for op in stores["acme"].operations if op.startswith("probe.")] == [
        "probe.look",
        "probe.look",
    ]


# -- a personal session reaches no tenant -----------------------------------------------------


def test_a_personal_session_reaches_no_tenant(create):
    """Every way a personal session can dispatch finds personal's rows and files, never
    acme's: acme has a session recorded and a file, and neither shows up."""
    from toft.session import Session

    home = create("acme")
    with Session("acme") as acme:  # kept apart, so this process may still open personal
        acme.probe.change(text="acme's own")
        acme_token = acme.token
    secret = home / "tenants" / "acme" / "files" / "acme-only.csv"
    secret.write_text("acme's data", encoding="utf-8")

    s = toft.init(tenant="personal")
    said = [
        s.dispatch("probe.look"),
        s.run("probe.look").result,  # a facade's result keeps the call's whole result
        s.probe.look().result,
        toft.probe.look().result,
        s.personal.probe.look().result,
        toft.personal.probe.look().result,
        s.probe.reach().result,
        s.personal.probe.reach().result,
        s.sessions.list().result,
        toft.sessions.list().result,
        s.dispatch("probe.change", text="mine"),
        s.dispatch("tenant.list"),
        s.dispatch("tenant.show", name="acme"),
    ]
    text = repr([(r.report, r.errors, r.warnings) for r in said])
    for trace in (acme_token, "acme-only", "acme's", "'acme'"):
        assert trace not in text, trace
    assert said[0].report["tenant"] == "personal" and said[0].report["read_only"] is False
    assert said[6].report["look"]["tenant"] == "personal"
    assert said[6].report["change"] == {"wrote": "changed.txt"}  # personal changes itself
    fails(said[11], "TENANT_COMMAND_IN_TENANT")
    fails(said[12], "TENANT_COMMAND_IN_TENANT")
    with pytest.raises(HandlerError) as e:
        toft.use(tenant="acme")
    assert e.value.code == "TENANT_LOCKED"
    with pytest.raises(HandlerError) as e:
        toft.init(tenant="acme")
    assert e.value.code == "TENANT_LOCKED"
    assert (home / "tenants" / "personal" / "files" / "changed.txt").read_text(
        encoding="utf-8"
    ) == "mine"
    assert secret.read_text(encoding="utf-8") == "acme's data"


# -- a read with recording off (the console's own reads) ----------------------------------------


def test_a_read_with_recording_off_reads_at_each_level_and_changes_nothing(home, personal_note):
    with Session("acme") as s:
        assert s.read("probe.look").report["tenant"] == "acme"
        assert s.personal.read("probe.look").report["tenant"] == "personal"
        fails(s.read("probe.change"), "NOT_A_READ")
        fails(s.personal.read("probe.change"), "NOT_A_READ")
        assert not (home / "tenants" / "acme" / "files" / "changed.txt").exists()


def test_a_read_with_recording_off_is_still_a_call_of_the_session(home):
    s = toft.init()
    before = s.current().expires_at
    assert s.read("probe.look").ok
    assert s.current().expires_at >= before  # it renews the session, as any call does
    s.close()
    fails(s.read("probe.look"), "SESSION_CLOSED")
