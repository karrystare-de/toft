"""Screen 26, Tools: a kit as a zip for another computer, which the browser saves.

toft keeps each for seven days (`toolkit.zip`), and the page has one again by its id. One is made
in a call of its own, which goes on when the page is left: what it downloads is asked for with the
list (`making`), whoever started it, and its own page also follows it as any call it started."""

from __future__ import annotations

from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.commands import once_of
from toft.console.transfers import Going
from toft.dispatch import programs

WHICH = ("kit", "size", "system")


def zips(asked: Asked) -> Report:
    """The zips that toft has, the newest first, and the one that is `making` just now, if any:
    `can_cancel` when it is stopped here (`runs.cancel`), and not where it was started."""
    said = asked.read("toolkit.zips")
    making = said.get("making")
    if making is not None:
        making = {**making, "can_cancel": programs.waiting(making["run_id"])}
    return {"zips": said["zips"], "making": making}


def sizes(asked: Asked) -> Report:
    """How large each zip of a kit gets, and what is downloaded for it. It reads the kit's files
    and asks git, so only a kit's own page asks."""
    return asked.read("toolkit.zip_sizes", from_cli=False, name=asked.path["kit"])


def make(asked: Action) -> Report:
    """Start making one, or find the call that makes the same one for another page. One that is
    there already is its answer at once."""
    once = once_of(asked)
    kit, size, system = (asked.given.get(name) for name in WHICH)
    params = {"name": kit, "size": size, "system": system}
    given = {name: value for name, value in params.items() if value is not None}
    alike = f"toolkit.zip {kit} {size} {system}"
    return {"started": asked.start("toolkit.zip", given, once, alike=alike).id}


def one(asked: Asked) -> Report:
    """Whether it is there and whole, before the browser is sent for it: a page can't see what
    comes of a download."""
    return asked.read("toolkit.zip_open", from_cli=False, zip=asked.path["id"])


def saved(asked: Asked) -> Report:
    """The file itself, for the browser to save."""
    report, path = asked.opened("toolkit.zip_open", zip=asked.path["id"])
    opened = path.open("rb", shared=True)
    return {"file": Going(opened, report["bytes"], report["media"], report["name"], saved=True)}


def delete(asked: Action) -> Report:
    return asked.do("toolkit.zip_delete", from_cli=False, zip=asked.path["id"])


ROUTES = (
    Route("GET", "zips", zips),
    Route("POST", "zips", make, takes=(*WHICH, "once")),
    Route("GET", "kits/{kit}/sizes", sizes, apart=True),
    Route("GET", "zips/{id}", one, apart=True),
    Route("GET", "zips/{id}/file", saved, apart=True, gives=True),
    Route("POST", "zips/{id}/delete", delete),
)
