"""`sessions.notebooks`: which notebooks the sessions of a level ran in, each by its path in the
level's notebooks folder. Run history asks it, as a run keeps no more than the file's name."""

from __future__ import annotations

from pathlib import Path

import pytest

from toft.modules import MANAGING
from toft.session import JUPYTERLAB_NOTEBOOK, Session
from toft.testing import failed, ok

from ..notebooks import MAKER, written


@pytest.fixture
def home(create) -> Path:
    return create("acme")


def ran_in(monkeypatch: pytest.MonkeyPatch, path: str | None) -> str:
    """A session in that notebook, or in a script: its token."""
    with monkeypatch.context() as patch:
        if path is not None:
            patch.setenv(JUPYTERLAB_NOTEBOOK, path)
        with Session("acme") as s:
            return str(s.token)


def test_each_notebook_has_its_sessions_and_its_place_in_the_folder(home: Path, monkeypatch):
    with Session("acme", specs=(*MANAGING, MAKER)) as s:
        third, fourth = (written(s, f"{q}/orders.ipynb") for q in ("q3", "q4"))
    there = [ran_in(monkeypatch, third) for _ in range(2)]
    gone = ran_in(monkeypatch, fourth)
    Path(fourth).unlink()  # its session is there still
    away = ran_in(monkeypatch, "D:/elsewhere/q3/orders.ipynb")
    ran_in(monkeypatch, None), ran_in(monkeypatch, str(Path(third).with_name("late.ipynb")))
    with Session("acme") as s:
        told = ok(s.read("sessions.notebooks", names=["orders.ipynb"])).report["notebooks"]
    its = {one["place"]: (one["name"], sorted(one["sessions"])) for one in told}
    assert its == {
        "q3/orders.ipynb": ("orders.ipynb", sorted(there)),
        "q4/orders.ipynb": ("orders.ipynb", [gone]),
        None: ("orders.ipynb", [away]),
    }
    assert "elsewhere" not in str(told)  # where else one is, is nobody's to know


def test_a_level_in_which_no_notebook_ran_has_none(home: Path, monkeypatch):
    with Session("acme", record=False) as s:
        assert ok(s.read("sessions.notebooks", names=["orders.ipynb"])).report == {"notebooks": []}
        assert ok(s.read("sessions.notebooks", names=[])).report == {"notebooks": []}
        failed(s.read("sessions.notebooks"), "INVALID_PARAMS")
    token = ran_in(monkeypatch, "D:/orders.ipynb")  # and there is no folder of notebooks yet
    with Session("acme") as s:
        told = ok(s.read("sessions.notebooks", names=["orders.ipynb"])).report["notebooks"]
    assert told == [{"name": "orders.ipynb", "place": None, "sessions": [token]}]


def test_without_the_notebook_module_no_folder_is_known_and_none_is_told(home: Path, monkeypatch):
    path = home / "tenants/acme/files/notebooks/q3/orders.ipynb"
    token = ran_in(monkeypatch, str(path))
    without = [module for module in MANAGING if module.name != "notebook"]
    with Session("acme", specs=without) as s:
        told = ok(s.read("sessions.notebooks", names=["orders.ipynb"])).report["notebooks"]
    assert told == [{"name": "orders.ipynb", "place": None, "sessions": [token]}]
