"""Two tenants side by side: nothing of tenant A, no row and no file, is reachable through
tenant B."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from toft.contracts import Status
from toft.core.catalog import Catalog
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.paths import refuse_other_tenant
from toft.core.tenant import resolve_tenant, toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request

MARKER = "acme-only-orders-2026"


class NotesCatalog(Catalog):
    NAME = "notes"
    MIGRATIONS = ("CREATE TABLE notes (title TEXT PRIMARY KEY)",)


@dataclass(frozen=True, kw_only=True)
class TitleParams(Params):
    title: str


@dataclass(frozen=True, kw_only=True)
class PathParams(Params):
    path: str


class Add(Handler):
    """Keep a note: a row in the tenant's notes catalog and a file in its files."""

    name = "notes.add"
    module = "notes"
    params_cls = TitleParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        tenant = self.context.tenant
        with NotesCatalog.for_tenant(tenant) as catalog:
            catalog.execute("INSERT INTO notes (title) VALUES (?)", (request.params.title,))
        (tenant.files_root / f"{request.params.title}.txt").write_text("x", encoding="utf-8")
        return Outcome()


class Notes(Handler):
    """Every note the tenant holds, in its catalog and in its files."""

    name = "notes.list"
    module = "notes"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        tenant = self.context.tenant
        with NotesCatalog.for_tenant(tenant) as catalog:
            rows = [r["title"] for r in catalog.query("SELECT title FROM notes")]
        files = sorted(p.stem for p in tenant.files_root.glob("*.txt"))
        return Outcome(report={"rows": rows, "files": files})


class Read(Handler):
    """Read a file the caller names, unless it is in another tenant's folder."""

    name = "notes.read"
    module = "notes"
    params_cls = PathParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        path = Path(request.params.path)
        refuse_other_tenant(toft_home(), self.context.tenant.name, path, path.name)
        return Outcome(report={"text": path.read_text(encoding="utf-8")})


NOTES = ModuleSpec("notes", ModuleConfig, (Add, Notes, Read))


def in_tenant(name: str) -> Dispatcher:
    d = Dispatcher(resolve_tenant(toft_home(), name), {}, NullRunStore())
    d.register(NOTES)
    return d


def test_nothing_of_tenant_a_is_reachable_through_tenant_b(create):
    create("acme", "beta")
    with in_tenant("acme") as a, in_tenant("beta") as b:
        assert a.dispatch("notes.add", title=MARKER).status is Status.SUCCESS
        assert b.dispatch("notes.add", title="beta-own").status is Status.SUCCESS
        assert dict(a.dispatch("notes.list").report) == {"rows": [MARKER], "files": [MARKER]}
        # B sees only its own row and file
        assert dict(b.dispatch("notes.list").report) == {
            "rows": ["beta-own"],
            "files": ["beta-own"],
        }
        # naming A's file from B is refused
        acme_file = a.tenant.files_root / f"{MARKER}.txt"
        assert b.dispatch("notes.read", path=str(acme_file)).errors[0].code == "OTHER_TENANT_PATH"
        assert a.dispatch("notes.read", path=str(acme_file)).report["text"] == "x"
    # and nothing under B's folder holds anything of A: no file name, no byte of a row
    beta = resolve_tenant(toft_home(), "beta")
    held = [p for p in beta.root.rglob("*") if p.is_file()]
    assert held  # B's catalog and file are there to be searched
    assert not [p for p in held if MARKER in p.name or MARKER.encode() in p.read_bytes()]


@pytest.mark.parametrize("planted", ["", "catalogs", "files"])
def test_a_link_planted_at_a_new_tenants_folder_reaches_nothing_of_another(
    create, tenants, link, link_kind, planted
):
    """A link at gamma's folder (or one of its own) to acme's would hand gamma acme's rows and
    files: gamma is not made, so no session can open in it."""
    home = create("acme")
    with in_tenant("acme") as a:
        assert a.dispatch("notes.add", title=MARKER).status is Status.SUCCESS
    gamma = home / "tenants" / "gamma"
    if planted:
        gamma.mkdir()
    link(gamma / planted if planted else gamma, home / "tenants" / "acme" / planted, link_kind)
    created = tenants.dispatch("tenant.create", name="gamma")
    assert created.errors[0].code == "TENANT_FOLDER_BLOCKED"
    with pytest.raises(HandlerError) as e:
        in_tenant("gamma")
    assert e.value.code == "TENANT_NOT_FOUND"
