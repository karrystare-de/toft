"""Screen 14, Templates: what a new document of each kind starts from in a level, and the page that
edits one.

A change is typed into a draft of `docs.template_save`, which is of the template's name, as every
typed text is (`toft.console.screens.drafts`), and a save takes that along. `after` says which
version it was made from, so of two pages the later one is refused (TEMPLATE_CHANGED). A copy of
personal's is taken as any (`toft.console.screens.use`)."""

from __future__ import annotations

from collections import Counter
from typing import Any

from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.drafts import DRAFT, saved
from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.personal import PERSONAL, own_part

SAVE = "docs.template_save"
DESIGN = "design"
EVERY = 1_000_000  # designs, to count them by their template
# what a list has no use for: a text may have 100,000 bytes, and a level has 19 of them
UNSAID = ("text", "checklist", "diagrams")


def found(asked: Asked) -> Report:
    """Each template of the level, those with the most documents first; and, in a tenant, the ones
    that are personal's own."""
    made = _made(asked)
    rows = asked.read("docs.templates")["templates"]
    lines = [
        {**_brief(one), "documents": made[one["name"]], "draft": _is_typed(asked, one["name"])}
        for one in rows
    ]
    lines.sort(key=lambda one: -one["documents"])
    return {"templates": lines, "personal": _of_personal(asked, rows)}


def _brief(one: Report) -> Report:
    return {key: value for key, value in one.items() if key not in UNSAID}


def _made(asked: Asked) -> Counter[str]:
    """How many documents the level has of each template's kind; of a design's, by the one it was
    made of."""
    own = PERSONAL if asked.level == PERSONAL else "tenant"
    counts = asked.read("artifacts.counts", type="document", level=own, status="active")["counts"]
    made = Counter({one["value"]: one["artifacts"] for one in counts if one["filter"] == "kind"})
    if made.pop(DESIGN, 0):
        designs = asked.read("docs.design_list", level=own, limit=EVERY)["designs"]
        made.update(one["template"] for one in designs)
    return made


def _is_typed(asked: Asked, name: str) -> bool:
    typed = asked.read("artifacts.typed", from_cli=False, save=SAVE, of=_word(name))
    return typed["texts"] is not None


def _word(name: str) -> str:
    """A template's name as an address and a draft have it: `data-pipeline`."""
    return name.replace(" ", "-")


def _of_personal(asked: Asked, ours: list[Report]) -> list[Report]:
    """Personal's own templates, as a tenant reads them; none, with a warning, when they can't be
    read."""
    if asked.level == PERSONAL:
        return []
    try:
        theirs = asked.read("docs.templates", level=PERSONAL)["templates"]
    except HandlerError as exc:  # its catalog is older than this toft, say
        asked.warnings.append(Issue.from_error(exc))
        return []
    here = {one["name"]: one for one in ours}
    return [
        {**_brief(one), "read_only": True, "here": _here(asked, one, here[own_part(one["name"])])}
        for one in theirs
        if one["own"]
    ]


def _here(asked: Asked, theirs: Report, ours: Report) -> Report | None:
    """What the tenant has of its own for that kind, and whether it is a copy of personal's; None
    when it uses the built-in one, and may take a copy."""
    if not ours["own"]:
        return None
    original = asked.read("tenant.made_from", id=ours["id"])["original"]
    return {
        "version": ours["version"],
        "is_copy": original is not None and original["id"] == theirs["id"],
    }


def counts(asked: Asked) -> Report:
    """What Global says of a level: how many templates of its own it has."""
    rows = asked.read("docs.templates")["templates"]
    return {"own": sum(one["own"] for one in rows)}


def shown(asked: Asked) -> Report:
    """One template with its text; of personal's, what the tenant has in its place."""
    one = asked.read("docs.template_show", template=asked.path["id"], **asked.given)
    name = own_part(one["name"])
    if asked.level != PERSONAL and one["level"] == PERSONAL:
        ours = asked.read("docs.template_show", template=name)
        here = _here(asked, one, ours)
        return {**one, "documents": None, "here": here}
    return {**one, "documents": _made(asked)[name], "here": None}


def versions(asked: Asked) -> Report:
    return asked.read("docs.template_versions", template=asked.path["id"])


def save(asked: Action) -> Report:
    given: dict[str, Any] = dict(asked.given)
    return saved(asked, SAVE, from_cli=False, template=asked.path["id"], **given)


def reset(asked: Action) -> Report:
    return asked.do("docs.template_reset", from_cli=False, template=asked.path["id"], **asked.given)


ROUTES = (
    Route("GET", "templates", found),
    Route("GET", "templates/counts", counts, opens=False),
    Route("GET", "templates/{id}", shown, takes=("from_version", "builtin"), exact=True),
    Route("GET", "templates/{id}/versions", versions),
    Route("POST", "templates/{id}/save", save,
          takes=("text", "fields", "starts", "field_help", "drop", "from_version", "after", DRAFT)),
    Route("POST", "templates/{id}/reset", reset, takes=("after",)),
)  # fmt: skip
