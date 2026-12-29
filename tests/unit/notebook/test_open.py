"""`notebook open [NOTEBOOK]`: the notebook (or the folder) in JupyterLab, in the browser,
on the tenant's server, which it starts as `start` does when none runs. The browser gets a
private page in the tenant's `temp/notebook/` that logs in: the token goes in no command
line, no report and no run."""

from __future__ import annotations

import os

from toft.cli import main

from .conftest import err, ok


def notebook(scope, name: str) -> None:
    (scope / name).parent.mkdir(parents=True, exist_ok=True)
    (scope / name).write_text("{}", encoding="utf-8")


def opened_url(page) -> str:
    text = page.read_text(encoding="utf-8")
    return text.split('content="0;url=', 1)[1].split('"', 1)[0].replace("&amp;", "&")


def test_open_starts_jupyterlab_and_opens_the_notebook_logged_in(
    d, lab, scope, home, notebook_machine
):
    notebook(scope, "q3/orders 1.ipynb")
    result = d.dispatch("notebook.open", notebook="q3/orders 1.ipynb")
    report = ok(result)
    (start,) = lab.starts
    token = start["config"]["IdentityProvider"]["token"]
    assert report["started"] is True and report["editor"] == "jupyterlab"
    assert report["url"] == "http://127.0.0.1:8888/lab/tree/q3/orders%201.ipynb"
    assert report["registered"] == ["q3/orders 1.ipynb"]
    assert token not in repr(report) and token not in repr(result.warnings)
    (page,) = notebook_machine.opened
    assert page.parent == (home / "tenants/acme/temp/notebook").resolve()
    assert opened_url(page) == f"{report['url']}?token={token}"
    if os.name == "posix":
        assert os.stat(page).st_mode & 0o777 == 0o600
    assert "--ServerApp.open_browser=False" in start["argv"]  # the page opens it, once


def test_open_uses_the_running_server(d, lab, scope, notebook_machine):
    notebook(scope, "orders.ipynb")
    ok(d.dispatch("notebook.start"))
    report = ok(d.dispatch("notebook.open", notebook="orders.ipynb"))
    assert len(lab.starts) == 1 and report["started"] is False and report["pid"] == 77
    assert opened_url(notebook_machine.opened[0]).startswith(
        "http://127.0.0.1:8888/lab/tree/orders.ipynb?token="
    )


def test_open_with_no_notebook_opens_the_folder(d, lab, notebook_machine):
    report = ok(d.dispatch("notebook.open"))
    assert report["url"] == "http://127.0.0.1:8888/lab" and report["started"] is True
    assert opened_url(notebook_machine.opened[0]).startswith("http://127.0.0.1:8888/lab?token=")


def test_a_notebook_not_in_the_folder_is_not_found_with_close_names(
    d, lab, scope, notebook_machine
):
    notebook(scope, "orders.ipynb")
    e = err(d.dispatch("notebook.open", notebook="order.ipynb"), "NOTEBOOK_NOT_FOUND")
    assert "orders.ipynb" in e.hint
    notebook(scope, "q3/one.ipynb")
    err(d.dispatch("notebook.open", notebook="q3"), "NOTEBOOK_NOT_FOUND")  # a folder
    err(d.dispatch("notebook.open", notebook="../beta/x.ipynb"), "PATH_OUTSIDE_SCOPE")
    assert lab.starts == [] and notebook_machine.opened == []


def test_without_jupyterlab_open_is_not_installed(d, lab, notebook_machine):
    notebook_machine.missing.add("jupyterlab")
    e = err(d.dispatch("notebook.open"), "NOT_INSTALLED")
    assert e.hint == "In toft's checkout, run: uv sync --all-packages --extra all"
    assert notebook_machine.opened == []


def test_the_cli_opens_a_notebook_by_its_path(home, lab, scope, notebook_machine, capsys):
    notebook(scope, "orders.ipynb")
    assert main(["--tenant", "acme", "notebook", "open", "orders.ipynb"]) == 0
    assert len(notebook_machine.opened) == 1
    assert lab.starts[0]["config"]["IdentityProvider"]["token"] not in capsys.readouterr().out
