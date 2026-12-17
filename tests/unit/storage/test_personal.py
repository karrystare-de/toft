"""Personal, read from a tenant session, is only read: ticket 07's review probe. An S0 handler
on `s.personal` tries every way to write a file there, through storage and around it, and
each is refused; personal's folder is unchanged."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

import toft
from toft import modules
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.storage import MODULE as STORAGE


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

        def to_read() -> object:
            return dispatch("storage.path", scope="mine", relative="sneaked.txt").value

        tries: dict[str, Callable[[], object]] = {
            "storage.path --write": to_write,
            "scoped path": lambda: to_read().write_text("sneaked"),
            "scoped path, opened": lambda: to_read().open("w"),
            "scoped path's os_path": lambda: to_read().os_path.write_text("sneaked"),
            "a folder in the scope": lambda: (to_read().parent / "made").mkdir(),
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
        return Outcome(report=codes)


PROBE = ModuleSpec("probe", ModuleConfig, (Sneak,))


@pytest.fixture
def home(create, monkeypatch) -> Path:
    """acme, and personal with a scope `mine` holding `mine.md`, made in personal itself."""
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, PROBE), raising=False)
    home = create("acme")
    with Dispatcher(TenantContext.at(home, "personal"), {}, NullRunStore()) as own:
        own.register(STORAGE)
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
        "scoped path's os_path": "PATH_READ_ONLY",
        "a folder in the scope": "PERSONAL_READ_ONLY",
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
