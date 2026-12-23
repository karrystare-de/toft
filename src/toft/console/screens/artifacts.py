"""Screen 29, Artifacts: a level's artifacts by filters, with how many each leaves, saved views, and
one artifact's page with its links, the runs that touched it and what the owner may change;
and what Ctrl+K and screen 4, Search and commands, find of them.

Every change is an operation of the artifacts module, whose report has an `undo` when it can
be taken back."""

from __future__ import annotations

from toft.console.screens.base import Action, Asked, Report, Route
from toft.core.errors import HandlerError
from toft.core.params import describe as params_of

RUNS = 10  # runs an artifact's page shows
MOST = 1000  # artifacts in one answer
COUNTED = 100  # matches `matches` counts to
SHARED = ("type", "kind", "tags", "level", "stage", "since", "before", "date")
FILTERS = (*SHARED, "name", "exact", "text", "status", "unsorted", "broken")


def found(asked: Asked) -> Report:
    """The first `limit` artifacts by `sort`, and whether there are more. The page asks for more by
    a larger limit, so what it shows is always one answer."""
    limit = _limit(asked)
    rows = asked.read("artifacts.find", **{**asked.given, "wide": True, "limit": limit + 1})
    return {"artifacts": rows["artifacts"][:limit], "more": len(rows["artifacts"]) > limit}


def _limit(asked: Asked) -> int:
    given = str(asked.given.get("limit", ""))
    return min(int(given), MOST) if given.isascii() and given.isdecimal() and int(given) else 50


def counts(asked: Asked) -> Report:
    return asked.read("artifacts.counts", **asked.given)


def words(asked: Asked) -> Report:
    """What the page's menus list: the types there are, the stages in their order, and how one
    artifact may link to another."""
    return {
        "types": asked.read("artifacts.types")["types"],
        "stages": _choices(asked, "artifacts.set_stage", "stage"),
        "links": _choices(asked, "artifacts.link", "type"),
    }


def _choices(asked: Asked, operation: str, name: str) -> list[str]:
    params_cls = next(info.params_cls for info in asked.operations() if info.name == operation)
    return [str(c) for f in params_of(params_cls) if f.name == name for c in f.choices or ()]


def search(asked: Asked) -> Report:
    """The best matches, each with where they matched (`**` around it)."""
    limit = _limit(asked)
    rows = asked.read("artifacts.search", **{**asked.given, "wide": True, "limit": limit + 1})
    return {"artifacts": rows["artifacts"][:limit], "more": len(rows["artifacts"]) > limit}


def matches(asked: Asked) -> Report:
    """How many match, counted to `COUNTED`: what Global shows of a level, never which."""
    rows = asked.read("artifacts.search", **asked.given, limit=COUNTED + 1)["artifacts"]
    return {"artifacts": min(len(rows), COUNTED), "more": len(rows) > COUNTED}


# -- one artifact ----------------------------------------------------------------------------------


def artifact(asked: Asked) -> Report:
    """One artifact, its links both ways, and the name of the one that superseded it."""
    shown = asked.read("artifacts.get", id=asked.path["id"])
    by = shown.get("superseded_by")
    named = asked.read("artifacts.named", ids=[by])["artifacts"][0] if by else None
    links = asked.read("artifacts.related", id=shown["id"])["links"]
    return {"artifact": shown, "superseded_by": named, "links": links}


def runs(asked: Asked) -> Report:
    listed = asked.read("runs.list", artifact=asked.path["id"], wide=True, all=True, limit=RUNS + 1)
    return {"runs": listed["runs"][:RUNS], "more": len(listed["runs"]) > RUNS}


def visit(asked: Action) -> Report:
    return asked.do("artifacts.visit", id=asked.path["id"])


def tag(asked: Action) -> Report:
    return asked.do("artifacts.tag", id=asked.path["id"], **asked.given)


def untag(asked: Action) -> Report:
    return asked.do("artifacts.untag", id=asked.path["id"], **asked.given)


def set_description(asked: Action) -> Report:
    return asked.do("artifacts.describe", id=asked.path["id"], **asked.given)


def stage(asked: Action) -> Report:
    return asked.do("artifacts.set_stage", id=asked.path["id"], **asked.given)


def status(asked: Action) -> Report:
    return asked.do("artifacts.set_status", id=asked.path["id"], **asked.given)


def link(asked: Action) -> Report:
    return asked.do("artifacts.link", source=asked.path["id"], **asked.given)


def unlink(asked: Action) -> Report:
    return asked.do("artifacts.unlink", link_id=asked.path["link_id"])


def undo(asked: Action) -> Report:
    """Take back a change of any module that can (`work.undo`): the run says whose it was."""
    run_id = asked.path["run_id"]
    try:
        made_by = str(asked.read("runs.show", run_id=run_id)["operation"])
    except HandlerError:  # no run of this level: `artifacts.undo` says so of the change
        made_by = "artifacts"
    own = f"{made_by.partition('.')[0]}.undo"
    known = any(info.name == own for info in asked.operations())
    return asked.do(own if known else "artifacts.undo", run_id=run_id)


# -- saved views, pins and recent artifacts --------------------------------------------------------


def saved(asked: Asked) -> Report:
    return asked.read("artifacts.saved", **asked.given)


def save_view(asked: Action) -> Report:
    return asked.do("artifacts.views", action="save", **asked.given)


def delete_view(asked: Action) -> Report:
    return asked.do("artifacts.views", action="delete", **asked.given)


def pin(asked: Action) -> Report:
    return asked.do("artifacts.views", action="pin", **asked.given)


def unpin(asked: Action) -> Report:
    return asked.do("artifacts.views", action="unpin", **asked.given)


ROUTES = (
    Route("GET", "artifacts", found, takes=(*FILTERS, "sort", "limit")),
    Route("GET", "artifacts/counts", counts, takes=FILTERS, opens=False),
    Route("GET", "artifacts/words", words),
    Route("GET", "artifacts/{id}", artifact),
    Route("GET", "artifacts/{id}/runs", runs),
    Route("POST", "artifacts/{id}/visit", visit),
    Route("POST", "artifacts/{id}/tag", tag, takes=("tags",)),
    Route("POST", "artifacts/{id}/untag", untag, takes=("tags",)),
    Route("POST", "artifacts/{id}/describe", set_description, takes=("text",)),
    Route("POST", "artifacts/{id}/stage", stage, takes=("stage",)),
    Route("POST", "artifacts/{id}/status", status, takes=("status", "superseded_by")),
    Route("POST", "artifacts/{id}/link", link, takes=("type", "target")),
    Route("POST", "links/{link_id}/unlink", unlink),
    Route("POST", "changes/{run_id}/undo", undo),
    Route("GET", "search", search, takes=(*SHARED, "text", "part", "limit")),
    Route("GET", "search/matches", matches, takes=(*SHARED, "text", "part"), opens=False),
    Route("GET", "views", saved, takes=("counted",)),
    Route("POST", "views/save", save_view, takes=("name", "filter", "columns", "sort")),
    Route("POST", "views/delete", delete_view, takes=("name",)),
    Route("POST", "views/pin", pin, takes=("name", "id")),
    Route("POST", "views/unpin", unpin, takes=("name", "id")),
)
