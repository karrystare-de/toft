"""A module that writes notebooks into a level's folder, as the plugins do, for the tests that need
some there: `Session(..., specs=(*MANAGING, MAKER))`, then `written(s, "q3/orders.ipynb")`."""

from __future__ import annotations

from dataclasses import dataclass

from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.session import Session


@dataclass(frozen=True, kw_only=True)
class WriteParams(Params):
    path: str


class Write(Handler):
    """Write a notebook with nothing in it."""

    name = "maker.write"
    module = "maker"
    safety_tier = "S1"
    params_cls = WriteParams

    def on_handle(self, request: Request[WriteParams]) -> Outcome:
        made = self.context.dispatch("notebook.write", path=request.params.path, cells=[])
        return Outcome(report=dict(made.report))


MAKER = ModuleSpec("maker", ModuleConfig, (Write,))


def written(s: Session, path: str) -> str:
    """Write the notebook at `path` of the folder: its whole path."""
    return str(s.dispatch(Write.name, path=path).raise_for_error().report["path"])
