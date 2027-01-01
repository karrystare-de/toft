"""Screen 29, Artifacts: a level's artifacts by filters, with how many each leaves, saved views, and
one artifact's page with its links, the runs that touched it and what the owner may change. And what
is pinned in the level and what was opened last there, of every screen.

Every change is an operation of the artifacts module, whose report has an `undo` when it can
be taken back (`toft.console.screens.undoing`)."""

from __future__ import annotations

from toft.console.screens import drafts
from toft.console.screens.asleft import WAIT_MS
from toft.console.screens.base import Action, Asked, Report, Route, limit_of, limited
from toft.core.catalog import brief_waits
from toft.core.params import describe as params_of

RUNS = 10  # runs an artifact's page shows
MANY = ("ids", "seen", "dry_run")  # what each change to many takes
FILTERS = (
    *("type", "kind", "without_kind", "tags", "level", "stage", "since", "before", "date"),
    *("name", "exact", "text", "status", "unsorted", "broken"),
)


def found(asked: Asked) -> Report:
    """The first `limit` artifacts by `sort`, and whether there are more. The page asks for more by
    a larger limit, so what it shows is always one answer."""
    limit = limit_of(asked)
    rows = asked.read("artifacts.find", **{**asked.given, "wide": True, "limit": limit + 1})
    return limited("artifacts", rows, limit)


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


# -- one artifact ----------------------------------------------------------------------------------


def artifact(asked: Asked) -> Report:
    """One artifact, its links both ways, the name of the one that superseded it, what is still
    open of it: what the page says before it is moved to a later stage; and where the thing is that
    it stands for, as nobody makes one active that is in the trash."""
    shown = asked.read("artifacts.get", id=asked.path["id"])
    by = shown.get("superseded_by")
    named = asked.read("artifacts.named", ids=[by])["artifacts"][0] if by else None
    links = asked.read("artifacts.related", id=shown["id"])["links"]
    left = asked.read("artifacts.unfinished", id=shown["id"])["unfinished"]
    at = asked.read("artifacts.whereabouts", id=shown["id"])
    return {
        "artifact": shown,
        "superseded_by": named,
        "links": links,
        "unfinished": left,
        "whereabouts": {key: at[key] for key in ("state", "until", "restore")},
    }


def runs(asked: Asked) -> Report:
    listed = asked.read("runs.list", artifact=asked.path["id"], wide=True, all=True, limit=RUNS + 1)
    runs = listed["runs"]
    return {
        "runs": runs[:RUNS],
        "more": len(runs) > RUNS,
        "deleted": listed.get("deleted"),  # there may have been more
    }


def tag(asked: Action) -> Report:
    return asked.do("artifacts.tag", id=asked.path["id"], as_known=True, **asked.given)


def untag(asked: Action) -> Report:
    return asked.do("artifacts.untag", id=asked.path["id"], **asked.given)


def set_description(asked: Action) -> Report:
    return drafts.saved(asked, "artifacts.describe", id=asked.path["id"], **asked.given)


def stage(asked: Action) -> Report:
    return asked.do("artifacts.set_stage", id=asked.path["id"], **asked.given)


def status(asked: Action) -> Report:
    return asked.do("artifacts.set_status", id=asked.path["id"], **asked.given)


def link(asked: Action) -> Report:
    return asked.do("artifacts.link", source=asked.path["id"], **asked.given)


def unlink(asked: Action) -> Report:
    return asked.do("artifacts.unlink", link_id=asked.path["link_id"])


# -- many at once, as the lists tick them ----------------------------------------------------------


def tag_many(asked: Action) -> Report:
    return asked.do("artifacts.tag_many", **asked.given)


def untag_many(asked: Action) -> Report:
    return asked.do("artifacts.untag_many", **asked.given)


def archive_many(asked: Action) -> Report:
    return asked.do("artifacts.archive_many", **asked.given)


# -- saved views -----------------------------------------------------------------------------------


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


# -- pages that are pinned, and Recent -------------------------------------------------------------


def pages(asked: Asked) -> Report:
    return asked.read("artifacts.pages", **asked.given)


def visit(asked: Action) -> Report:
    """It was open for two seconds. Not worth waiting for what another process has locked."""
    with brief_waits(WAIT_MS):
        return asked.do("artifacts.visit", **asked.given)


def move(asked: Action) -> Report:
    return asked.do("artifacts.views", action="move", **asked.given)


def rename(asked: Action) -> Report:
    return asked.do("artifacts.views", action="rename", **asked.given)


def forget(asked: Action) -> Report:
    return asked.do("artifacts.views", action="forget")


ROUTES = (
    Route("GET", "artifacts", found, takes=(*FILTERS, "sort", "limit")),
    Route("GET", "artifacts/counts", counts, takes=(*FILTERS, "trash"), opens=False),
    Route("GET", "artifacts/words", words),
    Route("GET", "artifacts/{id}", artifact),
    Route("GET", "artifacts/{id}/runs", runs),
    Route("POST", "artifacts/{id}/tag", tag, takes=("tags",)),
    Route("POST", "artifacts/{id}/untag", untag, takes=("tags",)),
    Route("POST", "artifacts/{id}/describe", set_description, takes=("text", "was", drafts.DRAFT)),
    Route("POST", "artifacts/{id}/stage", stage, takes=("stage",)),
    Route("POST", "artifacts/{id}/status", status, takes=("status", "superseded_by")),
    Route("POST", "artifacts/{id}/link", link, takes=("type", "target")),
    Route("POST", "links/{link_id}/unlink", unlink),
    Route("POST", "many/tag", tag_many, takes=("tags", *MANY)),
    Route("POST", "many/untag", untag_many, takes=("tags", *MANY)),
    Route("POST", "many/archive", archive_many, takes=MANY),
    Route("GET", "views", saved, takes=("counted", "trash")),
    Route("POST", "views/save", save_view, takes=("name", "filter", "columns", "sort")),
    Route("POST", "views/delete", delete_view, takes=("name",)),
    Route("POST", "views/pin", pin, takes=("name",)),
    Route("POST", "views/unpin", unpin, takes=("name",)),
    Route("GET", "pages", pages, takes=("limit", "text", "by_day")),
    Route("POST", "pages/visit", visit, takes=("page", "title")),
    Route("POST", "pages/pin", pin, takes=("id", "page", "title", "name", "place")),
    Route("POST", "pages/unpin", unpin, takes=("id", "page")),
    Route("POST", "pages/move", move, takes=("id", "page", "place")),
    Route("POST", "pages/rename", rename, takes=("id", "page", "name")),
    Route("POST", "pages/forget", forget),
)
