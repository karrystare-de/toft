"""Runtime and store scopes: sealed scopes only the runtimes module makes, `runtimes/<name>`
and the package store `runtimes/store`, side by side in `runtimes/`, a plain folder that is no
scope. Nobody writes in them through storage but storage's own runtime operations; the owner
lists and shows them and nothing more. `runtimes` here is a stand-in module (conftest's
`stand_in`), so its calls carry `caller == "runtimes"`."""

from __future__ import annotations

import json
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
from toft.storage.catalog import StorageCatalog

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


def test_runtimes_is_a_plain_folder_holding_them_side_by_side(d, files):
    make_sealed(d, files)
    e = err(d.dispatch("storage.show", scope="runtimes"), "SCOPE_NOT_FOUND")
    assert "toft storage list --under runtimes" in e.hint
    err(d.dispatch("storage.path", scope="runtimes", relative="dev"), "SCOPE_NOT_FOUND")
    assert names(d, under="runtimes") == ["runtimes/dev", "runtimes/store"]
    assert sorted(p.name for p in (files / "runtimes").iterdir()) == ["dev", "store"]


@pytest.mark.parametrize("parent", SEALED)
@pytest.mark.parametrize("who", (*OTHERS, "runtimes"))
def test_a_scope_inside_a_runtime_or_the_store_is_scope_nested(d, files, parent, who):
    make_sealed(d, files)
    for kind in ("folder", "project", "lake"):
        err(call(d, who, "storage.create", scope=f"{parent}/x", kind=kind), "SCOPE_NESTED")
    ok(d.dispatch("storage.create", scope="work"))
    err(call(d, who, "storage.move", scope="work", under=parent), "SCOPE_NESTED")
    untouched(files)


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
    """A module named runtimes that kept a scope would make `runtimes` one on its first write."""
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        d.register(STORAGE)
        d.register(stand_in("runtimes", owns_scope=True))
        e = err(d.dispatch("runtimes.write", scope="runtimes", relative="x.txt"), "SCOPE_RESERVED")
        assert "plain folder" in e.message
        assert names(d) == [] and not (files / "runtimes").exists()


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
    """The one way in: a path made with `env_write`, which no param sets and only storage's own
    runtime operations pass, after they checked the caller is the runtimes module."""
    make_sealed(d, files)
    tenant = TenantContext.at(home, "acme")
    with StorageCatalog.for_tenant(tenant) as cat:
        row = scopes.find_scope(cat, "runtimes/dev")
    with pytest.raises(HandlerError) as caught:
        scopes.scoped(tenant, row, "runtime.toml", writable=True)
    assert caught.value.code == "RUNTIME_MANAGED"
    path = scopes.scoped(tenant, row, "runtime.toml", writable=True, env_write=True)
    path.write_text("features = ['db']\n")
    assert (files / "runtimes/dev/runtime.toml").read_text(encoding="utf-8") == (
        "features = ['db']\n"
    )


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
    assert "toft storage list --under runtimes" in error["hint"]
