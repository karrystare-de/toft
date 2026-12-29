"""The runtime executor, one call at a time: temp scope, plan, runtime made ready, worker
started through `storage.env_spawn`, one ticket out, one result in, effects applied, value
read memory-mapped. Workers are fake processes over real pipes (`executor_helpers`), and one
real `python -m toft.worker`."""

from __future__ import annotations

import dataclasses
import gc
import sys
import threading
from pathlib import Path

import pyarrow as pa
import pytest

import toft.modules as modules_module
from toft.api import Rows, wrap
from toft.cli.render import plain
from toft.core.tenant import toft_home
from toft.dispatch import channel as channel_module
from toft.dispatch.values import read_value, temp_scope
from toft.runtimes import executor as executor_module
from toft.runtimes.configs import RuntimesConfig
from toft.runtimes.executor import installed_text
from toft.runtimes.process import Worker
from toft.storage.temp_folders import SCOPES
from toft.testing import ctrl_c_at

from .conftest import acme, err, ok
from .executor_helpers import (
    OWN_KEYS,
    ROWS,
    WAIT_S,
    after,
    executor_storage,
    faked_names,
    held,
    shown,
    temps,
)

MARKER = "s3cr3t-marker-7f1c"  # a secret: it must reach nothing written down


def test_a_call_runs_in_a_worker_and_its_report_says_where(d, spawns, storage, capfd):
    res = d.dispatch("echo.say", text="hi")
    report = ok(res)
    assert report["text"] == "hi"
    assert report["runtime"] == "default" and report["installed"] == "echo"
    assert report["ticket_id"] and report["ticket_id"] != res.run_id
    (proc,) = spawns.started
    assert proc.gone  # killed if it still ran, reaped, its pipes closed
    (argv,) = spawns.argv
    assert argv == ["-m", "toft.worker"]
    spawned = [c for c in storage.calls if c[0] == "storage.env_spawn"]
    assert [(c[1], c[2]["scope"]) for c in spawned] == [("runtimes", "runtimes/default")]
    run = shown(d, res.run_id)  # run history keeps where it ran, never the ticket
    assert {k: run["result"]["report"][k] for k in ("runtime", "installed", "ticket_id")} == {
        "runtime": "default",
        "installed": "echo",
        "ticket_id": report["ticket_id"],
    }
    assert "ticket" not in str(run["result"]).replace("ticket_id", "")
    progress = capfd.readouterr().err
    assert "runtime default: creating it with toft only (first runtime call)" in progress
    assert "runtime default: installing echo (first use)" in progress
    after()
    again = ok(d.dispatch("echo.say", text="again"))  # ready now: nothing installed
    assert again["installed"] == "" and again["ticket_id"] != report["ticket_id"]
    after()


def test_a_value_comes_back_memory_mapped_and_holds_its_scope_until_released(d):
    res = d.dispatch("echo.fetch_all", n=5, batch=2)
    assert res.ok and isinstance(res.value, pa.Table)
    assert res.value.column("id").to_pylist() == [0, 1, 2, 3, 4]
    assert len(temps()) == 1 and not held()  # the value holds the scope, not the runtime
    del res
    gc.collect()
    ok(d.dispatch("runs.list"))  # any call's safe point lets the scope go, not only a runtime's
    assert temps() == []


def test_a_value_released_during_a_call_is_given_back_when_that_call_ends(d, spawns):
    """The safe point after each top-level call: a value dropped while another call runs
    (by the garbage collector, or another thread) goes when that call ends."""
    kept = [d.dispatch("echo.fetch_all", n=3, batch=2).value]
    spawns.hook = lambda: (kept.clear(), gc.collect())  # inside the next call: only queued
    ok(d.dispatch("echo.say", text="next"))
    assert kept == [] and temps() == []


def test_a_listing_keeps_its_shape_beside_where_it_ran(d, spawns):
    ok(d.dispatch("echo.say", text="first"))  # default is ready
    spawns.mode = "rows"
    res = d.dispatch("echo.say", text="rows")
    assert res.report["items"] == ROWS and res.report["runtime"] == "default"
    rows = wrap(res)
    assert isinstance(rows, Rows) and [r["name"] for r in rows] == ["a", "b"]
    assert plain(res.report, res.own_report()).splitlines()[0].split() == ["id", "name"]
    spawns.mode = "own-keys"
    own = d.dispatch("echo.say", text="own")
    assert dict(own.report) == OWN_KEYS  # the handler's own keys win
    after()


def test_installed_text_fits_run_history():
    assert installed_text(()) == "" and installed_text(("a", "b")) == "a, b"
    many = tuple(f"feature-{i:03}" for i in range(40))
    text = installed_text(many)
    assert len(text) <= 200 and text.endswith(" more") and text.startswith("feature-000, ")
    assert installed_text(("x" * 300,)) == "1 feature"


def test_the_worker_is_a_jobs_and_gets_debug_as_a_flag(d, spawns, monkeypatch):
    """What env_spawn is asked to start after the runtime's Python: the worker, a job's (it
    outlives main: nothing ties it to main's pid), and `--debug` when main runs with
    TOFT_DEBUG=1 (a worker's variables are clean, so it could not read it)."""
    ok(d.dispatch("echo.say", text="plain"))
    monkeypatch.setenv("TOFT_DEBUG", "1")
    ok(d.dispatch("echo.say", text="debugging"))
    assert spawns.argv == [["-m", "toft.worker"], ["-m", "toft.worker", "--debug"]]
    assert spawns.jobs == [True, True]


def test_a_worker_that_dies_is_runtime_crashed_with_its_code_and_hint(d, spawns, capfd):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "crash"
    e = err(d.dispatch("echo.say", text="hi"), "RUNTIME_CRASHED")
    assert "code 3" in e.message
    assert "toft runtimes reset default" in e.hint
    assert e.hint.startswith("What the worker printed is above, on stderr")
    assert "worker: something broke" in capfd.readouterr().err  # copied to main's stderr
    assert spawns.started[-1].gone
    after()


def test_a_worker_that_does_not_exit_is_killed_and_its_result_still_counts(d, spawns, monkeypatch):
    ok(d.dispatch("echo.say", text="first"))
    monkeypatch.setattr(channel_module, "EXIT_WAIT_S", 0.2)
    spawns.mode = "linger"
    res = d.dispatch("echo.say", text="hi")
    assert res.ok and res.report["text"] == "hi"
    assert [w.code for w in res.warnings] == ["WORKER_NOT_EXITED"]
    assert spawns.started[-1].killed.is_set() and spawns.started[-1].gone
    after()


def test_a_channel_failure_kills_and_reaps_the_worker(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "garbage"
    err(d.dispatch("echo.say", text="hi"), "CHANNEL_CORRUPT")
    assert spawns.started[-1].killed.is_set() and spawns.started[-1].gone
    after()


def test_ctrl_c_kills_the_worker_cancels_the_run_and_frees_everything(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "ctrl-c"
    with pytest.raises(KeyboardInterrupt) as stopped:
        d.dispatch("echo.say", text="hi")
    run_id = stopped.value.toft_run_id
    assert shown(d, run_id)["status"] == "cancelled"
    assert spawns.started[-1].killed.is_set() and spawns.started[-1].gone
    after()


def test_ctrl_c_says_what_kept_the_jobs_end_from_being_recorded(d, spawns, capfd):
    """Ctrl-C goes on whatever the job's end does, but a failure to record it is said, never
    swallowed: here its grant record is gone with its catalog."""
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "ctrl-c-record-lost"
    with pytest.raises(KeyboardInterrupt) as stopped:
        d.dispatch("echo.say", text="hi")
    assert shown(d, stopped.value.toft_run_id)["status"] == "cancelled"
    said = capfd.readouterr().err
    assert "toft: warning: JOB_NOT_FOUND: the job's end was not recorded" in said
    assert spawns.started[-1].killed.is_set() and spawns.started[-1].gone
    after()


@pytest.fixture
def answered(monkeypatch) -> list[bool]:
    """One more in it each time that a job's answer has come: `Worker.run` is about to return."""
    came, run = [], Worker.run

    def runs(self: Worker, ticket: object) -> object:
        try:
            return run(self, ticket)
        finally:
            came.append(True)

    monkeypatch.setattr(Worker, "run", runs)
    return came


@pytest.mark.parametrize(("mode", "ends"), [("serve", "success"), ("crash", "failed")])
def test_ctrl_c_wherever_it_comes_after_the_answer_leaves_the_run_as_it_ended(
    d, spawns, answered, mode, ends
):
    """What the job did stands: a run that says `cancelled` would be made again. One press for each
    of the executor's functions that runs by then, and those it asks."""
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = mode
    asked = {"executor.py", "process.py", "calls.py", "progress.py", "apply.py", "jobs.py"}
    places: set[str] = set()

    def first_time_here() -> bool:
        code = sys._getframe(1).f_locals["code"]
        if not answered or Path(code.co_filename).name not in asked or code.co_name in places:
            return False
        places.add(code.co_name)
        answered.clear()
        return True

    while True:
        answered.clear()
        with ctrl_c_at(first_time_here) as got:
            d.dispatch("echo.say", text="hi")
        (run,) = ok(d.dispatch("runs.list", operation="echo.say", limit=1))["runs"]
        assert run["status"] == ends, got.pressed
        if not got.pressed:
            break
        assert got.stopped, got.pressed
    assert {"_take_end", "keep_progress"} <= places and len(places) > 15
    after()


def test_a_failed_spawn_leaves_nothing_behind(d, storage):
    from .conftest import failure

    ok(d.dispatch("echo.say", text="first"))
    storage.fail["storage.env_spawn"] = failure("SPAWN_FAILED")
    err(d.dispatch("echo.say", text="hi"), "SPAWN_FAILED")
    after()


def test_a_call_the_runtime_lacks_a_feature_for_fails_as_a_dispatched_call(make_d, spawns):
    """With auto_install off, `default` (made with toft alone) lacks echo: the call fails
    FEATURE_MISSING with the command that installs it, records its run failed, starts no
    worker, and gives its temp scope and the runtime back."""
    d = make_d(runtimes=RuntimesConfig(auto_install=False))
    res = d.dispatch("echo.say", text="hi")
    e = err(res, "FEATURE_MISSING")
    assert "auto_install is off" in e.hint
    assert e.hint.endswith("Install it: toft runtimes install default echo")
    assert "runtime" not in res.report  # it failed before it ran anywhere
    assert spawns.started == [] and shown(d, res.run_id)["status"] == "failed"
    after()


def test_a_calls_input_value_reaches_the_worker_through_its_temp_scope(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    seen: list[list[int]] = []

    def look() -> None:  # just before the worker starts: what its temp scope holds
        (scope,) = temps()
        folder = temp_scope(str(acme().temp / SCOPES / scope), writable=False)
        names = [p.name for p in (acme().temp / SCOPES / scope).iterdir()]
        seen.extend(read_value(folder, n).column("id").to_pylist() for n in names)

    spawns.hook = look
    ok(d.dispatch("echo.say", text="with a value", value=pa.table({"id": [4, 2]})))
    assert seen == [[4, 2]]  # written into the call's scope, which the ticket names
    after()  # and given back with the scope


def test_an_input_value_that_is_no_table_is_refused_before_a_worker_starts(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    e = err(d.dispatch("echo.say", text="hi", value={"id": [1]}), "VALUE_NOT_ARROW")
    assert "pyarrow" in e.hint or "table" in e.hint
    assert len(spawns.started) == 1  # the first call's only
    after()


@pytest.mark.parametrize(
    ("name", "code"),
    [("../value-x.arrow", "VALUE_NOT_IN_TEMP"), ("value-missing.arrow", "VALUE_NOT_FOUND")],
)
def test_a_value_main_cannot_read_fails_the_call_but_keeps_its_effects(d, spawns, name, code):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode, spawns.arg = "bad-value", name
    res = d.dispatch("echo.fetch_all", n=3, batch=2, register="kept")
    assert [x.code for x in res.errors] == [code] and res.value is None
    assert res.report["runtime"] == "default"  # what was applied stays: where it ran...
    found = ok(d.dispatch("artifacts.find", type="echo"))["artifacts"]
    assert [a["name"] for a in found] == ["kept"]  # ...and its effects
    assert shown(d, res.run_id)["status"] == "failed"
    after()


def test_a_spawn_that_gives_no_process_fails_the_call_and_leaves_nothing_behind(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.answer = "none"
    e = err(d.dispatch("echo.say", text="hi"), "SPAWN_FAILED")
    assert "toft runtimes reset default" in e.hint
    after()


def test_a_one_shot_call_answered_with_a_batch_is_refused(d, spawns):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode = "batch-for-one-shot"
    res = d.dispatch("echo.say", text="hi")
    e = err(res, "TICKET_MISMATCH")
    assert "toft runtimes reset default" in e.hint
    assert shown(d, res.run_id)["status"] == "failed" and spawns.started[-1].gone
    after()


def test_concurrent_calls_share_the_runtime_and_a_change_waits_for_them(make_d, spawns):
    first = make_d(runtimes=RuntimesConfig(busy_wait_s=0.2))
    ok(first.dispatch("echo.say", text="first"))
    spawns.mode = "linger"  # each holds its runtime until it is killed
    started = threading.Barrier(3, timeout=WAIT_S)
    spawns.hook = started.wait
    calls: list = []

    def call() -> None:
        calls.append(make_d().dispatch("echo.say", text="hi"))

    threads = [threading.Thread(target=call) for _ in range(2)]
    for t in threads:
        t.start()
    started.wait()  # both hold the runtime's use lock, about to start their worker
    spawns.hook = None
    e = err(first.dispatch("runtimes.reset", name="default"), "RUNTIME_BUSY")
    assert "in use" in e.message and "2 calls or open cursors" in e.message
    for proc in list(spawns.started):
        proc.killed.set()
    for t in threads:
        t.join(WAIT_S)
    assert [c.report["text"] for c in calls] == ["hi", "hi"]
    ok(first.dispatch("runtimes.reset", name="default"))  # free once they ended


def test_a_real_worker_runs_a_call_and_no_secret_reaches_anything(d, spawns, capfd):
    marker = MARKER
    ok(d.dispatch("echo.say", text="first"))
    ok(d.dispatch("vault.add", name="erp", platform="echo", secret=marker))
    spawns.mode = "real"
    said = ok(d.dispatch("echo.say", text="hi", shout=True))
    assert said["text"] == "HI" and said["runtime"] == "default"
    assert "echo: HI" in capfd.readouterr().err  # what the worker printed reached stderr
    res = d.dispatch("echo.secret", profile="erp")
    assert ok(res)["length"] == len(marker)
    proc = spawns.started[-1]
    assert proc.poll() is not None  # it exited, and was reaped
    run = shown(d, res.run_id)
    assert marker not in f"{dict(res.report)}{res.warnings}{res.errors}{run}"
    assert marker not in capfd.readouterr().err
    for path in Path(toft_home()).rglob("*"):
        if path.is_file():
            try:
                assert marker.encode() not in path.read_bytes(), path
            except PermissionError:  # a lock held now (Windows locks the bytes): empty
                assert path.suffix == ".lock" and path.stat().st_size == 0, path
    after()


# A worker whose operation {taker} logs in with the secret it is given, by a driver that says it in
# all it writes, and then fails by {error}. Last it says which modules it has imported.
LOGS_IN = """
import logging, os, sys, types, warnings
import toft_echo.handlers as echo

driver = types.ModuleType("somedriver")
exec("class LoginError(Exception): pass", driver.__dict__)

def login(self, request):
    if hasattr(request.params, "token"):
        secret = request.params.token
    else:
        name = request.params.profile
        secret = self.context.dispatch("vault.secret", name=name).report["secret"]
    said = f"ORA-01017: scott/{{secret}} is refused; tried {{secret!r}} at db1"
    print(said, flush=True)
    os.write(2, said.encode())  # past Python, as a driver in C writes
    logging.getLogger("somedriver").error(said)
    warnings.warn(said)
    try:
        raise driver.LoginError(said)
    except driver.LoginError as exc:
        {error}

echo.{taker}.on_handle = login
from toft.worker.__main__ import main
code = main({args})
print(" ".join(["IMPORTED", *(m for m in sys.modules if m.startswith("toft"))]), file=sys.stderr)
sys.exit(code)
"""
OF_ANOTHER = "from toft.storage.tree import OutOfTime; raise OutOfTime(said) from exc"
CODED = (
    "from toft.core.errors import ErrorCategory as C, HandlerError; "
    "raise HandlerError(C.PERMISSION, 'LOGIN_FAILED', said, 'Mend ' + said) from exc"
)


@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.parametrize(
    ("error", "code"),
    [
        pytest.param("raise", "UNEXPECTED_ERROR", id="the driver's own"),
        pytest.param(OF_ANOTHER, "UNEXPECTED_ERROR", id="a module's that the ticket does not name"),
        pytest.param(CODED, "LOGIN_FAILED", id="toft's, with the driver's words"),
    ],
)
@pytest.mark.parametrize("taker", ["Secret", "Token"])
def test_a_login_that_a_real_worker_s_driver_refuses_with_the_secret_in_its_words(
    d, spawns, capfd, caplog, monkeypatch, taker, error, code, debug
):
    """Whether its ticket names the vault (a profile's secret) or not (a secret param), and so
    whether the worker imports it: neither the answer, nor history, nor a log has the secret."""
    if debug:
        monkeypatch.setenv("TOFT_DEBUG", "1")
    ok(d.dispatch("echo.say", text="first"))
    ok(d.dispatch("vault.add", name="erp", platform="echo", secret=MARKER))
    capfd.readouterr()
    spawns.mode, spawns.arg = (
        "real",
        LOGS_IN.format(taker=taker, error=error, args=["--debug"] if debug else []),
    )
    if taker == "Secret":
        res = d.dispatch("echo.secret", profile="erp")
    else:
        res = d.dispatch("echo.token", token=MARKER)
    said = err(res, code)
    out, wrote = capfd.readouterr()
    imported = wrote.split("IMPORTED")[1].split()
    assert ("toft.vault" in imported) is (taker == "Secret") and "toft.runs" not in imported
    assert ("in login" in wrote) is (debug and code == "UNEXPECTED_ERROR")  # where a bug is
    log = str(dict(ok(d.dispatch("runs.log", run_id=res.run_id))))
    assert "ORA-01017" in wrote and "ORA-01017" in log  # it was said, and scrubbed
    answer = f"{said}{res.to_dict()}{res.warnings}"
    for text in (answer, str(shown(d, res.run_id)), log, wrote, out, caplog.text):
        assert MARKER not in text
    for path in Path(toft_home()).rglob("*"):
        if path.is_file() and path.suffix != ".lock":
            assert MARKER.encode() not in path.read_bytes(), path
    after()


def test_a_real_worker_process_that_exits_without_a_result_is_crashed(d, spawns, monkeypatch):
    ok(d.dispatch("echo.say", text="first"))
    spawns.mode, spawns.arg = "real", "raise SystemExit(5)"  # this code, not the worker
    e = err(d.dispatch("echo.say", text="hi"), "RUNTIME_CRASHED")
    assert "code 5" in e.message
    assert spawns.started[-1].poll() == 5
    after()


def test_the_readme_example_runs(storage, spawns, tenant, monkeypatch, capsys):
    """The runtimes README's Python example, as it is written there: in a real Session whose
    storage runs its runtime operations on the fake (no uv), with every other module real."""
    readme = (Path(executor_module.__file__).parent / "README.md").read_text(encoding="utf-8")
    (example,) = [b for b in readme.split("```python\n")[1:] if "s.echo.say" in b]
    real = {s.name: s for s in modules_module.MODULES}
    faked = executor_storage(storage, spawns)
    kept = tuple(h for h in real["storage"].handlers if h.name not in faked_names(faked))
    store = dataclasses.replace(real["storage"], handlers=(*kept, *faked.handlers))
    monkeypatch.setattr(modules_module, "MODULES", (*(real | {"storage": store}).values(),))
    exec(compile(example.split("```")[0], "README.md", "exec"), {})
    assert capsys.readouterr().out.split() == ["hi", "default"]
    assert spawns.started[-1].gone
