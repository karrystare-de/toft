"""A pipeline's own runtime (ticket 92): whose it is and what it is called, that it holds what the
pipeline's latest revision needs and nothing else, and that nothing else uses it. Every change
goes through the fake storage; `test_pipeline_jobs.py` runs a pipeline in one."""

from __future__ import annotations

import contextlib
import dataclasses
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.packages import toft_version
from toft.core.params import Params
from toft.dispatch import Handler, Outcome, Planner, Request
from toft.runtimes import locks
from toft.runtimes.catalog import RuntimeCatalog
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.ensure import foresee
from toft.runtimes.explain import would
from toft_pipeline.own_runtime import runtime_name

from .conftest import acme, ago, err, failure, free, ok, row, rows, set_row
from .test_maintenance import as_, calling
from .test_select import PAST, ensure, progress, refused

WAIT_S = 60
SALES, OTHER = new_id(), new_id()


def own(name: str = "sales", key: str = SALES, **more: Any) -> dict[str, Any]:
    """The plan of a run of the saved pipeline `name`, whose id is `key`: its runtime, and the
    one it takes over when it has none."""
    whose = {"made_for": f"pipeline:{key}", "takes_over": f"draft:{name}"}
    return {"runtime": runtime_name(name), **whose, **more}


def draft(name: str = "sales", **more: Any) -> dict[str, Any]:
    """The plan of a dry run of the pipeline `name`, which was never saved."""
    return {"runtime": runtime_name(name), "made_for": f"draft:{name}", **more}


def declare(checkout: Path, *clash: tuple[str, str | None]) -> None:
    """The checkout declares that these can't be installed together."""
    parts = (
        f'{{ package = "toft-{plugin}"' + (f', extra = "{extra}" }}' if extra else " }")
        for plugin, extra in clash
    )
    text = f"[tool.uv]\nconflicts = [[{', '.join(parts)}]]\n"
    (checkout / "pyproject.toml").write_text(text, encoding="utf-8")


def removed(storage: Any) -> list[tuple[str, list[str]]]:
    asked = [p for op, _, p in storage.calls if op == "storage.env_remove"]
    return [(p["scope"], list(p["features"])) for p in asked]


def changes(storage: Any) -> list[str]:
    """The changes of a runtime storage was asked for, in order."""
    made = ("add", "remove", "reset", "sync")
    return [op for op in storage.ops() if op in {f"storage.env_{change}" for change in made}]


def upgraded(storage: Any, name: str = "pipeline-sales") -> None:
    """Toft has a new version with a new dependency, which only a sync or a rebuild downloads."""
    set_row(name, toft_version="0.0.0-old")
    asked = len(storage.calls)

    def offline() -> None:
        if not {"storage.env_sync", "storage.env_reset"} & set(storage.ops()[asked:]):
            raise failure("PACKAGES_UNAVAILABLE")

    storage.hooks["storage.env_remove"] = offline


def plugin_gone(storage: Any, plugin: str = "echo", name: str = "pipeline-sales") -> None:
    """The checkout has no such plugin any more: whatever installs the whole runtime anew says
    so, and what takes the plugin away writes the runtime anew without it."""
    scope = f"runtimes/{name}"

    def gone() -> None:
        if plugin in storage.defs[scope].features:
            raise failure("FEATURE_UNKNOWN", ErrorCategory.NOT_FOUND)

    storage.hooks["storage.env_reset"] = storage.hooks["storage.env_sync"] = gone
    storage.hooks["storage.env_remove"] = lambda: storage.stale.pop(scope, None)
    storage.stale[scope] = {f"plugins/{plugin}/pyproject.toml": {"runtime": "1", "main": None}}


# -- whose it is ------------------------------------------------------------------------------


def test_a_renamed_pipeline_keeps_the_runtime_it_has(d, storage):
    ensure(d, "db", **own())
    ready = ensure(d, "db", **own("orders"))
    assert ready.row.name == "pipeline-sales" and ready.installed == ()
    assert [r.name for r in rows()] == ["pipeline-sales"]


def test_a_draft_s_runtime_is_left_when_the_pipeline_gets_one_as_it_is_taken_over(
    make_d, storage, monkeypatch
):
    first, second = make_d(), make_d()
    ensure(first, "db", **draft())
    update, there = RuntimeCatalog.update, []

    def meanwhile(cat: RuntimeCatalog, name: str, **changes: Any) -> None:
        if "made_for" in changes and not there:
            there.append(ensure(second, "db", **own("orders")).row.name)
        update(cat, name, **changes)

    with monkeypatch.context() as patched:
        patched.setattr(RuntimeCatalog, "update", meanwhile)
        ready = ensure(first, "db", **own())
    assert [ready.row.name] == there == ["pipeline-orders"]
    assert row("pipeline-sales").made_for == "draft:sales"
    free("pipeline-sales")


def test_a_name_another_runtime_has_gets_a_number(d, storage):
    ok(d.dispatch("runtimes.create", name="pipeline-sales", features=["db"]))
    assert ensure(d, "db", **own()).row.name == "pipeline-sales-2"
    assert ensure(d, "db", **own(key=OTHER)).row.name == "pipeline-sales-3"
    assert ensure(d, "db", **own()).row.name == "pipeline-sales-2"
    assert row("pipeline-sales").made_by == "manual"
    assert foresee(d._context("runtimes"), ["db"], **own(key=OTHER)).runtime == "pipeline-sales-3"


def test_a_saved_pipeline_takes_over_the_runtime_its_draft_was_tried_in(d, storage):
    ensure(d, "db", "echo", **draft())
    assert row("pipeline-sales").made_for == "draft:sales"
    assert foresee(d._context("runtimes"), ["db"], **own()).runtime == "pipeline-sales"
    ready = ensure(d, "db", **own(exact=True))
    assert (ready.row.name, ready.row.made_for) == ("pipeline-sales", f"pipeline:{SALES}")
    assert ready.row.features == ("db",) and len(rows()) == 1
    # the draft of another pipeline of that name has one of its own again
    assert ensure(d, "db", **draft()).row.name == "pipeline-sales-2"


def test_the_one_its_draft_was_tried_in_is_found_whatever_it_is_called(d, storage):
    ok(d.dispatch("runtimes.create", name="pipeline-sales", features=["db"]))
    assert ensure(d, "db", **draft()).row.name == "pipeline-sales-2"
    assert foresee(d._context("runtimes"), ["db"], **own()).runtime == "pipeline-sales-2"
    assert ensure(d, "db", **own()).row.name == "pipeline-sales-2"
    assert row("pipeline-sales-2").made_for == f"pipeline:{SALES}" and len(rows()) == 2


@pytest.mark.parametrize(("tried", "saved"), [("sales.", "sales"), ("a" * 95 + "1", "a" * 95)])
def test_the_draft_of_another_name_keeps_its_runtime(d, storage, tried, saved):
    """The two names have one runtime's name between them."""
    ensure(d, "db", "echo", **draft(tried))
    ready = ensure(d, "files", **own(saved, exact=True))
    assert ready.row.name != row(runtime_name(tried)).name and ready.removed == ()
    assert row(runtime_name(tried)).made_for == f"draft:{tried}"
    assert row(runtime_name(tried)).features == ("db", "echo")


def test_a_draft_s_runtime_left_half_removed_stops_no_saved_pipeline(d, storage):
    """`runtimes remove` or gc finishes that. The draft itself is refused in it, as any call is."""
    ensure(d, "db", **draft())
    set_row("pipeline-sales", status="broken", last_error_code="REMOVING")
    assert foresee(d._context("runtimes"), ["db"], **own()).runtime == "pipeline-sales-2"
    assert ensure(d, "db", **own()).row.name == "pipeline-sales-2"
    assert row("pipeline-sales").last_error_code == "REMOVING"
    refused(lambda: ensure(d, "db", **draft()), "RUNTIME_BEING_REMOVED")


@pytest.mark.parametrize("step", ["storage.create", "storage.env_add"])
@pytest.mark.parametrize("tried", [False, True])
def test_a_pipeline_renamed_during_its_first_run_has_one_runtime(make_d, storage, step, tried):
    """A second run wants another name for it, whose locks the first one does not hold: the one
    whose runtime is there first has it, and both run in that."""
    first, second = make_d(), make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    if tried:  # under the name it has now
        ensure(first, "db", **draft("orders"))
    got = []

    def meanwhile() -> None:
        storage.hooks.clear()
        try:
            got.append(ensure(second, "db", **own("orders")).row.name)
        except HandlerError as exc:  # the first one's is still being built
            got.append(exc.code)

    storage.hooks[step] = meanwhile
    here = ensure(first, "db", **own()).row.name
    first_there = step == "storage.env_add"  # its row
    assert (here, got) == (
        ("pipeline-sales", ["RUNTIME_BUSY"])
        if first_there
        else ("pipeline-orders", ["pipeline-orders"])
    )
    assert row(here).made_for == f"pipeline:{SALES}" and row(here).status == "ready"
    assert ensure(second, "db", **own("orders")).row.name == here
    left = {here, "pipeline-orders"} if tried else {here}  # the draft's own, for gc
    assert {r.name for r in rows()} == left == {f.name for f in locks.folders(acme())}
    runtimes = {scope for scope, kind in storage.scopes.items() if kind == "runtime"}
    assert runtimes == {f"runtimes/{name}" for name in left}


def test_two_first_runs_of_two_pipelines_that_want_one_name_get_two(make_d, storage, on_wait):
    """The second waits for the first one's build, finds another pipeline's runtime there and
    takes the next name."""
    waiting = threading.Event()
    on_wait(lambda what: waiting.set())

    def slow() -> None:
        assert waiting.wait(WAIT_S)

    # it has the name's lock and no row yet: one that found its row would not wait for it
    storage.hooks["storage.create"] = slow
    start = threading.Barrier(2, timeout=WAIT_S)

    def call(disp: Any, key: str) -> str:
        start.wait()
        return ensure(disp, "db", **own(key=key)).row.name

    with ThreadPoolExecutor(2) as pool:
        made = [pool.submit(call, make_d(), key) for key in (SALES, OTHER)]
        names = {f.result(timeout=WAIT_S) for f in made}
    assert names == {"pipeline-sales", "pipeline-sales-2"}
    assert {r.made_for for r in rows()} == {f"pipeline:{SALES}", f"pipeline:{OTHER}"}


# -- what it holds ----------------------------------------------------------------------------


def test_the_latest_revision_takes_away_what_it_no_longer_needs(d, storage, capsys):
    ensure(d, "db[oracle,postgres]", "dataset", "echo", **own(exact=True))
    progress(capsys)
    ready = ensure(d, "db[oracle]", "dataset", **own(exact=True))
    assert ready.row.features == ("dataset", "db[oracle]") and ready.installed == ()
    assert removed(storage) == [("runtimes/pipeline-sales", ["db[postgres]", "echo"])]
    assert progress(capsys) == [
        "runtime pipeline-sales: removing db[postgres], echo, which its pipeline no longer needs"
    ]
    # other features: what the run needs comes first, so a refusal of it has cost nothing
    ensure(d, "files", **own(exact=True))
    assert row("pipeline-sales").features == ("files",)
    assert changes(storage)[-2:] == ["storage.env_add", "storage.env_remove"]


def test_the_same_features_change_nothing(d, storage):
    ensure(d, "db[oracle]", "dataset", **own(exact=True))
    calls = len(storage.calls)
    ensure(d, "dataset", "db", "db[oracle]", **own(exact=True))
    assert set(storage.ops()[calls:]) == {"storage.env_status"}


def test_another_run_adds_what_it_lacks_and_takes_nothing_away(d, storage):
    """An older revision, a dry run, a draft: the latest one's features stay for its next run."""
    ensure(d, "db", **own(exact=True))
    assert ensure(d, "echo", **own()).installed == ("echo",)
    assert row("pipeline-sales").features == ("db", "echo") and removed(storage) == []


def test_what_can_t_stand_beside_the_others_takes_their_place(d, storage, capsys):
    """An older revision whose features can't be installed beside the latest one's."""
    ensure(d, "db[oracle]", **own(exact=True))

    def clash() -> None:
        scope = storage.runtime(storage.calls[-1][2]["scope"])
        if "db[oracle]" in scope.features and storage.calls[-1][2]["features"]:
            raise HandlerError(ErrorCategory.CONFLICT, "ENV_CONFLICT", "clash", "fix")

    storage.hooks["storage.env_add"] = clash
    progress(capsys)
    ready = ensure(d, "db[postgres]", **own())
    assert (ready.row.status, ready.row.features) == ("ready", ("db[postgres]",))
    assert progress(capsys) == [
        "runtime pipeline-sales: installing db[postgres] (first use)",
        "runtime pipeline-sales: removing db[oracle], which this run can't have beside its own",
        "runtime pipeline-sales: installing db[postgres] (first use)",
    ]


def test_a_run_never_waits_to_take_a_feature_away(make_d, storage, capsys):
    """It has all it needs, so it goes beside whoever uses the runtime; the first run that has
    the runtime to itself takes the feature away."""
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    held = ensure(d, "db", "echo", hold=True, **own(exact=True))
    progress(capsys)
    ready = ensure(d, "db", **own(exact=True))
    assert (ready.removed, ready.warnings) == ((), ())
    assert row("pipeline-sales").features == ("db", "echo") and changes(storage)[1:] == []
    assert progress(capsys) == []
    held.lock.release()
    assert ensure(d, "db", **own(exact=True)).removed == ("echo",)
    assert row("pipeline-sales").features == ("db",)


def test_one_that_may_wait_does_and_says_who_uses_it(make_d, storage, capsys):
    """`toft pipeline prepare`, which is there to leave the runtime as it should be."""
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    held = ensure(d, "db", "echo", hold=True, **own(exact=True))
    refused(lambda: ensure(d, "db", waits=True, **own(exact=True)), "RUNTIME_BUSY")
    assert row("pipeline-sales").features == ("db", "echo") and removed(storage) == []
    assert "waiting for 1 call or open cursor" in progress(capsys)[-1]
    held.lock.release()
    assert ensure(d, "db", waits=True, **own(exact=True)).removed == ("echo",)


def test_after_an_upgrade_of_toft_it_is_synced_before_anything_goes(d, storage):
    """The new toft's dependency is downloaded by the sync, and by nothing else."""
    ensure(d, "db", "echo", **own(exact=True))
    upgraded(storage)
    ready = ensure(d, "db", **own(exact=True))
    assert (ready.row.status, ready.row.features) == ("ready", ("db",))
    assert (ready.removed, ready.warnings) == (("echo",), ())
    assert changes(storage)[1:] == ["storage.env_sync", "storage.env_remove"]


@pytest.mark.parametrize("expired", [True, False])
def test_a_feature_whose_plugin_is_gone_stops_nothing(d, storage, capsys, expired):
    """Neither a rebuild nor a sync can be done with it, so it goes, and then they can."""
    ensure(d, "db", "echo", **own(exact=True))
    plugin_gone(storage)
    if expired:
        set_row("pipeline-sales", expires_at=PAST)
        storage.defs["runtimes/pipeline-sales"].built_at = PAST
        storage.defs["runtimes/pipeline-sales"].expires_after_days = 1
    progress(capsys)
    ready = ensure(d, "db", **own(exact=True))
    assert (ready.row.status, ready.row.features) == ("ready", ("db",))
    assert ready.removed == ("echo",)
    said = [line.split(": ")[1].split(" ")[0] for line in progress(capsys)]
    assert said == (
        ["rebuilding", "removing", "rebuilding"] if expired else ["syncing", "removing"]
    )


@pytest.mark.parametrize("code", ["ENV_CONFLICT", "PACKAGES_UNAVAILABLE"])
def test_so_does_one_that_can_t_be_installed_with_the_rest_any_more(d, storage, code):
    """An upgrade brought a clash, or there is no network and the store lacks what it needs."""
    ensure(d, "db", "echo", **own())
    set_row("pipeline-sales", toft_version="0.0.0-old")

    def with_echo() -> None:
        if "echo" in storage.defs["runtimes/pipeline-sales"].features:
            raise failure(code)

    storage.hooks["storage.env_sync"] = with_echo
    ready = ensure(d, "db", **own())
    assert (ready.row.status, ready.row.features) == ("ready", ("db",))
    assert changes(storage)[1:] == ["storage.env_sync", "storage.env_remove"]
    # and one that the run needs is refused as storage says
    set_row("pipeline-sales", toft_version="0.0.0-old")
    storage.hooks.clear()
    storage.fail["storage.env_sync"] = failure(code)
    refused(lambda: ensure(d, "db", **own()), code)


def test_a_plugin_that_is_gone_and_an_upgrade_of_toft_at_once(d, storage):
    ensure(d, "db", "echo", **own(exact=True))
    set_row("pipeline-sales", toft_version="0.0.0-old")
    plugin_gone(storage)
    ready = ensure(d, "db", **own(exact=True))
    assert (ready.row.status, ready.row.features) == ("ready", ("db",))
    assert ready.row.toft_version == toft_version() and ready.warnings == ()


def test_an_earlier_revision_too_goes_on_without_a_plugin_that_is_gone(d, storage):
    """No run of any revision can use it, and the runtime can't be made whole with it."""
    ensure(d, "db", "echo", **own(exact=True))
    plugin_gone(storage)
    assert ensure(d, "db", **own()).row.features == ("db",)


def test_what_a_killed_change_left_in_it_goes_too_when_it_stops_a_rebuild(d, storage):
    """Its row says what it held before that change; its files say what it holds."""
    ensure(d, "db", **own())
    storage.defs["runtimes/pipeline-sales"].features = ["db", "echo"]
    set_row("pipeline-sales", status="building")
    plugin_gone(storage)
    ready = ensure(d, "db", **own())
    assert (ready.row.status, ready.row.features) == ("ready", ("db",))


def test_a_feature_that_can_t_be_taken_away_is_a_warning(d, storage):
    """The run has all it needs, so it goes; the next one tries again."""
    ensure(d, "db", "echo", **own(exact=True))
    storage.fail["storage.env_remove"] = failure("PACKAGES_UNAVAILABLE")
    ready = ensure(d, "db", **own(exact=True))
    assert (ready.row.status, ready.row.features) == ("ready", ("db", "echo"))
    (said,) = ready.warnings
    assert said.code == "FEATURES_NOT_REMOVED" and "echo" in said.message
    assert "PACKAGES_UNAVAILABLE" in said.message and "fix PACKAGES" in said.hint
    assert ready.removed == () and changes(storage)[1:] == ["storage.env_remove"]
    del storage.fail["storage.env_remove"]
    assert ensure(d, "db", **own(exact=True)).removed == ("echo",)


def test_one_that_taking_a_feature_away_broke_is_rebuilt_for_the_run(d, storage):
    ensure(d, "db", "echo", **own(exact=True))
    storage.fail["storage.env_remove"] = failure("UV_FAILED")
    ready = ensure(d, "db", **own(exact=True))
    assert (ready.row.status, [w.code for w in ready.warnings]) == (
        "ready",
        ["FEATURES_NOT_REMOVED"],
    )
    assert changes(storage)[1:] == ["storage.env_remove", "storage.env_reset"]
    # not whole, and it can't be made so: that ends the run
    storage.fail["storage.env_reset"] = failure("UV_FAILED")
    refused(lambda: ensure(d, "db", **own(exact=True)), "UV_FAILED")
    assert row("pipeline-sales").status == "broken"


@pytest.mark.parametrize("status", ["broken", "building"])
def test_one_left_half_changed_is_never_ready_before_it_is_rebuilt(d, storage, status):
    """Taking a feature away from it mends nothing: it stays broken until the rebuild is done."""
    ensure(d, "db", "echo", **own(exact=True))
    set_row("pipeline-sales", status=status, last_error_code=None)
    seen = []
    storage.hooks["storage.env_reset"] = lambda: seen.append(row("pipeline-sales").status)
    storage.fail["storage.env_reset"] = HandlerError(ErrorCategory.EXTERNAL, "UV_FAILED", "m", "h")
    refused(lambda: ensure(d, "db", **own(exact=True)), "UV_FAILED")
    assert row("pipeline-sales").status == "broken"
    del storage.fail["storage.env_reset"]
    ensure(d, "db", **own(exact=True))
    r = row("pipeline-sales")
    assert (r.status, r.features, seen) == ("ready", ("db",), ["building", "building"])


def test_one_whose_first_build_was_refused_is_built_for_the_revision_that_runs_next(d, storage):
    storage.fail["storage.env_add"] = HandlerError(
        ErrorCategory.CONFLICT, "ENV_CONFLICT", "clash", "fix"
    )
    clash = refused(lambda: ensure(d, "db", "echo", **own(exact=True)), "ENV_CONFLICT")
    assert "Make two pipelines" in clash.hint and row("pipeline-sales").status == "broken"
    del storage.fail["storage.env_add"]
    ready = ensure(d, "db", **own(exact=True))
    assert (ready.row.status, ready.row.features) == ("ready", ("db",))
    assert removed(storage) == []


def test_it_is_not_called_ready_between_the_two_changes(d, storage):
    """So a process killed there leaves no half runtime that the next run takes for a whole one."""
    ensure(d, "db", "echo", **own(exact=True))
    set_row("pipeline-sales", status="broken", last_error_code="UV_FAILED")
    plugin_gone(storage)  # else the rebuild comes first, and makes it whole
    seen = []

    def look() -> None:
        r = row("pipeline-sales")
        if "storage.env_remove" in storage.ops():
            seen.append((r.status, r.last_error_code, r.features))

    storage.hooks["storage.env_status"] = look
    ensure(d, "db", **own(exact=True))
    assert seen[0] == ("broken", "FEATURE_UNKNOWN", ("db",))


def test_what_it_would_do_is_told_without_doing_it(d, storage):
    ensure(d, "db", "echo", **own(exact=True))
    ops = len(storage.calls)
    seen = foresee(d._context("runtimes"), ["db", "files"], **own(exact=True))
    assert (seen.runtime, seen.remove, seen.install) == ("pipeline-sales", ("echo",), ("files",))
    assert foresee(d._context("runtimes"), ["db"], **own()).remove == ()
    assert set(storage.ops()[ops:]) <= {"storage.env_status"}


def test_what_is_declared_at_odds_with_a_run_goes_before_it_installs_anything(d, storage, checkout):
    """Two revisions that can't stand side by side: uv is not asked first, and it is told."""
    ensure(d, "db[oracle]", "dataset", **own(exact=True))
    declare(checkout, ("db", "oracle"), ("db", "postgres"))
    for exact in (False, True):
        seen = foresee(d._context("runtimes"), ["db[postgres]"], **own(exact=exact))
        assert (seen.remove, seen.install) == (("dataset", "db[oracle]"), ("db[postgres]",))
        assert would(seen) == (
            "remove dataset, db[oracle] from runtime pipeline-sales, which this run can't have "
            "beside its own; then install db[postgres] into it"
        )
    ready = ensure(d, "db[postgres]", **own())
    assert (ready.row.features, ready.removed) == (("db[postgres]",), ("dataset", "db[oracle]"))
    assert changes(storage)[1:] == ["storage.env_remove", "storage.env_add"]


def test_a_clash_with_what_default_holds_takes_nothing_from_it(d, storage, checkout):
    ok(d.dispatch("runtimes.create", name="default", features=["db[oracle]"]))
    declare(checkout, ("db", "oracle"), ("db", "postgres"))

    def clash() -> None:
        if storage.calls[-1][2]["scope"] == "runtimes/default":
            raise failure("ENV_CONFLICT", ErrorCategory.CONFLICT)

    storage.hooks["storage.env_add"] = clash
    seen = foresee(d._context("runtimes"), ["db[postgres]"])
    assert (seen.runtime, seen.remove) == ("default", ()) and seen.conflict is not None
    assert ensure(d, "db[postgres]").row.name == seen.conflict
    assert row("default").features == ("db[oracle]",)
    assert "storage.env_remove" not in storage.ops()


def test_features_the_checkout_declares_at_odds_are_refused_before_anything_runs(
    d, storage, checkout
):
    declare(checkout, ("db", "oracle"), ("echo", None))
    error = refused(lambda: ensure(d, "db[oracle]", "echo", **own()), "ENV_CONFLICT")
    assert "db[oracle] and echo" in error.message and "two" in error.hint
    assert storage.ops() == [] and rows() == []
    seen = foresee(d._context("runtimes"), ["db[oracle]", "echo"], **own())
    assert seen.refused is not None and seen.refused.code == "ENV_CONFLICT"
    assert not locks.folder(acme(), "pipeline-sales").path.exists()


# -- that it is nobody else's -------------------------------------------------------------------


def test_a_document_can_t_name_another_pipeline_s_runtime(d, storage):
    ensure(d, "db", **own())
    error = refused(lambda: ensure(d, "db", runtime="pipeline-sales"), "RUNTIME_OF_PIPELINE")
    assert "toft runtimes create" in error.hint
    seen = foresee(d._context("runtimes"), ["db"], runtime="pipeline-sales")
    assert seen.refused is not None and seen.refused.code == "RUNTIME_OF_PIPELINE"


def test_nor_one_whose_name_a_pipeline_s_runtime_got_as_the_run_began(d, storage):
    """The one the owner made was removed and its name taken, before this run had its lock."""
    ok(d.dispatch("runtimes.create", name="pipeline-sales", features=["db"]))

    def meanwhile() -> None:  # as it is looked at, which needs no lock
        storage.hooks.clear()
        set_row("pipeline-sales", made_by="pipeline", made_for=f"pipeline:{OTHER}")

    storage.hooks["storage.env_status"] = meanwhile
    refused(lambda: ensure(d, "db", runtime="pipeline-sales"), "RUNTIME_OF_PIPELINE")
    assert storage.hooks == {}
    free("pipeline-sales")


def test_nothing_is_installed_in_it_by_hand(d, storage):
    """Its next run would take it away again. Its expiry is the owner's to set."""
    ensure(d, "db", **own())
    for given in ({"features": ["echo"]}, {"package": ["requests"]}, {"kit": ["fixedwidth"]}):
        error = err(
            d.dispatch("runtimes.install", name="pipeline-sales", **given), "RUNTIME_OF_PIPELINE"
        )
        assert "toft runtimes create" in error.hint
    err(
        d.dispatch("runtimes.uninstall", name="pipeline-sales", features=["db"]),
        "RUNTIME_OF_PIPELINE",
    )
    ok(d.dispatch("runtimes.install", name="pipeline-sales", expires_after=3))
    assert row("pipeline-sales").features == ("db",) and row("pipeline-sales").expires_at


def test_one_that_a_run_uses_is_not_removed(make_d):
    d = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    held = ensure(d, "db", hold=True, **own())
    err(d.dispatch("runtimes.remove", name="pipeline-sales"), "RUNTIME_BUSY")
    held.lock.release()
    free("pipeline-sales")
    assert row("pipeline-sales").status == "ready"


def test_removing_it_says_that_the_next_run_makes_it_again(d):
    ensure(d, "db", **own())
    got = ok(d.dispatch("runtimes.remove", name="pipeline-sales"))
    assert "next run of its pipeline" in got["note"] and "runtimes create" not in got["note"]
    assert ensure(d, "db", **own()).installed == ("db",)


@pytest.mark.parametrize("name", ["sales", "0" * 26])
def test_a_draft_s_goes_when_nobody_used_it_for_long(d, name):
    """Nothing says when a pipeline that was never saved is gone. One may have a name that looks
    like an id."""
    ensure(d, "db", **draft(name))
    set_row(runtime_name(name), expires_at=ago(1))
    assert ok(d.dispatch("runtimes.gc", dry_run=True))["items"] == []
    set_row(runtime_name(name), last_used_at=ago(31))
    (item,) = ok(d.dispatch("runtimes.gc"))["items"]
    assert (item["name"], item["reason"]) == (
        runtime_name(name),
        "unused for 31 days (keep_unused_days 30)",
    )


# -- whose it is, as it is shown, and made ready without a run ----------------------------------


@dataclass(frozen=True, kw_only=True)
class RunParams(Params):
    needs: tuple[str, ...] = ()
    key: str | None = None
    refused: bool = False


class FakeRun(Handler):
    """A pipeline's run, as far as main plans it: a job when it is made for a runtime."""

    name = "pipeline.run"
    module = "pipeline"
    params_cls = RunParams
    safety_tier = "S1"
    planned_in_main = True
    may_be_job = True

    @classmethod
    def plan(cls, params: RunParams, planner: Planner) -> None:
        assert planner.features_only
        for feature in params.needs:
            planner.feature(feature)
        if params.key is not None:
            planner.use_runtime("pipeline-sales", made_for=f"pipeline:{params.key}", exact=True)
            planner.as_job()
        if params.refused:
            with contextlib.suppress(HandlerError):
                planner.child("pipeline.no_run")

    def on_handle(self, request: Request) -> Outcome:
        raise AssertionError("it is not run")


class NoRun(Handler):
    """What no run may do."""

    name = "pipeline.no_run"
    module = "pipeline"
    runs_in = "runtime"
    safety_tier = "S1"

    @classmethod
    def plan(cls, params: Params, planner: Planner) -> None:
        raise HandlerError(ErrorCategory.NOT_FOUND, "TABLE_NOT_FOUND", "no such table", "make it")

    def on_handle(self, request: Request) -> Outcome:
        raise AssertionError("it is not run")


@pytest.fixture
def plugin(d: Any) -> Any:
    call = calling("pipeline", artifact_types=("pipeline",))
    d.register(dataclasses.replace(call, handlers=(*call.handlers, FakeRun, NoRun)))
    return d


def made_ready(d: Any, *needs: str, dry_run: bool = False, **params: Any) -> Any:
    given = {"operation": "pipeline.run", "params": {"needs": list(needs), **params}}
    return as_(d, "pipeline", "runtimes.ensure", dry_run=dry_run, **given)


def test_a_call_s_runtime_is_made_ready_without_the_call(plugin, storage):
    got = ok(made_ready(plugin, "db", "echo", key=SALES, dry_run=True))
    assert got["would"] == (
        "create runtime pipeline-sales for its pipeline alone with db, echo, pipeline"
    )
    assert (got["installed"], storage.ops()) == (["db", "echo", "pipeline"], [])
    assert rows() == [] and not locks.folder(acme(), "pipeline-sales").path.exists()
    got = ok(made_ready(plugin, "db", "echo", key=SALES))
    assert (got["runtime"], got["installed"]) == ("pipeline-sales", ["db", "echo", "pipeline"])
    got = ok(made_ready(plugin, "db", "files", key=SALES, dry_run=True))
    assert got["would"] == (
        "install files into runtime pipeline-sales; "
        "then remove echo from it, once no other run uses it"
    )
    assert (got["installed"], got["removed"]) == (["files"], ["echo"])
    got = ok(made_ready(plugin, "db", "files", key=SALES))
    assert (got["installed"], got["removed"]) == (["files"], ["echo"])
    free("pipeline-sales")


def test_a_call_that_runs_in_main_has_none(plugin, storage):
    got = ok(made_ready(plugin, "db"))
    assert got["runs_in"] == "main" and storage.ops() == [] and rows() == []


def test_its_own_runtime_that_the_call_does_not_use_is_told(plugin, storage):
    whose = {"made_for": f"pipeline:{SALES}"}

    def unused(*needs: str, **params: Any) -> str | None:
        given = {"operation": "pipeline.run", "params": {"needs": list(needs), **params}}
        return ok(as_(plugin, "pipeline", "runtimes.ensure", **given, **whose))["unused"]

    assert unused("db") is None
    assert unused("db", key=SALES) is None
    assert unused("db") == "pipeline-sales"
    whose["made_for"] = f"pipeline:{OTHER}"
    assert unused("db") is None


def test_what_refuses_a_part_of_the_call_is_a_warning(plugin, storage):
    """What that part needs is not known then, so nothing is taken away."""
    ok(made_ready(plugin, "db", "echo", key=SALES))
    for dry_run in (True, False):
        done = made_ready(plugin, "db", key=SALES, refused=True, dry_run=dry_run)
        assert [w.code for w in done.warnings] == ["TABLE_NOT_FOUND"]
        assert ok(done)["removed"] == []
    assert row("pipeline-sales").features == ("db", "echo", "pipeline")


def test_only_a_module_s_own_call_is_made_ready(plugin):
    err(plugin.dispatch("runtimes.ensure", operation="pipeline.run"), "CHILD_ONLY")
    plugin.register(calling("other"))
    err(as_(plugin, "other", "runtimes.ensure", operation="pipeline.run"), "NOT_FOR_CALLER")


def test_conflicts_are_told_of_a_job_alone(plugin, checkout):
    def asked(*needs: str, **params: Any) -> Any:
        given = {"operation": "pipeline.run", "params": {"needs": list(needs), **params}}
        return as_(plugin, "pipeline", "runtimes.conflicts", **given)

    ok(asked("db[oracle]", "echo", key=SALES))
    declare(checkout, ("db", "oracle"), ("echo", None))
    err(asked("db[oracle]", "echo", key=SALES), "ENV_CONFLICT")
    ok(asked("db[oracle]", "echo"))  # it runs in main, which has every plugin
    ok(asked("db[oracle]", key=SALES))


def test_what_else_refuses_a_job_is_not_told_as_a_conflict(plugin, checkout):
    """Its run says it. A save asks this, and refuses nothing else that a run is refused for."""
    declare(checkout, ("db", "oracle"), ("echo", None))
    ok(as_(plugin, "pipeline", "runtimes.conflicts", operation="pipeline.no_run", params={}))


def test_what_making_it_ready_warns_of_is_passed_on(plugin, storage):
    ok(made_ready(plugin, "db", "echo", key=SALES))
    storage.fail["storage.env_remove"] = failure("PACKAGES_UNAVAILABLE")
    done = made_ready(plugin, "db", key=SALES)
    assert (ok(done)["removed"], [w.code for w in done.warnings]) == ([], ["FEATURES_NOT_REMOVED"])


def test_it_is_shown_by_the_name_its_pipeline_has_now(plugin):
    made = ok(as_(plugin, "pipeline", "artifacts.register", type="pipeline", name="sales"))["id"]
    ok(made_ready(plugin, "db", key=made))

    def shown() -> set[str]:
        (line,) = ok(plugin.dispatch("runtimes.list"))["runtimes"]
        return {
            line["made_for"],
            ok(plugin.dispatch("runtimes.show", name=line["name"]))["made_for"],
        }

    def owner() -> dict[str, str]:
        (line,) = ok(plugin.read("runtimes.overview"))["runtimes"]
        return line["owner"]

    assert shown() == {"pipeline:sales"} and owner() == {"name": "sales", "state": "open"}
    ok(as_(plugin, "pipeline", "artifacts.rename", id=made, name="orders"))
    assert shown() == {"pipeline:orders"}
    # another may have its name once it is archived
    ok(as_(plugin, "pipeline", "artifacts.set_status", id=made, status="archived"))
    assert shown() == {"pipeline:orders (archived)"}
    assert owner() == {"name": "orders", "state": "archived"}
    ok(as_(plugin, "pipeline", "artifacts.remove", id=made))
    assert shown() == {f"pipeline:{made}"} and owner() == {"name": made, "state": "gone"}
    set_row("pipeline-sales", made_for="draft:sales")
    assert shown() == {"draft:sales"}
