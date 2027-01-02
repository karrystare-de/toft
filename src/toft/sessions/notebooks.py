"""`sessions.notebooks`: which notebook each session ran in, for who knows its file's name and no
more. Run history keeps that one alone (`toft.dispatch.Opener`), and two notebooks may have it.

A notebook in the level's own folder is told by its path there, as its artifact is named
(`q3/orders.ipynb`). Of one anywhere else no folder is told: `place` is None, and two of them are
told as one. It goes by the path that the session was opened with, and nothing looks that up: a
share that is gone keeps nobody waiting, and a notebook that is gone still has its place."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.core.params import Params
from toft.core.paths import last_name
from toft.dispatch import Handler, Outcome, Request
from toft.sessions.catalog import SessionsCatalog

NOTEBOOK = "notebook"  # the module that has the folder


@dataclass(frozen=True, kw_only=True)
class NotebooksParams(Params):
    names: list[str] = field(
        metadata={"help": "Notebooks by the names of their files: orders.ipynb."}
    )


class Notebooks(Handler):
    """Tell which notebooks of these names the level's sessions ran in, each with its sessions."""

    name = "sessions.notebooks"
    module = "sessions"
    safety_tier = "S0"
    reads_only = True
    hidden = True
    recorded = False
    params_cls = NotebooksParams

    def on_handle(self, request: Request[NotebooksParams]) -> Outcome:
        names = set(request.params.names)
        catalog = SessionsCatalog.existing(self.context.tenant) if names else None
        if catalog is None:
            return Outcome(report={"notebooks": []})
        with catalog:
            opened = catalog.notebooks()
        modules = {module.name: module for module in self.context.dispatcher.modules()}
        folder = modules[NOTEBOOK].scope if NOTEBOOK in modules else None
        found: dict[tuple[str, str | None], list[str]] = {}
        for path, tokens in opened.items():
            if (name := last_name(path)) in names:
                place = self.context.tenant.place_of(path, folder) if folder else None
                found.setdefault((name, place), []).extend(tokens)
        told = [{"name": n, "place": place, "sessions": t} for (n, place), t in found.items()]
        return Outcome(report={"notebooks": told})


HANDLERS: tuple[type[Handler], ...] = (Notebooks,)
