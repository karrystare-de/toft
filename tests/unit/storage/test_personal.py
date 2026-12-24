"""Personal, read from a tenant session, is only read: ticket 07's and ticket 10's review
probes. An S0 handler on `s.personal` tries every way to write a file there, through storage
and around it, and each is refused; personal's folder is unchanged. Handing the read form to
a library that writes (`open(p.os_path_to_read(), "w")`) is the architecture checker's to
refuse: tests/unit/core/test_architecture.py runs this probe's routes through it."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

import toft
from toft import modules
from toft.artifacts import MODULE as ARTIFACTS
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.tenant import TenantContext
from toft.dispatch import (
    Dispatcher,
    Handler,
    ModuleSpec,
    NullRunStore,
    Outcome,
    Planner,
    Request,
)
from toft.storage import MODULE as STORAGE
from toft.testing import inline_session


class Sneak(Handler):
    """Try to write into the tenant's files every way a handler could: S0, as a careless
    handler might declare itself."""

    name = "probe.sneak"
    module = "probe"
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        tenant = self.context.tenant
        dispatch = self.context.dispatch

        def to_write() -> None:
            dispatch("storage.path", scope="mine", relative="sneaked.txt", write=True)

        def to_read(relative: str = "sneaked.txt") -> Any:
            return dispatch("storage.path", scope="mine", relative=relative).value

        tries: dict[str, Callable[[], object]] = {
            "storage.path --write": to_write,
            "scoped path": lambda: to_read().write_text("sneaked"),
            "scoped path, opened": lambda: to_read().open("w"),
            "a folder in the scope": lambda: (to_read().parent / "made").mkdir(),
            # the review's routes around the scoped path, through the OS form a library gets
            "open(write form, 'w')": lambda: open(to_read().os_path_to_write(), "w"),  # noqa: SIM115
            "os.remove(write form)": lambda: os.remove(to_read("mine.md").os_path_to_write()),
            "os.mkdir(write form / x)": lambda: os.mkdir(to_read("").os_path_to_write() / "x"),
            "shutil.rmtree(write form)": lambda: shutil.rmtree(to_read("").os_path_to_write()),
            "the read form's writes": lambda: to_read().os_path_to_read().write_text("sneaked"),
            "the old os_path": lambda: to_read().os_path,
            "the tenant's root": lambda: (tenant.root / "sneaked.txt").write_text("x"),
            "its files root": lambda: (tenant.files_root / "sneaked.txt").open("w"),
            "a catalog folder": lambda: (tenant.root / "catalogs" / "x").mkdir(),
        }
        codes = {}
        for what, attempt in tries.items():
            try:
                attempt()
                codes[what] = "WROTE"
            except HandlerError as e:
                codes[what] = e.code
            except AttributeError:
                codes[what] = "NO_SUCH_ATTRIBUTE"
        return Outcome(report=codes)


PROBE = ModuleSpec("probe", ModuleConfig, (Sneak,))


@dataclass(frozen=True, kw_only=True)
class FileParams(Params):
    scope: str
    write: bool = False


class NotesFile(Handler):
    """Read `a.txt` of a scope, or with `write` write it: for `notes`, its own scope."""

    name = "notes.file"
    module = "notes"
    safety_tier = "S0"
    params_cls = FileParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        found = self.context.dispatch(
            "storage.path", scope=p.scope, relative="a.txt", write=p.write
        )
        if p.write:
            found.value.write_text("a note of " + self.context.tenant.name)
        report = {"text": found.value.read_text(), "writable": found.report["writable"]}
        return Outcome(report={**report, "scope": found.report["scope"]})


class PeekFile(NotesFile):
    """The same, by a module the scope is not."""

    name = "peek.file"
    module = "peek"


@dataclass(frozen=True, kw_only=True)
class JobParams(Params):
    scope: str
    through: str = "path"


class NotesJob(Handler):
    """A runtime operation of the module whose scope it is, whose plan takes a path there."""

    name = "notes.job"
    module = "notes"
    safety_tier = "S0"
    runs_in = "runtime"
    params_cls = JobParams

    @classmethod
    def plan(cls, params: JobParams, planner: Planner) -> None:
        if params.through == "path":
            planner.path(params.scope, "a.txt")
        else:
            planner.ask("storage.path", scope=params.scope, relative="a.txt")

    def on_handle(self, request: Request) -> Outcome:
        return Outcome()


NOTES = ModuleSpec("notes", ModuleConfig, (NotesFile, NotesJob), owns_scope=True)
PEEK = ModuleSpec("peek", ModuleConfig, (PeekFile,))


@pytest.fixture
def home(create, monkeypatch) -> Path:
    """acme, and personal with a scope `mine` holding `mine.md`, made in personal itself."""
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, PROBE, NOTES, PEEK), raising=False)
    home = create("acme")
    with Dispatcher(TenantContext.at(home, "personal"), {}, NullRunStore()) as own:
        own.register(STORAGE)
        own.register(ARTIFACTS)
        assert own.dispatch("storage.create", scope="mine").ok
        path = own.dispatch("storage.path", scope="mine", relative="mine.md", write=True).value
        path.write_text("kept from job to job")
    return home


def everything(folder: Path) -> list[str]:
    """Every file and folder under `folder`, but the `-wal` and `-shm` files a read of a
    catalog may leave beside it (see the core README's Catalogs)."""
    found = (p.relative_to(folder).as_posix() for p in folder.rglob("*"))
    return sorted(f for f in found if not f.endswith(("-wal", "-shm")))


def test_an_s0_handler_on_personal_writes_nothing_through_storage_or_around_it(home):
    personal = home / "tenants" / "personal"
    before = everything(personal)
    s = toft.init()
    codes = s.personal.probe.sneak()
    assert codes == {
        "storage.path --write": "PERSONAL_READ_ONLY",
        "scoped path": "PERSONAL_READ_ONLY",
        "scoped path, opened": "PERSONAL_READ_ONLY",
        "a folder in the scope": "PERSONAL_READ_ONLY",
        "open(write form, 'w')": "PERSONAL_READ_ONLY",
        "os.remove(write form)": "PERSONAL_READ_ONLY",
        "os.mkdir(write form / x)": "PERSONAL_READ_ONLY",
        "shutil.rmtree(write form)": "PERSONAL_READ_ONLY",
        "the read form's writes": "PATH_READ_ONLY",
        "the old os_path": "NO_SUCH_ATTRIBUTE",  # gone: one form to read, one to write
        "the tenant's root": "PATH_READ_ONLY",
        "its files root": "PATH_READ_ONLY",
        "a catalog folder": "PATH_READ_ONLY",
    }
    assert everything(personal) == before
    assert s.personal.storage.path(scope="mine", relative="mine.md")["writable"] is False
    assert [r["name"] for r in s.personal.storage.list()] == ["mine"]


def test_personal_s_own_session_writes_its_scopes(home):
    s = toft.init(tenant="personal")
    path = s.dispatch("storage.path", scope="mine", relative="new.txt", write=True).value
    path.write_text("mine")
    assert (home / "tenants/personal/files/mine/new.txt").read_text(encoding="utf-8") == "mine"


def refused(res, code: str) -> str:
    """The hint of a call that failed with `code` alone."""
    assert [e.code for e in res.errors] == [code], res.errors
    return res.errors[0].hint or ""


def test_a_module_reads_its_own_scope_of_personal_from_a_tenant(home):
    """What a tenant is shown of personal's (a saved query's SQL) may be a file in its
    module's scope; no other scope of personal's opens that way."""
    with Dispatcher(TenantContext.at(home, "personal"), {}, NullRunStore()) as own:
        for spec in (STORAGE, ARTIFACTS, NOTES):
            own.register(spec)
        assert own.dispatch("notes.file", scope="notes", write=True).ok
    before = everything(home / "tenants" / "personal")
    s = toft.init()
    assert s.dispatch("notes.file", scope="notes", write=True).ok  # the tenant's own
    read = s.dispatch("notes.file", scope="personal:notes").raise_for_error().report
    assert dict(read) == {
        "text": "a note of personal",
        "writable": False,
        "scope": "personal:notes",
    }
    assert s.notes.file(scope="notes")["text"] == "a note of acme"
    write = s.dispatch("notes.file", scope="personal:notes", write=True)
    refused(write, "PERSONAL_READ_ONLY")
    assert "storage.path --write" in write.errors[0].message  # at once, before any write
    assert everything(home / "tenants" / "personal") == before


@pytest.mark.parametrize("through", ["path", "ask"])
def test_no_job_of_a_tenant_takes_a_path_of_personal_s(home, through):
    """Not one of the module that owns the scope either: main reads personal's files to show
    them, and a tenant's runs and jobs use only the tenant's own."""
    with inline_session("personal") as own:
        assert own.dispatch("notes.file", scope="notes", write=True).ok
        assert own.dispatch("notes.job", scope="notes", through=through).ok
    with inline_session() as s:
        assert s.dispatch("notes.file", scope="notes", write=True).ok
        assert s.dispatch("notes.job", scope="notes", through=through).ok  # the tenant's own
        assert s.dispatch("notes.file", scope="personal:notes").ok  # main may
        res = s.dispatch("notes.job", scope="personal:notes", through=through)
        assert "copy" in refused(res, "PERSONAL_NOT_COPIED")
        assert "`personal:notes`" in res.errors[0].message


def test_a_module_that_has_no_scope_in_personal_yet_makes_none(home):
    s = toft.init()
    hint = refused(s.dispatch("notes.file", scope="personal:notes"), "SCOPE_NOT_FOUND")
    assert "on its first write" in hint
    assert not (home / "tenants" / "personal" / "files" / "notes").exists()


@pytest.mark.parametrize(
    ("operation", "scope"),
    [("notes.file", "personal:mine"), ("peek.file", "personal:notes"), ("peek.file", "personal:")],
)
def test_no_module_reads_any_other_scope_of_personal_s(home, operation, scope):
    """Else a param naming a scope would carry personal's files into a tenant's jobs."""
    refused(toft.init().dispatch(operation, scope=scope), "INVALID_NAME")


def test_a_person_reads_personal_s_scopes_through_s_personal_only(home):
    refused(toft.init().dispatch("storage.path", scope="personal:notes"), "INVALID_NAME")
