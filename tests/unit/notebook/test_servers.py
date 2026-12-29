"""JupyterLab for a tenant: `notebook.start` runs it rooted at the tenant's notebooks scope,
with the tenant fixed for its kernels; `notebook.list` shows it and `notebook.stop` stops it.
No process starts here: `lab` stands in for JupyterLab (conftest.py)."""

from __future__ import annotations

import json
import os
import sys

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core import jupyter
from toft.core.tenant import TenantContext
from toft.dispatch import Dispatcher, NullRunStore
from toft.notebook import MODULE as NOTEBOOK
from toft.storage import MODULE as STORAGE

from .conftest import err, ok


def test_start_runs_jupyterlab_for_the_tenant_rooted_at_its_notebooks_scope(d, lab, scope):
    report = ok(d.dispatch("notebook.start"))
    (start,) = lab.starts
    assert start["cwd"] == scope and start["config"]["ServerApp"]["root_dir"] == str(scope)
    assert start["argv"][:3] == [sys.executable, "-m", "jupyterlab"]
    assert report["url"] == "http://127.0.0.1:8888/lab" and report["pid"] == 77
    assert report["port"] == 8888 and report["folder"] == str(scope)
    assert "port" not in start["config"]["ServerApp"]  # a free one: JupyterLab picks it
    shown = ok(d.dispatch("storage.show", scope="notebooks"))
    assert (shown["owner"], shown["kind"]) == ("notebook", "folder")  # made on first use


def test_start_on_a_port_takes_that_port_or_none(d, lab):
    report = ok(d.dispatch("notebook.start", port=8890))
    server = lab.starts[0]["config"]["ServerApp"]
    assert (server["port"], server["port_retries"]) == (8890, 0)
    assert report["url"] == "http://127.0.0.1:8890/lab"


def test_its_kernels_get_the_tenant_its_environment_and_its_temp(d, lab, home, monkeypatch):
    monkeypatch.setenv("SOME_USER_VARIABLE", "kept")  # main's own variables are kept
    monkeypatch.setenv("TOFT_ENVIRONMENT", "prod")  # the session's environment wins
    ok(d.dispatch("notebook.start"))
    env = lab.starts[0]["env"]
    assert env["TOFT_HOME"] == str(home.resolve()) and env["TOFT_TENANT"] == "acme"
    assert env["TOFT_ENVIRONMENT"] == "dev" and env["SOME_USER_VARIABLE"] == "kept"
    runtime = (home / "tenants/acme/temp/notebook").resolve()
    assert env["JUPYTER_RUNTIME_DIR"] == str(runtime)
    # the server's own temporary files stay in its runtime folder; its kernels get the
    # tenant's temp/ through the kernel spec it finds first, which toft writes there
    assert env["TEMP"] == env["TMP"] == env["TMPDIR"] == str(runtime / "tmp")
    assert env["JUPYTER_DATA_DIR"] == str(runtime / "data")
    assert env["JUPYTER_PREFER_ENV_PATH"] == "0"  # its own data folder first, not the venv's
    spec_file = runtime / "data/kernels/python3/kernel.json"
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    temp = str((home / "tenants/acme/temp").resolve())
    assert spec["env"] == {"TEMP": temp, "TMP": temp, "TMPDIR": temp}
    assert spec["argv"] == [sys.executable, "-m", "ipykernel_launcher", "-f", "{connection_file}"]
    assert spec["language"] == "python"


def test_ten_starts_and_stops_leave_nothing_behind(d, lab, home):
    """Each start reads no Jupyter config, so jupyter_core makes a blank config folder in
    the server's temporary folder: that folder is the server's own, in its runtime folder,
    emptied as the next server starts, so nothing reaches the tenant's temp/ or piles up."""
    temp = home / "tenants/acme/temp"
    for _ in range(10):
        ok(d.dispatch("notebook.start"))
        ok(d.dispatch("notebook.stop"))
    assert len(lab.starts) == 10
    assert sorted(p.name for p in temp.iterdir()) == ["notebook"]
    (last,) = temp.rglob("jupyter-clean-cfg-*")  # the last start's, until the next one
    assert last.parent == temp / "notebook/tmp"


def test_a_session_with_no_environment_leaves_toft_environment_out(home, lab, monkeypatch):
    monkeypatch.setenv("TOFT_ENVIRONMENT", "prod")
    with Dispatcher(TenantContext.at(home, "acme"), {}, NullRunStore()) as d:
        for spec in (STORAGE, ARTIFACTS, NOTEBOOK):
            d.register(spec)
        ok(d.dispatch("notebook.start"))
    assert "TOFT_ENVIRONMENT" not in lab.starts[0]["env"]


def test_the_server_listens_on_127_0_0_1_with_a_token_no_root_and_no_terminal(d, lab, home):
    """Every setting that keeps the server to its owner is in the config toft writes, and
    the token is nowhere on its command line or in its variables."""
    ok(d.dispatch("notebook.start"))
    (start,) = lab.starts
    config = start["config"]
    server = config["ServerApp"]
    assert server["ip"] == "127.0.0.1" and server["allow_remote_access"] is False
    assert server["terminals_enabled"] is False and server["allow_root"] is False
    assert config["LabApp"]["extension_manager"] == "readonly"  # no pip install from it
    pinned = start["argv"][4:]  # after python -m jupyterlab --config=...: they win over it
    for word in (
        "--ServerApp.ip=127.0.0.1",
        "--ServerApp.allow_remote_access=False",
        "--ServerApp.allow_origin=",
        "--ServerApp.allow_origin_pat=",
        "--ServerApp.disable_check_xsrf=False",
        "--ServerApp.local_hostnames=localhost",
        "--ServerApp.allow_root=False",
        "--ServerApp.terminals_enabled=False",
        "--LabApp.extension_manager=readonly",
        "--ServerApp.open_browser=False",  # in the background
        "--ServerApp.contents_manager_class="
        "toft.notebook.types.jupyterlab.contents.InsideContentsManager",
        "--AsyncMappingKernelManager.kernel_manager_class="
        "toft.notebook.types.jupyterlab.kernels.JobsGoOnKernelManager",
    ):
        assert word in pinned
    token = config["IdentityProvider"]["token"]
    assert len(token) >= 32
    assert all(token not in word for word in start["argv"])
    assert all(token not in value for value in start["env"].values())
    (word,) = [w for w in start["argv"] if w.startswith("--config=")]
    config_file = word.removeprefix("--config=")
    runtime = (home / "tenants/acme/temp/notebook").resolve()
    assert os.path.dirname(config_file) == str(runtime)  # inside TOFT_HOME, private
    if os.name == "posix":
        assert os.stat(runtime).st_mode & 0o777 == 0o700
        assert os.stat(config_file).st_mode & 0o777 == 0o600


def test_each_start_gets_a_new_token(d, lab):
    ok(d.dispatch("notebook.start"))
    ok(d.dispatch("notebook.stop"))
    ok(d.dispatch("notebook.start"))
    first, second = (s["config"]["IdentityProvider"]["token"] for s in lab.starts)
    assert first != second


def test_a_second_start_reports_the_running_server_and_how_to_restart_it(d, lab):
    first = ok(d.dispatch("notebook.start", port=8890))
    again = ok(d.dispatch("notebook.start"))
    assert len(lab.starts) == 1 and again["pid"] == first["pid"] == 77
    assert again["url"] == first["url"] and "already running" in again["note"]
    assert "toft --tenant acme notebook stop" in again["note"]
    moved = ok(d.dispatch("notebook.start", port=9999))
    assert len(lab.starts) == 1 and "8890" in moved["note"] and "--port 9999" in moved["note"]
    waited = ok(d.dispatch("notebook.start", wait=True))  # one server per tenant
    assert len(lab.starts) == 1 and "already running" in waited["note"]


def test_list_shows_the_running_servers_without_their_token(d, lab):
    assert ok(d.dispatch("notebook.list")) == {"servers": []}
    ok(d.dispatch("notebook.start", port=8890))
    (server,) = ok(d.dispatch("notebook.list"))["servers"]
    assert (server["pid"], server["port"]) == (77, 8890)
    assert server["url"] == "http://127.0.0.1:8890/lab"
    token = lab.starts[0]["config"]["IdentityProvider"]["token"]
    assert token not in json.dumps(server)


def test_stop_stops_them_and_says_so_when_none_runs(d, lab):
    none = ok(d.dispatch("notebook.stop"))
    assert none["stopped"] == [] and "no JupyterLab runs" in none["note"]
    ok(d.dispatch("notebook.start"))
    (stopped,) = ok(d.dispatch("notebook.stop"))["stopped"]
    assert stopped["pid"] == 77 and lab.stopped == [77]
    assert ok(d.dispatch("notebook.list"))["servers"] == []


def test_a_server_that_stopped_by_itself_is_not_listed_and_its_file_goes(d, lab, home):
    ok(d.dispatch("notebook.start"))
    lab.crashed.add(77)  # its runtime file stays, nothing answers there
    assert ok(d.dispatch("notebook.list"))["servers"] == []
    ok(d.dispatch("notebook.start"))  # a start clears what is stale
    runtime = home / "tenants/acme/temp/notebook"
    assert sorted(p.name for p in runtime.glob("jpserver-*.json")) == ["jpserver-78.json"]


def test_wait_keeps_it_in_the_foreground_until_it_ends(d, lab):
    report = ok(d.dispatch("notebook.start", wait=True))
    (start,) = lab.starts
    assert report["exit_code"] == 0 and start["log"] is None  # its output to the terminal
    assert "--ServerApp.open_browser=True" in start["argv"]


def test_ctrl_c_in_the_foreground_stops_the_server(d, lab):
    lab.interrupt = True
    with pytest.raises(KeyboardInterrupt):
        d.dispatch("notebook.start", wait=True)
    assert lab.stopped == [77]


def test_without_jupyterlab_start_is_not_installed(d, lab, scope, notebook_machine):
    notebook_machine.missing.add("jupyterlab")
    e = err(d.dispatch("notebook.start"), "NOT_INSTALLED")
    assert (
        "JupyterLab" in e.message
        and e.hint == "In toft's checkout, run: uv sync --all-packages --extra all"
    )
    assert lab.starts == [] and not scope.exists()


def test_a_start_that_fails_shows_the_end_of_its_log_without_the_token(d, lab):
    lab.exit_code = 1
    lab.log = "starting\nhttp://127.0.0.1:8888/lab?token=abc123secret\nport 8890 is in use\n"
    e = err(d.dispatch("notebook.start", port=8890), "NOTEBOOK_FAILED")
    text = e.message + e.hint
    assert "exit code 1" in e.message and "port 8890 is in use" in text
    assert "abc123secret" not in text and "token=" in text


def test_a_start_that_never_answers_is_notebook_slow(d, lab, monkeypatch):
    monkeypatch.setattr(jupyter, "START_TIMEOUT", 0.0)
    lab.hang = True
    e = err(d.dispatch("notebook.start"), "NOTEBOOK_SLOW")
    assert "toft --tenant acme notebook list" in e.hint


def test_an_archived_tenant_starts_nothing_but_lists_and_stops_what_runs(d, lab, scope, create):
    """A server started before the tenant was archived would go on writing there: stopping
    it is never refused. The notebooks' artifacts are left as they are, and it says so."""
    ok(d.dispatch("notebook.start"))
    (scope / "orders.ipynb").write_text("{}", encoding="utf-8")
    home = create()
    with Dispatcher(TenantContext.at(home, "acme", archived=True), {}, NullRunStore()) as a:
        for spec in (STORAGE, ARTIFACTS, NOTEBOOK):
            a.register(spec)
        err(a.dispatch("notebook.start"), "TENANT_ARCHIVED")
        assert ok(a.dispatch("notebook.list"))["servers"][0]["pid"] == 77
        stopped = a.dispatch("notebook.stop")
        report = ok(stopped)
        assert report["stopped"][0]["pid"] == 77 and "registered" not in report
        assert "artifacts are left as they are" in report["note"] and stopped.warnings == ()
    assert len(lab.starts) == 1 and lab.stopped == [77]


@pytest.mark.parametrize("port", [0, -5, 65536])
def test_a_port_outside_1_to_65535_is_refused(d, lab, port):
    e = err(d.dispatch("notebook.start", port=port), "INVALID_PARAMS")
    assert str(port) in e.message and "65535" in e.hint and "-5" not in e.hint
    assert lab.starts == []


def test_a_temporary_folder_a_stopping_server_still_holds_is_refused(d, lab, monkeypatch):
    """On Windows a server still stopping holds its temporary folder: the next start says so
    instead of failing as a bug."""

    def held(path, *args, **kwargs):
        exc = PermissionError(13, "The process cannot access the file", str(path))
        exc.winerror = 32  # a sharing violation
        raise exc

    monkeypatch.setattr(jupyter.shutil, "rmtree", held)
    monkeypatch.setattr(jupyter, "LET_GO", 0.0)
    e = err(d.dispatch("notebook.start"), "NOTEBOOK_FAILED")
    assert "still holds its temporary folder" in e.message
    assert "toft --tenant acme notebook list" in e.hint and lab.starts == []
