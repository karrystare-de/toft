"""A notebook that another module makes, `notebook.write`, and what takes it back, `notebook.trash`:
the file is as JupyterLab itself writes one, never over one that is there, and an artifact."""

from __future__ import annotations

import platform
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import pytest

from toft.artifacts import MODULE as ARTIFACTS
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.paths import same_name_key
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.testing import act_before

from .conftest import err, ok

NAME = "orders.ipynb"
CELLS = [
    {"text": "# orders\nReads and writes."},
    {"code": "name = \"Đơn hàng '1'\\n\"\nprint(name)"},
    {"code": ""},
]


@dataclass(frozen=True, kw_only=True)
class AskParams(Params):
    path: str
    cells: list[Any] = field(default_factory=lambda: list(CELLS))


class Ask(Handler):
    """Have the notebook module write one, as a plugin does."""

    name = "maker.ask"
    module = "maker"
    safety_tier = "S1"
    params_cls = AskParams

    def on_handle(self, request: Request) -> Outcome:
        p: AskParams = request.params
        done = self.context.dispatch("notebook.write", path=p.path, cells=p.cells)
        return Outcome(report=dict(done.report), artifacts=done.artifacts, warnings=done.warnings)


@pytest.fixture
def maker(d) -> Iterator[Any]:
    d.register(ModuleSpec("maker", ModuleConfig, (Ask,)))
    yield d


def artifacts(d, status: str = "active") -> list[str]:
    found = ok(d.dispatch("artifacts.find", type="notebook", status=status))["artifacts"]
    return sorted(a["name"] for a in found)


def test_it_is_written_as_jupyterlab_writes_one(maker, scope):
    import nbformat

    done = maker.dispatch("maker.ask", path="q3/orders.ipynb")
    report = ok(done)
    path = scope / "q3/orders.ipynb"
    assert (report["notebook"], report["path"]) == ("q3/orders.ipynb", str(path))
    data = path.read_bytes()
    assert b"\r" not in data and data.endswith(b"}\n") and "Đơn".encode() in data
    book = nbformat.reads(data.decode("utf-8"), as_version=nbformat.NO_CONVERT)
    nbformat.validate(book)
    # what JupyterLab's own contents manager would write of it: a save changes nothing
    assert nbformat.writes(book, version=nbformat.NO_CONVERT) + "\n" == data.decode("utf-8")
    assert (book.nbformat, book.nbformat_minor) == (4, 5)
    assert [(c.cell_type, c.source) for c in book.cells] == [
        ("markdown", CELLS[0]["text"]), ("code", CELLS[1]["code"]), ("code", ""),
    ]  # fmt: skip
    assert len({c.id for c in book.cells}) == 3
    assert all(c.outputs == [] and c.execution_count is None for c in book.cells[1:])
    assert book.metadata.kernelspec.name == "python3"
    assert book.metadata.language_info.version == platform.python_version()
    assert artifacts(maker) == ["q3/orders.ipynb"] and len(done.artifacts) == 1


def test_one_that_is_there_is_never_written_over(maker, scope):
    ok(maker.dispatch("maker.ask", path="orders.ipynb"))
    path = scope / "orders.ipynb"
    path.write_text("mine", encoding="utf-8")
    err(maker.dispatch("maker.ask", path="orders.ipynb"), "FILE_EXISTS")
    assert path.read_text(encoding="utf-8") == "mine"
    assert [p.name for p in scope.iterdir()] == ["orders.ipynb"]


@pytest.mark.parametrize("path", ["orders.txt", ".ipynb", "../orders.ipynb", "con.ipynb", ""])
def test_a_path_that_is_no_notebook_s_is_refused(maker, home, path):
    result = maker.dispatch("maker.ask", path=path)
    assert not result.ok and result.errors[0].hint
    files = home / "tenants/acme/files"
    assert [p for p in files.rglob("*") if p.is_file()] == []


def test_cells_of_no_kind_are_refused(maker, scope):
    for cells in ([{"sql": "select 1"}], [{"text": "a", "code": "b"}], ["a"], [{"code": 1}]):
        err(maker.dispatch("maker.ask", path="a.ipynb", cells=cells), "INVALID_PARAMS")
    assert not (scope / "a.ipynb").exists()


@pytest.mark.parametrize("operation", ["artifacts.find", "artifacts.register"])
def test_one_that_is_written_is_made_though_its_artifact_could_not_be(
    maker, scope, monkeypatch, operation
):
    """What fails after the file is there is told, and the next one is not refused for a file that
    nobody knows of. The next change of the notebook module registers it."""
    ok(maker.dispatch("maker.ask", path="first.ipynb"))  # its folder is there
    (cls,) = [one for one in ARTIFACTS.handlers if one.name == operation]

    def busy() -> None:
        raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is busy", "Try again.")

    with monkeypatch.context() as patch:
        act_before(patch, cls, "on_handle", busy)
        done = maker.dispatch("maker.ask", path="orders.ipynb")
    assert ok(done)["notebook"] == "orders.ipynb" and (scope / "orders.ipynb").is_file()
    (said,) = done.warnings
    assert said.code in ("ARTIFACT_MISSING", "ARTIFACT_STALE") and "CATALOG_BUSY" in said.message
    assert "toft notebook start, stop or open" in said.hint
    assert artifacts(maker) == ["first.ipynb"]
    ok(maker.dispatch("notebook.stop"))
    assert artifacts(maker) == ["first.ipynb", "orders.ipynb"]


def test_only_a_module_asks_for_one(d):
    err(d.dispatch("notebook.write", path="a.ipynb", cells=CELLS), "CHILD_ONLY")


def test_it_says_when_nothing_here_opens_one(maker, notebook_machine):
    assert maker.dispatch("maker.ask", path="a.ipynb").warnings == ()
    notebook_machine.missing.add("jupyterlab")
    result = maker.dispatch("maker.ask", path="b.ipynb")
    assert [w.code for w in result.warnings] == ["NOT_INSTALLED"]
    assert "uv sync" in result.warnings[0].hint
    assert ok(result)["notebook"] == "b.ipynb"


def test_the_trash_takes_it_back_and_its_artifact_goes_with_it(maker, scope):
    ok(maker.dispatch("maker.ask", path="orders.ipynb"))
    report = ok(maker.dispatch("notebook.trash", notebook="orders.ipynb"))
    assert not (scope / "orders.ipynb").exists() and artifacts(maker) == []
    (gone,) = ok(maker.dispatch("storage.trash_list"))["trash"]
    assert gone["trash_id"] == report["trash_id"] and gone["path"] == "orders.ipynb"
    ok(maker.dispatch("maker.ask", path="orders.ipynb"))  # its name is free again
    assert artifacts(maker) == ["orders.ipynb"]


@pytest.mark.parametrize("name", ["gone.ipynb", "q3", "q3/notes.txt", ""])
def test_only_a_notebook_goes_to_the_trash(maker, scope, name):
    ok(maker.dispatch("maker.ask", path="q3/orders.ipynb"))
    (scope / "q3/notes.txt").write_text("mine", encoding="utf-8")
    err(maker.dispatch("notebook.trash", notebook=name), "NOTEBOOK_NOT_FOUND")
    err(maker.dispatch("notebook.trash", notebook="../a.ipynb"), "PATH_OUTSIDE_SCOPE")
    assert len([p for p in scope.rglob("*") if p.is_file()]) == 2


def test_one_that_is_open_in_jupyterlab_goes_only_when_it_is_said_again(maker, scope, lab):
    """What is typed there and not saved is known to its page alone, and is lost with the file."""
    ok(maker.dispatch("maker.ask", path="orders.ipynb"))
    ok(maker.dispatch("notebook.start"))
    same = [n for n in ("Orders.ipynb", "orders.ipynb") if same_name_key(n) == same_name_key(NAME)]
    lab.pages = {same[0]: 1}  # as JupyterLab may call it, where the system takes both for one file
    error = err(maker.dispatch("notebook.trash", notebook="orders.ipynb"), "NOTEBOOK_OPEN")
    # a page writes the first letter large, which would be another name
    assert error.message == "JupyterLab has orders.ipynb open, where cells of it may not be saved"
    assert (scope / "orders.ipynb").exists()
    ok(maker.dispatch("notebook.trash", notebook="orders.ipynb", while_open=True))
    assert not (scope / "orders.ipynb").exists()


@pytest.mark.parametrize(("pages", "saved_in", "goes"), [
    (1, 1, True), (2, 1, False), (0, 0, True), (1, 0, False),
])  # fmt: skip
def test_the_pages_that_are_known_to_have_it_saved_do_not_keep_it(
    maker, scope, lab, pages, saved_in, goes
):
    ok(maker.dispatch("maker.ask", path="orders.ipynb"))
    ok(maker.dispatch("notebook.start"))
    lab.pages = {"orders.ipynb": pages, "q3/orders.ipynb": 1}  # that one is another notebook
    result = maker.dispatch("notebook.trash", notebook="orders.ipynb", saved_in=saved_in)
    assert result.ok is goes
    assert (scope / "orders.ipynb").exists() is not goes


def test_a_jupyterlab_that_gives_no_answer_may_have_it_open(maker, scope, lab):
    ok(maker.dispatch("maker.ask", path="orders.ipynb"))
    ok(maker.dispatch("notebook.start"))
    lab.silent.add(77)
    error = err(maker.dispatch("notebook.trash", notebook="orders.ipynb"), "NOTEBOOK_OPEN")
    assert "no answer" in error.message
    ok(maker.dispatch("notebook.trash", notebook="orders.ipynb", while_open=True))
    assert not (scope / "orders.ipynb").exists()


@pytest.mark.parametrize(
    ("operation", "params"),
    [
        ("notebook.start", {}),
        ("notebook.open", {}),
        ("notebook.open", {"vscode": True}),
        ("maker.ask", {"path": "orders.ipynb"}),
    ],
    ids=["start", "open", "vscode", "write"],
)
def test_the_first_use_tells_that_the_folders_scope_has_no_artifact(
    maker, lab, code, scope, monkeypatch, operation, params
):
    """The folder is made and used all the same; only here is it said that nothing knows of it."""
    (cls,) = [one for one in ARTIFACTS.handlers if one.name == "artifacts.register"]
    turns = iter([True])  # the scope is registered first, before any notebook

    def busy() -> None:
        if next(turns, False):
            raise HandlerError(ErrorCategory.RESOURCE, "CATALOG_BUSY", "it is busy", "Try again.")

    act_before(monkeypatch, cls, "on_handle", busy)
    done = maker.dispatch(operation, **params)
    ok(done)
    assert scope.is_dir()
    (said,) = done.warnings
    assert said.code == "ARTIFACT_MISSING" and "CATALOG_BUSY" in said.message
    assert "scope notebooks" in said.message and "toft artifacts doctor --repair" in said.hint
    again = maker.dispatch(
        operation, **(params | {"path": "b.ipynb"} if "path" in params else params)
    )
    ok(again)
    assert again.warnings == ()  # its folder is there by now
