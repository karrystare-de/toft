"""`artifacts.near_names`: for each name that a link of a text has and nothing is called, the
active artifacts whose names are nearest to it (`toft.artifacts.spelling`), each with the link that
leads there. In a tenant they are its own and personal's: a name that only the other level has is
the nearest there is. The names are of the owner's text: no run and no message has them."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.artifacts import fields
from toft.artifacts.base import Report
from toft.artifacts.levels import Found, Levels
from toft.artifacts.linkable import Leads, line
from toft.artifacts.mentions import SHOWN
from toft.artifacts.reads import Read
from toft.artifacts.spelling import Spelled
from toft.core.params import Params
from toft.dispatch import Request

AT_ONCE = 50
MOST = 3  # of one name


@dataclass(frozen=True, kw_only=True)
class NearNamesParams(Params):
    names: list[str] = field(
        metadata={"help": f"The names, at most {AT_ONCE} at once.", "unrecorded": True}
    )
    shown: bool = field(
        default=False, metadata={"help": "Of ![[links]], which show a file: only library files."}
    )
    but: str | None = field(
        default=None, metadata={"help": "The id of the text's own artifact, which is not offered."}
    )


class NearNames(Read):
    """Say which artifacts have the names nearest to those that nothing has (modules only)."""

    name = "artifacts.near_names"
    params_cls = NearNamesParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: NearNamesParams, r: Request) -> Report:
        if len(p.names) > AT_ONCE:
            raise fields.invalid(
                f"`names` holds {len(p.names)} names", f"Pass at most {AT_ONCE} at once."
            )
        named: list[tuple[str, bool]] = []  # the id of each at its level, and whether personal's
        names: list[str] = []
        for at in levels.readable(None):
            assert at.catalog is not None  # it is one that can be read
            for id_, name in at.catalog.active_names(SHOWN if p.shown else None):
                named.append((id_, at.personal))
                names.append(name)
        spelled = Spelled(names)
        # one more: the text's own is taken out
        near = {name: [named[at] for at in spelled.near(name, MOST + 1)] for name in p.names}
        found: dict[tuple[str, bool], Found] = {}
        for at in levels.readable(None):
            ids = {id_ for its in near.values() for id_, personal in its if personal == at.personal}
            assert at.catalog is not None
            for row in at.catalog.with_ids(ids):
                found[row.id, at.personal] = Found(row, personal=at.personal)
        leads = Leads(levels, p.shown)
        links = {one.ref: (one, link) for one, link in leads.links(found.values())}
        said: Report = {}
        for name, its in near.items():
            refs = [found[one].ref for one in its if one in found]
            lines = [line(levels, *links[ref]) for ref in refs if ref in links and ref != p.but]
            said[name] = lines[:MOST]
        return {"near": said}


HANDLERS = (NearNames,)
