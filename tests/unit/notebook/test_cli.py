"""The notebook commands on the CLI: each takes --json, and a JupyterLab's kernels get what
`toft.init()` needs to open the tenant with no argument and refuse another."""

from __future__ import annotations

import json

import pytest

import toft
from toft.cli import main
from toft.core.errors import HandlerError


@pytest.fixture
def acme(capsys) -> None:
    assert main(["tenant", "create", "acme"]) == 0
    assert main(["tenant", "create", "beta"]) == 0
    capsys.readouterr()


def as_json(capsys, *argv: str) -> tuple[int, dict]:
    code = main(["--tenant", "acme", "--json", *argv])
    out = capsys.readouterr().out
    return code, json.loads(out)


@pytest.mark.parametrize(
    ("argv", "key"),
    [
        (("notebook", "start"), "url"),
        (("notebook", "list"), "servers"),
        (("notebook", "stop"), "stopped"),
        (("notebook", "open", "--vscode"), "folder"),
        (("notebook", "doctor"), "drifted"),
    ],
)
def test_every_notebook_command_takes_json(acme, lab, code, capsys, argv, key):
    exit_code, contract = as_json(capsys, *argv)
    assert exit_code == 0 and contract["status"] == "success", contract
    assert key in contract["report"]


def test_the_token_is_in_no_json_and_no_output_of_a_pipe(acme, lab, capsys):
    exit_code, contract = as_json(capsys, "notebook", "start")
    token = lab.starts[0]["config"]["IdentityProvider"]["token"]
    assert exit_code == 0 and token not in json.dumps(contract)
    assert contract["report"]["url"] == "http://127.0.0.1:8888/lab"
    assert main(["--tenant", "acme", "notebook", "list"]) == 0
    printed = capsys.readouterr()
    assert token not in printed.out + printed.err


def test_start_help_names_the_port_and_wait(capsys):
    with pytest.raises(SystemExit):
        main(["notebook", "start", "--help"])
    out = capsys.readouterr().out
    assert "--port" in out and "--wait" in out


def test_without_jupyterlab_the_cli_prints_the_sync_command(acme, capsys, notebook_machine):
    notebook_machine.missing.add("jupyterlab")
    assert main(["--tenant", "acme", "notebook", "start"]) != 0
    printed = capsys.readouterr()
    assert "NOT_INSTALLED" in printed.err and "uv sync --extra main --extra notebook" in (
        printed.err
    )


def test_the_cli_takes_toft_environment_for_the_kernels(acme, lab, capsys, monkeypatch):
    monkeypatch.setenv("TOFT_ENVIRONMENT", "dev")
    assert main(["--tenant", "acme", "notebook", "start"]) == 0
    assert lab.starts[0]["env"]["TOFT_ENVIRONMENT"] == "dev"


def test_a_kernel_opens_its_tenant_with_no_argument_and_refuses_another(
    acme, lab, capsys, monkeypatch
):
    """What JupyterLab's kernels get, set in this process as a kernel has it, with the
    notebook it runs, which lies in the server's root (`JPY_SESSION_NAME`): another tenant
    is TENANT_MISMATCH, as the folder and TOFT_TENANT agree on beta."""
    assert main(["--tenant", "beta", "--environment", "dev", "notebook", "start"]) == 0
    (start,) = lab.starts
    kernel = start["env"]
    for name in ("TOFT_HOME", "TOFT_TENANT", "TOFT_ENVIRONMENT"):
        monkeypatch.setenv(name, kernel[name])
    notebook = start["cwd"] / "q3" / "orders.ipynb"
    monkeypatch.setenv("JPY_SESSION_NAME", str(notebook))
    s = toft.init()
    assert (s.context.name, s.context.environment) == ("beta", "dev")
    for other in ("acme", "personal"):
        with pytest.raises(HandlerError) as e:
            toft.init(tenant=other)
        assert e.value.code == "TENANT_MISMATCH"
    s.close()
