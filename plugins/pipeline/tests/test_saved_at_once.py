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

from toft.artifacts.owners import Register
from toft.core import catalog as core_catalog
from toft.dispatch import Outcome, Request
from toft.testing import SlowDisk, inline_session
from toft_pipeline.catalog import PipelineCatalog

from .conftest import ok, refused, save
from .operations import document
from .test_saved_processes import SESSION, finish, start

PROCESSES = 4
FLUSH = 0.2  # seconds: four saves that hold the lock for 18 flushes each wait past its 5 s

# Its disk is slow from the start; its session opens, and once every process has one it saves.
SLOW_SAVER = (
    SESSION
    + """
from toft.testing import SlowDisk

folder, me, count = Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])
with inline_session() as s:
    disk = SlowDisk(float(sys.argv[5]))
    (folder / me).touch()
    deadline = time.monotonic() + 120
    while len(list(folder.iterdir())) < count:
        if time.monotonic() > deadline:
            sys.exit("waited 120 s for the other processes")
        time.sleep(0.001)
    result = s.dispatch("pipeline.save", document=document(f"p{me}"))
print(json.dumps([[e.code for e in result.errors], disk.flushes]))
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
    # each waited for the disk that often: one save at a time would take longer than the 5 s
    assert min(flushes for _, flushes in ended) * FLUSH * (PROCESSES - 1) > 5
    lines = ok(s.dispatch("pipeline.list"))["pipelines"]
    assert [(p["name"], p["rev"]) for p in lines] == [(f"p{n}", 1) for n in names]


def test_a_save_holds_its_lock_for_its_own_flushes_only(s, monkeypatch):
    """How long the others wait: a commit, and the start of the catalog's `-wal` file."""
    monkeypatch.setattr(core_catalog, "SYNCHRONOUS", "FULL")
    disk = SlowDisk(patch=monkeypatch.setattr)
    save(s)
    save(s, expr="amount > 2")
    assert disk.most_under("pipeline.sqlite") == 2
    assert disk.flushes > 20  # the rest: run history's and the artifacts catalog's


# -- another call between two steps ---------------------------------------------------------------


def before_registering(monkeypatch: pytest.MonkeyPatch, act: Callable[[], Any]) -> None:
    """Run `act` once, when a save found no pipeline of its name and is about to make one."""
    real, waiting = Register.on_handle, [act]

    def on_handle(self: Register, request: Request) -> Outcome:
        if waiting:
            waiting.pop()()
        return real(self, request)

    monkeypatch.setattr(Register, "on_handle", on_handle)


def around_the_lock(
    monkeypatch: pytest.MonkeyPatch,
    *,
    before: Callable[[], Any] | None = None,
    failed: Callable[[], Any] | None = None,
) -> None:
    """Run `before` once, when a save has its artifact and no lock yet; and `failed` once, when
    a change to the catalog failed and its lock was just let go."""
    real = PipelineCatalog.transaction
    todo = {"before": before, "failed": failed}

    def act(when: str) -> None:
        if (one := todo.pop(when, None)) is not None:
            one()

    @contextmanager
    def transaction(self: PipelineCatalog) -> Iterator[None]:
        act("before")
        try:
            with real(self):
                yield
        except BaseException:
            act("failed")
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
        before_registering(monkeypatch, lambda: theirs.append(save(other, expr="amount > 2")))
        mine = save(s, expr="amount > 1")
    assert (theirs[0]["rev"], mine["rev"]) == (1, 2) and mine["id"] == theirs[0]["id"]
    assert pipelines(s) == [("orders", "active")]
    assert [r["rev"] for r in ok(s.dispatch("pipeline.show", name="orders"))["revisions"]] == [2, 1]


def test_a_save_finds_the_pipeline_that_took_the_name_by_a_rename(s, monkeypatch):
    made = save(s, "sales")
    with inline_session() as other:
        renamed = lambda: ok(other.dispatch("pipeline.rename", name="sales", to="orders"))  # noqa: E731
        before_registering(monkeypatch, renamed)
        kept = save(s, "orders", expr="amount > 2")
    assert (kept["id"], kept["rev"]) == (made["id"], 2)
    assert pipelines(s) == [("orders", "active")]


@pytest.mark.parametrize("stopped", [OSError("full"), KeyboardInterrupt()])
def test_another_save_completes_the_pipeline_a_first_save_failed_to_keep(s, monkeypatch, stopped):
    """It finds the name between the failure and the end of the failed save, which must take
    nothing back: no revision may be left under an artifact that is gone."""
    theirs: list[dict[str, Any]] = []
    stop_the_next_keep(monkeypatch, stopped)
    with inline_session() as other:
        around_the_lock(monkeypatch, failed=lambda: theirs.append(save(other, expr="amount > 2")))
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
        renamed = lambda: ok(other.dispatch("pipeline.rename", name="orders", to="sales"))  # noqa: E731
        around_the_lock(monkeypatch, before=renamed)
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

        around_the_lock(monkeypatch, before=renamed_then_archived)
        kept = save(s)
    assert pipelines(s) == [("sales", "archived")]
    refused(s.dispatch("pipeline.load", name="orders"), "PIPELINE_NOT_FOUND")
    ok(s.dispatch("artifacts.set_status", id=kept["id"], status="active"))
    loaded = ok(s.dispatch("pipeline.load", name="sales"))
    assert (loaded["id"], loaded["rev"]) == (kept["id"], kept["rev"])
