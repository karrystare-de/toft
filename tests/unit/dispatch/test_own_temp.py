"""`toft.dispatch.calls.own_temp`: a folder for what an operation stages. In main it is a temp
scope made for the call and given back; in a runtime's call, the temp scope the call has."""

from __future__ import annotations

from typing import Any

import pytest

from toft.core.config import ModuleConfig
from toft.dispatch import Handler, ModuleSpec, Outcome
from toft.dispatch.calls import own_temp
from toft.storage.handlers import TempCreate
from toft.testing import inline_session


class _Stage(Handler):
    module = "stage"
    safety_tier = "S0"

    def on_handle(self, request) -> Outcome:
        with own_temp(self.context, request, purpose="trial") as temp:
            (temp.folder / "a.txt").write_bytes(b"a")
            path = temp.folder.os_path_to_read()
            planned = request.planned is not None and request.planned.temp
        report: dict[str, Any] = {"path": str(path), "kept": path.exists(), "planned": planned}
        return Outcome(report=report, warnings=temp.left)


class InMain(_Stage):
    """Stage a file in main."""

    name = "stage.main"


class InRuntime(_Stage):
    """Stage a file in a runtime."""

    name = "stage.runtime"
    runs_in = "runtime"


@pytest.fixture
def s():
    spec = ModuleSpec("stage", ModuleConfig, (InMain, InRuntime))
    with inline_session(modules=(spec,)) as session:
        yield session


def test_in_main_the_folder_is_made_for_the_call_and_given_back(s, monkeypatch):
    asked: list[str] = []
    real = TempCreate.on_handle

    def on_handle(self, request):
        asked.append(request.params.purpose)
        return real(self, request)

    monkeypatch.setattr(TempCreate, "on_handle", on_handle)
    res = s.dispatch("stage.main").raise_for_error()
    assert asked == [f"stage.main trial {res.run_id}"]
    assert res.report["planned"] is False and res.report["kept"] is False
    assert res.warnings == ()
    assert s.dispatch("storage.list", kind="temp").report["scopes"] == []


def test_in_a_runtime_s_call_it_is_the_call_s_own_which_the_call_gives_back(s):
    res = s.dispatch("stage.runtime").raise_for_error()
    assert res.report["path"].startswith(res.report["planned"]) and res.report["kept"] is True
    assert s.dispatch("storage.list", kind="temp").report["scopes"] == []
