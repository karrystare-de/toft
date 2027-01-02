"""`toolkit.zip` while something else goes on: another call for the same zip, Cancel, Ctrl-C, a
process that is killed, and somebody who looks how far it is."""

from __future__ import annotations

import contextlib
import functools
import gc
import itertools
import json
import os
import shutil
import subprocess
import sys
import threading
import zipfile
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace
from typing import Any

import pytest

from toft.contracts import ExecutionResult, Status
from toft.core import interrupts
from toft.core import locks as core_locks
from toft.core.locks import LockFolder, unlock, wait_for
from toft.core.tenant import toft_home
from toft.dispatch import Outcome, Request, programs
from toft.session import Session
from toft.testing import FakeRun, clock_at, ctrl_c_at, inline_session
from toft_toolkit import cache, getting, kept_zips
from toft_toolkit.zips import Zip, ZipParams

from .toolkit_helpers import error, folder, make_kit, ok, temp_scopes, with_kits
from .zip_helpers import LAST_S, MONDAY, kept, on_its_way, uv_makes

WAITS = "import time; print('up', flush=True); time.sleep(600)"


@pytest.fixture
def s(kits, demo, uv, start) -> Session:
    make_kit(kits, "other", "print('other')\n", where="tools")
    return start()


type Came = list[ExecutionResult | str]


@pytest.fixture
def another(kits) -> Callable[..., AbstractContextManager[Came]]:
    """`toolkit.zip` in a session and a thread of its own; what came of it, once the block is
    over."""

    @contextmanager
    def begin(operation: str = "toolkit.zip", **call: Any) -> Iterator[Came]:
        came: Came = []
        session = inline_session(specs=with_kits(kits))

        def run() -> None:
            try:
                came.append(session.dispatch(operation, **call))
            except KeyboardInterrupt:
                came.append("stopped")

        thread = threading.Thread(target=run)
        thread.start()
        try:
            yield came
        finally:
            thread.join(LAST_S)
            session.close()
        assert not thread.is_alive()

    return begin


def until(look: Any) -> Any:
    """What `look` gives once it gives something."""
    found = wait_for(lambda: look() or None, wait_s=LAST_S, every_s=0.02)
    assert found is not None
    return found


def making(s: Session) -> dict[str, Any] | None:
    return ok(s.dispatch("toolkit.zips")).report.get("making")


def run_of(s: Session) -> str:
    """The run of the `toolkit.zip` that goes on."""
    runs = ok(s.dispatch("runs.list", operation="toolkit.zip")).report["runs"]
    return next(r["run_id"] for r in runs if r["status"] == "running")


def test_it_says_what_comes_and_how_much_of_it_is_here(s, another, releases):
    releases.holds = True
    with another(name="demo", size="package", system="windows"):
        assert releases.half.wait(LAST_S)
        half = len(releases.archives["windows"]) // 2
        seen = until(lambda: (m := making(s)) and m["parts"][0]["got"] and m)
        assert {k: seen[k] for k in ("kit", "size", "system", "step", "run_id")} == {
            "kit": "demo", "size": "package", "system": "windows", "step": "downloading",
            "run_id": run_of(s),
        }  # fmt: skip
        uv, *rest = seen["parts"]
        assert 0 < uv.pop("got") <= half
        size = len(releases.archives["windows"])
        assert uv == {"part": "uv", "system": "windows", "bytes": size, "state": "coming"}
        assert [(p["part"], p["state"], p["got"]) for p in rest] == [
            ("python", "waits", 0), ("wheels", "waits", 0),
        ]  # fmt: skip
        assert ok(s.dispatch("toolkit.zips", kit="other")).report.get("making") is None
        releases.go.set()
    assert making(s) is None


def test_two_calls_for_one_zip_make_it_once(s, another, releases, capsys):
    releases.holds = True
    with another(name="demo", system="windows") as first:
        assert releases.half.wait(LAST_S)
        with another(name="demo", system="windows") as second:
            until(lambda: "another call builds a zip" in capsys.readouterr().err)
            busy = error(s.dispatch("toolkit.cache", clean="all"), "CACHE_BUSY")
            assert "being built" in busy.message
            releases.go.set()
    reports = [ok(done).report for done in (*first, *second)]
    assert sorted(r["already"] for r in reports) == [False, True]
    assert len({r["id"] for r in reports}) == 1
    assert releases.asked == ["windows"] and len(kept(s)) == 3 and temp_scopes(s) == []


def test_a_bundle_waits_for_it_as_both_use_the_cache(s, another, releases, capsys):
    releases.holds = True
    bundle = {"names": ["demo"], "mode": "box", "target": "windows", "to_scope": "raw"}
    with another(name="demo", system="windows"):
        assert releases.half.wait(LAST_S)
        with another("toolkit.bundle", **bundle) as came:
            until(lambda: "another call builds a zip" in capsys.readouterr().err)
            releases.go.set()
    assert ok(came[0]).report["count"] == 1 and releases.asked == ["windows"]


def test_who_waits_too_long_is_told_what_to_do(s, another, releases, monkeypatch):
    monkeypatch.setattr(cache, "WAIT_S", 0.1)
    monkeypatch.setattr(kept_zips, "WAIT_S", 0.1)
    releases.holds = True
    with another(name="demo", system="windows"):
        assert releases.half.wait(LAST_S)
        busy = error(s.dispatch("toolkit.zip", name="demo", system="linux"), "CACHE_BUSY")
        assert "Ctrl-C in its terminal" in busy.hint and "toft runs" not in busy.hint
        releases.go.set()
    made = ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report
    moving = LockFolder.of(s.context, "toolkit", "zips").take("kept")  # another call's
    assert moving is not None
    error(s.dispatch("toolkit.zip_delete", zip=made["id"]), "ZIP_IN_USE")
    unlock(moving)
    ok(s.dispatch("toolkit.zip_delete", zip=made["id"]))


def test_slim_waits_for_nobody(s, another, releases):
    releases.holds = True
    with another(name="demo", system="windows"):
        assert releases.half.wait(LAST_S)
        assert ok(s.dispatch("toolkit.zip", name="demo", size="slim")).report["already"] is False
        assert ok(s.dispatch("toolkit.gc", dry_run=True)).report["halves"] is False  # it goes on
        releases.go.set()


def test_cancel_ends_a_download_that_hangs_and_leaves_nothing_half(s, another, releases):
    releases.holds = True
    with another(name="demo", system="windows") as came:
        assert releases.half.wait(LAST_S)
        ok(s.dispatch("runs.cancel", run_id=run_of(s)))
    assert came == ["stopped"]
    shown = ok(s.dispatch("runs.list", operation="toolkit.zip")).report["runs"]
    assert [r["status"] for r in shown] == ["cancelled"]
    assert kept(s) == [] and temp_scopes(s) == [] and on_its_way(s) == [] and making(s) is None


def test_after_a_stop_only_what_is_missing_is_downloaded(s, another, uv, releases):
    begun = threading.Event()

    def holds(run: FakeRun) -> int | list[str]:
        if "compile" not in run.argv:
            return uv_makes(run)
        begun.set()
        return [sys.executable, "-c", WAITS]  # a real program, which ends with the call

    uv.runs = holds
    with another(name="demo", size="package", system="windows") as came:
        assert begun.wait(LAST_S)
        ok(s.dispatch("runs.cancel", run_id=run_of(s)))
    assert came == ["stopped"] and kept(s) == [] and on_its_way(s) == []
    uv.runs = uv_makes
    row = next(
        r for r in ok(s.dispatch("toolkit.zip_sizes", name="demo")).report["sizes"]
        if (r["size"], r["system"]) == ("package", "windows")
    )  # fmt: skip
    assert [p["there"] for p in row["parts"]] == [True, True, False]  # uv, Python, the packages
    ran: list[list[str]] = []
    uv.runs = lambda run: ran.append(run.argv) or uv_makes(run)
    ok(s.dispatch("toolkit.zip", name="demo", size="package", system="windows"))
    assert releases.asked == ["windows"] and not any("--install-dir" in argv for argv in ran)


def test_cancel_as_it_is_packed_stops_at_the_next_file(s, releases, monkeypatch):
    """No program runs then that it could end."""
    packed: list[str] = []
    real = zipfile.ZipFile.writestr

    def writestr(self: zipfile.ZipFile, info: zipfile.ZipInfo, data: bytes) -> None:
        packed.append(info.filename)
        real(self, info, data)
        if info.filename.endswith("python.exe"):
            assert programs.cancel(run_of(s)) is not None

    monkeypatch.setattr(zipfile.ZipFile, "writestr", writestr)
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("toolkit.zip", name="demo", size="package", system="windows")
    assert packed[-1].endswith("python.exe") and kept(s) == [] and temp_scopes(s) == []


def test_ctrl_c_ends_it_and_leaves_nothing_half(s, uv):
    def pressed(run: FakeRun) -> int | list[str]:
        raise KeyboardInterrupt

    uv.runs = pressed
    with pytest.raises(KeyboardInterrupt):
        s.dispatch("toolkit.zip", name="demo", system="windows")
    assert kept(s) == [] and temp_scopes(s) == [] and making(s) is None


class Enters(Zip):
    """Does `work` in a call, with the handler at hand."""

    name = "toolkit.enters"
    work: Callable[[Zip], None]

    def on_handle(self, request: Request[ZipParams]) -> Outcome:
        type(self).work(self)
        return Outcome()


@pytest.fixture
def enter(kits, demo, uv) -> Iterator[Callable[[Callable[[Zip], None]], None]]:
    """Run what it is given as `Enters.work`."""
    *others, toolkit = with_kits(kits)
    toolkit = replace(toolkit, handlers=(*toolkit.handlers, Enters))
    with inline_session(specs=(*others, toolkit)) as session:

        def run(work: Callable[[Zip], None]) -> None:
            Enters.work = work
            ok(session.dispatch("toolkit.enters", name="demo"))

        yield run


def holds_the_cache(zip_: Zip) -> Callable[[], None]:
    own = zip_._own_folder(cache.CACHE)

    def work() -> None:
        with cache.cache_held(zip_.context, own):
            pass

    return work


def gets_a_part(zip_: Zip) -> Callable[[], None]:
    own = zip_._own_folder(cache.CACHE)
    about = {"kit": "demo", "size": "box", "system": "windows"}

    def work() -> None:
        shutil.rmtree((own / "python").os_path_to_write(), ignore_errors=True)
        getting.Getting(zip_.context, own, about, []).downloads.python_dir("windows")

    return work


def changes_a_zip(zip_: Zip) -> Callable[[], None]:
    zips, gone = zip_.to_change(), dict.fromkeys(("file", "sha256", "run", "made_at", "key"), "")
    zip_of_old = kept_zips.KeptZip(
        id="gone", kit="demo", size="slim", system=None, bytes=0, dirty=False, **gone
    )
    return lambda: zips.spoil(zip_of_old)


@pytest.mark.parametrize("block", [holds_the_cache, gets_a_part, changes_a_zip])
def test_ctrl_c_at_any_step_gives_the_locks_back_and_ends_the_thread(enter, block):
    """The next zip would wait an hour for a lock of this very process. At `contextlib`'s steps too:
    a press there left the block half entered, until Python dropped it at some later time."""
    left: dict[str, list[str]] = {}
    tried: list[str] = []
    at_work: list[bool] = []

    def press(zip_: Zip) -> None:
        work, locks = block(zip_), cache.locks(zip_.context)
        near = {m.__file__ for m in (contextlib, interrupts, core_locks, cache, getting, kept_zips)}
        for step in itertools.count():
            steps = itertools.count()

            def at(steps=steps, step=step) -> bool:
                code = sys._getframe(1).f_locals["code"]
                return bool(at_work) and code.co_filename in near and next(steps) == step

            with ctrl_c_at(at, contextlib, cache, getting, kept_zips) as got:
                at_work.append(True)
                try:
                    work()
                finally:
                    at_work.clear()  # `ctrl_c_at` is `contextlib`'s too
            if not got.pressed:
                break
            tried.extend(got.pressed)
            stays = [t.name for t in threading.enumerate() if t.name == "toft-kit-progress"]
            for name in ("change", "kept"):
                lock = wait_for(functools.partial(locks.take, name), wait_s=1)
                stays += [name] if lock is None else []
                if lock is not None:
                    unlock(lock)
            if stays or not got.stopped:
                left[got.pressed[0]] = stays
                break  # the next one would wait for that lock

    gc.disable()
    try:
        enter(press)
    finally:
        gc.enable()
    assert left == {} and len(tried) > 20


@pytest.mark.parametrize("name", ["change", "kept"])
def test_ctrl_c_stops_a_call_that_waits_for_another_at_once(enter, monkeypatch, name):
    monkeypatch.setattr(cache, "WAIT_S", 0.5)  # of an hour: it would wait that long first
    monkeypatch.setattr(kept_zips, "WAIT_S", 0.5)
    waits = itertools.count()

    def at() -> bool:
        return sys._getframe(1).f_locals["code"].co_name == "wait_for" and next(waits) == 3

    def press(zip_: Zip) -> None:
        work = {"change": holds_the_cache, "kept": changes_a_zip}[name](zip_)
        held = cache.locks(zip_.context).take(name)
        assert held is not None
        with ctrl_c_at(at) as got:
            work()
        unlock(held)
        assert got.pressed and got.stopped
        assert next(waits) == 4  # it took no other step there

    enter(press)


def test_a_call_that_waits_for_another_can_be_cancelled(s, another, releases, capsys):
    releases.holds = True
    with another(name="demo", system="windows") as first:
        assert releases.half.wait(LAST_S)
        before = run_of(s)
        with another(name="demo", system="windows") as second:
            until(lambda: "another call builds a zip" in capsys.readouterr().err)
            assert (mine := run_of(s)) != before
            ok(s.dispatch("runs.cancel", run_id=mine))
        assert second == ["stopped"]
        releases.go.set()
    assert ok(first[0]).report["already"] is False


# -- in processes of their own -----------------------------------------------------------------

APART = """
import json, sys
from pathlib import Path

from toft.modules import MODULES
from toft.testing import inline_session
from toft_kit import downloads
from toft_toolkit.module import module_of

given = json.loads(sys.argv[1])
downloads.UV_RELEASES = given["url"]
downloads.UV_SHA256.update(given["sums"])
others = [m for m in MODULES if m.name != "toolkit"]
with inline_session(specs=(*others, module_of(Path(given["root"])))) as s:
    done = s.dispatch("toolkit.zip", name="demo", **given["call"])
    print(json.dumps({"errors": [str(e) for e in done.errors], **done.report}))
"""


@pytest.fixture
def apart(kits, releases) -> Iterator[Any]:
    """Start `toolkit.zip` in a process of its own; one that still runs at the end is killed."""
    procs: list[subprocess.Popen[str]] = []

    def begin(**call: Any) -> subprocess.Popen[str]:
        given = {"url": releases.url, "sums": releases.sums, "root": str(kits), "call": call}
        proc = subprocess.Popen(
            [sys.executable, "-c", APART, json.dumps(given)],
            env={**os.environ, "TOFT_HOME": str(toft_home())},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        )  # fmt: skip
        procs.append(proc)
        return proc

    yield begin
    for proc in procs:
        if proc.poll() is None:
            proc.kill()
        proc.communicate(timeout=LAST_S)


@pytest.mark.parametrize("size", ["slim", "box"])
def test_two_processes_that_make_one_zip_get_the_same_one(s, apart, releases, size):
    procs = [apart(size=size, system="windows") for _ in range(3)]
    said = [proc.communicate(timeout=LAST_S) for proc in procs]
    reports = [json.loads(out.splitlines()[-1]) for out, _ in said]
    assert [r["errors"] for r in reports] == [[], [], []], said
    assert len({(r["id"], r["sha256"]) for r in reports}) == 1
    assert sorted(r["already"] for r in reports) == [False, True, True]
    assert len(kept(s)) == 3 and len(releases.asked) == (0 if size == "slim" else 1)


def test_what_a_killed_process_left_goes_at_the_next_cleaning(s, apart, releases):
    releases.holds = True
    proc = apart(system="windows")
    assert releases.half.wait(LAST_S)
    until(lambda: making(s))
    proc.kill()
    proc.communicate(timeout=LAST_S)
    releases.holds = False
    releases.go.set()
    until(lambda: making(s) is None)  # its word is still there, and counts no more
    assert ok(s.dispatch("toolkit.zips")).report["zips"] == []
    assert ok(s.dispatch("toolkit.gc", dry_run=True)).report["halves"] is True
    assert ok(s.dispatch("toolkit.gc")).report["deleted"] == 0
    assert on_its_way(s) == [] and kept(s) == []
    assert ok(s.dispatch("toolkit.gc", dry_run=True)).report["halves"] is False
    made = ok(s.dispatch("toolkit.zip", name="demo", system="windows"))
    assert made.status is Status.SUCCESS and made.report["already"] is False


def test_one_that_a_killed_process_left_is_in_nobodys_way(s, apart, releases):
    """The next zip cleans up too."""
    releases.holds = True
    proc = apart(system="windows")
    assert releases.half.wait(LAST_S)
    until(lambda: on_its_way(s))
    proc.kill()
    proc.communicate(timeout=LAST_S)
    left = {p.name for p in on_its_way(s)}
    releases.holds = False
    releases.go.set()
    with clock_at(MONDAY):
        ok(s.dispatch("toolkit.zip", name="demo", system="linux"))
    assert left and not left & {p.name for p in on_its_way(s)}
    assert (folder(s, "toolkit") / "zips").is_dir() and len(kept(s)) == 3
