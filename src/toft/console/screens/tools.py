"""Screen 26, Tools: every operation a level may call by its name and every kit, in one list.

The forms themselves are `screens/commands.py`'s, and a preset's `screens/again.py`'s: this screen
has none of its own. The list reads no operation's params, as a kit's are in its script and there
are more than a hundred kits; what a kit is about comes from `toolkit.list`."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from toft.console.screens.base import Asked, Report, Route
from toft.console.screens.commands import MADE_AGAIN, why_not
from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.dispatch import OperationInfo

KITS = "toolkit.list"
NOT_READY = "toft has no form for this kit yet, and runs it for nobody: it is run by hand"


def tools(asked: Asked) -> Report:
    """Every operation, by name, with `no_form` for one that has none here: why, and how and
    where it starts instead."""
    infos = sorted(asked.operations(), key=lambda info: info.name)
    kits = _kits(asked) if any(info.name == KITS for info in infos) else {}
    return {"operations": [_line(info, kits.get(info.name)) for info in infos]}


def _kits(asked: Asked) -> Mapping[str, Report]:
    """The kits by their operation. Without them the list has every operation all the same."""
    try:
        return {kit["operation"]: kit for kit in asked.read(KITS)["kits"]}
    except HandlerError as exc:
        asked.warnings.append(Issue.from_error(exc))
        return {}


def _line(info: OperationInfo, kit: Mapping[str, Any] | None) -> Report:
    return {
        "name": info.name,
        "help": info.help,
        "tier": info.safety_tier,
        "asks": bool(info.asks_first),
        "in": info.runs_in,
        "kit": None if kit is None else {"title": kit["title"], "tags": kit["tags"]},
        "no_form": _no_form(info, kit),
    }


def _no_form(info: OperationInfo, kit: Mapping[str, Any] | None) -> Report | None:
    """Why an operation has no form here, `where` it starts (`python`, a `terminal`, the `runs`
    screen, or `alone`, without toft), and the words that start it (`how`; a toft command's come
    after `toft --tenant LEVEL`)."""
    if kit is not None and not kit["ready"]:
        return {"why": NOT_READY, "where": "alone", "how": f"{kit['standalone']} --help"}
    if (why := why_not(info)) is None:
        return None
    group, _, verb = info.name.partition(".")
    if info.name in MADE_AGAIN:
        return {"why": why, "where": "runs", "how": None}
    if info.needs_terminal:
        return {"why": why, "where": "terminal", "how": f"{group} {verb}"}
    return {"why": why, "where": "python", "how": f"s.{group}.{verb}(...)"}


ROUTES = (Route("GET", "tools", tools),)
