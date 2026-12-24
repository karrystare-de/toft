"""Screen 8, Initiatives: a level's initiatives and personal's beside them, one's page with all that
belongs to it, and what the owner may change of them.

The page holds every initiative that is not put away and filters them itself, as the tasks' page
does. What a thing belongs to is asked here too, for the page of a task and of any artifact
(`initiatives/of/ID`): one operation says it, so no page has a rule of its own. Making one and
changing its words are the operation's own form (`commands/work.initiative_create/start`)."""

from __future__ import annotations

from toft.console.screens.base import Action, Asked, Report, Route

SHOWN = 500  # initiatives in one answer


def found(asked: Asked) -> Report:
    """Every initiative of the level and of personal, when each moved last and what comes next in
    it; `archived=true`: those put away too."""
    return asked.read("work.initiatives", limit=SHOWN, **asked.given)


def counts(asked: Asked) -> Report:
    """What Global says of a level: how many of each status, never which."""
    return asked.read("work.initiative_counts")


def names(asked: Asked) -> Report:
    """Those that are not put away, by name: what a filter or a new design can offer."""
    return asked.read("work.initiative_names")


def of_thing(asked: Asked) -> Report:
    """The initiatives that a task, an artifact or a run belongs to."""
    return asked.read("work.initiatives_of", things=[asked.path["id"]])["things"][0]


def initiative(asked: Asked) -> Report:
    return asked.read("work.initiative_show", initiative=asked.path["id"])


def set_status(asked: Action) -> Report:
    return asked.do("work.initiative_set_status", initiative=asked.path["id"], **asked.given)


def link(asked: Action) -> Report:
    return asked.do("work.initiative_link", initiative=asked.path["id"], **asked.given)


def unlink(asked: Action) -> Report:
    return asked.do("work.initiative_unlink", initiative=asked.path["id"], **asked.given)


ROUTES = (
    # for each it reads all that belongs to it: a long history, so it waits for nothing else
    Route("GET", "initiatives", found, takes=("archived",), apart=True),
    Route("GET", "initiatives/counts", counts, opens=False),
    Route("GET", "initiatives/names", names),
    Route("GET", "initiatives/of/{id}", of_thing),
    Route("GET", "initiatives/{id}", initiative),
    Route("POST", "initiatives/{id}/status", set_status, takes=("status",)),
    Route("POST", "initiatives/{id}/link", link, takes=("things", "instead")),
    Route("POST", "initiatives/{id}/unlink", unlink, takes=("things",)),
)
