"""`notebook.open --vscode` opens the tenant's notebooks folder in VS Code, with main's Python
as the kernel and the tenant set: `.vscode/settings.json` names main's Python and an env file
(`.vscode/toft.env`) holding what JupyterLab's kernels get. It reports the folder
`notebook.start` uses."""

from __future__ import annotations

import json
import os
import sys

from .conftest import err, ok


def settings(scope) -> dict:
    return json.loads((scope / ".vscode/settings.json").read_text(encoding="utf-8"))


def env_file(scope) -> dict[str, str]:
    lines = (scope / ".vscode/toft.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def test_open_runs_code_on_the_notebooks_folder_with_one_constant_argument(d, code, scope):
    report = ok(d.dispatch("notebook.open", vscode=True))
    (launch,) = code.launches
    assert launch == {"argv": ["/opt/vscode/bin/code", "."], "cwd": scope}
    assert report["folder"] == str(scope) and report["editor"] == "vscode"
    assert report["python"] == sys.executable


def test_open_reports_the_folder_start_uses(d, code, lab, scope):
    opened = ok(d.dispatch("notebook.open", vscode=True))["folder"]
    assert ok(d.dispatch("notebook.start"))["folder"] == opened


def test_main_python_is_the_interpreter_and_the_kernels_get_the_tenant(d, code, scope, home):
    ok(d.dispatch("notebook.open", vscode=True))
    assert settings(scope) == {
        "python.defaultInterpreterPath": sys.executable,
        "python.envFile": "${workspaceFolder}/.vscode/toft.env",
    }
    temp = str((home / "tenants/acme/temp").resolve())
    assert env_file(scope) == {
        "TOFT_HOME": str(home.resolve()),
        "TOFT_TENANT": "acme",
        "TOFT_ENVIRONMENT": "dev",
        "TEMP": temp,
        "TMP": temp,
        "TMPDIR": temp,
        "TOFT_IPYTHON_HISTORY": os.path.join(temp, "ipython.sqlite"),
    }


def test_settings_of_ones_own_are_kept(d, code, scope):
    (scope / ".vscode").mkdir(parents=True)
    own = {"editor.fontSize": 14, "python.defaultInterpreterPath": "/usr/bin/python3"}
    (scope / ".vscode/settings.json").write_text(json.dumps(own), encoding="utf-8")
    ok(d.dispatch("notebook.open", vscode=True))
    assert settings(scope)["editor.fontSize"] == 14
    assert settings(scope)["python.defaultInterpreterPath"] == sys.executable


def test_settings_toft_cant_read_are_kept_with_a_warning_saying_what_to_add(d, code, scope):
    (scope / ".vscode").mkdir(parents=True)
    commented = '{\n  // mine\n  "editor.fontSize": 14,\n}\n'
    (scope / ".vscode/settings.json").write_text(commented, encoding="utf-8")
    result = d.dispatch("notebook.open", vscode=True)
    ok(result)
    assert (scope / ".vscode/settings.json").read_text(encoding="utf-8") == commented
    (warning,) = result.warnings
    assert warning.code == "VSCODE_SETTINGS_KEPT"
    assert "python.envFile" in warning.hint and sys.executable.replace("\\", "\\\\") in warning.hint
    assert code.launches  # VS Code opens all the same


def test_vscode_opens_the_folder_not_one_notebook(d, code, scope):
    e = err(d.dispatch("notebook.open", notebook="orders.ipynb", vscode=True), "INVALID_PARAMS")
    assert "toft --tenant acme notebook open --vscode" in e.hint
    assert code.launches == []


def test_without_vs_codes_code_command_open_says_how_to_install_it(d, code, scope):
    code.path = None
    e = err(d.dispatch("notebook.open", vscode=True), "NOT_INSTALLED")
    assert "VS Code" in e.message and "code" in e.hint and "PATH" in e.hint
    assert code.launches == [] and not scope.exists()


def test_without_ipykernel_open_says_to_sync_the_notebook_extra(d, code, notebook_machine):
    notebook_machine.missing.add("ipykernel")
    e = err(d.dispatch("notebook.open", vscode=True), "NOT_INSTALLED")
    assert e.hint == "In toft's checkout, run: uv sync --all-packages --extra all"


def test_code_that_fails_is_editor_failed(d, code, scope):
    code.exit_code = 3
    e = err(d.dispatch("notebook.open", vscode=True), "EDITOR_FAILED")
    assert "exit code 3" in e.message and str(scope) in e.hint


def test_open_registers_the_folders_notebooks(d, code, scope):
    ok(d.dispatch("notebook.open", vscode=True))
    (scope / "orders.ipynb").write_text("{}", encoding="utf-8")
    assert ok(d.dispatch("notebook.open", vscode=True))["registered"] == ["orders.ipynb"]
