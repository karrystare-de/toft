"""Runtime and store scopes: sealed scopes only the runtimes module makes, `runtimes/<name>`
and the package store `runtimes/store`, side by side in `runtimes/`, a plain folder that is no
scope. Nobody writes in them through storage but storage's own runtime operations; the owner
lists and shows them and nothing more. `runtimes` here is a stand-in module (conftest's
`stand_in`), so its calls carry `caller == "runtimes"`."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field

import pytest

from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.storage import MODULE as STORAGE
from toft.storage import scopes
from toft.storage.catalog import ScopeRow, StorageCatalog, now

from .conftest import as_, err, ok, stand_in

RUNTIMES = stand_in("runtimes", owns_scope=False)
SEALED = ("runtimes/dev", "runtimes/store")
OTHERS = (None, "notes", "dataset")  # the owner, a module with a scope, one without


@pytest.fixture
def d(d):
    d.register(RUNTIMES)
    return d


def call(d, who: str | None, op: str, **args):
    """`op` as the owner (`who` None) or as module `who`."""
    return d.dispatch(op, **args) if who is None else as_(d, who, op, **args)


def make_sealed(d, files) -> None:
    """What the runtimes module does: a runtime `dev` and the store, each with a file in it."""
    ok(as_(d, "runtimes", "storage.create", scope="runtimes/dev", kind="runtime"))
    ok(as_(d, "runtimes", "storage.create", scope="runtimes/store", kind="store"))
    (files / "runtimes/dev/runtime.toml").write_bytes(b"features = []\n")
    (files / "runtimes/store/store.toml").write_bytes(b"")


def names(d, **filters) -> list[str]:
    return [s["name"] for s in ok(d.dispatch("storage.list", **filters))["scopes"]]


def requester(caller: str | None) -> scopes.Requester:
    return scopes.Requester(caller=caller, reserved={"notes": "notes"}, operations={})


def offered(hint: str) -> list[str]:
    """The names a hint offers: `... such as a, b, c.`"""
    found = re.search(r"such as (.+)\.$", hint)
    assert found, hint
    return found.group(1).split(", ")


def legacy_folder(home, files, name: str = "runtimes/x") -> None:
    """A folder scope in runtimes/ as no route makes one any more: straight into the catalog."""
    with StorageCatalog.for_tenant(TenantContext.at(home, "acme")) as cat, cat.transaction():
        moment = now()
        cat.add(ScopeRow(
            id="01LEGACY", name=name, kind="folder", status="open", alias=None,
            classification=None, purpose=None, owner=None, created_at=moment, updated_at=moment,
        ))  # fmt: skip
    (files / name).mkdir(parents=True)
    (files / name / "kept.txt").write_bytes(b"kept")


def untouched(files) -> None:
    assert sorted(p.name for p in (files / "runtimes/dev").iterdir()) == ["runtime.toml"]
    assert sorted(p.name for p in (files / "runtimes/store").iterdir()) == ["store.toml"]


# -- who makes them ---------------------------------------------------------------------------


def test_the_runtimes_module_makes_a_runtime_and_the_store(d, files):
    dev = ok(as_(d, "runtimes", "storage.create", scope="runtimes/dev", kind="runtime"))
    store = ok(as_(d, "runtimes", "storage.create", scope="runtimes/store", kind="store"))
    assert (dev["kind"], dev["owner"]) == ("runtime", "runtimes")
    assert dev["scoped_path"] == "runtimes/dev:"
    assert (store["kind"], store["owner"]) == ("store", "runtimes")
    assert (files / "runtimes/dev").is_dir() and (files / "runtimes/store").is_dir()
    if sys.platform != "win32":
        assert (files / "runtimes/dev").stat().st_mode & 0o777 == 0o700


@pytest.mark.parametrize("kind", ["runtime", "store"])
@pytest.mark.parametrize("who", OTHERS)
def test_any_other_caller_making_one_is_kind_reserved(d, files, kind, who):
    scope = "runtimes/store" if kind == "store" else "runtimes/dev"
    e = err(call(d, who, "storage.create", scope=scope, kind=kind), "KIND_RESERVED")
    assert "toft runtimes create NAME" in e.hint
    assert not (files / "runtimes").exists() and names(d) == []


def test_not_even_the_runtimes_module_makes_a_temp_scope(d, files):
    err(as_(d, "runtimes", "storage.create", scope="runtimes/tmp", kind="temp"), "KIND_RESERVED")
    assert not (files / "runtimes").exists()


@pytest.mark.parametrize(
    ("kind", "scope", "shape"),
    [
        ("runtime", "runtimes/store", "'store' is the package store's"),
        ("runtime", "dev", "runtimes/NAME"),
        ("runtime", "work/dev", "runtimes/NAME"),
        ("runtime", "runtimes", "runtimes/NAME"),
        ("runtime", "runtimes/a/b", "runtimes/NAME"),
        ("store", "runtimes/other", "runtimes/store"),
        ("store", "store", "runtimes/store"),
        ("store", "runtimes/store/x", "runtimes/store"),
    ],
)
def test_a_runtime_or_store_out_of_shape_is_invalid_name(d, files, kind, scope, shape):
    e = err(as_(d, "runtimes", "storage.create", scope=scope, kind=kind), "INVALID_NAME")
    assert shape in e.hint
    assert names(d) == [] and not (files / scope).exists()


# -- runtimes/ only groups them ---------------------------------------------------------------


def test_a_sealed_scope_made_twice_offers_only_names_of_its_shape(d, files):
    """The review: the store's SCOPE_EXISTS offered runtimes/store-2, which is INVALID_NAME."""
    make_sealed(d, files)
    e = err(as_(d, "runtimes", "storage.create", scope="runtimes/store", kind="store"),
            "SCOPE_EXISTS")  # fmt: skip
    assert "store-2" not in e.hint and "toft storage show runtimes/store" in e.hint
    e = err(as_(d, "runtimes", "storage.create", scope="runtimes/dev", kind="runtime"),
            "SCOPE_EXISTS")  # fmt: skip
    found = re.search(r"pick a free name: (.+?)\.(?: \(child run|$)", e.hint)
    assert found, e.hint
    free = found.group(1).split(", ")
    assert free == ["runtimes/dev-2", "runtimes/dev-3", "runtimes/dev-4"]
    for name in free:
        ok(as_(d, "runtimes", "storage.create", scope=name, kind="runtime"))


def test_runtimes_is_a_plain_folder_holding_them_side_by_side(d, files):
    make_sealed(d, files)
    e = err(d.dispatch("storage.show", scope="runtimes"), "SCOPE_NOT_FOUND")
    assert "toft storage list --under runtimes" in e.hint
    err(d.dispatch("storage.path", scope="runtimes", relative="dev"), "SCOPE_NOT_FOUND")
    assert names(d, under="runtimes") == ["runtimes/dev", "runtimes/store"]
    assert sorted(p.name for p in (files / "runtimes").iterdir()) == ["dev", "store"]


@pytest.mark.parametrize("parent", SEALED)
@pytest.mark.parametrize("who", (*OTHERS, "runtimes"))
def test_no_scope_goes_inside_a_runtime_or_the_store(d, files, parent, who):
    """The runtimes folder's rule runs first, before the one on scopes inside scopes."""
    make_sealed(d, files)
    for kind in ("folder", "project", "lake"):
        err(call(d, who, "storage.create", scope=f"{parent}/x", kind=kind), "SCOPE_RESERVED")
    err(call(d, "runtimes", "storage.create", scope=f"{parent}/x", kind="runtime"), "INVALID_NAME")
    ok(d.dispatch("storage.create", scope="work"))
    err(call(d, who, "storage.move", scope="work", under=parent), "SCOPE_RESERVED")
    untouched(files)


@pytest.mark.parametrize("who", (*OTHERS, "runtimes"))
def test_the_runtimes_folder_is_refused_first_with_a_runtime_in_it(d, files, who):
    """`runtimes` would hold runtimes/dev (SCOPE_NESTED) and runtimes/dev is a scope
    (SCOPE_EXISTS), but what is refused is the name: runtimes/ holds no other scope."""
    make_sealed(d, files)
    ok(d.dispatch("storage.create", scope="work"))
    for scope in ("runtimes", *SEALED):
        err(call(d, who, "storage.create", scope=scope), "SCOPE_RESERVED")
    err(call(d, None, "storage.rename", scope="work", new="runtimes"), "SCOPE_RESERVED")
    for under in ("runtimes", *SEALED):
        err(call(d, None, "storage.move", scope="work", under=under), "SCOPE_RESERVED")
    assert names(d) == ["runtimes/dev", "runtimes/store", "work"]
    untouched(files)


def test_a_reserved_name_offers_only_names_that_would_pass(d, files):
    """The review: with a scope runtimes-2, `runtimes/y` offered runtimes-2/y, inside it."""
    ok(d.dispatch("storage.create", scope="runtimes-2"))
    ok(d.dispatch("storage.create", scope="runtimes-4/y"))
    (files / "runtimes-5").mkdir()  # a folder already at its place
    (files / "runtimes-5/y").write_bytes(b"not a scope's")
    hint = err(d.dispatch("storage.create", scope="runtimes/y"), "SCOPE_RESERVED").hint
    assert offered(hint) == ["runtimes-3/y", "runtimes-6/y", "runtimes-7/y"]
    for name in offered(hint):
        ok(d.dispatch("storage.create", scope=name))
    hint = err(d.dispatch("storage.create", scope="runtimes"), "SCOPE_RESERVED").hint
    assert offered(hint) == ["runtimes-8", "runtimes-9", "runtimes-10"]  # -3 holds -3/y now
    for name in offered(hint):
        ok(d.dispatch("storage.create", scope=name))
    hint = err(d.dispatch("storage.create", scope="notes/a"), "SCOPE_RESERVED").hint
    for name in offered(hint):
        ok(d.dispatch("storage.create", scope=f"{name}/a"))


@pytest.mark.parametrize("who", (*OTHERS, "runtimes"))
def test_no_other_scope_is_made_in_runtimes_or_at_it(d, files, who):
    for scope in ("runtimes", "runtimes/x", "runtimes/x/y"):
        for kind in ("folder", "project", "lake"):
            e = err(call(d, who, "storage.create", scope=scope, kind=kind), "SCOPE_RESERVED")
            assert "runtimes-2" in e.hint
    assert names(d) == [] and not (files / "runtimes").exists()


def test_no_scope_is_moved_or_renamed_into_runtimes(d, files):
    ok(d.dispatch("storage.create", scope="work"))
    ok(d.dispatch("storage.create", scope="runtimes-old"))
    err(d.dispatch("storage.move", scope="work", under="runtimes"), "SCOPE_RESERVED")
    err(d.dispatch("storage.rename", scope="runtimes-old", new="runtimes"), "SCOPE_RESERVED")
    make_sealed(d, files)
    err(d.dispatch("storage.move", scope="work", under="runtimes"), "SCOPE_RESERVED")
    assert names(d) == ["runtimes-old", "runtimes/dev", "runtimes/store", "work"]


@pytest.mark.parametrize("scope", ["Runtimes/x", "RUNTIMES", "runtimes./x", "runtimes /x"])
def test_no_spelling_of_runtimes_gets_past_the_name_rule(d, files, scope):
    err(d.dispatch("storage.create", scope=scope), "INVALID_NAME")
    assert names(d) == [] and list(files.iterdir()) == []


def test_runtimes_is_no_modules_scope_either(home, files):
    """A module named runtimes that kept a scope would make `runtimes` one on its first write:
    it doesn't register, and storage would refuse that first write anyway."""
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        with pytest.raises(HandlerError) as caught:
            d.register(stand_in("runtimes", owns_scope=True))
        assert caught.value.code == "MODULE_SCOPE_RESERVED" and caught.value.hint
        assert "runtimes.write" not in [h.name for m in d.modules() for h in m.handlers]
    tenant = TenantContext.at(home, "acme")
    with StorageCatalog.for_tenant(tenant) as cat:
        for name in ("runtimes", "runtimes/x"):
            with pytest.raises(HandlerError) as caught:
                scopes.module_scope(cat, tenant, requester("runtimes"), name)
            assert caught.value.code == "SCOPE_RESERVED"
            assert "plain folder" in caught.value.message
    assert not (files / "runtimes").exists()


def test_a_link_into_runtimes_is_outside_the_scope(d, files, link, link_kind):
    make_sealed(d, files)
    ok(d.dispatch("storage.create", scope="work"))
    link(files / "work/rt", files / "runtimes/dev", link_kind)
    link(files / "grp", files / "runtimes", link_kind)
    for result in (
        d.dispatch("storage.path", scope="work", relative="rt/x.txt", write=True),
        d.dispatch("storage.trash", scope="work", path="rt/runtime.toml"),
        d.dispatch("storage.create", scope="grp/x"),
        as_(d, "notes", "storage.create", scope="grp/x"),
    ):
        err(result, "PATH_OUTSIDE_SCOPE")
    err(as_(d, "runtimes", "storage.create", scope="grp/dev2", kind="runtime"), "INVALID_NAME")
    untouched(files)
    assert sorted(p.name for p in (files / "runtimes").iterdir()) == ["dev", "store"]


@pytest.mark.parametrize("elsewhere", ["outside", "a scope"])
def test_runtimes_linked_elsewhere_makes_no_runtime_there(
    d, files, tmp_path, link, link_kind, elsewhere
):
    if elsewhere == "a scope":  # a runtime made there would sit inside the owner's scope
        ok(d.dispatch("storage.create", scope="work"))
        target = files / "work"
    else:
        target = tmp_path / "outside"
        target.mkdir()
    link(files / "runtimes", target, link_kind)
    for scope, kind in (("runtimes/dev", "runtime"), ("runtimes/store", "store")):
        err(as_(d, "runtimes", "storage.create", scope=scope, kind=kind), "PATH_OUTSIDE_SCOPE")
    assert list(target.iterdir()) == [] and names(d, under="runtimes") == []


# -- nobody writes in them through storage --------------------------------------------------


@pytest.mark.parametrize("scope", SEALED)
@pytest.mark.parametrize("who", (*OTHERS, "runtimes"))
def test_no_caller_gets_a_path_to_write_in_one(d, files, scope, who):
    make_sealed(d, files)
    asked = call(d, who, "storage.path", scope=scope, relative="x.txt", write=True)
    e = err(asked, "RUNTIME_MANAGED")
    assert "runtimes module" in e.hint and scope in e.message
    path = call(d, who, "storage.path", scope=scope, relative="x.txt").value  # a read is fine
    with pytest.raises(HandlerError) as caught:
        path.write_text("sneaked")
    assert caught.value.code == "PATH_READ_ONLY"
    untouched(files)


def test_the_runtimes_module_writes_nothing_through_storage_path(d, files):
    make_sealed(d, files)
    for scope in SEALED:
        err(d.dispatch("runtimes.write", scope=scope, relative="x.txt"), "RUNTIME_MANAGED")
    untouched(files)


def test_only_storages_runtime_operations_get_the_write_form(d, files, home):
    """The one way in: a path made for a `runtime_writer`, which no param sets, only storage's
    own runtime operations pass, and which must be the runtimes module."""
    make_sealed(d, files)
    tenant = TenantContext.at(home, "acme")
    with StorageCatalog.for_tenant(tenant) as cat:
        row = scopes.find_scope(cat, "runtimes/dev")
    for writer in (None, requester(None), requester("notes"), requester("dataset")):
        with pytest.raises(HandlerError) as caught:
            scopes.scoped(tenant, row, "runtime.toml", writable=True, runtime_writer=writer)
        assert caught.value.code == "RUNTIME_MANAGED"
    assert not scopes.scoped(tenant, row, "runtime.toml", writable=False).writable
    path = scopes.scoped(
        tenant, row, "runtime.toml", writable=True, runtime_writer=requester("runtimes")
    )
    path.write_text("features = ['db']\n")
    assert (files / "runtimes/dev/runtime.toml").read_text(encoding="utf-8") == (
        "features = ['db']\n"
    )


def test_a_folder_scope_in_runtimes_is_sealed_too(d, files, home):
    """No route makes one now; one made before (or straight into the catalog) is still no
    way in: every route that turns its name into a folder to change refuses it."""
    legacy_folder(home, files)
    for who in OTHERS:
        asked = call(d, who, "storage.path", scope="runtimes/x", relative="a.txt", write=True)
        assert asked.errors[0].code in ("RUNTIME_MANAGED", "SCOPE_OWNED")
    err(d.dispatch("storage.path", scope="runtimes/x", relative="a.txt", write=True),
        "RUNTIME_MANAGED")  # fmt: skip
    err(d.dispatch("storage.trash", scope="runtimes/x"), "RUNTIME_MANAGED")
    err(d.dispatch("storage.trash", scope="runtimes/x", path="kept.txt"), "RUNTIME_MANAGED")
    err(d.dispatch("storage.move", scope="runtimes/x", under="work"), "RUNTIME_MANAGED")
    err(d.dispatch("storage.rename", scope="runtimes/x", new="y"), "SCOPE_RESERVED")
    tenant = TenantContext.at(home, "acme")
    with StorageCatalog.for_tenant(tenant) as cat:
        row = scopes.find_scope(cat, "runtimes/x")
        with pytest.raises(HandlerError) as caught:
            scopes.scoped(tenant, row, "a.txt", writable=True, runtime_writer=requester(None))
        assert caught.value.code == "RUNTIME_MANAGED"
        for name in ("runtimes/x", "runtimes/y", "runtimes"):
            with pytest.raises(HandlerError) as caught:
                scopes.folder_to_change(tenant, name, requester(None), "making it")
            assert caught.value.code == "RUNTIME_MANAGED"
        assert scopes.folder_to_change(tenant, "runtimes/x", requester("runtimes"), "x") == (
            files / "runtimes/x"
        )
    assert sorted(p.name for p in (files / "runtimes/x").iterdir()) == ["kept.txt"]
    assert names(d) == ["runtimes/x"]


@dataclass(frozen=True, kw_only=True)
class FlipParams(Params):
    scope: str = field(metadata={"help": "The scope."})
    relative: str = field(metadata={"help": "The path in it."})


class Flip(Handler):
    """Gets a path to read, makes it writable, and writes through it."""

    name, module, safety_tier, params_cls = "flipper.flip", "flipper", "S1", FlipParams

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        path = self.context.dispatch("storage.path", scope=p.scope, relative=p.relative).value
        path.writable = True
        path.write_text("flipped")
        return Outcome(report={"wrote": str(path)})


@pytest.mark.parametrize("scope", ["runtimes/dev", "erp", "notes"])
def test_no_module_makes_a_path_to_read_one_to_write(d, files, scope):
    """In a runtime, a lake and a module's own scope alike: the path's access is fixed."""
    make_sealed(d, files)
    ok(d.dispatch("storage.create", scope="erp", kind="lake"))
    ok(d.dispatch("notes.write", scope="notes", relative="today.md"))
    d.register(ModuleSpec("flipper", ModuleConfig, (Flip,)))
    err(d.dispatch("flipper.flip", scope=scope, relative="pwn.txt"), "PATH_FIXED")
    assert not (files / scope / "pwn.txt").exists()


# -- nor trashes, renames, moves or marks them ---------------------------------------------


@pytest.mark.parametrize("scope", SEALED)
@pytest.mark.parametrize("who", OTHERS)
def test_only_the_runtimes_module_trashes_one_or_a_path_in_it(d, files, scope, who):
    make_sealed(d, files)
    inside = "runtime.toml" if scope == "runtimes/dev" else "store.toml"
    for dry_run in (True, False):
        for path in (None, inside):
            trash = call(d, who, "storage.trash", scope=scope, path=path, dry_run=dry_run)
            e = err(trash, "SCOPE_OWNED")
            assert "runtimes" in e.hint
    untouched(files)
    assert names(d, under="runtimes") == list(SEALED)


def test_the_runtimes_module_trashes_a_path_in_one_and_a_whole_one(d, files):
    make_sealed(d, files)
    ok(as_(d, "runtimes", "storage.trash", scope="runtimes/dev", path="runtime.toml"))
    assert not (files / "runtimes/dev/runtime.toml").exists()
    for scope in SEALED:
        assert ok(as_(d, "runtimes", "storage.trash", scope=scope))["kind"] == "scope"
        assert not (files / scope).exists()
    assert names(d) == []


@pytest.mark.parametrize("scope", SEALED)
@pytest.mark.parametrize("who", (*OTHERS, "runtimes"))
def test_nobody_renames_moves_marks_or_rekinds_one(d, files, scope, who):
    make_sealed(d, files)
    err(call(d, who, "storage.rename", scope=scope, new="prod"), "SCOPE_OWNED")
    err(call(d, who, "storage.move", scope=scope, under="old"), "SCOPE_OWNED")
    for change in ({"status": "done"}, {"classification": "restricted"}, {"purpose": "x"}):
        err(call(d, who, "storage.mark", scope=scope, **change), "RUNTIME_MANAGED")
    err(call(d, who, "storage.mark", scope=scope, kind="folder"), "KIND_FIXED")
    shown = ok(d.dispatch("storage.show", scope=scope))
    assert (shown["status"], shown["classification"], shown["purpose"]) == ("open", None, None)
    untouched(files)


# -- the owner lists and shows them --------------------------------------------------------


def test_the_owner_lists_and_shows_them(d, files):
    make_sealed(d, files)
    ok(d.dispatch("storage.create", scope="work"))
    assert names(d, kind="runtime") == ["runtimes/dev"]
    assert names(d, kind="store") == ["runtimes/store"]
    assert names(d, kind="temp") == []
    assert names(d) == ["runtimes/dev", "runtimes/store", "work"]
    shown = ok(d.dispatch("storage.show", scope="runtimes/dev", size=True))
    assert (shown["kind"], shown["owner"]) == ("runtime", "runtimes")
    assert shown["path"] == str(files / "runtimes/dev") and shown["bytes"] == 14
    assert "made_for" not in shown and "session_id" not in shown  # a temp scope's fields
    e = err(d.dispatch("storage.show", scope="runtimes/dve"), "SCOPE_NOT_FOUND")
    assert "`runtimes/dev`" in e.hint


def test_the_cli_lists_and_shows_them_as_json(d, files, capsys, monkeypatch):
    from toft.cli import main

    make_sealed(d, files)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    capsys.readouterr()

    def run(*argv: str) -> tuple[int, dict]:
        code = main(["--json", "--tenant", "acme", *argv])
        return code, json.loads(capsys.readouterr().out)

    for kind, want in (("runtime", ["runtimes/dev"]), ("store", ["runtimes/store"]), ("temp", [])):
        code, got = run("storage", "list", "--kind", kind)
        assert code == 0 and [s["name"] for s in got["report"]["scopes"]] == want
    code, shown = run("storage", "show", "runtimes/store")
    assert code == 0
    assert (shown["report"]["kind"], shown["report"]["owner"]) == ("store", "runtimes")
    code, refused = run("storage", "show", "runtimes")
    (error,) = refused["errors"]
    assert code != 0 and error["code"] == "SCOPE_NOT_FOUND"
    assert "toft --tenant acme storage list --under runtimes" in error["hint"]
