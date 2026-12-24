"""What another save, a rename or an archive can do between two steps of a save: a save finds or
registers its artifact first, and only then takes the pipeline catalog's lock, for its own rows
alone. Each test puts the other call at one place, but the first, whose processes save at once
on a slow disk."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

from toft.artifacts.owners import Register, Rename
from toft.core import catalog as core_catalog
from toft.testing import SlowDisk, act_before, inline_session
from toft_pipeline.catalog import PipelineCatalog

from .conftest import ok, refused, save
from .operations import document
from .test_saved_processes import SESSION, finish, start

PROCESSES = 4
FLUSH = 0.25  # seconds. A first save makes 8 flushes at least, so three of them take 6 s

# Its session opens on a disk that is still quick; once every process has one, each saves.
SLOW_SAVER = (
    SESSION
    + """
from toft.testing import SlowDisk, wait_for_all

folder, me, count, seconds = Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]), float(sys.argv[5])
disk = SlowDisk(setattr)
with inline_session() as s:
    wait_for_all(folder, me, count)
    disk.seconds, before = seconds, disk.flushes
    result = s.dispatch("pipeline.save", document=document(f"p{me}"))
    print(json.dumps([[e.code for e in result.errors], disk.flushes - before]))
"""
)


def test_first_saves_at_once_on_a_slow_disk_all_succeed(s, tmp_path):
    """The first pipelines of their tenant. While each save held the lock over registering its
    artifact, some of them waited more than 5 seconds for it (CATALOG_BUSY)."""
    names = [str(n) for n in range(PROCESSES)]
    done = finish([start(SLOW_SAVER, str(tmp_path), n, str(PROCESSES), str(FLUSH)) for n in names])
    assert [err for code, _, err in done if code] == []
    ended = [json.loads(out) for _, out, _ in done]
    assert [errors for errors, _ in ended] == [[]] * PROCESSES
    # one save at a time, the last would wait for the flushes of the others: longer than it can
    flushes = sorted(flushes for _, flushes in ended)
    assert sum(flushes[:-1]) * FLUSH > core_catalog.BUSY_TIMEOUT_MS / 1000
    lines = ok(s.dispatch("pipeline.list"))["pipelines"]
    assert [(p["name"], p["rev"]) for p in lines] == [(f"p{n}", 1) for n in names]


def test_a_save_holds_its_lock_for_its_own_flushes_only(s, monkeypatch):
    """How long the others wait: a commit, and the start of the catalog's `-wal` file."""
    monkeypatch.setattr(core_catalog, "SYNCHRONOUS", "FULL")
    disk = SlowDisk(monkeypatch.setattr)
    save(s)
    save(s, expr="amount > 2")
    assert disk.most_under("pipeline.sqlite") == 2
    assert disk.flushes > 20  # the rest: run history's and the artifacts catalog's


# -- another call between two steps ---------------------------------------------------------------


def after_a_failure(monkeypatch: pytest.MonkeyPatch, act: Callable[[], Any]) -> None:
    """Run `act` once, when a change to the catalog has failed and its lock was just let go."""
    real, waiting = PipelineCatalog.transaction, [act]

    @contextmanager
    def transaction(self: PipelineCatalog) -> Iterator[None]:
        try:
            with real(self):
                yield
        except BaseException:
            if waiting:
                waiting.pop()()
            raise

    monkeypatch.setattr(PipelineCatalog, "transaction", transaction)


def stop_the_next_keep(monkeypatch: pytest.MonkeyPatch, exc: BaseException) -> None:
    """The next revision is not kept: `exc` is raised in its place, with the lock held."""
    real, left = PipelineCatalog.keep, [exc]

    def keep(self: PipelineCatalog, *args: Any) -> Any:
        if left:
            raise left.pop()
        return real(self, *args)

    monkeypatch.setattr(PipelineCatalog, "keep", keep)


def pipelines(s: Any) -> list[tuple[str, str]]:
    """Every pipeline's artifact, as its name and status."""
    found = ok(s.dispatch("artifacts.find", type="pipeline", status="all"))["artifacts"]
    return sorted((a["name"], a["status"]) for a in found)


def test_a_first_save_that_finds_the_name_taken_uses_the_pipeline_that_is_there(s, monkeypatch):
    theirs: list[dict[str, Any]] = []
    with inline_session() as other:
        act_before(
            monkeypatch, Register, "on_handle",
            lambda: theirs.append(save(other, expr="amount > 2")),
        )  # fmt: skip
        mine = save(s, expr="amount > 1")
    assert (theirs[0]["rev"], mine["rev"]) == (1, 2) and mine["id"] == theirs[0]["id"]
    assert pipelines(s) == [("orders", "active")]
    assert [r["rev"] for r in ok(s.dispatch("pipeline.show", name="orders"))["revisions"]] == [2, 1]


def test_a_save_finds_the_pipeline_that_took_the_name_by_a_rename(s, monkeypatch):
    made = save(s, "sales")
    with inline_session() as other:
        act_before(
            monkeypatch, Register, "on_handle",
            lambda: ok(other.dispatch("pipeline.rename", name="sales", to="orders")),
        )  # fmt: skip
        kept = save(s, "orders", expr="amount > 2")
    assert (kept["id"], kept["rev"]) == (made["id"], 2)
    assert pipelines(s) == [("orders", "active")]


def test_of_two_renames_of_one_pipeline_at_once_the_second_finds_none(s, monkeypatch):
    save(s)
    with inline_session() as other:
        act_before(
            monkeypatch, Rename, "on_handle",
            lambda: ok(other.dispatch("pipeline.rename", name="orders", to="customers")),
        )  # fmt: skip
        res = s.dispatch("pipeline.rename", name="orders", to="sales")
    assert refused(res, "PIPELINE_NOT_FOUND").message == "there is no pipeline `orders` here"
    assert pipelines(s) == [("customers", "active")]


@pytest.mark.parametrize("stopped", [OSError("full"), KeyboardInterrupt()])
def test_another_save_completes_the_pipeline_a_first_save_failed_to_keep(s, monkeypatch, stopped):
    """It finds the name between the failure and the end of the failed save, which must take
    nothing back: no revision may be left under an artifact that is gone."""
    theirs: list[dict[str, Any]] = []
    stop_the_next_keep(monkeypatch, stopped)
    with inline_session() as other:
        after_a_failure(monkeypatch, lambda: theirs.append(save(other, expr="amount > 2")))
        if isinstance(stopped, KeyboardInterrupt):
            with pytest.raises(KeyboardInterrupt):
                s.dispatch("pipeline.save", document=document())
        else:
            refused(s.dispatch("pipeline.save", document=document()), "UNEXPECTED_ERROR")
    assert (theirs[0]["rev"], theirs[0]["new"]) == (1, True)
    assert pipelines(s) == [("orders", "active")]
    loaded = ok(s.dispatch("pipeline.load", name="orders"))
    assert (loaded["id"], loaded["rev"]) == (theirs[0]["id"], 1)


def test_a_failed_save_leaves_the_name_it_was_given_meanwhile(s, monkeypatch):
    """Renamed before the save took the lock: the pipeline has no revision, and a save of its
    new name completes it."""
    stop_the_next_keep(monkeypatch, KeyboardInterrupt())
    with inline_session() as other:
        act_before(
            monkeypatch, PipelineCatalog, "transaction",
            lambda: ok(other.dispatch("pipeline.rename", name="orders", to="sales")),
        )  # fmt: skip
        with pytest.raises(KeyboardInterrupt):
            s.dispatch("pipeline.save", document=document())
    assert pipelines(s) == [("sales", "active")]
    assert save(s, "sales")["rev"] == 1
    assert save(s, "orders")["rev"] == 1
    assert pipelines(s) == [("orders", "active"), ("sales", "active")]


@pytest.mark.parametrize("first", [True, False], ids=["first save", "later save"])
def test_a_pipeline_renamed_or_archived_while_it_is_saved_keeps_the_revision(s, monkeypatch, first):
    """As if the save had come first: the revision is under the artifact the save found, and the
    name is free."""
    if not first:
        save(s, expr="amount > 9")
    with inline_session() as other:

        def renamed_then_archived() -> None:
            id_ = ok(other.dispatch("pipeline.rename", name="orders", to="sales"))["id"]
            ok(other.dispatch("artifacts.set_status", id=id_, status="archived"))

        act_before(monkeypatch, PipelineCatalog, "transaction", renamed_then_archived)
        kept = save(s)
    assert pipelines(s) == [("sales", "archived")]
    refused(s.dispatch("pipeline.load", name="orders"), "PIPELINE_NOT_FOUND")
    ok(s.dispatch("artifacts.set_status", id=kept["id"], status="active"))
    loaded = ok(s.dispatch("pipeline.load", name="sales"))
    assert (loaded["id"], loaded["rev"]) == (kept["id"], kept["rev"])


# -- a new pipeline only --------------------------------------------------------------------------


def new_only(s: Any, expr: str = "amount > 1") -> Any:
    return s.dispatch("pipeline.save", document=document("orders", expr), if_exists="fail")


def test_with_fail_a_name_that_a_pipeline_has_is_refused_and_nothing_is_kept(s):
    ok(new_only(s))
    before = ok(s.dispatch("pipeline.show", name="orders"))
    for expr in ("amount > 1", "amount > 2"):
        error = refused(new_only(s, expr), "PIPELINE_EXISTS")
        assert "toft pipeline rename orders NAME" in error.hint
    assert ok(s.dispatch("pipeline.show", name="orders")) == before


def test_with_fail_a_pipeline_that_another_save_made_meanwhile_is_left_as_it_is(s, monkeypatch):
    with inline_session() as other:
        act_before(monkeypatch, Register, "on_handle", lambda: save(other, expr="amount > 2"))
        late = new_only(s)
    assert "saving it again completes" not in refused(late, "PIPELINE_EXISTS").hint
    assert len(ok(s.dispatch("pipeline.show", name="orders"))["revisions"]) == 1


def test_with_fail_a_first_save_that_stopped_halfway_is_completed(s, monkeypatch):
    stop_the_next_keep(monkeypatch, OSError("no disk"))
    assert not new_only(s).ok
    assert ok(new_only(s))["rev"] == 1
    assert pipelines(s) == [("orders", "active")]
