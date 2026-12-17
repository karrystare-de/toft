"""What JupyterLab itself makes of the config `notebook.start` writes: its terminal is off,
so a request to open one is refused, and it listens on 127.0.0.1 only, behind toft's token.
JupyterLab builds its server from that config in a process of its own (`server_probe.py`),
which listens nowhere; the start itself is the stand-in's (conftest.py)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from .conftest import ok

PROBE = Path(__file__).with_name("server_probe.py")
REQUESTS = ("POST /api/terminals", "GET /api/terminals", "GET /terminals/1", "GET /api/status")


def built_from(config: str, tmp_path: Path) -> dict:
    """The server JupyterLab builds from `config`, with its own folders kept in `tmp_path`."""
    jupyter = {f"JUPYTER_{name}_DIR": str(tmp_path / name.lower()) for name in ("CONFIG", "DATA")}
    env = {**os.environ, **jupyter, "JUPYTER_RUNTIME_DIR": str(tmp_path / "rt")}
    done = subprocess.run(
        [sys.executable, str(PROBE), config, *REQUESTS],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_jupyterlab_reads_the_terminal_off_and_refuses_to_open_one(d, lab, scope, tmp_path):
    ok(d.dispatch("notebook.start"))
    (start,) = lab.starts
    (word,) = [w for w in start["argv"] if w.startswith("--config=")]
    server = built_from(word.removeprefix("--config="), tmp_path)
    assert server["terminals_enabled"] is False
    assert "jupyter_server_terminals" in server["extensions"]  # there, and it added nothing
    routes = server["routes"]
    assert routes["POST /api/terminals"] == routes["GET /terminals/1"] == "Template404"
    assert routes["GET /api/terminals"] == "Template404"
    assert routes["GET /api/status"] == "APIStatusHandler"  # the server answers the rest
    assert (server["ip"], server["allow_remote_access"], server["allow_root"]) == (
        "127.0.0.1",
        False,
        False,
    )
    assert server["token"] == start["config"]["IdentityProvider"]["token"]
    assert server["token_generated"] is False  # so its own log shows `token=...`
    assert Path(server["root_dir"]) == scope and server["extension_manager"] == "readonly"


def test_the_probe_sees_a_terminal_where_the_config_leaves_it_on(d, lab, tmp_path):
    """So the refusal above is the config's doing, not the probe's."""
    ok(d.dispatch("notebook.start"))
    config = lab.starts[0]["config"]
    del config["ServerApp"]["terminals_enabled"]
    on = tmp_path / "terminals-on.json"
    on.write_text(json.dumps(config), encoding="utf-8")
    routes = built_from(str(on), tmp_path)["routes"]
    assert routes["POST /api/terminals"] != "Template404"
