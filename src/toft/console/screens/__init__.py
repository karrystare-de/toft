"""What each screen asks of a level's session: one module per screen, whose `ROUTES` say what
the page may ask (see the console's README, "Add a screen")."""

from __future__ import annotations

from toft.console.screens import runs
from toft.console.screens.base import Action, Asked, Route

ROUTES: tuple[Route, ...] = (*runs.ROUTES,)

__all__ = ["ROUTES", "Action", "Asked", "Route"]
