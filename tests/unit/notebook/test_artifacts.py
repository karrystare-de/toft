"""Each notebook kept in the tenant's notebooks folder is an artifact of type `notebook`, named
by its path in the folder. JupyterLab and VS Code make and delete the files, so the notebook
module brings its artifacts in step whenever it runs a change: `notebook.start`, `stop` and
`open`. A notebook gone is archived (because it went), and made active again when it is back;
one a person archived stays so."""

from __future__ import annotations

from pathlib import Path

import pytest

from toft.notebook import MODULE

from .conftest import ok


def notebook(scope: Path, name: str) -> Path:
    path = scope / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    return path


def artifacts(d, status: str = "active") -> dict[str, dict]:
    found = ok(d.dispatch("artifacts.find", type="notebook", status=status))["artifacts"]
    return {a["name"]: a for a in found}


@pytest.fixture
def started(d, lab, scope) -> Path:
    """The folder made by a first start, which registered nothing: it was empty."""
    report = ok(d.dispatch("notebook.start"))
    assert "registered" not in report
    ok(d.dispatch("notebook.stop"))
    return scope


def test_notebooks_in_the_folder_are_registered_on_start(d, lab, started):
    notebook(started, "orders.ipynb")
    notebook(started, "q3/sales.ipynb")
    notebook(started, "q3/notes.txt")  # not a notebook
    notebook(started, ".ipynb_checkpoints/orders-checkpoint.ipynb")  # JupyterLab's own
    notebook(started, "q3/.virtual_documents/sales.ipynb")
    result = d.dispatch("notebook.start")
    report = ok(result)
    assert report["registered"] == ["orders.ipynb", "q3/sales.ipynb"]
    found = artifacts(d)
    assert sorted(found) == ["orders.ipynb", "q3/sales.ipynb"]
    one = ok(d.dispatch("artifacts.get", type="notebook", name="q3/sales.ipynb"))
    assert (one["module"], one["made_in"], one["status"]) == ("notebook", "main", "active")
    assert set(result.artifacts) == {a["id"] for a in found.values()}
    again = ok(d.dispatch("notebook.stop"))  # registering again changes nothing
    assert "registered" not in again and sorted(artifacts(d)) == sorted(found)


def test_a_notebook_gone_is_archived_and_back_is_the_same_artifact(d, lab, started):
    orders = notebook(started, "orders.ipynb")
    ok(d.dispatch("notebook.start"))
    first = artifacts(d)["orders.ipynb"]["id"]
    orders.unlink()
    report = ok(d.dispatch("notebook.stop"))
    assert report["archived"] == ["orders.ipynb"]
    gone = ok(d.dispatch("artifacts.get", id=first))
    assert (gone["status"], gone["archived_because"]) == ("archived", "gone")
    notebook(started, "orders.ipynb")
    report = ok(d.dispatch("notebook.start"))
    assert report["back"] == ["orders.ipynb"] and "registered" not in report
    assert artifacts(d)["orders.ipynb"]["id"] == first


def test_a_notebook_a_person_archived_stays_archived(d, lab, started):
    notebook(started, "orders.ipynb")
    ok(d.dispatch("notebook.start"))
    ok(d.dispatch("artifacts.set_status", id="orders.ipynb", status="archived"))
    report = ok(d.dispatch("notebook.stop"))
    assert not {"registered", "back", "archived"} & set(report)
    assert artifacts(d) == {} and list(artifacts(d, "archived")) == ["orders.ipynb"]


def test_a_notebook_whose_name_looks_like_a_secret_is_a_warning_naming_no_secret(d, lab, started):
    secret = "password=Xq7rT2vLm9Kd"
    notebook(started, f"{secret}.ipynb")
    notebook(started, "orders.ipynb")
    result = d.dispatch("notebook.start")
    report = ok(result)
    assert report["registered"] == ["orders.ipynb"]
    (warning,) = result.warnings
    assert warning.code == "ARTIFACT_MISSING" and warning.hint
    assert "SECRET_IN_TEXT" in warning.message
    assert secret not in str(result.to_dict())


def test_the_module_declares_the_notebook_type():
    assert MODULE.artifact_types == ("notebook",)


def test_a_link_out_of_the_folder_is_neither_followed_nor_a_failure(
    d, lab, started, link, link_kind, tmp_path
):
    outside = tmp_path / "outside"
    notebook(outside, "theirs.ipynb")
    link(started / "elsewhere", outside, link_kind)
    notebook(started, "orders.ipynb")
    result = d.dispatch("notebook.start")
    assert ok(result)["registered"] == ["orders.ipynb"]
    assert sorted(artifacts(d)) == ["orders.ipynb"]
    (warning,) = result.warnings
    assert warning.code == "PATH_OUTSIDE_SCOPE" and warning.message.startswith("elsewhere:")
    assert warning.hint


def test_a_notebook_renamed_in_case_only_renames_its_artifact(d, lab, started):
    two = notebook(started, "two.ipynb")
    ok(d.dispatch("notebook.start"))
    first = artifacts(d)["two.ipynb"]["id"]
    two.rename(started / "Two.ipynb")
    report = ok(d.dispatch("notebook.stop"))
    assert report["renamed"] == ["Two.ipynb"] and "registered" not in report
    assert artifacts(d) == {"Two.ipynb": artifacts(d)["Two.ipynb"]}
    assert artifacts(d)["Two.ipynb"]["id"] == first


def test_a_notebook_whose_name_is_written_decomposed_is_a_warning(d, lab, started):
    decomposed = "cafe\u0301.ipynb"  # é as e and a combining accent (NFD)
    notebook(started, decomposed)
    notebook(started, "orders.ipynb")
    result = d.dispatch("notebook.start")
    assert ok(result)["registered"] == ["orders.ipynb"]
    (warning,) = result.warnings
    assert warning.message.startswith(f"{decomposed}: left out of the notebooks")
    assert warning.hint


def test_search_and_the_graph_find_a_notebook_like_any_artifact(d, lab, started):
    notebook(started, "q3/forecast.ipynb")
    ok(d.dispatch("notebook.start"))
    hits = ok(d.dispatch("artifacts.search", text="forecast"))["artifacts"]
    assert [(h["type"], h["name"], h["snippet"]) for h in hits] == [
        ("notebook", "q3/forecast.ipynb", "q3/**forecast**.ipynb")
    ]
    nodes = ok(d.dispatch("artifacts.graph", type="notebook"))["nodes"]
    assert [(n["id"], n["name"]) for n in nodes] == [(hits[0]["id"], "q3/forecast.ipynb")]
