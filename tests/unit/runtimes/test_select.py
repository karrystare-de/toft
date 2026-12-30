"""Choosing a runtime and making it ready (ticket 27): `select`, then `ensure_runtime`, which
adds what a call needs, creates `default` or an `auto-*` runtime, rebuilds what expired or
drifted, and hands the call a use lock. Every change goes through the fake storage.

No test waits a fixed time: a wait ends on the signal the code gives (the line a lock's wait
says on stderr), with a bound."""

from __future__ import annotations

import hashlib
import shlex
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from toft.cli.main import PREFIX, _parse, build_parser
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.packages import fetch_hint, toft_version
from toft.runtimes import locks
from toft.runtimes.catalog import RuntimeCatalog, RuntimeRow
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.ensure import Ready, ensure_runtime
from toft.runtimes.select import auto_name, lacking, select
from toft.session import operations

from .conftest import acme, free, ok, row, set_row
from .test_locks import kill, start_holder

DEFAULT = "runtimes/default"
NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
PAST = "2026-01-31T00:00:00+00:00"
WAIT_S = 60  # how long a test waits on a real signal before it fails


def rt(name: str, *features: str, **fields) -> RuntimeRow:
    base = {
        "status": "ready",
        "made_by": "manual",
        "toft_version": toft_version(),
        "created_at": "2026-12-01T00:00:00+00:00",
    }
    return RuntimeRow(name=name, scope=f"runtimes/{name}", features=features, **{**base, **fields})


def ensure(d, *features: str, hold: bool = False, **plan) -> Ready:
    """Make a runtime ready for a call that needs `features`, as the executor does; the use
    lock is released at once unless `hold` (the call is still running)."""
    ready = ensure_runtime(d._context("runtimes"), features, **plan)
    if not hold:
        ready.lock.release()
    return ready


def refused(call, code: str) -> HandlerError:
    with pytest.raises(HandlerError) as caught:
        call()
    assert caught.value.code == code and caught.value.hint, caught.value
    return caught.value


def progress(capsys) -> list[str]:
    return capsys.readouterr().err.splitlines()


def adds(storage) -> list[tuple[str, list[str]]]:
    return [
        (c["scope"], list(c["features"])) for op, _, c in storage.calls if op == "storage.env_add"
    ]


def command(hint: str, before: str) -> tuple[str, dict]:
    """The toft command at the end of `hint` (after `before`), read by the real CLI parser:
    the operation and its params, ready to dispatch."""
    words = shlex.split(hint.rsplit(before, 1)[1])
    assert words[0] == "toft"
    args, extra = _parse(build_parser(operations()), words[1:])
    assert extra == []
    params = {k[len(PREFIX) :]: v for k, v in vars(args).items() if k.startswith(PREFIX)}
    return args.info.name, {k: tuple(v) if isinstance(v, list) else v for k, v in params.items()}


# -- select -------------------------------------------------------------------------------------


def test_select_prefers_default_then_fewest_then_recent():
    def pick(features, rows, default="default"):
        return select(frozenset(features), rows, default=default, now=NOW)

    rows = [rt("default", "dataset", "db[oracle]"), rt("erp", "db"), rt("big", "dataset", "db")]
    assert pick({"db"}, rows) == "default"  # default, though it holds more
    # default lacks it: the runtime with the fewest extra features (db[oracle] has one extra)
    rows = [rt("default"), rt("erp", "db[oracle]"), rt("big", "dataset", "db", "echo")]
    assert pick({"db"}, rows) == "erp"
    # as few: the most recently used, one never used last
    rows = [
        rt("a", "db", last_used_at="2026-12-01T00:00:00+00:00"),
        rt("b", "db", last_used_at="2026-12-05T00:00:00+00:00"),
        rt("c", "db"),
    ]
    assert pick({"db"}, rows) == "b"
    # none has it: default, which gets what it lacks (made first when there is none)
    rows = [rt("default", "db"), rt("erp", "dataset")]
    assert pick({"db[oracle]", "echo"}, rows) == "default"
    assert lacking({"db[oracle]", "echo"}, rows[0].features) == ("db[oracle]", "echo")
    assert pick({"db[oracle]"}, [rt("erp", "dataset")]) == "default"
    assert pick({"db"}, [], default="main") == "main" and lacking({"db"}, ()) == ("db",)
    # a feature's extras: db[oracle] has db; db[oracle,postgres] needs both extras
    assert pick({"db"}, [rt("x", "db[oracle]")]) == "x"
    rows = [rt("default", "db[oracle]")]
    assert pick({"DB[oracle,postgres,run]"}, rows) == "default"
    assert lacking({"DB[oracle,postgres,run]"}, rows[0].features) == ("db[postgres]",)
    # nothing needed but toft: any ready runtime does
    assert pick(set(), [rt("erp", "dataset")]) == "erp"


def test_select_skips_expired_stale_and_pipeline_runtimes():
    rows = [
        rt("default", "dataset", expires_at=PAST),  # past its expiry: rebuilt, not chosen
        rt("old", "dataset", toft_version="0.0.0-old"),  # built for another toft
        rt("pipeline-sales", "dataset", made_by="pipeline", made_for="pipeline:sales"),
        rt("gone", "dataset", status="expired"),
        rt("half", "dataset", status="broken"),
        rt("busy", "dataset", status="building"),
    ]
    assert select(frozenset({"dataset"}), rows, default="default", now=NOW) == "default"
    assert select(frozenset({"dataset"}), rows[1:], default="default", now=NOW) == "default"
    later = rt("later", "dataset", expires_at="2027-01-01T00:00:00+00:00")
    assert select(frozenset({"dataset"}), [*rows, later], default="default", now=NOW) == "later"


def test_an_auto_runtime_is_named_by_the_hash_of_its_sorted_features():
    name = "auto-" + hashlib.sha256(b"dataset\ndb[oracle,postgres]").hexdigest()[:8]
    assert auto_name({"db[postgres]", "dataset", "DB[oracle]"}) == name
    assert auto_name(["dataset", "db[oracle,postgres]"]) == name


# -- ensure -------------------------------------------------------------------------------------


def test_missing_features_added_to_default(d, storage, capsys):
    ready = ensure(d, "db[oracle]")
    assert ready.row.name == "default" and ready.row.status == "ready"
    assert ready.installed == ("db[oracle]",) and ready.row.made_by == "auto"
    # made with toft alone, then what the call needs added
    assert adds(storage) == [(DEFAULT, []), (DEFAULT, ["db[oracle]"])]
    assert progress(capsys) == [
        "runtime default: creating it with toft only (first runtime call)",
        "runtime default: installing db[oracle] (first use)",
    ]
    assert ok(d.dispatch("artifacts.get", type="runtime", name="default"))["module"] == "runtimes"
    # what it lacks is added; what it has is not installed again
    ready = ensure(d, "DB", "dataset")
    assert ready.installed == ("dataset",) and adds(storage)[-1] == (DEFAULT, ["dataset"])
    assert progress(capsys) == ["runtime default: installing dataset (first use)"]
    calls = len(storage.calls)
    ready = ensure(d, "dataset", "db[oracle]")
    assert ready.installed == () and progress(capsys) == []
    assert storage.ops()[calls:] == ["storage.env_status"]  # only looked at
    assert row("default").features == ("dataset", "db[oracle]")
    assert row("default").last_used_at is not None
    free("default")  # nothing is left holding it


def test_conflict_creates_auto_runtime_named_by_hash(d, storage, capsys):
    ensure(d, "db[oracle]")
    progress(capsys)

    def conflict():
        params = storage.calls[-1][2]
        if params["scope"] == DEFAULT and "db[postgres]" in params["features"]:
            raise HandlerError(
                ErrorCategory.CONFLICT, "ENV_CONFLICT", "db[postgres] clashes", "fix ENV_CONFLICT"
            )

    storage.hooks["storage.env_add"] = conflict
    ready = ensure(d, "db[postgres]", "dataset")
    name = "auto-" + hashlib.sha256(b"dataset\ndb[postgres]").hexdigest()[:8]
    assert auto_name({"db[postgres]", "dataset"}) == name == ready.row.name
    r = row(name)
    assert (r.made_by, r.status, r.features) == ("auto", "ready", ("dataset", "db[postgres]"))
    assert ready.installed == ("dataset", "db[postgres]")
    assert progress(capsys) == [
        "runtime default: installing dataset, db[postgres] (first use)",  # tried first
        f"runtime {name}: creating it for dataset, db[postgres], which runtime default can't "
        "take (ENV_CONFLICT)",
    ]
    # made with exactly these features, in one build
    made = [a for a in adds(storage) if a[0] == f"runtimes/{name}"]
    assert made == [(f"runtimes/{name}", ["dataset", "db[postgres]"])]
    # default refused before it changed anything: still ready, as it was
    r = row("default")
    assert (r.status, r.features, r.last_error_code) == ("ready", ("db[oracle]",), "ENV_CONFLICT")
    # the next call that needs them finds the auto runtime
    calls = len(storage.calls)
    assert ensure(d, "dataset", "db[postgres]").row.name == name
    assert "storage.env_add" not in storage.ops()[calls:]
    free("default")
    free(name)


def test_a_selected_runtime_that_changed_meanwhile_gives_way_to_default(d, storage, capsys):
    """The call chose `erp` for what it has, which changed before the call took its lock
    (another session uninstalled from it, say): the call does not use it, but goes to
    `default`, which gets what it lacks."""
    ensure(d)  # default, with toft alone
    ok(d.dispatch("runtimes.create", name="erp", features=["dataset", "db"]))
    progress(capsys)
    rows = [row("default"), row("erp")]
    assert select(frozenset({"dataset", "db"}), rows, default="default", now=NOW) == "erp"
    changed = []

    def meanwhile():  # the look before the lock: then another session changes erp
        if not changed:
            changed.append("erp")
            set_row("erp", features=("dataset",))

    storage.hooks["storage.env_status"] = meanwhile
    ready = ensure(d, "dataset", "db")
    assert changed == ["erp"] and ready.row.name == "default"
    assert ready.installed == ("dataset", "db")
    assert row("erp").features == ("dataset",)  # the call changed nothing there
    assert progress(capsys) == ["runtime default: installing dataset, db (first use)"]
    free("default")
    free("erp")


def test_a_conflict_in_another_runtime_is_the_calls_error(d, storage):
    """Only `default` gives way to an auto runtime: ENV_CONFLICT installing into a pipeline's
    own runtime is the call's error."""

    def conflict():
        if storage.calls[-1][2]["features"]:
            raise HandlerError(ErrorCategory.CONFLICT, "ENV_CONFLICT", "clash", "fix")

    storage.hooks["storage.env_add"] = conflict
    plan = {"runtime": "pipeline-sales", "made_for": "pipeline:sales"}
    refused(lambda: ensure(d, "db", **plan), "ENV_CONFLICT")
    assert [s for s in storage.scopes if s.startswith("runtimes/auto-")] == []


def test_a_clash_inside_an_auto_runtime_is_tried_again_not_rebuilt(d, storage, capsys):
    """Features that clash with default and with each other: their auto runtime is kept
    broken, never built. The next such call tries the same install again (one env_add),
    with no rebuild that would leave it ready and empty."""
    ensure(d, "db[oracle]")

    def conflict():
        if "db[postgres]" in storage.calls[-1][2]["features"]:
            raise HandlerError(ErrorCategory.CONFLICT, "ENV_CONFLICT", "clash", "fix ENV_CONFLICT")

    storage.hooks["storage.env_add"] = conflict
    refused(lambda: ensure(d, "db[postgres]", "dataset"), "ENV_CONFLICT")
    name = auto_name({"db[postgres]", "dataset"})
    r = row(name)
    assert (r.status, r.last_error_code, r.built_at, r.features) == (
        "broken",
        "ENV_CONFLICT",
        None,
        (),
    )
    progress(capsys)
    calls = len(storage.calls)
    refused(lambda: ensure(d, "db[postgres]", "dataset"), "ENV_CONFLICT")
    assert "storage.env_reset" not in storage.ops()[calls:]
    assert adds(storage)[-2:] == [
        (DEFAULT, ["dataset", "db[postgres]"]),
        (f"runtimes/{name}", ["dataset", "db[postgres]"]),
    ]
    assert progress(capsys) == [
        "runtime default: installing dataset, db[postgres] (first use)",
        f"runtime {name}: installing dataset, db[postgres] (first use)",
    ]
    r = row(name)
    assert (r.status, r.last_error_code, r.features) == ("broken", "ENV_CONFLICT", ())


def test_an_expired_auto_runtime_needed_again_is_rebuilt(d, storage, capsys):
    ensure(d, "db[oracle]")

    def conflict():
        params = storage.calls[-1][2]
        if params["scope"] == DEFAULT and "db[postgres]" in params["features"]:
            raise HandlerError(ErrorCategory.CONFLICT, "ENV_CONFLICT", "clash", "fix")

    storage.hooks["storage.env_add"] = conflict
    name = ensure(d, "db[postgres]").row.name
    set_row(name, expires_at=PAST)
    progress(capsys)
    assert ensure(d, "db[postgres]").row.name == name
    assert progress(capsys) == [
        "runtime default: installing db[postgres] (first use)",
        f"runtime {name}: rebuilding it, as it expired on 2026-01-31",
    ]
    assert row(name).status == "ready"


def test_a_refused_first_build_is_built_again_before_use(d, storage, capsys):
    """default's first build refused before it changed anything (the store was empty while
    offline): the next call builds it (env_add), not a rebuild, and only then uses it."""
    storage.fail["storage.env_add"] = HandlerError(
        ErrorCategory.EXTERNAL, "PACKAGES_UNAVAILABLE", "offline", "toft runtimes download"
    )
    refused(lambda: ensure(d), "PACKAGES_UNAVAILABLE")
    assert (row("default").status, row("default").built_at) == ("broken", None)
    del storage.fail["storage.env_add"]
    progress(capsys)
    ready = ensure(d)
    assert progress(capsys) == [
        "runtime default: building it, as its first build was refused (PACKAGES_UNAVAILABLE)"
    ]
    assert adds(storage)[-1] == (DEFAULT, []) and "storage.env_reset" not in storage.ops()
    assert (ready.row.status, row("default").status) == ("ready", "ready")


def test_a_store_without_toft_names_the_calls_features_to_download(d, storage):
    """The first call, with a store that lacks even toft's wheels: default's toft-only build
    is refused, and the hint downloads what the call needs, never a placeholder."""
    storage.fail["storage.env_add"] = HandlerError(
        ErrorCategory.EXTERNAL, "PACKAGES_UNAVAILABLE", "toft could not be found", fetch_hint(())
    )
    e = refused(lambda: ensure(d, "db[oracle]", "dataset"), "PACKAGES_UNAVAILABLE")
    assert 'toft runtimes download dataset "db[oracle]".' in e.hint and "FEATURES" not in e.hint
    assert "HTTPS_PROXY" in e.hint  # what uv reads behind a proxy, as storage says it
    assert fetch_hint(()).startswith("Download them while online: toft runtimes download. ")


def test_a_plans_features_are_named_once_in_the_download_hint(d, storage):
    """A db plan's features are `db` and `db[oracle]`: the hint names `db[oracle]` alone, as
    db's own DRIVER_MISSING does (`download_command`)."""
    storage.fail["storage.env_add"] = HandlerError(
        ErrorCategory.EXTERNAL, "PACKAGES_UNAVAILABLE", "toft could not be found", fetch_hint(())
    )
    e = refused(lambda: ensure(d, "db", "db[oracle]"), "PACKAGES_UNAVAILABLE")
    assert e.hint.startswith('Download them while online: toft runtimes download "db[oracle]". ')


def test_a_broken_runtime_rebuilt_empty_gets_the_plans_features_after(d, storage, capsys):
    """Ticket 26's review: a create storage failed part-way leaves no definition, so its
    rebuild holds toft alone. The call installs its features after the rebuild, as
    `runtimes install` would, and runs with them."""
    storage.fail["storage.env_add"] = HandlerError(ErrorCategory.EXTERNAL, "UV_FAILED", "m", "h")
    plan = {"runtime": "pipeline-sales", "made_for": "pipeline:sales"}
    refused(lambda: ensure(d, "db", "dataset", **plan), "UV_FAILED")
    assert (row("pipeline-sales").status, row("pipeline-sales").features) == ("broken", ())
    del storage.fail["storage.env_add"]
    progress(capsys)
    ready = ensure(d, "db", "dataset", **plan)
    assert progress(capsys) == [
        "runtime pipeline-sales: rebuilding it, as its last change failed (UV_FAILED)",
        "runtime pipeline-sales: installing dataset, db (first use)",
    ]
    assert ready.installed == ("dataset", "db") and ready.row.features == ("dataset", "db")
    changes = [op for op in storage.ops() if op in ("storage.env_reset", "storage.env_add")]
    assert changes[-2:] == ["storage.env_reset", "storage.env_add"]
    assert adds(storage)[-1] == ("runtimes/pipeline-sales", ["dataset", "db"])


def test_packages_unavailable_fails_without_new_runtime(d, storage):
    ensure(d)
    storage.fail["storage.env_add"] = HandlerError(
        ErrorCategory.EXTERNAL,
        "PACKAGES_UNAVAILABLE",
        "db[oracle] could not be found",
        "Fill the store while online: toft runtimes download db[oracle]",
    )
    e = refused(lambda: ensure(d, "db[oracle]"), "PACKAGES_UNAVAILABLE")
    assert "toft runtimes download" in e.hint  # storage's own fix
    assert [s for s in storage.scopes if s.startswith("runtimes/auto-")] == []
    with RuntimeCatalog.for_tenant(acme()) as cat:
        assert [r.name for r in cat.all()] == ["default"]
    assert row("default").status == "ready"  # refused before anything changed
    free("default")


def test_auto_install_off_feature_missing_hint(make_d, storage):
    d = make_d(runtimes=RuntimesConfig(auto_install=False))
    # auto_create is on: the first call makes default, with toft alone, and installs nothing
    e = refused(lambda: ensure(d, "db[oracle]", "dataset"), "FEATURE_MISSING")
    assert e.category == ErrorCategory.NOT_FOUND and "auto_install" in e.hint
    r = row("default")
    assert (r.status, r.features) == ("ready", ()) and adds(storage) == [(DEFAULT, [])]
    op, params = command(e.hint, ": ")
    assert op == "runtimes.install" and params["name"] == "default"
    assert params["features"] == ("dataset", "db[oracle]")
    ok(d.dispatch(op, **params))  # the hint's own command makes the call work: default exists
    assert ensure(d, "db[oracle]", "dataset").installed == ()
    calls = len(storage.calls)
    e = refused(lambda: ensure(d, "echo"), "FEATURE_MISSING")  # nor into one that exists
    assert [op for op in storage.ops()[calls:] if op != "storage.env_status"] == []
    assert command(e.hint, ": ")[1]["features"] == ("echo",)

    # with auto_create off, a runtime that does not exist is not made
    d = make_d(runtimes=RuntimesConfig(auto_create=False, default="main"))
    e = refused(lambda: ensure(d, "db", "echo"), "FEATURE_MISSING")
    assert "auto_create" in e.hint and row("main") is None
    op, params = command(e.hint, ": ")
    assert op == "runtimes.create" and params["name"] == "main"
    assert params["features"] == ("db", "echo")
    ok(d.dispatch(op, **params))
    assert ensure(d, "db", "echo").row.name == "main"

    # a pipeline's own runtime is made and filled on its run, whatever the flags say
    d = make_d(runtimes=RuntimesConfig(auto_create=False, auto_install=False, default="main"))
    plan = {"runtime": "pipeline-sales", "made_for": "pipeline:sales"}
    ready = ensure(d, "dataset", **plan)
    assert (ready.row.made_by, ready.installed) == ("pipeline", ("dataset",))
    assert ensure(d, "dataset", "db", **plan).installed == ("db",)  # a revision needs more

    # nor is an auto runtime, when the features can't share default
    def conflict():
        if storage.calls[-1][2]["scope"] == "runtimes/main":
            raise HandlerError(ErrorCategory.CONFLICT, "ENV_CONFLICT", "clash", "fix")

    storage.hooks["storage.env_add"] = conflict
    d = make_d(runtimes=RuntimesConfig(auto_create=False, default="main"))
    e = refused(lambda: ensure(d, "db[postgres]"), "FEATURE_MISSING")  # no runtime has it
    assert "ENV_CONFLICT" in e.message
    op, params = command(e.hint, ": ")
    assert op == "runtimes.create" and params["name"] == auto_name({"db[postgres]"})
    assert params["features"] == ("db[postgres]",)


def test_a_fix_command_with_a_bracketed_feature_is_one_shell_word(make_d, storage):
    # zsh reads `db[oracle]` as a glob ("no matches found"): it is printed quoted
    d = make_d(runtimes=RuntimesConfig(auto_install=False))
    e = refused(lambda: ensure(d, "db[oracle]", "dataset"), "FEATURE_MISSING")
    assert shlex.split(e.hint.rsplit(": ", 1)[1])[4:] == ["dataset", "db[oracle]"]
    d = make_d(runtimes=RuntimesConfig(auto_create=False, default="main"))
    e = refused(lambda: ensure(d, "db[oracle]"), "FEATURE_MISSING")
    assert shlex.split(e.hint.rsplit("Make it: ", 1)[1])[-2:] == ["--features", "db[oracle]"]


def test_expired_default_rebuilt_with_progress(d, storage, capsys):
    ensure(d, "db")
    # built long ago, to expire 30 days later
    storage.defs[DEFAULT].expires_after_days = 30
    storage.defs[DEFAULT].built_at = "2026-01-01T00:00:00+00:00"
    set_row("default", built_at="2026-01-01T00:00:00+00:00", expires_at=PAST)
    progress(capsys)
    ready = ensure(d, "db")
    assert progress(capsys) == ["runtime default: rebuilding it, as it expired on 2026-01-31"]
    assert storage.last("storage.env_reset") == {"scope": DEFAULT, "dry_run": False}
    r = row("default")
    assert (r.status, ready.row.name) == ("ready", "default")
    assert datetime.fromisoformat(r.expires_at) > datetime.fromisoformat(PAST) + timedelta(days=29)

    # another runtime past its expiry is never chosen: marked expired, as if it didn't exist
    ok(d.dispatch("runtimes.create", name="erp", features=["dataset"]))
    set_row("erp", expires_at=PAST)
    assert ensure(d, "dataset").row.name == "default"
    assert row("erp").status == "expired"
    assert [c["scope"] for op, _, c in storage.calls if op == "storage.env_reset"] == [DEFAULT]
    listed = {r["name"]: r for r in ok(d.dispatch("runtimes.list"))["runtimes"]}
    assert listed["erp"]["status"] == "expired"


def test_a_runtime_rebuilt_meanwhile_is_not_marked_expired(tenant):
    """A call marks a ready runtime past its expiry `expired` only as it saw it: one that
    another process rebuilt meanwhile (a new expiry) stays ready."""
    with RuntimeCatalog.for_tenant(tenant) as cat:
        cat.add(rt("erp", "dataset", expires_at="2027-06-01T00:00:00+00:00"))  # rebuilt
        cat.mark_expired("erp", PAST)  # the expiry the call saw before the rebuild
        assert cat.get("erp").status == "ready"
        cat.mark_expired("erp", "2027-06-01T00:00:00+00:00")
        assert cat.get("erp").status == "expired"


def test_dedicated_runtime_created_with_plan_features_only(d, storage, capsys):
    ensure(d, "db")
    progress(capsys)
    plan = {"runtime": "pipeline-sales", "made_for": "pipeline:sales"}
    ready = ensure(d, "db", "dataset", **plan)
    r = row("pipeline-sales")
    assert (ready.row.name, r.made_by, r.made_for) == (
        "pipeline-sales",
        "pipeline",
        "pipeline:sales",
    )
    assert r.features == ("dataset", "db") and row("default").features == ("db",)
    assert ready.installed == ("dataset", "db")
    assert progress(capsys) == ["runtime pipeline-sales: creating it for its pipeline alone"]
    made = [a for a in adds(storage) if a[0] == "runtimes/pipeline-sales"]
    assert made == [("runtimes/pipeline-sales", ["dataset", "db"])]  # one build, its features
    # selection never uses it: a call that needs dataset gets it in default
    assert ensure(d, "dataset").row.name == "default"
    # a revision that needs one more feature adds it
    ensure(d, "db", "dataset", "echo", **plan)
    assert adds(storage)[-1] == ("runtimes/pipeline-sales", ["echo"])
    # past its expiry, a pipeline's own runtime is rebuilt like default
    set_row("pipeline-sales", expires_at=PAST)
    progress(capsys)
    ensure(d, "db", **plan)
    said = "runtime pipeline-sales: rebuilding it, as it expired on 2026-01-31"
    assert progress(capsys) == [said]

    # a runtime named without made_for must already have every feature
    ok(d.dispatch("runtimes.create", name="erp", features=["db"]))
    assert ensure(d, "db", runtime="erp").row.name == "erp"
    calls = len(storage.calls)
    e = refused(lambda: ensure(d, "db", "dataset", runtime="erp"), "FEATURE_MISSING")
    assert "plan names runtime erp" in e.hint
    assert [op for op in storage.ops()[calls:] if op != "storage.env_status"] == []
    op, params = command(e.hint, ": ")
    assert (op, params["name"], params["features"]) == ("runtimes.install", "erp", ("dataset",))
    e = refused(lambda: ensure(d, "db", runtime="erq"), "RUNTIME_NOT_FOUND")
    assert "Did you mean erp?" in e.hint
    assert not locks.folder(acme(), "erq").path.exists()  # a typo leaves no lock folder
    refused(lambda: ensure(d, "db", runtime="Bad Name"), "INVALID_NAME")


def test_concurrent_first_calls_build_default_once(make_d, storage, on_wait):
    """Two sessions make their first runtime call at the same moment: default is built once,
    the second waits for the build, then runs in it too. The build lasts until the other call
    is seen waiting for it."""
    sessions = [make_d(), make_d()]
    waiting = threading.Event()
    on_wait(lambda what: waiting.set())

    def slow():  # a build takes a while: the other call arrives meanwhile
        assert waiting.wait(WAIT_S)

    storage.hooks["storage.env_add"] = slow

    def both(*features: str) -> list[Ready]:
        waiting.clear()
        start = threading.Barrier(2, timeout=WAIT_S)

        def call(disp):
            start.wait()
            return ensure_runtime(disp._context("runtimes"), features)

        with ThreadPoolExecutor(2) as pool:
            got = [f.result(timeout=WAIT_S) for f in [pool.submit(call, s) for s in sessions]]
        assert [g.row.name for g in got] == ["default", "default"]
        assert all(g.lock.held for g in got)  # both calls run in it at once
        for g in got:
            g.lock.release()
        return got

    both()
    assert adds(storage) == [(DEFAULT, [])]  # one env_add
    creates = [c["scope"] for op, _, c in storage.calls if op == "storage.create"]
    assert creates.count(DEFAULT) == 1
    got = both("db")  # both need what default lacks: installed once
    assert adds(storage) == [(DEFAULT, []), (DEFAULT, ["db"])]
    assert sorted(g.installed for g in got) == [(), ("db",)]
    assert row("default").status == "ready"


def test_calls_with_no_drift_look_at_the_runtime_side_by_side(make_d, storage):
    """The drift test runs before the change lock, so calls that find nothing to change
    never queue on it just to look: both are inside env_status at once here, and neither
    looks again under the lock."""
    sessions = [make_d(), make_d()]
    ensure(sessions[0], "db")  # default exists with db: nothing left to change
    calls = len(storage.calls)
    inside = threading.Barrier(2, timeout=WAIT_S)  # broken unless both look at the same time
    storage.hooks["storage.env_status"] = inside.wait
    start = threading.Barrier(2, timeout=WAIT_S)

    def call(disp):
        start.wait()
        return ensure(disp, "db")

    with ThreadPoolExecutor(2) as pool:
        got = [f.result(timeout=WAIT_S) for f in [pool.submit(call, s) for s in sessions]]
    assert [g.row.name for g in got] == ["default", "default"]
    assert storage.ops()[calls:] == ["storage.env_status", "storage.env_status"]


def test_drift_found_before_the_lock_is_looked_at_again_under_it(d, storage, capsys):
    """A look before the lock that finds drift is only a hint: under the lock the runtime
    is looked at again (another call may have synced it meanwhile), then synced."""
    ensure(d, "db")
    storage.stale[DEFAULT] = {"plugins/db/pyproject.toml": {"runtime": "a" * 12, "main": "b" * 12}}
    progress(capsys)
    calls = len(storage.calls)
    ensure(d, "db")
    assert storage.ops()[calls:] == [
        "storage.env_status",  # before the lock: drift
        "storage.env_status",  # under it: still there
        "storage.env_sync",
        "storage.env_status",  # read back into the row after the change
    ]
    assert progress(capsys) == ["runtime default: syncing it, as plugins/db/pyproject.toml changed"]


@pytest.mark.parametrize(
    ("had", "why"),
    [
        ("a" * 12, "uv.lock gives it other versions now"),
        (None, "toft did not keep yet which versions of uv.lock it has"),
    ],
)
def test_a_runtime_whose_versions_an_update_changed_is_synced_at_its_next_call(
    d, storage, capsys, had, why
):
    ensure(d, "db")
    storage.stale[DEFAULT] = {"uv.lock": {"runtime": had, "main": "b" * 12}}
    progress(capsys)
    calls = len(storage.calls)
    for _ in range(2):
        ensure(d, "db")
    assert storage.ops()[calls:].count("storage.env_sync") == 1
    assert progress(capsys) == [f"runtime default: syncing it, as {why}"]


def test_an_archived_tenant_uses_a_runtime_whose_versions_an_update_changed(
    make_d, d, storage, capsys
):
    """Nothing in it can be changed, and it works as it is."""
    ensure(d, "db")
    archived = make_d(archived=True)
    for had in (None, "a" * 12):
        storage.stale[DEFAULT] = {"uv.lock": {"runtime": had, "main": "b" * 12}}
        progress(capsys)
        assert ensure(archived, "db").row.status == "ready"
        assert progress(capsys) == [] and "storage.env_sync" not in storage.ops()
        (listed,) = ok(archived.dispatch("runtimes.list"))["runtimes"]
        assert listed["stale"] is False
        assert ok(archived.dispatch("runtimes.doctor"))["findings"] == []
        shown = archived.dispatch("runtimes.show", name="default")
        assert ok(shown)["stale"] == ["uv.lock"] and shown.warnings == ()


def test_what_an_archived_tenant_refuses_leaves_the_runtime_as_it_was(make_d, d, storage):
    ensure(d, "db")
    archived = make_d(archived=True)
    refused(lambda: ensure(archived, "dataset"), "TENANT_ARCHIVED")
    assert row("default").status == "ready"
    plugin = {"plugins/db/pyproject.toml": {"runtime": "a" * 12, "main": "b" * 12}}
    versions = {"uv.lock": {"runtime": "a" * 12, "main": "b" * 12}}
    for stale in (plugin, plugin | versions):  # the call may need what the plugin has by now
        storage.stale[DEFAULT] = stale
        refused(lambda: ensure(archived, "db"), "TENANT_ARCHIVED")
        assert row("default").status == "ready"
    del storage.stale[DEFAULT]
    assert ensure(archived, "db").row.status == "ready"


def test_a_runtime_in_use_takes_an_updates_versions_once_it_is_free(make_d, storage, capsys):
    """A job that runs over an update holds up nobody: the next call runs beside it, as before."""
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.3))
    ensure(d, "db")
    storage.stale[DEFAULT] = {"uv.lock": {"runtime": "a" * 12, "main": "b" * 12}}
    running = ensure(d, "db", hold=True)
    assert storage.ops().count("storage.env_sync") == 1  # nobody used it
    storage.stale[DEFAULT] = {"uv.lock": {"runtime": "b" * 12, "main": "c" * 12}}
    progress(capsys)
    ensure(d, "db")
    assert storage.ops().count("storage.env_sync") == 1 and progress(capsys) == []
    refused(lambda: ensure(d, "db", waits=True), "RUNTIME_BUSY")  # it was asked to
    running.lock.release()
    ensure(d, "db")
    assert storage.ops().count("storage.env_sync") == 2


def test_interrupted_build_recovered(make_d, storage, capsys):
    """A change stopped by a crash leaves its row building with nobody holding the lock: the
    next call rebuilds it, and never waits on it forever."""
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.3))
    ensure(d, "db")
    set_row("default", status="building")  # what a process killed mid-install leaves
    progress(capsys)
    seen = []
    storage.hooks["storage.env_reset"] = lambda: seen.append(row("default").last_error_code)
    ready = ensure(d, "db")
    assert progress(capsys) == [
        "runtime default: rebuilding it, as an earlier change of it was interrupted"
    ]
    assert seen == ["INTERRUPTED"]  # marked broken first, so a failed rebuild says why
    del storage.hooks["storage.env_reset"]
    assert storage.last("storage.env_reset") == {"scope": DEFAULT, "dry_run": False}
    r = row("default")
    assert (r.status, r.last_error_code, ready.row.status) == ("ready", None, "ready")

    # a build still running (its builder holds the lock) is waited for, never taken over
    set_row("default", status="building")
    calls = len(storage.calls)
    with locks.for_change(locks.folder(acme(), "default"), wait_s=1):
        e = refused(lambda: ensure(d, "db"), "RUNTIME_BUSY")
    assert "being changed" in e.message and storage.calls[calls:] == []
    assert row("default").status == "building"
    ensure(d, "db")
    assert row("default").status == "ready"

    # a change that failed leaves it broken: the next call rebuilds it first
    storage.fail["storage.env_add"] = HandlerError(ErrorCategory.EXTERNAL, "UV_FAILED", "m", "h")
    refused(lambda: ensure(d, "dataset"), "UV_FAILED")
    assert (row("default").status, row("default").last_error_code) == ("broken", "UV_FAILED")
    del storage.fail["storage.env_add"]
    progress(capsys)
    ensure(d, "dataset")
    assert progress(capsys) == [
        "runtime default: rebuilding it, as its last change failed (UV_FAILED)",
        "runtime default: installing dataset (first use)",
    ]
    assert row("default").status == "ready"


def test_busy_runtime_change_times_out(make_d, storage, capsys):
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.3, default="dev"))
    ok(d.dispatch("runtimes.create", name="dev"))
    call = ensure(d, hold=True)  # a call (or an open cursor) runs in dev, the default
    assert call.row.name == "dev"
    calls = len(storage.calls)
    progress(capsys)
    start = time.monotonic()
    e = d.dispatch("runtimes.install", name="dev", features=["db"]).errors[0]
    assert e.code == "RUNTIME_BUSY" and 0.3 <= time.monotonic() - start < WAIT_S
    assert "in use (1 call or open cursor)" in e.message
    assert "a notebook or another toft command using runtime dev" in e.hint
    assert progress(capsys) == [
        "runtime dev: waiting for 1 call or open cursor using it to end (up to 0.3 s)"
    ]
    assert d.dispatch("runtimes.uninstall", name="dev", features=["db"]).errors[0].code == (
        "RUNTIME_BUSY"
    )
    # another call that needs what dev lacks waits the same way: never installed under a call
    refused(lambda: ensure(d, "db"), "RUNTIME_BUSY")
    assert [op for op in storage.ops()[calls:] if op != "storage.env_status"] == []
    r = row("dev")
    assert (r.status, r.last_error_code, r.features) == ("ready", None, ())
    # calls that need nothing new still share it
    ensure(d)
    call.lock.release()
    got = ok(d.dispatch("runtimes.install", name="dev", features=["db"]))
    assert got["features"] == ["db"]


def test_waits_are_said_before_the_change(make_d, storage, capsys, on_wait):
    """Each wait is said once it starts, and the step it waited for after it: the holder
    lets go as soon as the wait is said."""
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=WAIT_S))
    held: list = []
    on_wait(lambda what: held.pop().release())
    held.append(ensure(d, hold=True).lock)  # a call runs in default, and ends once waited for
    progress(capsys)
    ensure(d, "db")
    assert progress(capsys) == [
        f"runtime default: waiting for 1 call or open cursor using it to end (up to {WAIT_S} s)",
        "runtime default: installing db (first use)",  # said once it can install
    ]
    held.append(locks.for_change(locks.folder(acme(), "default"), wait_s=1))  # a command
    ensure(d, "dataset")
    assert progress(capsys) == [
        f"runtime default: waiting for another command changing it (up to {WAIT_S} s)",
        "runtime default: installing dataset (first use)",
    ]
    held.append(locks.for_use(locks.folder(acme(), "default"), wait_s=1))
    set_row("default", status="broken", last_error_code="UV_FAILED")
    ensure(d, "dataset")
    assert progress(capsys) == [
        f"runtime default: waiting for 1 call or open cursor using it to end (up to {WAIT_S} s)",
        "runtime default: rebuilding it, as its last change failed (UV_FAILED)",
    ]
    assert held == []


def test_a_killed_builder_is_recovered(make_d, storage, capsys, tmp_path):
    """A process killed while it changed default (its row still building): once the OS has
    freed its lock, the next call takes over without waiting out busy_wait_s and rebuilds it."""
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=WAIT_S))
    ensure(d, "db")
    where = locks.folder(acme(), "default")
    builder = start_holder(where, "change", tmp_path / "ready")
    set_row("default", status="building")  # what it was doing when it was killed
    kill(builder)
    # Windows frees a dead process's lock after a delay that grows with the machine's load;
    # wait for that, so the call below meets a free lock and a row still building.
    locks.for_change(where, wait_s=5).release()
    progress(capsys)
    start = time.monotonic()
    ready = ensure(d, "db")
    assert time.monotonic() - start < 5  # it did not wait out busy_wait_s
    assert progress(capsys) == [
        "runtime default: rebuilding it, as an earlier change of it was interrupted"
    ]
    assert (ready.row.status, ready.row.name) == ("ready", "default")
    assert row("default").last_error_code is None


def test_plugin_pyproject_change_triggers_sync(d, storage, capsys):
    ensure(d, "db")
    storage.stale[DEFAULT] = {"plugins/db/pyproject.toml": {"runtime": "a" * 12, "main": "b" * 12}}
    progress(capsys)
    ensure(d, "db")
    assert progress(capsys) == ["runtime default: syncing it, as plugins/db/pyproject.toml changed"]
    assert storage.last("storage.env_sync") == {"scope": DEFAULT}
    # built for another toft version: synced too
    set_row("default", toft_version="0.0.0-old")
    ensure(d, "db")
    assert progress(capsys) == [
        f"runtime default: syncing it, as it was built for toft 0.0.0-old (main: {toft_version()})"
    ]
    assert row("default").toft_version == toft_version()
    # its environment (.venv) is gone: synced, which builds it again
    storage.defs[DEFAULT].built_at = None
    ensure(d, "db")
    assert progress(capsys) == ["runtime default: syncing it, as its venv is missing"]
    # built from another checkout: rebuilt from runtime.toml
    storage.stale[DEFAULT] = {"source": {"runtime": "~/old/toft", "main": "~/src/toft"}}
    ensure(d, "db")
    assert progress(capsys) == [
        "runtime default: rebuilding it, as it was built from another checkout"
    ]
    assert [op for op in storage.ops() if op in ("storage.env_sync", "storage.env_reset")] == [
        "storage.env_sync",
        "storage.env_sync",
        "storage.env_sync",
        "storage.env_reset",
    ]
    storage.stale.pop(DEFAULT)
    # nothing differs any more: nothing runs but the look
    calls = len(storage.calls)
    ensure(d, "db")
    assert storage.ops()[calls:] == ["storage.env_status"] and progress(capsys) == []


def test_a_failed_look_leaves_the_check_to_the_one_under_the_lock(d, storage):
    ensure(d, "db")
    free("default")
    seen = []

    def once() -> None:  # the first env_status (the look) fails, the next (under the lock) works
        seen.append(1)
        if len(seen) > 1:
            storage.fail.pop("storage.env_status", None)

    storage.hooks["storage.env_status"] = once
    storage.fail["storage.env_status"] = HandlerError(
        ErrorCategory.EXTERNAL, "ENV_BUSY", "storage is busy for a moment", "wait a moment"
    )
    assert ensure(d, "db").installed == ()
    assert len(seen) >= 2
    free("default")


def test_a_malformed_feature_is_refused_before_any_runtime_is_touched(d, storage):
    refused(lambda: ensure(d, "db[oracle"), "INVALID_PARAMS")
    assert storage.calls == [] and row("default") is None
