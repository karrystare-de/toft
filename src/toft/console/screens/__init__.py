"""What each screen asks of a level's session: one module per screen, whose `ROUTES` say what
the page may ask (see the console's README, "Add a screen")."""

from __future__ import annotations

from toft.console.screens import (
    again,
    artifacts,
    calls,
    commands,
    cursors,
    daily,
    designs,
    documents,
    graph,
    initiatives,
    lakes,
    library,
    notebooks,
    pipelines,
    projects,
    promote,
    queries,
    runs,
    runtimes,
    search,
    storage,
    tasks,
    tenants,
    tools,
    trash,
    undoing,
    use,
    vault,
)
from toft.console.screens.base import Action, Asked, Place, Route

ROUTES: tuple[Route, ...] = (
    *runs.ROUTES,
    *runtimes.ROUTES,
    *again.ROUTES,
    *artifacts.ROUTES,
    *documents.ROUTES,
    *designs.ROUTES,
    *daily.ROUTES,
    *graph.ROUTES,
    *search.ROUTES,
    *commands.ROUTES,
    *calls.ROUTES,
    *cursors.ROUTES,
    *lakes.ROUTES,
    *library.ROUTES,
    *notebooks.ROUTES,
    *pipelines.ROUTES,
    *projects.ROUTES,
    *queries.ROUTES,
    *storage.ROUTES,
    *trash.ROUTES,
    *tasks.ROUTES,
    *initiatives.ROUTES,
    *tenants.ROUTES,
    *promote.ROUTES,
    *tools.ROUTES,
    *undoing.ROUTES,
    *use.ROUTES,
    *vault.ROUTES,
)

__all__ = ["ROUTES", "Action", "Asked", "Place", "Route"]
