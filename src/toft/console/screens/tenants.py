"""Screen 32, Tenants and settings: every tenant with its dates and how many promote words it has,
made, given another colour, archived and brought back with the tenant commands; and one level's
settings.

The words are asked and changed in their own tenant's session alone, so no other level's session,
answer or page ever holds one: what is said of the tenants together counts them."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import fields

from toft.cli import spell
from toft.console.screens.again import started_by
from toft.console.screens.base import Action, Asked, Report, Route
from toft.core.tenant import TenantRecord, locked_tenant, next_marks
from toft.session import goes_on, operations

# where toft's folders are is not the page's to know
SHOWN = (
    "name", "display_name", "number", "colour", "status", "created_at", "archived_at", "personal",
    "word_count",
)  # fmt: skip
ASKED_FIRST = {"RUNS_GO_ON", "JOBS_WAIT", "SECRETS_STAY"}  # what archiving warns of


def tenants(asked: Asked) -> Report:
    """Every tenant, and the number and colour that the `next` new one gets."""
    listed = asked.read("tenant.list")["tenants"]
    return {
        "tenants": [{key: tenant[key] for key in SHOWN} for tenant in listed],
        "next": _next(listed),
    }


def _next(listed: Sequence[Report]) -> Report | None:
    """None while `TOFT_TENANT` is set: the others are not listed, and none can be made."""
    if locked_tenant():
        return None
    of = [field.name for field in fields(TenantRecord)]
    number, colour = next_marks([TenantRecord(**{name: t[name] for name in of}) for t in listed])
    return {"number": number, "colour": colour.value}


def create(asked: Action) -> Report:
    return _done(asked, asked.do("tenant.create", from_cli=False, **asked.given))


def command(asked: Asked) -> Report:
    """The `toft` command that makes the tenant a form describes, for bash and PowerShell alike;
    without a name yet, a placeholder stands for it."""
    info = next(i for i in operations(asked.modules) if i.name == "tenant.create")
    given = {name: text for name, text in asked.given.items() if text}
    start, hard = started_by()
    line = spell.command(info, given, () if given.get("name") else ("name",), hard=hard)
    return {"command": f"{start} {line}", "folder": start != "toft"}


def still(asked: Asked) -> Report:
    """What archiving the level leaves to go on in it: asked before it is done."""
    return dict(goes_on(asked.read))


def archive(asked: Action) -> Report:
    report = asked.do("tenant.archive", name=asked.path["name"])
    # the page says so before it is done, where the owner can still turn back
    asked.warnings = [w for w in asked.warnings if w.code not in ASKED_FIRST]
    return _done(asked, report)


def unarchive(asked: Action) -> Report:
    return _done(asked, asked.do("tenant.unarchive", name=asked.path["name"]))


def set_colour(asked: Action) -> Report:
    """Give the tenant the colour that was picked; `swapped_with`: the tenant that had it, which has
    this one's now."""
    given = {**asked.given, "name": asked.path["name"]}
    report = asked.do("tenant.set_colour", from_cli=False, **given)
    more = {key: report[key] for key in ("was", "swapped_with", "changed")}
    return {**_done(asked, report), **more}


def _done(asked: Action, report: Report) -> Report:
    """The tenant after a change, whether it `already` was so, and the run in its history that
    did it."""
    shown = {key: report[key] for key in SHOWN if key in report}
    return {**shown, "already": report.get("already", False), "run_id": asked.run_id}


# -- a level's own settings ------------------------------------------------------------------------


def settings(asked: Asked) -> Report:
    """The level's settings; of the word list, its last change too."""
    shown = dict(asked.read("tenant.settings", name=asked.level))
    (change,) = (c for c in shown.pop("changes") if c["setting"] == "promote_words")
    return {**shown, **{key: change[key] for key in ("changed_at", "edit", "undo")}}


def set_words(asked: Action) -> Report:
    """Replace the word list, as long as it is the one the page's was made from."""
    return asked.do("tenant.set_promote_words", from_cli=False, name=asked.level, **asked.given)


ROUTES = (
    Route("GET", "tenants", tenants, of="tenants"),
    Route("POST", "tenants", create, takes=("name", "display_name"), of="tenants"),
    Route("GET", "tenants/command", command, takes=("name", "display_name"), of="tenants"),
    Route("POST", "tenants/{name}/archive", archive, of="tenants"),
    Route("POST", "tenants/{name}/unarchive", unarchive, of="tenants"),
    Route("POST", "tenants/{name}/colour", set_colour, takes=("colour",), of="tenants"),
    Route("GET", "goes-on", still, opens=False),
    Route("GET", "settings", settings),
    Route("POST", "settings/words", set_words, takes=("words", "base")),
)
