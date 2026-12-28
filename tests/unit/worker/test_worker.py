"""The worker process: one ticket in on stdin, one result out on stdout (`python -m toft.worker`).

Each test starts a real worker with this checkout's Python, as a runtime starts it: no `TOFT_*`
variable, and the temp variables pointing at the ticket's temp scope. The test plugins in
`fixtures/plugins` reach it through its PYTHONPATH.
"""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from importlib.metadata import version
from pathlib import Path

import pyarrow as pa
import pytest

from toft.contracts import (
    Answer,
    BatchRequest,
    Call,
    DeferredGrant,
    RuntimeResult,
    Status,
    Ticket,
)
from toft.core.errors import HandlerError
from toft.dispatch import channel as channel_module
from toft.dispatch.channel import read_frame, worker_argv, write_frame
from toft.dispatch.jobs import RESULT_FILE
from toft.dispatch.values import read_value, ticket_temp, write_value_in
from toft.worker import __main__ as worker_main

FIXTURES = Path(__file__).parent / "fixtures"
SECRET = "TICKET_SECRET_9C4E"  # fits in an error code, as a plugin may put it there
FIX_DEFAULT = "toft runtimes doctor default, then toft runtimes reset default"
CRASH_HINT = (
    "toft runtimes doctor, then toft runtimes reset, naming the runtime the call ran in "
    "(toft runtimes list)"
)


def errors_of(result: RuntimeResult) -> list:
    assert result.outcome.status is Status.FAILED
    return list(result.outcome.errors)


# -- one ticket, one result ------------------------------------------------------------------


def test_the_worker_runs_echo_say_and_sends_one_result(worker, make_ticket):
    ticket = make_ticket(params={"text": "hi"})
    result = worker.run(ticket)
    assert result.ticket_id == ticket.ticket_id
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert dict(result.outcome.report) == {"text": "hi"}
    assert (result.outcome.run_id, result.outcome.operation) == (ticket.run_id, "echo.say")
    assert result.value_file is None and result.effects == ()
    assert worker.exit_code() == 0  # exits once its result is sent


SAYS_IMPORTS = (
    "import sys; from toft.worker.__main__ import main; code = main([]);"
    "print(*(m for m in sys.modules if m.startswith('toft')), file=sys.stderr); sys.exit(code)"
)


def test_a_worker_imports_the_modules_its_ticket_names_and_no_other(start_worker, make_ticket):
    """All of toft's own take longer to import than a short call takes to run."""
    worker = start_worker(args=("-c", SAYS_IMPORTS))
    ticket = make_ticket(
        children=(Call("echo", "probe.inner", {}),),
        answers=(Answer(Call("echo", "vault.resolve", {"name": "shop"}), {}),),
        deferred=(DeferredGrant(Call("echo", "artifacts.register", {})),),
    )
    assert worker.run(ticket).outcome.status is Status.SUCCESS
    assert worker.exit_code() == 0
    imported = set(worker.stderr().split())
    assert {"toft_echo", "toft_probe", "toft.vault", "toft.artifacts"} <= imported
    assert not {"toft.tenants", "toft.sessions", "toft.runs", "toft.storage"} & imported


def test_a_call_into_a_module_that_the_ticket_does_not_name_is_refused_by_its_name(
    start_worker, make_ticket
):
    worker = start_worker(args=("-c", SAYS_IMPORTS))
    (error,) = errors_of(worker.run(make_ticket("probe.write_path", {})))
    assert error.code == "NOT_GRANTED" and "storage.path is not allowed" in error.message
    assert "`storage.path` was not planned" in error.hint and "`probe`'s plan()" in error.hint
    assert worker.exit_code() == 0 and "toft.storage" not in worker.stderr().split()


def test_a_module_of_toft_s_own_that_does_not_load_is_named(start_worker, make_ticket):
    """As with a damaged install: refused for the ticket that names it, and for no other."""
    without = (
        "import sys; sys.modules['toft.vault'] = None;"
        "from toft.worker.__main__ import main; sys.exit(main([]))"
    )
    needs = (Answer(Call("echo", "vault.resolve", {"name": "shop"}), {}),)
    ticket = make_ticket(answers=needs, runtime="default")
    (error,) = errors_of(start_worker(args=("-c", without), runtime="default").run(ticket))
    assert error.code == "PLUGIN_BROKEN" and error.hint == FIX_DEFAULT
    assert "toft's own module vault does not load" in error.message
    assert "(ModuleNotFoundError: toft.vault)" in error.message
    other = start_worker(args=("-c", without)).run(make_ticket())
    assert other.outcome.status is Status.SUCCESS, other.outcome.errors


def test_a_plugin_that_prints_never_corrupts_the_channel(worker, make_ticket):
    result = worker.run(make_ticket(params={"text": "hi", "shout": True}))
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert dict(result.outcome.report) == {"text": "HI"}
    assert worker.exit_code() == 0
    printed = worker.stderr()  # print() and a write to file descriptor 1 both end up here
    assert "echo: HI" in printed and "echo (fd 1): HI" in printed


def test_a_plugin_writing_to_every_output_or_starting_a_process_never_touches_it(
    worker, make_ticket
):
    result = worker.run(make_ticket("probe.noisy", {}))
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert worker.exit_code() == 0
    printed = worker.stderr()
    for line in ("noisy print", "noisy stderr", "noisy fd 1", "noisy fd 2", "noisy child"):
        assert line in printed
    assert "''" in printed  # the child read its stdin: the null device, at its end at once


def test_a_plugin_reading_stdin_gets_end_of_file_not_the_channel(worker, make_ticket):
    ticket = make_ticket("echo.stdin", {})
    worker.channel.send_ticket(ticket)
    request = io.BytesIO()
    write_frame(request, "request", BatchRequest(size=1).to_bytes())
    bait = request.getvalue() * 4096  # protocol bytes, more than the channel's buffer takes in
    stdin = worker.process.stdin
    with contextlib.suppress(OSError):  # the worker closes its end: a broken pipe
        stdin.write(bait)
        stdin.flush()
    with contextlib.suppress(OSError):
        stdin.close()
    result = worker.channel.receive()
    assert isinstance(result, RuntimeResult)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert dict(result.outcome.report) == {"input": None, "read": ""}  # the null device: EOF


# -- refusals: each one a failed result for that ticket ------------------------------------


def test_another_ticket_schema_version_is_ticket_version(worker, make_ticket):
    ticket = make_ticket(schema_version=2)
    result = worker.run(ticket)
    (error,) = errors_of(result)
    assert error.code == "TICKET_VERSION" and "toft runtimes reset" in error.hint
    assert result.ticket_id == ticket.ticket_id  # still answered, so main can tell why
    assert result.outcome.run_id == ticket.run_id
    assert worker.exit_code() == 0


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"toft_version": "0.0.0+other"}, "main runs 0.0.0+other"),
        ({"plugin_versions": {"echo": "9.9.9"}}, "toft-echo"),
    ],
)
def test_another_toft_or_plugin_version_is_runtime_stale(start_worker, make_ticket, changes, says):
    result = start_worker(runtime="default").run(make_ticket(runtime="default", **changes))
    (error,) = errors_of(result)
    assert error.code == "RUNTIME_STALE" and says in error.message
    assert "toft runtimes reset default" in error.hint


def test_the_plugin_versions_main_runs_are_the_runtimes(worker, make_ticket):
    ticket = make_ticket(plugin_versions={"echo": version("toft-echo")})
    assert worker.run(ticket).outcome.status is Status.SUCCESS


def test_a_plugin_that_is_not_installed_is_plugin_not_installed(start_worker, make_ticket):
    """Main has toft-nope, so its ticket names it; the runtime has no such plugin at all:
    installing it is the fix, not a rebuild (RUNTIME_STALE)."""
    ticket = make_ticket("nope.say", plugin_versions={"nope": "1.0.0"}, runtime="default")
    result = start_worker(runtime="default").run(ticket)
    (error,) = errors_of(result)
    assert error.code == "PLUGIN_NOT_INSTALLED" and "toft-nope" in error.message
    assert "toft runtimes install default nope" in error.hint


@pytest.mark.parametrize(
    ("plugin", "why"),
    [
        ("broken", "(ModuleNotFoundError: toft_package_this_runtime_lacks)"),
        ("wrongspec", "its MODULE is not"),
    ],
)
def test_a_plugin_that_fails_to_import_is_plugin_broken(start_worker, make_ticket, plugin, why):
    ticket = make_ticket(f"{plugin}.go", {}, runtime="default")
    result = start_worker(runtime="default").run(ticket)
    (error,) = errors_of(result)
    assert error.code == "PLUGIN_BROKEN" and f"toft-{plugin}" in error.message
    assert why in error.message
    assert error.hint == FIX_DEFAULT


def test_a_malformed_ticket_still_gets_one_result_saying_why(worker, make_ticket):
    data = make_ticket().to_dict()
    del data["operation"]
    write_frame(worker.process.stdin, "ticket", json.dumps(data).encode("ascii"))
    kind, payload = read_frame(worker.process.stdout)
    result = RuntimeResult.from_bytes(payload)
    assert kind == "result" and result.ticket_id == data["ticket_id"]
    (error,) = errors_of(result)
    assert error.code == "INVALID_CONTRACT" and "operation" in error.message
    assert worker.exit_code() == 0
    assert worker.process.stdout.read() == b""  # one result, nothing after it


# -- values -----------------------------------------------------------------------------------


def test_an_output_value_is_an_arrow_ipc_file_in_the_temp_scope(worker, make_ticket, keep):
    ticket = make_ticket("probe.table", {"n": 5}, deferred=(DeferredGrant(keep),))
    result = worker.run(ticket)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    temp = Path(ticket.temp)
    assert sorted(p.name for p in temp.iterdir()) == sorted([result.value_file, RESULT_FILE])
    with pa.OSFile(str(temp / result.value_file), "rb") as f:  # the IPC file format
        assert pa.ipc.open_file(f).num_record_batches >= 1
    table = read_value(ticket_temp(ticket), result.value_file)
    assert table.column("id").to_pylist() == [0, 1, 2, 3, 4]
    assert table.column_names == ["id", "name"]
    del table  # Windows: the memory map holds the file until the table is gone
    assert [e.call for e in result.effects] == [keep]


def test_a_value_that_is_not_arrow_fails_and_its_effects_still_come_back(worker, make_ticket, keep):
    ticket = make_ticket("probe.not_arrow", {}, deferred=(DeferredGrant(keep),))
    result = worker.run(ticket)
    (error,) = errors_of(result)
    assert error.code == "VALUE_NOT_ARROW" and "dict" in error.message
    assert result.value_file is None
    assert [p.name for p in Path(ticket.temp).iterdir()] == [RESULT_FILE]  # no value file
    assert dict(result.outcome.report) == {"rows": 1}  # the call's own report still goes back
    assert [e.call for e in result.effects] == [keep]
    assert worker.exit_code() == 0


def test_a_temp_scope_that_is_gone_is_value_not_written_and_effects_come_back(
    worker, make_ticket, tmp_path, keep
):
    gone = tmp_path / "gone"  # the call's temp scope vanished while it ran
    ticket = make_ticket("probe.table", {}, temp=str(gone), deferred=(DeferredGrant(keep),))
    result = worker.run(ticket)
    (error,) = errors_of(result)
    assert error.code == "VALUE_NOT_WRITTEN" and result.value_file is None
    assert [e.call for e in result.effects] == [keep]
    assert worker.exit_code() == 0


def test_an_input_value_is_read_from_the_temp_scope(worker, make_ticket):
    ticket = make_ticket("probe.count", {})
    name = write_value_in(pa.table({"x": [1, 2, 3, 4]}), ticket_temp(ticket))
    result = worker.run(dataclasses.replace(ticket, value_in=name))
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    assert dict(result.outcome.report) == {"rows": 4}


@pytest.mark.parametrize("value_in", ["../outside.arrow", "sub/x.arrow", "C:\\x.arrow"])
def test_a_value_in_outside_the_temp_scope_is_value_not_in_temp(
    worker, make_ticket, tmp_path, value_in
):
    (tmp_path / "outside.arrow").write_bytes(b"x")
    result = worker.run(make_ticket("probe.count", {}, value_in=value_in))
    (error,) = errors_of(result)
    assert error.code == "VALUE_NOT_IN_TEMP" and error.hint


# -- how the worker ends ---------------------------------------------------------------------


@pytest.mark.parametrize("hard", [False, True])
def test_a_worker_that_exits_without_a_result_is_runtime_crashed(worker, make_ticket, hard):
    worker.channel.send_ticket(make_ticket("probe.exit", {"code": 3, "hard": hard}))
    with pytest.raises(HandlerError) as e:
        worker.channel.receive()
    assert e.value.code == "RUNTIME_CRASHED" and "exited with code 3" in e.value.message
    assert e.value.hint == CRASH_HINT


def test_a_worker_that_dies_names_its_runtime(start_worker, make_ticket):
    w = start_worker(runtime="default")
    w.channel.send_ticket(make_ticket("probe.exit", {"code": 3}, runtime="default"))
    with pytest.raises(HandlerError) as e:
        w.channel.receive()
    assert e.value.code == "RUNTIME_CRASHED" and "exited with code 3" in e.value.message
    assert e.value.hint == FIX_DEFAULT


@pytest.mark.parametrize(
    "sent",
    [
        b"TFTT\x00\x00\x00\x64" + b"{" * 10,  # a frame cut short
        b"not a frame at all",
        b"",  # nothing
    ],
)
def test_a_stream_that_never_carries_a_whole_ticket_exits_2_with_the_reason(worker, sent):
    worker.process.stdin.write(sent)
    worker.process.stdin.close()
    with pytest.raises(HandlerError) as e:
        worker.channel.receive()
    assert e.value.code == "RUNTIME_CRASHED" and "exited with code 2" in e.value.message
    assert e.value.hint == CRASH_HINT
    assert "toft worker:" in worker.stderr()


def test_a_ticket_frame_without_a_ticket_id_exits_2(worker):
    write_frame(worker.process.stdin, "ticket", b'{"schema_version": 1}')
    worker.process.stdin.close()
    assert worker.exit_code() == 2
    assert worker.process.stdout.read() == b""
    assert "toft worker: INVALID_CONTRACT" in worker.stderr()


def test_anything_a_worker_sends_after_its_result_is_ticket_mismatch(start_worker, make_ticket):
    script = "\n".join(
        [
            "import sys",
            "from toft.contracts import ExecutionResult, RuntimeResult, Status, Ticket",
            "from toft.dispatch.channel import read_frame, write_frame",
            "_, raw = read_frame(sys.stdin.buffer)",
            "t = Ticket.from_bytes(raw)",
            "out = ExecutionResult(run_id=t.run_id, operation=t.operation, status='success')",
            "frame = RuntimeResult(ticket_id=t.ticket_id, outcome=out).to_bytes()",
            "write_frame(sys.stdout.buffer, 'result', frame)",
            "write_frame(sys.stdout.buffer, 'result', frame)",
        ]
    )
    w = start_worker(args=("-c", script))
    w.channel.send_ticket(make_ticket())
    with pytest.raises(HandlerError) as e:
        w.channel.receive()
    assert e.value.code == "TICKET_MISMATCH" and "after its result" in e.value.message


# -- the call as main planned it ---------------------------------------------------------------


def test_every_request_carries_the_plans_run_id_and_time(worker, make_ticket):
    planned_at = datetime(2026, 12, 18, 23, 59, 30, tzinfo=timezone(timedelta(hours=-7)))
    ticket = make_ticket(
        "probe.when",
        {},
        caller="dataset",
        children=(Call("probe", "probe.inner", {}),),
        planned_at=planned_at,
    )
    result = worker.run(ticket)
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    planned = [ticket.run_id, "2026-12-18T23:59:30-07:00"]  # main's time, with main's offset
    outer, inner = result.outcome.report["outer"], result.outcome.report["inner"]
    assert outer == {"run_id": ticket.run_id, "caller": "dataset", "planned": planned}
    assert inner["planned"] == planned and inner["caller"] == "probe"


# -- --doctor -----------------------------------------------------------------------------------


@pytest.fixture
def run_doctor(tmp_path, wait_s) -> Callable[..., subprocess.CompletedProcess]:
    """`run_doctor(paths=())`: `python -m toft.worker --doctor`, importing from `paths` too;
    what it did."""

    def run(paths: tuple[Path, ...] = ()) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("TOFT_")}
        env.pop("PYTHONPATH", None)
        if paths:
            env["PYTHONPATH"] = os.pathsep.join(str(p) for p in paths)
        return subprocess.run(
            [sys.executable, "-m", "toft.worker", "--doctor"],
            capture_output=True,
            env=env,
            cwd=tmp_path,
            timeout=wait_s,
        )

    return run


def test_doctor_prints_what_imports_here(run_doctor):
    done = run_doctor()
    assert done.returncode == 0, done.stderr.decode("utf-8", errors="replace")
    report = json.loads(done.stdout)
    assert sorted(report) == ["failed", "packages", "python", "toft"]
    assert report["toft"] == version("toft") and report["python"] == sys.version.split()[0]
    assert report["packages"]["toft-echo"] == version("toft-echo")
    assert report["packages"]["pyarrow"] == pa.__version__
    assert report["failed"] == {}


def test_doctor_output_survives_imports_that_print_exit_or_are_interrupted_and_exits_1(
    run_doctor,
):
    """toft-noisy prints to stdout and to descriptor 1 while it is imported, then fails;
    toft-quits calls sys.exit and toft-stops raises KeyboardInterrupt while imported, each
    with a message that holds a marker; toft-needs lacks a package; toft-nospec has no
    MODULE. `failed` names each one's error type (and the missing module), nothing more."""
    done = run_doctor((FIXTURES / "doctor",))
    printed = done.stderr.decode("utf-8", errors="replace")
    assert done.returncode == 1, printed
    report = json.loads(done.stdout)  # one JSON object, and nothing else
    assert report["failed"] == {
        "toft-needs": "ModuleNotFoundError: toft_package_this_runtime_lacks",
        "toft-noisy": "ImportError",
        "toft-nospec": "NO_MODULE_SPEC",
        "toft-quits": "SystemExit",
        "toft-stops": "KeyboardInterrupt",
    }
    assert report["packages"]["toft-noisy"] == report["packages"]["toft-quits"] == "0.1.0"
    assert "noisy import" in printed and "noisy fd 1" in printed
    assert IMPORT_MARKER.encode("utf-8") not in done.stdout + done.stderr


def test_doctor_names_a_module_of_toft_s_own_that_does_not_load(monkeypatch):
    monkeypatch.setitem(sys.modules, "toft.vault", None)
    _, failed = worker_main._imports_here()
    assert failed == {"toft.vault": "ModuleNotFoundError: toft.vault"}


def _wheel(where: Path, name: str, *, names: str, record: str, needs: tuple[str, ...] = ()) -> None:
    """An installed distribution: the top-level names it says it has, and the files it recorded."""
    info = where / f"{name}-1.0.dist-info"
    info.mkdir(parents=True)
    requires = "".join(f"Requires-Dist: {need}\n" for need in needs)
    info.joinpath("METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n{requires}", encoding="utf-8"
    )
    info.joinpath("top_level.txt").write_text(names, encoding="utf-8")
    info.joinpath("RECORD").write_text(record, encoding="utf-8")


def test_doctor_imports_no_name_that_a_package_says_it_has_and_never_installed(
    run_doctor, tmp_path
):
    """azure-identity 1.27.1 names `images` beside `azure` and installs no such thing. A part that
    was installed and is gone still fails, and so does a package of which nothing is there."""
    here = tmp_path / "site"
    for part in ("toft_named", "shipped_part", "kept_part"):
        (here / part).mkdir(parents=True)
        (here / part / "__init__.py").write_text("", encoding="utf-8")
    spec = (
        "from toft.core.config import ModuleConfig\n"
        "from toft.dispatch import ModuleSpec\n"
        "MODULE = ModuleSpec(name='named', config_cls=ModuleConfig, handlers=())\n"
    )
    (here / "toft_named" / "__init__.py").write_text(spec, encoding="utf-8")
    needs = ("toft", "says_more", "lost_a_part", "all_gone")
    _wheel(here, "toft_named", names="toft_named\n", record="", needs=needs)
    _wheel(
        here,
        "says_more",
        names="never_there\nshipped_part\n",
        record="shipped_part/__init__.py,,\n",
    )
    recorded = "kept_part/__init__.py,,\nlost_part/__init__.py,,\n"
    _wheel(here, "lost_a_part", names="kept_part\nlost_part\n", record=recorded)
    _wheel(here, "all_gone", names="gone_part\n", record="")
    report = json.loads(run_doctor((here,)).stdout)
    assert report["failed"] == {
        "lost-a-part": "ModuleNotFoundError: lost_part",
        "all-gone": "ModuleNotFoundError: gone_part",
    }
    assert report["packages"]["says-more"] == "1.0"


# -- --debug, a clean set of variables and secrets -------------------------------------------------

LEAK = Answer(Call("probe", "probe.secret", {}), {"secret": SECRET}, secret=True)


@pytest.mark.parametrize("debug", [False, True])
def test_with_toft_debug_in_main_the_worker_names_where_a_bug_happened_never_its_message(
    start_worker, make_ticket, monkeypatch, debug
):
    """A worker starts with a clean set of variables (TOFT_DEBUG is not passed on): main
    starts it with --debug when it runs with TOFT_DEBUG=1 (`worker_argv`), and the worker
    then prints the trace, file and line only."""
    if debug:
        monkeypatch.setenv("TOFT_DEBUG", "1")
    w = start_worker(args=worker_argv(sys.executable)[1:])
    (error,) = errors_of(w.run(make_ticket("probe.leak_bug", {}, answers=(LEAK,))))
    assert error.code == "UNEXPECTED_ERROR" and SECRET not in str(error)
    w.close()
    err = w.stderr()
    assert ("toft: RuntimeError in probe.leak_bug" in err) is debug
    assert ("toft_probe" in err and ".py:" in err) is debug  # the file and line
    assert SECRET not in err and "password" not in err


def test_a_clean_set_of_variables_has_no_toft_variable(worker, make_ticket):
    result = worker.run(make_ticket("echo.env", {}))
    assert result.outcome.status is Status.SUCCESS, result.outcome.errors
    names = result.outcome.report["names"]
    assert names == sorted(names)
    assert not [n for n in names if n.upper().startswith("TOFT_")]
    assert "TEMP" in {n.upper() for n in names}


@pytest.mark.parametrize(
    ("operation", "code"),
    [
        ("probe.leak", None),
        ("probe.leak_error", "LEAKED_REDACTED"),
        ("probe.leak_bug", "UNEXPECTED_ERROR"),
    ],
)
def test_no_secret_of_the_ticket_is_written_anywhere(
    start_worker, make_ticket, tmp_path, operation, code
):
    """The job reads a secret answer and puts it everywhere it can: a report's value and
    key, a metric's name, a warning's or an error's code, message and hint, a child run, a
    deferred write's params, a bug's message. None of it leaves the worker (stdout, stderr,
    the value file) or lands in a file under TOFT_HOME or the test's temp folder."""
    w = start_worker(args=("-m", "toft.worker", "--debug"))
    ticket = make_ticket(
        operation,
        {},
        answers=(LEAK,),
        children=(Call("probe", "probe.leak_child", {}),),
        deferred=(DeferredGrant(Call("probe", "probe.keep", {"name": SECRET})),),
    )
    write_frame(w.process.stdin, "ticket", ticket.to_bytes())
    w.process.stdin.close()
    sent = w.process.stdout.read()  # every byte the worker wrote on its stdout
    assert w.exit_code() == 0
    assert SECRET.encode("utf-8") not in sent
    kind, payload = read_frame(io.BytesIO(sent))
    result = RuntimeResult.from_bytes(payload)
    outcome = result.outcome
    assert kind == "result"
    if code is None:  # it ran, and every text it made of the secret is redacted
        assert outcome.status is Status.SUCCESS, outcome.errors
        assert dict(outcome.report) == {
            "said": "the secret is <redacted>",
            "<redacted>": "as a key",
        }
        assert dict(outcome.metrics) == {"<redacted>": 1}
        (said,) = outcome.warnings
        assert (said.code, said.message) == ("SAID_REDACTED", "the secret is <redacted>")
        (child,) = result.child_runs
        assert child["operation"] == "probe.leak_child"
        assert child["result"]["metrics"] == {"<redacted>": 1}
        assert child["result"]["warnings"][0]["code"] == "SAW_REDACTED"
        assert [e.call.params for e in result.effects] == [{"name": "<redacted>"}]
    else:
        assert outcome.errors[0].code == code
    w.close()  # flush and release the stderr file, so it is checked too
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(files) >= 2 - (code is not None)  # stderr, and probe.leak's value file
    assert not [p for p in files if SECRET.encode("utf-8") in p.read_bytes()]
    assert Path(os.environ["TOFT_HOME"]).is_relative_to(tmp_path)  # so it was searched too


# -- what is not an Exception ------------------------------------------------------------------

IMPORT_MARKER = "IMPORT-MARKER-5d1"  # what the import-time fixtures print if let through


@pytest.mark.parametrize(
    ("kind", "name"), [("interrupt", "KeyboardInterrupt"), ("base", "ProbeEscape")]
)
@pytest.mark.parametrize("debug", [False, True])
def test_a_base_exception_in_a_call_is_unexpected_error_and_keeps_its_effects_and_child_runs(
    start_worker, make_ticket, keep, kind, name, debug
):
    """KeyboardInterrupt, or a plugin's own BaseException, holding the secret: the result
    names its type only, keeps what the call asked of main and its child runs, and stderr
    shows where it happened (with --debug) and never its message."""
    w = start_worker(args=("-m", "toft.worker", *(["--debug"] if debug else [])))
    ticket = make_ticket(
        "probe.escape",
        {"kind": kind},
        answers=(LEAK,),
        deferred=(DeferredGrant(keep),),
        children=(Call("probe", "probe.inner", {}),),
    )
    result = w.run(ticket)
    (error,) = errors_of(result)
    assert error.code == "UNEXPECTED_ERROR" and name in error.message
    assert SECRET not in str(error) and "pw=" not in str(error)
    assert [e.call for e in result.effects] == [keep]
    assert [r["operation"] for r in result.child_runs] == ["probe.inner"]
    assert w.exit_code() == 0
    w.close()
    err = w.stderr()
    assert SECRET not in err and "pw=" not in err
    assert (f"toft: {name} in probe.escape" in err) is debug
    assert ("toft_probe" in err and ".py:" in err) is debug  # the file and line


def test_sys_exit_with_a_message_prints_where_and_never_the_message(start_worker, make_ticket):
    """Nothing is left to catch it: the worker's last guard prints the type and where it
    happened, even without --debug, and main sees RUNTIME_CRASHED."""
    w = start_worker()
    w.channel.send_ticket(make_ticket("probe.exit_saying", {}, answers=(LEAK,)))
    with pytest.raises(HandlerError) as e:
        w.channel.receive()
    assert e.value.code == "RUNTIME_CRASHED" and "exited with code 1" in e.value.message
    w.close()
    err = w.stderr()
    assert SECRET not in err and "pw=" not in err
    assert "toft: SystemExit in the worker" in err
    assert "toft_probe" in err and ".py:" in err  # the file and line


@pytest.mark.parametrize(
    ("plugin", "name"), [("quits", "SystemExit"), ("stops", "KeyboardInterrupt")]
)
def test_a_plugin_that_exits_or_is_interrupted_while_imported_is_plugin_broken(
    start_worker, make_ticket, plugin, name
):
    w = start_worker(also=(FIXTURES / "doctor",))
    (error,) = errors_of(w.run(make_ticket(f"{plugin}.go", {})))
    assert error.code == "PLUGIN_BROKEN" and f"toft-{plugin}" in error.message
    assert name in error.message and IMPORT_MARKER not in str(error)
    assert w.exit_code() == 0
    w.close()
    assert IMPORT_MARKER not in w.stderr()


# -- the worker loop in this process ----------------------------------------------------------


@pytest.fixture
def serve(serve_here) -> Callable[[Ticket], tuple[int, RuntimeResult | None]]:
    """`serve(ticket)`: the worker loop run here on one ticket; its exit code and its result
    (None when it sent none)."""

    def run(ticket: Ticket) -> tuple[int, RuntimeResult | None]:
        to_worker = io.BytesIO()
        write_frame(to_worker, "ticket", ticket.to_bytes())
        to_worker.seek(0)
        code, sent = serve_here(to_worker)
        if not sent:
            return code, None
        out = io.BytesIO(sent)
        kind, payload = read_frame(out)
        assert kind == "result" and out.read() == b""
        return code, RuntimeResult.from_bytes(payload)

    return run


def test_serve_answers_a_ticket_over_any_pair_of_streams(make_ticket, serve):
    """`serve` is the worker loop without the process set-up, so a test (or the runtime
    executor's fake process) can run the real worker code on a thread."""
    code, got = serve(make_ticket())
    assert code == worker_main.EXIT_OK and dict(got.outcome.report) == {"text": "hi"}


def test_a_result_over_the_frame_limit_goes_back_failed_with_its_effects(
    make_ticket, monkeypatch, probe_here, serve, keep
):
    ticket = make_ticket("probe.big", {"size": 5000}, deferred=(DeferredGrant(keep),))
    monkeypatch.setattr(channel_module, "MAX_FRAME", len(ticket.to_bytes()) + 200)
    code, got = serve(ticket)
    assert code == worker_main.EXIT_OK
    (error,) = errors_of(got)
    assert error.code == "FRAME_TOO_LARGE" and error.hint
    assert got.outcome.report == {} and got.value_file is None and got.child_runs == ()
    assert [e.call for e in got.effects] == [keep]  # main still applies what the call asked


def test_serve_without_a_whole_ticket_says_why_and_exits_2(capsys):
    assert worker_main.serve(io.BytesIO(b"TFT"), io.BytesIO()) == worker_main.EXIT_NO_TICKET
    assert "NO_TICKET" in capsys.readouterr().err
