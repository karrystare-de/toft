"""A kit through a real worker process, started as a runtime starts one: its secret comes with
the ticket, and is nowhere the worker writes, whatever the kit prints."""

from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from toft.contracts import RuntimeResult, Status
from toft.dispatch.channel import WorkerChannel
from toft.testing import add_profile, plan_of

from .test_profile import FAR, OWN, SECRET, TWO
from .toolkit_helpers import make_kit, put

TIMEOUT_S = 120  # a hung worker is killed, so the test fails instead of hanging
# the worker finds the kits of the checkout toft runs from; here, of the test's
WORKER = """
import runpy, sys
from pathlib import Path
import toft_toolkit
from toft_toolkit.module import module_of

toft_toolkit.MODULE = module_of(Path(sys.argv.pop(1)))
runpy.run_module("toft.worker", run_name="__main__", alter_sys=True)
"""


def _run(kits: Path, plan, tmp_path: Path, **params) -> tuple[RuntimeResult, dict[str, str]]:
    """The planned call run by a worker that is reaped however it ends: its result, and
    everything it wrote, by where."""
    temp = tmp_path / "temp"
    temp.mkdir()
    ticket = dataclasses.replace(plan, temp=str(temp)).ticket(
        operation="toolkit.send", params=params, configs={}
    )
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("TOFT_")}
    env.pop("PYTHONPATH", None)
    env.update(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
    err = tmp_path / "worker.err"
    with err.open("wb") as sink:
        proc = subprocess.Popen(
            [sys.executable, "-c", WORKER, str(kits)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=sink,
            env=env,
            cwd=temp,
        )
        timer = threading.Timer(TIMEOUT_S, proc.kill)
        timer.start()
        try:
            channel = WorkerChannel(proc)
            channel.send_ticket(ticket)
            result = channel.receive()
            proc.wait(TIMEOUT_S)
        finally:
            timer.cancel()
            proc.kill()
            proc.wait()
            for stream in (proc.stdin, proc.stdout):
                stream.close()
    wrote = {
        p.relative_to(tmp_path).as_posix(): p.read_bytes().decode("utf-8", "replace")
        for p in [err, *temp.rglob("*")]
        if p.is_file()
    }
    assert isinstance(result, RuntimeResult), wrote
    return result, wrote


# past sys.stdout, as a program the kit starts writes
PAST = TWO.replace(
    "    print(said)", "    print(said)\n    os.write(1, f'past {config.other}'.encode())"
)


def test_a_worker_runs_a_kit_and_writes_its_secret_nowhere(kits, start, tmp_path):
    make_kit(kits, "send", PAST, dependencies=FAR, interface=OWN)
    s = start()
    put(s, "a", "a")
    both = json.dumps({"token": SECRET, "other": "0th3r-hunter2"})
    add_profile(s, "p", "send", secret=both, settings={"host": "h"})
    asked = {"profile": "p", "to_scope": "work", "to_name": "o.txt"}
    result, wrote = _run(kits, plan_of(s, "toolkit.send", **asked), tmp_path, **asked)

    done = result.outcome
    assert done.status is Status.SUCCESS, (done.errors, wrote)
    assert (done.report["host"], done.report["length"]) == ("h", len(SECRET))
    assert done.report["in_env"] is False
    assert "token is" in wrote["worker.err"]  # the kit printed it, and logged it
    assert "past <redacted>" in wrote["worker.err"]
    assert [name for name, text in wrote.items() if "hunter2" in text] == []
    assert "hunter2" not in repr(result)
    (effect,) = result.effects  # what the kit wrote waits for main to move it into place
    assert (effect.call.operation, effect.call.params["path"]) == ("storage.write_file", "o.txt")
