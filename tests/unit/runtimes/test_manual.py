"""Runtimes made by hand (ticket 26): create, install, uninstall, reset, download, list and
show, through a fake storage module that records every operation. The runtimes module never
touches a folder, runs uv or starts a process itself: it dispatches storage."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pytest

import toft.runtimes as runtimes_package
from toft.artifacts import MODULE as ARTIFACTS
from toft.contracts import Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import toft_version
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request
from toft.runs import MODULE as RUNS
from toft.runs import RunHistory, RunsConfig
from toft.runtimes import MODULE as RUNTIMES
from toft.runtimes import common as runtimes_common
from toft.runtimes import handlers as runtimes_handlers
from toft.runtimes import locks
from toft.runtimes.catalog import RuntimeCatalog, RuntimeRow
from toft.runtimes.configs import RuntimesConfig
from toft.session import Session
from toft.sessions import MODULE as SESSIONS
from toft.storage import MODULE as STORAGE

from .conftest import (
    BUILT_AT,
    DEV,
    RESET_AT,
    STORE,
    Defined,
    acme,
    err,
    failure,
    fake_storage,
    ok,
    row,
)


def listed(d) -> dict[str, dict]:
    return {r["name"]: r for r in ok(d.dispatch("runtimes.list"))["runtimes"]}


# -- create, install, uninstall ---------------------------------------------------------------


def test_create_makes_the_store_the_scope_the_row_and_the_artifact(d, storage):
    res = d.dispatch("runtimes.create", name="dev", features=["db[oracle]"])
    got = ok(res)
    assert got["name"] == "dev" and got["scope"] == DEV and got["status"] == "ready"
    assert got["features"] == ["db[oracle]"] and got["packages"] == []
    # the store first, then the runtime's scope, its install, and what it now holds
    assert storage.ops() == [
        "storage.show",
        "storage.create",
        "storage.create",
        "storage.env_add",
        "storage.env_status",
    ]
    assert [c[2]["scope"] for c in storage.calls if c[0] == "storage.create"] == [STORE, DEV]
    assert storage.scopes == {STORE: "store", DEV: "runtime"}  # no scope of the module's own
    assert storage.last("storage.env_add")["features"] == ("db[oracle]",)
    assert {caller for _, caller, _ in storage.calls} == {"runtimes"}
    # its artifact: type runtime, owned by the runtimes module, touched by this run
    art = ok(d.dispatch("artifacts.get", type="runtime", name="dev"))
    assert art["module"] == "runtimes" and art["id"] == got["artifact_id"]
    assert res.artifacts == (got["artifact_id"],)
    # the catalog row
    r = row("dev")
    assert (r.status, r.made_by, r.made_for) == ("ready", "manual", None)
    assert r.scope == DEV and r.features == ("db[oracle]",) and r.packages == ()
    assert r.toft_version == toft_version() and r.built_at == BUILT_AT
    assert r.expires_at is None and r.last_used_at is None and r.last_error_code is None
    assert datetime.fromisoformat(r.created_at).tzinfo is not None

    # a second runtime finds the store: no second store
    ok(d.dispatch("runtimes.create", name="erp"))
    creates = [c[2] for c in storage.calls if c[0] == "storage.create"]
    assert [(c["scope"], c["kind"]) for c in creates] == [
        (STORE, "store"),
        (DEV, "runtime"),
        ("runtimes/erp", "runtime"),
    ]
    assert storage.last("storage.env_add")["features"] == ()  # toft only

    # the same name again: refused before storage is asked anything
    calls = len(storage.calls)
    e = err(d.dispatch("runtimes.create", name="dev"), "RUNTIME_EXISTS")
    assert "toft runtimes install dev" in e.hint
    assert len(storage.calls) == calls


def test_install_feature_marks_runnable(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    got = ok(d.dispatch("runtimes.install", name="dev", features=["db[oracle]"]))
    assert storage.last("storage.env_add") == {
        "scope": DEV,
        "features": ("db[oracle]",),
        "packages": (),
        "expires_after_days": None,
    }
    assert got["features"] == ["db[oracle]"] and got["added"] == ["db[oracle]"]
    assert row("dev").features == ("db[oracle]",) and row("dev").status == "ready"
    # several at once, as the CLI passes them (a JSON list), normalized
    ok(d.dispatch("runtimes.install", name="dev", features=["DATASET", "db[postgres,run]"]))
    assert storage.last("storage.env_add")["features"] == ("dataset", "db[postgres]")
    assert listed(d)["dev"]["features"] == ["dataset", "db[oracle,postgres]"]
    # an internal plugin (echo, for tests) installs too: it is only left out of the catalog
    ok(d.dispatch("runtimes.install", name="dev", features=("echo",)))
    assert "echo" in row("dev").features


def test_install_kit_maps_to_toolkit_feature(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    got = ok(d.dispatch("runtimes.install", name="dev", kit=["fixedwidth"]))
    assert storage.last("storage.env_add")["features"] == ("toolkit[fixedwidth]",)
    assert got["features"] == ["toolkit[fixedwidth]"]
    assert row("dev").features == ("toolkit[fixedwidth]",)
    ok(d.dispatch("runtimes.install", name="dev", kit=["activemq", "csvdoctor"]))
    assert storage.last("storage.env_add")["features"] == (
        "toolkit[activemq]",
        "toolkit[csvdoctor]",
    )
    # a kit named as a feature is the same thing
    ok(d.dispatch("runtimes.install", name="dev", features=["toolkit[csvdoctor]"]))
    assert storage.last("storage.env_add")["features"] == ("toolkit[csvdoctor]",)
    e = err(d.dispatch("runtimes.install", name="dev", kit=["fixedwidht"]), "FEATURE_UNKNOWN")
    assert "fixedwidth" in e.hint and "toft runtimes plugins --kind kit" in e.hint


def test_install_package_marks_nothing_and_not_pinned(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    got = ok(d.dispatch("runtimes.install", name="dev", package=["requests>=2", "pyarrow>=20"]))
    assert storage.last("storage.env_add")["features"] == ()
    assert storage.last("storage.env_add")["packages"] == ("requests>=2", "pyarrow>=20")
    assert got["packages"] == ["requests>=2", "pyarrow>=20"]
    r = row("dev")
    assert r.features == ("db",)  # a plain library marks nothing as runnable
    assert r.packages == ("requests>=2", "pyarrow>=20")
    shown = ok(d.dispatch("runtimes.show", name="dev"))
    assert shown["packages"] == [
        {"package": "requests>=2", "lock": "not pinned"},
        {"package": "pyarrow>=20", "lock": "pinned"},  # the workspace lock pins pyarrow
    ]
    assert storage.ops()[-1] == "storage.env_status"
    assert {"name": "requests", "version": "1.0"} in shown["installed"]
    assert shown["features"] == ["db"] and shown["status"] == "ready"


def test_unknown_feature_hint(d, storage):
    e = err(d.dispatch("runtimes.create", name="dev", features=["db[oracel]"]), "FEATURE_UNKNOWN")
    assert "db[oracle]" in e.hint and "db[postgres]" in e.hint
    assert storage.calls == [] and row("dev") is None  # nothing made
    e = err(d.dispatch("runtimes.create", name="dev", features=["datset"]), "FEATURE_UNKNOWN")
    assert "Did you mean dataset?" in e.hint and "toft runtimes plugins" in e.hint
    # a kit given as a feature: the hint says how to name it
    e = err(d.dispatch("runtimes.create", name="dev", features=["fixedwidth"]), "FEATURE_UNKNOWN")
    assert "--kit fixedwidth" in e.hint
    ok(d.dispatch("runtimes.create", name="dev"))
    calls = len(storage.calls)
    e = err(d.dispatch("runtimes.install", name="dev", features=["nope"]), "FEATURE_UNKNOWN")
    assert "toft runtimes plugins" in e.hint
    e = err(d.dispatch("runtimes.install", name="dev", kit=["csvdoctr"]), "FEATURE_UNKNOWN")
    assert "csvdoctor" in e.hint
    err(d.dispatch("runtimes.install", name="dev", features=["db oracle"]), "INVALID_PARAMS")
    # outside the CLI a list param takes a list: one plain string is refused, not split
    err(d.dispatch("runtimes.install", name="dev", features="db"), "INVALID_PARAMS")
    assert len(storage.calls) == calls and row("dev").status == "ready"
    # an unknown runtime: the close name, and how to make one
    e = err(d.dispatch("runtimes.install", name="deb", features=["db"]), "RUNTIME_NOT_FOUND")
    assert "Did you mean dev?" in e.hint and "toft runtimes create deb" in e.hint


def test_an_unknown_runtime_named_against_the_rule_is_not_repeated(d):
    e = err(d.dispatch("runtimes.show", name="Pass w0rd!"), "RUNTIME_NOT_FOUND")
    assert "w0rd" not in e.message + e.hint
    assert "toft runtimes create NAME" in e.hint


def test_uninstall_removes_through_env_remove(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db[oracle,postgres]", "dataset"]))
    ok(d.dispatch("runtimes.install", name="dev", kit=["csvdoctor"], package=["requests"]))
    got = ok(
        d.dispatch(
            "runtimes.uninstall", name="dev", features=["db[oracle]"], kit=["csvdoctor"],
            package=["requests"],
        )
    )  # fmt: skip
    assert storage.last("storage.env_remove") == {
        "scope": DEV,
        "features": ("db[oracle]", "toolkit[csvdoctor]"),
        "packages": ("requests",),
    }
    assert got["removed"] == ["db[oracle]", "toolkit[csvdoctor]", "requests"]
    # the extras named go; the plugin stays (storage's rule): toolkit without csvdoctor
    assert row("dev").features == ("dataset", "db[postgres]", "toolkit")
    assert row("dev").packages == ()
    # a feature the checkout no longer has still uninstalls: storage says what it holds
    err(d.dispatch("runtimes.uninstall", name="dev", features=["gone"]), "NOT_IN_RUNTIME")


def files_of(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_nothing_in_the_module_starts_a_process(make_d, storage, checkout, monkeypatch):
    d = make_d(history=False)  # the module's own writes only: no run history

    def no_process(*args, **kwargs):
        raise AssertionError("the runtimes module started a process")

    monkeypatch.setattr(subprocess, "Popen", no_process)
    monkeypatch.setattr(subprocess, "run", no_process)
    monkeypatch.setattr(os, "system", no_process)
    if hasattr(os, "startfile"):  # Windows only
        monkeypatch.setattr(os, "startfile", no_process)
    home_before, checkout_before = files_of(toft_home()), files_of(checkout)
    ok(d.dispatch("runtimes.plugins"))
    ok(d.dispatch("runtimes.create", name="dev", features=["db[oracle]"], expires_after=5))
    ok(d.dispatch("runtimes.install", name="dev", features=["dataset"], kit=["csvdoctor"]))
    ok(d.dispatch("runtimes.install", name="dev", package=["requests"]))
    ok(d.dispatch("runtimes.uninstall", name="dev", features=["db[oracle]"], package=["requests"]))
    ok(d.dispatch("runtimes.reset", name="dev"))
    ok(d.dispatch("runtimes.download", features=["db"]))
    ok(d.dispatch("runtimes.list"))
    ok(d.dispatch("runtimes.show", name="dev"))
    # every change is one of storage's operations, asked as the runtimes module
    assert {"storage.env_add", "storage.env_remove", "storage.env_reset"} <= set(storage.ops())
    assert {caller for _, caller, _ in storage.calls} == {"runtimes"}
    # outside the runtimes catalog, the artifact catalog it registers its runtime in and
    # the runtime's lock folder (in the tenant's temp folder), nothing in TOFT_HOME and
    # nothing in the checkout changed: every change is the fake storage's
    home_after = files_of(toft_home())
    changed = {
        k for k in home_before.keys() | home_after.keys() if home_before.get(k) != home_after.get(k)
    }
    catalogs = "tenants/acme/catalogs/"
    lock_folder = "tenants/acme/temp/runtimes/dev/"
    own = (catalogs + "runtimes.sqlite", catalogs + "artifacts.sqlite", lock_folder)
    assert changed and all(k.startswith(own) for k in changed), sorted(changed)
    assert files_of(checkout) == checkout_before


def process_calls(source: str) -> list[str]:
    """What in `source` could start a process or copy files: an import of subprocess or
    shutil, or os.system / os.startfile / os.popen / os.exec* / os.spawn*."""
    found = []
    for node in ast.walk(ast.parse(source)):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or "", *(f"{node.module}.{a.name}" for a in node.names)]
        elif isinstance(node, ast.Attribute) and getattr(node.value, "id", None) == "os":
            names = [f"os.{node.attr}"]
        found += [
            n
            for n in names
            if n.split(".")[0] in ("subprocess", "shutil")
            or n in ("os.system", "os.startfile", "os.popen")
            or n.startswith(("os.exec", "os.spawn"))
        ]
    return found


def test_the_runtimes_module_has_no_way_to_start_a_process():
    assert process_calls("import subprocess\nfrom os import system\nos.spawnl(1)") == [
        "subprocess",
        "os.system",
        "os.spawnl",
    ]
    folder = Path(runtimes_package.__file__).parent
    for path in sorted(folder.rglob("*.py")):
        assert process_calls(path.read_text(encoding="utf-8")) == [], path.name


# -- what the design settles (Task 14) ---------------------------------------------------------


def test_create_makes_the_store_only_when_it_is_missing(d, storage):
    storage.scopes[STORE] = "store"  # made by an earlier runtime
    ok(d.dispatch("runtimes.create", name="dev"))
    creates = [c[2]["scope"] for c in storage.calls if c[0] == "storage.create"]
    assert creates == [DEV]
    # a store that can't be looked at stops the create before the runtime is made
    storage.fail["storage.show"] = failure("CATALOG_BUSY", ErrorCategory.RESOURCE)
    err(d.dispatch("runtimes.create", name="erp"), "CATALOG_BUSY")
    assert "runtimes/erp" not in storage.scopes and row("erp") is None


def test_a_create_storage_failed_keeps_the_runtime_broken_and_says_how_to_finish_it(d, storage):
    storage.fail["storage.env_add"] = failure("UV_FAILED")
    e = err(d.dispatch("runtimes.create", name="dev", features=["db[oracle]"]), "UV_FAILED")
    assert e.hint.startswith("fix UV_FAILED")  # storage's own fix first
    assert "kept" in e.hint and 'toft runtimes install dev "db[oracle]"' in e.hint
    assert "expiry" not in e.hint  # none was asked for
    r = row("dev")
    assert (r.status, r.last_error_code) == ("broken", "UV_FAILED")
    assert ok(d.dispatch("artifacts.get", type="runtime", name="dev"))["module"] == "runtimes"
    assert listed(d)["dev"]["last_error_code"] == "UV_FAILED"
    # once the cause is gone, the command in the hint finishes it
    del storage.fail["storage.env_add"]
    ok(d.dispatch("runtimes.install", name="dev", features=["db[oracle]"]))
    r = row("dev")
    assert (r.status, r.last_error_code, r.features) == ("ready", None, ("db[oracle]",))


def test_a_failed_create_s_hint_names_its_features_as_words_and_its_expiry(d, storage):
    storage.fail["storage.env_add"] = failure("UV_FAILED")
    e = err(
        d.dispatch(
            "runtimes.create", name="erp", features=["db[oracle]", "dataset"], expires_after=5
        ),
        "UV_FAILED",
    )
    assert 'toft runtimes install erp "db[oracle]" dataset --expires-after 5' in e.hint
    assert '["' not in e.hint and "expiry (5 days) was not set" in e.hint


@pytest.mark.parametrize(
    ("before", "code", "after"),
    [
        # what storage refuses before it changes anything keeps the status it had
        *(("ready", code, "ready") for code in sorted(runtimes_handlers.REFUSED_FIRST)),
        ("broken", "ENV_CONFLICT", "broken"),
        # anything else may have left it half-changed
        ("ready", "PATH_TOO_LONG", "broken"),
        ("ready", "UV_FAILED", "broken"),
    ],
)
def test_a_failed_change_keeps_or_breaks_the_runtime(d, storage, before, code, after):
    ok(d.dispatch("runtimes.create", name="dev"))
    if before == "broken":
        storage.fail["storage.env_add"] = failure("UV_FAILED")
        err(d.dispatch("runtimes.install", name="dev", package=["attrs"]), "UV_FAILED")
    storage.fail["storage.env_add"] = failure(code, ErrorCategory.CONFLICT)
    err(d.dispatch("runtimes.install", name="dev", package=["requests"]), code)
    assert (row("dev").status, row("dev").last_error_code) == (after, code)


@pytest.mark.parametrize("op", ["env_add", "env_remove", "env_reset"])
@pytest.mark.parametrize(
    ("code", "changed", "after"),
    [
        ("UV_TOO_OLD", False, "ready"),
        ("NOT_INSTALLED", False, "ready"),
        ("HASH_MISMATCH", False, "ready"),
        ("UV_FAILED", False, "ready"),
        ("HASH_MISMATCH", True, "broken"),
        ("ENV_CONFLICT", True, "broken"),  # a reset had deleted the venv by then
        ("UV_FAILED", True, "broken"),
    ],
)
def test_what_storage_says_it_changed_decides_and_not_the_code(
    d, storage, op, code, changed, after
):
    ok(
        d.dispatch(
            "runtimes.create",
            name="dev",
            features=["db"],
        )
    )
    storage.fail[f"storage.{op}"] = failure(code)
    storage.changed[f"storage.{op}"] = changed
    ask, given = {
        "env_add": ("install", {"package": ["requests"]}),
        "env_remove": ("uninstall", {"features": ["db"]}),
        "env_reset": ("reset", {}),
    }[op]
    e = err(d.dispatch(f"runtimes.{ask}", name="dev", **given), code)
    assert e.hint.startswith(f"fix {code}") and "child run" in e.hint
    assert (row("dev").status, row("dev").last_error_code) == (after, code)


def test_a_feature_the_checkout_has_no_more_is_taken_out_by_the_command_the_hint_names(
    d, storage, checkout
):
    ok(d.dispatch("runtimes.create", name="dev", features=["db[oracle]", "dataset"]))
    shutil.rmtree(checkout / "plugins/dataset")
    e = err(d.dispatch("runtimes.install", name="dev", features=["dataset"]), "FEATURE_UNKNOWN")
    assert "toft runtimes uninstall dev dataset" in e.hint
    e = err(d.dispatch("runtimes.test", name="dev", plugin="dataset"), "FEATURE_UNKNOWN")
    assert "toft runtimes uninstall dev dataset" in e.hint
    e = err(d.dispatch("runtimes.install", name="dev", features=["nope"]), "FEATURE_UNKNOWN")
    assert "uninstall" not in e.hint  # it never had that one
    ok(d.dispatch("runtimes.uninstall", name="dev", features=["dataset"]))
    assert row("dev").features == ("db[oracle]",)


def test_an_interrupted_change_never_leaves_a_runtime_building(d, storage, monkeypatch):
    ok(d.dispatch("runtimes.create", name="dev"))

    def stop(*_args):
        raise KeyboardInterrupt

    storage.hooks["storage.env_add"] = stop
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("runtimes.install", name="dev", package=["requests"])
    assert (row("dev").status, row("dev").last_error_code) == ("broken", "INTERRUPTED")
    # a create stopped after its row was written, before env_add
    monkeypatch.setattr(runtimes_handlers.Create, "register", stop)
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("runtimes.create", name="erp")
    assert (row("erp").status, row("erp").last_error_code) == ("broken", "INTERRUPTED")


def test_a_bug_in_storage_marks_the_runtime_broken(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))

    def bug():
        raise RuntimeError("boom")

    storage.hooks["storage.env_add"] = bug
    err(d.dispatch("runtimes.install", name="dev", package=["requests"]), "UNEXPECTED_ERROR")
    assert (row("dev").status, row("dev").last_error_code) == ("broken", "UNEXPECTED_ERROR")


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (HandlerError(ErrorCategory.EXTERNAL, "UV_FAILED", "m", "h"), "UV_FAILED"),
        (RuntimeError("boom"), "UNEXPECTED_ERROR"),  # the code its run records
        (KeyboardInterrupt(), "INTERRUPTED"),
        (SystemExit(1), "INTERRUPTED"),
    ],
)
def test_the_code_a_failed_change_records(exc, code):
    assert runtimes_common.failure_code(exc) == code


def test_a_change_storage_made_but_could_not_read_back_is_not_broken(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    storage.fail["storage.env_status"] = failure("BAD_RUNTIME_TOML", ErrorCategory.INVALID_INPUT)
    res = d.dispatch("runtimes.install", name="dev", package=["requests"])
    got = ok(res)  # the install itself worked
    assert [w.code for w in res.warnings] == ["RUNTIME_UNREAD"]
    assert "BAD_RUNTIME_TOML" in res.warnings[0].message
    assert res.warnings[0].hint.startswith("fix BAD_RUNTIME_TOML")  # storage's own fix
    r = row("dev")
    assert (r.status, r.last_error_code) == ("ready", None)
    assert r.features == ("db",) and r.packages == ("requests",)  # env_add's own report
    assert r.built_at == BUILT_AT and got["packages"] == ["requests"]


def test_a_changes_own_warnings_are_passed_on(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    stale = Issue("STORE_USERS_STALE", "store.toml could not be updated", "Nothing to fix now")
    storage.status_warnings[DEV] = [Issue("LOCK_UNREADABLE", "uv.lock can't be read", "reset")]
    original = fake_storage(storage)
    add = next(h for h in original.handlers if h.name == "storage.env_add")

    class WarnedAdd(add):
        def on_handle(self, request: Request) -> Outcome:
            done = super().on_handle(request)
            return Outcome(report=done.report, warnings=(stale,))

    spec = ModuleSpec(
        "storage",
        original.config_cls,
        tuple(WarnedAdd if h is add else h for h in original.handlers),
    )
    with Dispatcher(acme(), {}, NullRunStore()) as other:
        for s in (spec, RUNTIMES, SESSIONS, ARTIFACTS):
            other.register(s)
        res = other.dispatch("runtimes.install", name="dev", package=["requests"])
    ok(res)
    assert [w.code for w in res.warnings] == ["STORE_USERS_STALE"]
    shown = d.dispatch("runtimes.show", name="dev")
    assert [w.code for w in shown.warnings] == ["LOCK_UNREADABLE"]  # storage's, passed on


def test_a_change_registers_a_missing_runtime_artifact(d, storage):
    """A create whose artifact could not be registered is repaired by the next change."""
    d.register(OTHER)
    ok(d.dispatch("other.call", op="artifacts.register", args={"type": "runtime", "name": "dev"}))
    e = err(d.dispatch("runtimes.create", name="dev"), "ARTIFACT_EXISTS")
    assert "kept" in e.hint and row("dev").status == "broken"
    theirs = ok(d.dispatch("artifacts.get", type="runtime", name="dev"))
    ok(d.dispatch("artifacts.set_status", id=theirs["id"], status="archived"))
    res = d.dispatch("runtimes.install", name="dev")
    got = ok(res)
    mine = ok(d.dispatch("artifacts.get", type="runtime", name="dev"))
    assert (mine["module"], mine["status"]) == ("runtimes", "active") and mine["id"] != theirs["id"]
    assert got["artifact_id"] == mine["id"] and res.artifacts == (mine["id"],)
    assert row("dev").status == "ready"
    # the next change finds it: no second artifact
    ok(d.dispatch("runtimes.install", name="dev", package=["requests"]))
    found = ok(d.dispatch("artifacts.find", type="runtime", status="all"))["artifacts"]
    assert sorted(a["id"] for a in found) == sorted([theirs["id"], mine["id"]])


def test_a_store_made_meanwhile_by_another_process_is_fine(d, storage):
    def race():  # made between this create's storage.show and its storage.create
        storage.scopes.setdefault(STORE, "store")

    storage.hooks["storage.create"] = race
    ok(d.dispatch("runtimes.create", name="dev"))
    assert row("dev").status == "ready"
    assert [c[2]["scope"] for c in storage.calls if c[0] == "storage.create"] == [STORE, DEV]


@pytest.mark.parametrize(
    ("name", "why"),
    [
        ("Dev", "Try dev: toft runtimes create dev"),
        ("Store", "store"),
        ("store", "store"),
        ("con", "Windows"),
        ("con.txt", "Windows"),
        ("a/b", "NAME"),
        ("", "NAME"),
        ("-x", "NAME"),
        ("dev.", "NAME"),
        ("a b", "Try a-b: toft runtimes create a-b"),
    ],
)
def test_create_refuses_a_bad_name_before_anything_is_made(d, storage, name, why):
    e = err(d.dispatch("runtimes.create", name=name), "INVALID_NAME")
    assert why in e.message + e.hint and "toft runtimes create" in e.hint
    assert storage.calls == [] and row(name) is None
    assert not name or repr(name) not in e.message  # what was typed is not repeated


def test_create_checks_the_name_then_the_expiry_then_the_features(d, storage):
    err(d.dispatch("runtimes.create", name="Bad Name", expires_after=-1), "INVALID_PARAMS")
    e = err(d.dispatch("runtimes.create", name="dev", expires_after=-1), "INVALID_PARAMS")
    assert "1 or more" in e.hint and "or 0" in e.hint
    e = err(d.dispatch("runtimes.create", name="Bad Name", features=["nope"]), "INVALID_NAME")
    assert storage.calls == []


def test_status_is_building_while_storage_works(d, storage):
    seen = []

    def watch(op):
        def hook():
            seen.append((op, row("dev").status if row("dev") else None))

        return hook

    storage.hooks["storage.env_add"] = watch("storage.env_add")
    storage.hooks["storage.env_remove"] = watch("storage.env_remove")
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    ok(d.dispatch("runtimes.uninstall", name="dev", features=["db"]))
    assert seen == [("storage.env_add", "building"), ("storage.env_remove", "building")]
    assert row("dev").status == "ready"


def test_expiry_from_create_or_the_config(make_d, storage):
    d = make_d(runtimes=RuntimesConfig(expire_after_days=30))
    ok(d.dispatch("runtimes.create", name="dev"))
    assert storage.last("storage.env_add")["expires_after_days"] == 30
    built = datetime.fromisoformat(BUILT_AT)
    assert row("dev").expires_at == (built + timedelta(days=30)).isoformat()
    got = ok(d.dispatch("runtimes.create", name="tmp", expires_after=7))
    assert storage.last("storage.env_add")["expires_after_days"] == 7
    assert got["expires_at"] == (built + timedelta(days=7)).isoformat()
    calls = len(storage.calls)
    e = err(d.dispatch("runtimes.create", name="bad", expires_after=-1), "INVALID_PARAMS")
    assert "1 or more" in e.hint and "or 0" in e.hint and len(storage.calls) == calls
    # 0: it never expires, whatever the config says
    got = ok(d.dispatch("runtimes.create", name="kept", expires_after=0))
    assert storage.last("storage.env_add")["expires_after_days"] == 0
    assert got["expires_at"] is None
    # the config's 0 means the same as the CLI's: no expiry
    d = make_d(runtimes=RuntimesConfig(expire_after_days=0))
    got = ok(d.dispatch("runtimes.create", name="never"))
    assert storage.last("storage.env_add")["expires_after_days"] is None
    assert got["expires_at"] is None
    # install sets it later: days, 0 for none, or left out to keep it
    got = ok(d.dispatch("runtimes.install", name="never", expires_after=3))
    assert storage.last("storage.env_add")["expires_after_days"] == 3
    assert got["expires_at"] == (built + timedelta(days=3)).isoformat()
    ok(d.dispatch("runtimes.install", name="never", package=["requests"]))
    assert storage.last("storage.env_add")["expires_after_days"] is None  # kept
    assert row("never").expires_at == (built + timedelta(days=3)).isoformat()
    got = ok(d.dispatch("runtimes.install", name="never", expires_after=0))
    assert got["expires_at"] is None
    err(d.dispatch("runtimes.install", name="never", expires_after=-2), "INVALID_PARAMS")


def test_create_takes_over_what_a_lost_row_left(d, storage):
    """A runtime whose catalog row is gone leaves its artifact and its scope behind:
    creating that name again takes both over, each with a warning."""
    first = ok(d.dispatch("runtimes.create", name="dev"))
    with RuntimeCatalog.for_tenant(acme()) as cat:
        cat.execute("DELETE FROM runtimes WHERE name = ?", ("dev",))
    res = d.dispatch("runtimes.create", name="dev")
    got = ok(res)
    assert sorted(w.code for w in res.warnings) == ["ARTIFACT_REPLACED", "RUNTIME_ADOPTED"]
    assert all(w.hint for w in res.warnings)
    assert got["artifact_id"] != first["artifact_id"]
    assert ok(d.dispatch("artifacts.get", id=first["artifact_id"]))["status"] == "archived"


def test_create_takes_over_a_runtime_scope_left_without_a_row(d, storage):
    """A create stopped between storage.create and its catalog row leaves runtimes/dev in
    storage: creating dev again finishes the job instead of failing with SCOPE_EXISTS."""
    storage.scopes.update({STORE: "store", DEV: "runtime"})
    storage.defs[DEV] = Defined(features=["db"])
    res = d.dispatch("runtimes.create", name="dev", features=["dataset"])
    got = ok(res)
    assert [w.code for w in res.warnings] == ["RUNTIME_ADOPTED"] and res.warnings[0].hint
    assert got["features"] == ["dataset", "db"]  # what runtime.toml holds, read back
    creates = [c[2]["scope"] for c in storage.calls if c[0] == "storage.create"]
    assert creates == [DEV]  # tried, refused with SCOPE_EXISTS, then adopted
    assert row("dev").status == "ready"
    # a scope of another kind with that name is not taken over
    storage.scopes["runtimes/erp"] = "folder"
    err(d.dispatch("runtimes.create", name="erp"), "SCOPE_EXISTS")
    assert row("erp") is None


def test_uninstall_and_show_refuse_what_is_not_there(d, storage):
    e = err(d.dispatch("runtimes.show", name="dev"), "RUNTIME_NOT_FOUND")
    assert "toft runtimes list" in e.hint
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    e = err(d.dispatch("runtimes.uninstall", name="dev"), "INVALID_PARAMS")
    assert "toft runtimes uninstall dev" in e.hint
    err(d.dispatch("runtimes.uninstall", name="dev", features=["dataset"]), "NOT_IN_RUNTIME")
    assert row("dev").status == "ready" and row("dev").last_error_code == "NOT_IN_RUNTIME"


# -- list and show ------------------------------------------------------------------------------


def test_list_is_a_table_of_every_runtime(d, storage):
    assert ok(d.dispatch("runtimes.list")) == {"runtimes": []}
    ok(d.dispatch("runtimes.create", name="erp", features=["db[oracle]"]))
    ok(d.dispatch("runtimes.create", name="dev"))
    calls = len(storage.calls)
    rows = ok(d.dispatch("runtimes.list"))["runtimes"]
    # the catalog, and each runtime's size from storage (test_maintenance)
    assert {op for op, _, _ in storage.calls[calls:]} == {"storage.show", "storage.env_status"}
    assert [r["name"] for r in rows] == ["dev", "erp"]
    assert rows[1]["features"] == ["db[oracle]"] and rows[1]["status"] == "ready"
    assert rows[1]["made_by"] == "manual" and rows[1]["built_at"] == BUILT_AT
    assert json.dumps(rows)  # plain values only


def test_the_list_says_which_runtimes_are_behind_the_checkout(d, storage):
    """Such a runtime works, and is brought up to date by its next call: it is `ready` too."""
    for name in ("dev", "erp", "old"):
        ok(d.dispatch("runtimes.create", name=name, features=["db"]))
    storage.stale[DEV] = {"uv.lock": {"runtime": "a" * 12, "main": "b" * 12}}
    storage.fail["storage.env_reset"] = failure("UV_FAILED", ErrorCategory.EXTERNAL)
    assert not d.dispatch("runtimes.reset", name="old").ok
    rows = listed(d)
    assert [(r["status"], r["stale"]) for r in rows.values()] == [
        ("ready", True),
        ("ready", False),
        ("broken", None),
    ]


def test_show_reads_runtime_toml_and_the_installed_versions(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"], expires_after=7))
    ok(d.dispatch("runtimes.install", name="dev", package=["requests", "attrs==24.1"]))
    storage.stale[DEV] = {"plugins/db/pyproject.toml": {"runtime": "aaa", "main": "bbb"}}
    res = d.dispatch("runtimes.show", name="dev")
    got = ok(res)
    assert got["name"] == "dev" and got["status"] == "ready" and got["built"] is True
    assert got["features"] == ["db"] and got["expires_after_days"] == 7
    assert got["packages"] == [
        {"package": "requests", "lock": "not pinned"},
        {"package": "attrs==24.1", "lock": "pinned"},  # one exact version pins it
    ]
    assert got["installed"] == [
        {"name": "toft", "version": "0.1.0"},
        {"name": "requests", "version": "1.0"},
        {"name": "attrs", "version": "1.0"},
    ]
    assert got["python"] == "3.12" and got["source"] == "~/src/toft"  # as storage shows it
    assert got["stale"] == ["plugins/db/pyproject.toml"]
    (w,) = res.warnings
    assert w.code == "RUNTIME_STALE" and "toft runtimes reset dev" in w.hint
    assert json.dumps(got)


def test_show_says_what_storage_could_not(d, storage):
    ok(
        d.dispatch(
            "runtimes.create",
            name="dev",
            features=["db"],
        )
    )
    ok(d.dispatch("runtimes.install", name="dev", package=["requests"]))
    storage.fail["storage.env_status"] = failure("BAD_RUNTIME_TOML", ErrorCategory.INVALID_INPUT)
    res = d.dispatch("runtimes.show", name="dev")
    assert res.status is Status.PARTIAL
    assert res.report["name"] == "dev" and res.report["features"] == ["db"]
    assert res.report["packages"] == [{"package": "requests", "lock": "unknown"}]
    assert [w.code for w in res.warnings] == ["BAD_RUNTIME_TOML"] and res.warnings[0].hint


# -- dry runs -----------------------------------------------------------------------------------


def test_a_dry_run_install_says_what_it_would_add_and_changes_nothing(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db[oracle]"]))
    ok(d.dispatch("runtimes.install", name="dev", package=["requests"]))
    before = row("dev")
    got = ok(
        d.dispatch(
            "runtimes.install", name="dev", features=["db[oracle]", "db[postgres]", "dataset"],
            kit=["csvdoctor"], package=["requests", "attrs"], expires_after=0, dry_run=True,
        )
    )  # fmt: skip
    assert got["dry_run"] is True and "without --dry-run" in got["note"]
    assert got["would_add"] == ["db[postgres]", "dataset", "toolkit[csvdoctor]", "attrs"]
    assert got["would_set_expires_after_days"] == 0  # it would never expire
    assert storage.ops()[-1] == "storage.env_status"  # read, and nothing else
    assert row("dev") == before
    # a dry run refuses what the real one refuses
    err(
        d.dispatch("runtimes.install", name="dev", features=["nope"], dry_run=True),
        "FEATURE_UNKNOWN",
    )
    err(d.dispatch("runtimes.install", name="nope", dry_run=True), "RUNTIME_NOT_FOUND")


def test_a_dry_run_uninstall_says_what_it_would_remove_and_changes_nothing(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db[oracle,postgres]", "dataset"]))
    ok(d.dispatch("runtimes.install", name="dev", package=["requests>=2"]))
    before, calls = row("dev"), len(storage.calls)
    got = ok(
        d.dispatch(
            "runtimes.uninstall", name="dev", features=["db[oracle]"], package=["Requests"],
            dry_run=True,
        )
    )  # fmt: skip
    assert got["dry_run"] is True and got["would_remove"] == ["db[oracle]", "Requests"]
    assert storage.ops()[calls:] == ["storage.env_status"] and row("dev") == before
    for what in ({"features": ["db[sqlite]"]}, {"package": ["attrs"]}, {"kit": ["csvdoctor"]}):
        e = err(
            d.dispatch("runtimes.uninstall", name="dev", dry_run=True, **what), "NOT_IN_RUNTIME"
        )
        assert "toft runtimes show dev" in e.hint
    assert row("dev") == before


def test_a_dry_run_install_compares_packages_by_name(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    ok(d.dispatch("runtimes.install", name="dev", package=["requests>=2"]))
    got = ok(
        d.dispatch(
            "runtimes.install", name="dev", package=["Requests", "attrs_x", "Attrs.X"],
            dry_run=True,
        )
    )  # fmt: skip
    assert got["would_add"] == ["attrs_x", "Attrs.X"]  # requests is held, whatever its case


def test_a_dry_run_create_says_what_it_would_make_and_changes_nothing(make_d, storage):
    d = make_d(runtimes=RuntimesConfig(expire_after_days=30))
    got = ok(
        d.dispatch("runtimes.create", name="dev", features=["DB[oracle]", "dataset"], dry_run=True)
    )
    assert got == {
        "name": "dev",
        "scope": DEV,
        "dry_run": True,
        "would_install": ["db[oracle]", "dataset"],
        "expires_after_days": 30,
        "note": runtimes_handlers.NOT_RUN,
    }
    assert ok(d.dispatch("runtimes.create", name="x", expires_after=0, dry_run=True))[
        "expires_after_days"
    ] is None  # fmt: skip
    assert storage.calls == [] and row("dev") is None
    # it refuses what the real one refuses
    err(d.dispatch("runtimes.create", name="Bad Name", dry_run=True), "INVALID_NAME")
    err(d.dispatch("runtimes.create", name="dev", features=["nope"], dry_run=True),
        "FEATURE_UNKNOWN")  # fmt: skip
    ok(d.dispatch("runtimes.create", name="dev"))
    err(d.dispatch("runtimes.create", name="dev", dry_run=True), "RUNTIME_EXISTS")


def test_a_bad_name_s_suggestion_is_free(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    ok(d.dispatch("runtimes.create", name="dev-2"))
    e = err(d.dispatch("runtimes.create", name="Dev"), "INVALID_NAME")
    assert "Try dev-3: toft runtimes create dev-3" in e.hint
    e = err(d.dispatch("runtimes.create", name="store"), "INVALID_NAME")
    assert "package store" in e.message and "Try store-2" in e.hint


def test_a_runtime_named_in_another_case_is_suggested(d, storage):
    ok(d.dispatch("runtimes.create", name="dev"))
    e = err(d.dispatch("runtimes.show", name="DEV"), "RUNTIME_NOT_FOUND")
    assert "Did you mean dev?" in e.hint


# -- reset and download --------------------------------------------------------------------------


def test_reset_rebuilds_a_runtime_from_its_definition(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["db"], expires_after=7))
    calls = len(storage.calls)
    got = ok(d.dispatch("runtimes.reset", name="dev", dry_run=True))
    assert got["dry_run"] is True and got["would_delete"] == [".venv", "pyproject.toml", "uv.lock"]
    assert "without --dry-run" in got["note"] and row("dev").built_at == BUILT_AT
    assert storage.ops()[calls:] == ["storage.env_reset"]
    assert storage.last("storage.env_reset") == {"scope": DEV, "dry_run": True}
    res = d.dispatch("runtimes.reset", name="dev")
    got = ok(res)
    assert storage.last("storage.env_reset") == {"scope": DEV, "dry_run": False}
    assert got["deleted"] == [".venv", "pyproject.toml", "uv.lock"] and got["fetched"] == 1
    assert got["status"] == "ready" and got["features"] == ["db"]
    assert res.artifacts == (got["artifact_id"],)  # so @last finds it
    reset = datetime.fromisoformat(RESET_AT)
    r = row("dev")
    assert r.built_at == RESET_AT  # its expiry starts again
    assert r.expires_at == (reset + timedelta(days=7)).isoformat()
    assert {caller for _, caller, _ in storage.calls} == {"runtimes"}
    e = err(d.dispatch("runtimes.reset", name="deb"), "RUNTIME_NOT_FOUND")
    assert "Did you mean dev?" in e.hint


def test_reset_mends_a_broken_runtime_even_one_whose_create_failed(d, storage):
    """A create storage refused leaves a scope with nothing in it, no runtime.toml: reset
    builds it as it is (toft only), and the runtime is ready to install into."""
    storage.fail["storage.env_add"] = failure("PACKAGES_UNAVAILABLE")
    err(d.dispatch("runtimes.create", name="dev", features=["db"]), "PACKAGES_UNAVAILABLE")
    assert row("dev").status == "broken"
    got = ok(d.dispatch("runtimes.reset", name="dev"))
    assert got["status"] == "ready" and got["features"] == [] and got["deleted"] == []
    assert (row("dev").status, row("dev").last_error_code) == ("ready", None)
    # a reset that fails leaves it broken, with the code
    storage.fail["storage.env_reset"] = failure("UV_FAILED")
    err(d.dispatch("runtimes.reset", name="dev"), "UV_FAILED")
    assert (row("dev").status, row("dev").last_error_code) == ("broken", "UV_FAILED")


def test_download_fills_the_store_ahead_of_time(d, storage):
    got = ok(d.dispatch("runtimes.download", features=["DB[oracle]"], kit=["csvdoctor"],
                        package=["requests"]))  # fmt: skip
    assert storage.last("storage.env_download") == {
        "store": STORE,
        "features": ("db[oracle]", "toolkit[csvdoctor]"),
        "packages": ("requests",),
        "runtime": None,
        "refresh": False,
    }
    assert got["fetched"] == 3
    assert storage.scopes == {STORE: "store"}  # made with the first download; no runtime
    ok(d.dispatch("runtimes.download"))  # toft's own wheels
    assert [c[2]["scope"] for c in storage.calls if c[0] == "storage.create"] == [STORE]
    calls = len(storage.calls)
    err(d.dispatch("runtimes.download", features=["nope"]), "FEATURE_UNKNOWN")
    err(d.dispatch("runtimes.download", package=["--index-url=x"]), "INVALID_PARAMS")
    assert len(storage.calls) == calls


# -- params, @last and what is kept -------------------------------------------------------------


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("runtimes.create", {"name": "x", "features": 3}),
        ("runtimes.install", {"name": "dev", "kit": [1]}),
        ("runtimes.install", {"name": "dev", "unknown": 1}),
        ("runtimes.plugins", {"kind": "tool"}),
    ],
)
def test_params_are_typed(d, op, args):
    err(d.dispatch(op, **args), "INVALID_PARAMS")


def test_show_at_last_is_the_runtime_last_made_or_changed(tenant, storage, checkout):
    specs = (fake_storage(storage), RUNS, ARTIFACTS, RUNTIMES, SESSIONS)
    with Session("acme", specs=specs, record=False) as s:
        ok(s.dispatch("runtimes.create", name="dev"))
        ok(s.dispatch("runtimes.create", name="erp"))
        assert ok(s.dispatch("runtimes.show", name="@last"))["name"] == "erp"
        ok(s.dispatch("runtimes.install", name="dev", package=["requests"]))
        assert ok(s.dispatch("runtimes.show", name="@last"))["name"] == "dev"
        assert s.runtimes.show(name="@last").name == "dev"  # the facade too


@dataclass(frozen=True, kw_only=True)
class CallParams(Params):
    op: str = field(metadata={"help": "The operation."})
    args: dict = field(default_factory=dict, metadata={"help": "Its params."})


class _Call(Handler):
    name = "other.call"
    module = "other"
    params_cls = CallParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        got = self.context.dispatch(request.params.op, **request.params.args)
        return Outcome(report=got.report)


OTHER = ModuleSpec("other", ModuleConfig, (_Call,), artifact_types=("runtime",))


class _AsRuntimes(_Call):
    name = "runtimes.call_through"
    module = "runtimes"


def test_the_fake_env_status_answers_like_the_real_one(tenant, storage):
    """The fake storage's env_status report has the real one's keys and value types, so a
    change to storage's report breaks this test, not only the runtimes module in use."""
    reports = []
    for spec in (STORAGE, fake_storage(storage)):
        with Dispatcher(tenant, {}, NullRunStore()) as disp:
            disp.register(spec)
            disp.register(ModuleSpec("runtimes", ModuleConfig, (_AsRuntimes,)))
            for scope, kind in ((STORE, "store"), (DEV, "runtime")):
                args = {"scope": scope, "kind": kind}
                ok(disp.dispatch("runtimes.call_through", op="storage.create", args=args))
            got = disp.dispatch(
                "runtimes.call_through", op="storage.env_status", args={"scope": DEV}
            )
            reports.append(ok(got))
    real, fake = reports
    assert set(fake) == set(real)
    assert {k: type(v) for k, v in fake.items() if v is not None and real[k] is not None} == {
        k: type(v) for k, v in real.items() if v is not None and fake[k] is not None
    }
    unset = {"built_at", "expires_after_days", "damaged"}
    assert {k for k, v in real.items() if v is None} == unset
    assert {k for k, v in fake.items() if v is None} == unset


@pytest.mark.parametrize("op", ["runtimes.install", "runtimes.uninstall"])
@pytest.mark.parametrize(
    "spec, says",
    [
        ("git+https://u:SECRET-MARKER-9@host/r", "is a URL, a path, an option"),
        ("--index-url=https://u:SECRET-MARKER-9@host/simple", "is a URL, a path, an option"),
        ("toft-SECRET-MARKER-9", "is part of toft"),
    ],
)
def test_a_refused_package_spec_leaves_no_trace(tenant, storage, checkout, op, spec, says):
    with Dispatcher(
        tenant, {}, RunHistory(tenant, RunsConfig())
    ) as d:  # a store that really records
        for module in (fake_storage(storage), RUNTIMES, ARTIFACTS, RUNS, SESSIONS):
            d.register(module)
        ok(d.dispatch("runtimes.create", name="dev"))
        calls = len(storage.calls)
        res = d.dispatch(op, name="dev", package=["requests", spec])
    e = err(res, "INVALID_PARAMS")
    assert says in e.message and "--package #2" in e.message
    said = json.dumps(res.to_dict(), default=str) + e.message + (e.hint or "")
    assert "SECRET-MARKER-9" not in said
    assert len(storage.calls) == calls  # nothing was dispatched to storage
    catalogs = toft_home() / "tenants" / "acme" / "catalogs"
    stored = b"".join(p.read_bytes() for p in catalogs.glob("runs.sqlite*"))
    assert b"runtimes.create" in stored  # the run store is in use...
    assert b"SECRET-MARKER-9" not in stored and b"git+https" not in stored  # ...not for this


# -- the change lock: no change while a call or an open cursor uses the runtime -----------------


def test_a_reset_during_a_call_waits_for_it_then_is_runtime_busy(make_d, storage, tenant, capfd):
    """A call holds a use lock on its runtime (`runtimes.locks.for_use`): a reset waits for
    it, saying so on stderr, and after `busy_wait_s` is RUNTIME_BUSY, naming what holds it.
    Nothing was changed: storage was never asked, and the row is still ready."""
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    ok(d.dispatch("runtimes.create", name="dev", features=["db"]))
    calls = len(storage.calls)
    capfd.readouterr()
    with locks.for_use(locks.folder(tenant, "dev"), wait_s=1):
        e = err(d.dispatch("runtimes.reset", name="dev"), "RUNTIME_BUSY")
    assert "in use (1 call or open cursor)" in e.message and "busy_wait_s" in e.hint
    said = capfd.readouterr().err
    assert "runtime dev: waiting for 1 call or open cursor using it to end (up to 0.2 s)" in said
    assert storage.ops()[calls:] == [] and row("dev").status == "ready"
    ok(d.dispatch("runtimes.reset", name="dev"))  # the call ended: the reset runs


def test_a_reset_during_a_call_on_another_thread_runs_once_the_call_ends(
    d, storage, tenant, monkeypatch
):
    ok(d.dispatch("runtimes.create", name="dev"))
    use = locks.for_use(locks.folder(tenant, "dev"), wait_s=1)
    draining = threading.Event()
    real_drain = locks.ChangeLock.drain

    def drain(self) -> None:  # the reset holds the gate and waits for the call
        draining.set()
        real_drain(self)

    def call() -> None:  # a call on another thread, which ends once the reset waits for it
        assert draining.wait(60)
        use.release()

    monkeypatch.setattr(locks.ChangeLock, "drain", drain)
    storage.hooks["storage.env_reset"] = lambda: seen.append(use.held)
    seen: list[bool] = []
    caller = threading.Thread(target=call)
    caller.start()
    ok(d.dispatch("runtimes.reset", name="dev"))
    caller.join(60)
    assert seen == [False]  # storage rebuilt it only once the call had ended
    assert row("dev").status == "ready" and row("dev").built_at == RESET_AT


def test_a_change_waits_for_another_change_then_is_runtime_busy(make_d, storage, tenant, capfd):
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    ok(d.dispatch("runtimes.create", name="dev"))
    capfd.readouterr()
    with locks.for_change(locks.folder(tenant, "dev"), wait_s=1):
        e = err(d.dispatch("runtimes.install", name="dev", package=["requests"]), "RUNTIME_BUSY")
        assert "being changed by another toft command" in e.message
        err(d.dispatch("runtimes.create", name="dev"), "RUNTIME_EXISTS")  # before any wait
    said = capfd.readouterr().err
    assert said.count("runtime dev: waiting for another command changing it (up to 0.2 s)") == 1
    assert row("dev").packages == () and row("dev").status == "ready"


def test_a_create_reads_again_under_the_lock_and_builds_nothing_made_meanwhile(
    d, storage, tenant, monkeypatch
):
    """Another process made the runtime between this create's check and its lock: under
    the lock the create finds it (RUNTIME_EXISTS) and builds nothing."""
    real_for_change = locks.for_change

    def made_meanwhile(where, **kwargs):
        with RuntimeCatalog.for_tenant(tenant) as cat:
            cat.add(
                RuntimeRow(
                    name="dev",
                    scope=DEV,
                    status="ready",
                    made_by="manual",
                    toft_version=toft_version(),
                    created_at=BUILT_AT,
                )
            )
        return real_for_change(where, **kwargs)

    monkeypatch.setattr(locks, "for_change", made_meanwhile)
    err(d.dispatch("runtimes.create", name="dev"), "RUNTIME_EXISTS")
    assert "storage.env_add" not in storage.ops() and DEV not in storage.scopes


def test_an_unknown_runtime_leaves_no_lock_folder(d, tenant):
    err(d.dispatch("runtimes.reset", name="nope"), "RUNTIME_NOT_FOUND")
    err(d.dispatch("runtimes.install", name="nope", package=["requests"]), "RUNTIME_NOT_FOUND")
    assert not locks.folder(tenant, "nope").path.exists()


def test_a_runtime_whose_folder_was_deleted_names_the_packages_it_had(d, storage):
    ok(d.dispatch("runtimes.create", name="dev", features=["dataset"]))
    ok(d.dispatch("runtimes.install", name="dev", package=["attrs>=25", "requests"]))
    held = storage.defs["runtimes/dev"]
    held.packages = ["requests"]  # as if its runtime.toml was deleted and written anew
    result = d.dispatch("runtimes.reset", name="dev")
    (gone,) = [w for w in result.warnings if w.code == "PACKAGES_GONE"]
    assert "attrs>=25" in gone.message and "requests" not in gone.message
    assert 'toft runtimes install dev --package "attrs>=25"' in gone.hint
    assert not d.dispatch("runtimes.reset", name="dev").warnings  # said once
    assert not d.dispatch("runtimes.uninstall", name="dev", package=["requests"]).warnings
