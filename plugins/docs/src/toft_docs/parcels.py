"""The docs module's four operations for a parcel (`toft.dispatch.carried`): `docs.needs`,
`docs.out`, `docs.take` and `docs.back`. Each takes documents and library files together; what each
type says for itself is in `parcel_documents` and `parcel_library`."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from functools import cached_property
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Outcome, Request
from toft.dispatch.carried import (
    BackParams,
    Carried,
    Comes,
    NeedsParams,
    OutParams,
    TakeParams,
)
from toft_docs.base import DocsChange, DocsHandler, DocsRead
from toft_docs.library_params import LIBRARY_FILE
from toft_docs.params import DOCUMENT
from toft_docs.parcel_documents import DocumentCarrier
from toft_docs.parcel_library import LibraryCarrier
from toft_docs.parcel_things import About, Carrier
from toft_docs.titles import put_away


class _Parcels(DocsHandler):
    hidden = True

    @cached_property
    def carriers(self) -> Mapping[str, Carrier[Any]]:
        return {
            DOCUMENT: DocumentCarrier(self.documents, self.settings.max_text_bytes),
            LIBRARY_FILE: LibraryCarrier(self.documents),
        }

    def abouts(self, ids: list[str]) -> dict[str, About]:
        """What artifacts has of those that are there, and of docs."""
        found = self.context.read("artifacts.carried", ids=ids).report["artifacts"]
        return {ref: about for ref, about in found.items() if about["type"] in self.carriers}


class Needs(_Parcels, DocsRead):
    """Say what comes into a parcel with documents and library files, and how large each is."""

    name = "docs.needs"
    params_cls = NeedsParams

    def on_handle(self, request: Request[NeedsParams]) -> Outcome:
        p = request.params
        things = [
            asdict(self.carriers[about["type"]].need(ref, about, for_someone=p.for_someone))
            for ref, about in self.abouts(p.ids).items()
        ]
        return Outcome(report={"things": things})


class Out(_Parcels, DocsRead):
    """Give documents and library files as a parcel has them."""

    name = "docs.out"
    params_cls = OutParams

    def on_handle(self, request: Request[OutParams]) -> Outcome:
        p = request.params
        things = [
            self.carriers[about["type"]].out(ref, about, for_someone=p.for_someone)
            for ref, about in self.abouts(p.ids).items()
        ]
        return Outcome(report={"things": len(things)}, value=things)


class Take(_Parcels, DocsChange):
    """Take in the documents and library files of a parcel, each under its own id."""

    name = "docs.take"
    child_only = True
    params_cls = TakeParams
    history_keys = ("taken", "dry_run")

    def change(self, request: Request[TakeParams]) -> Outcome:
        p, said = request.params, []
        for came in request.value or ():
            carrier = self.carriers[came.type]
            name = p.names.get(came.id)
            coming = carrier.read(came, name)
            # whatever type it is of: an id is one thing's alone
            found = self.context.read("artifacts.carried", ids=[came.id]).report["artifacts"]
            here = found.get(came.id)
            comes = carrier.comes(coming, here, name, for_someone=p.for_someone)
            if comes is Comes.NEW:
                carrier.prove_new(coming)
            if not p.dry_run:
                self.take(carrier, coming, comes, name)
            renamed = name is not None and comes not in (Comes.HERE, Comes.OTHER)
            said.append({
                "type": came.type, "id": came.id, "comes": comes.value,
                "name": coming.title if here is None or renamed else here["name"],
                "digest": coming.digest,
            })  # fmt: skip
        taken = sum(one["comes"] in (Comes.NEW, Comes.BACK) for one in said)
        return Outcome(report={"things": said, "taken": taken, "dry_run": p.dry_run})

    @staticmethod
    def take(carrier: Carrier[Any], coming: Any, comes: Comes, name: str | None) -> None:
        if comes is Comes.TAKEN:  # since the caller asked
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "NAME_TAKEN",
                "another one got the name of something in the parcel meanwhile",
                "Take it in again: it says which one, and takes another name for it.",
            )
        if comes is Comes.NEW:
            carrier.take(coming)
        elif comes is Comes.BACK:
            carrier.bring_back(coming.id, None if name is None else coming.title)


class Back(_Parcels, DocsChange):
    """Take back documents and library files that a parcel brought, into the trash.

    Of a parcel that never came whole, what is still as it came goes for good."""

    name = "docs.back"
    child_only = True
    params_cls = BackParams
    history_keys = ("gone",)

    def change(self, request: Request[BackParams]) -> Outcome:
        p = request.params
        found = self.abouts(p.ids)
        for id_ in p.ids:
            about, came = found.get(id_), p.as_came.get(id_)
            of = list(self.carriers.values()) if about is None else [self.carriers[about["type"]]]
            if came is not None and all(self.never_had(one, id_, about, came) for one in of):
                for carrier in of:  # one whose artifact is gone already may have left the rest
                    carrier.delete(id_)
                if about is not None:
                    self.context.dispatch("artifacts.remove_all", ids=[id_])
                    self.documents.left.titles.add(about["name"])
                continue
            for carrier in of:
                if not carrier.has_row(id_):
                    continue
                if carrier.trashed_at(id_) is None:
                    carrier.to_trash(id_)
                elif about is not None and not about["archived"]:  # a process died half way
                    put_away(self.documents, id_, about["name"], trashed=True)
        return Outcome(report={"gone": len(p.ids)})

    @staticmethod
    def never_had(carrier: Carrier[Any], id_: str, about: About | None, came: str) -> bool:
        """Whether nobody ever had it: it is there half, or as it came."""
        if about is None or not carrier.has_row(id_):
            return True
        mine = carrier.mine(id_, about)
        return mine is not None and mine.digest == came


HANDLERS = (Needs, Out, Take, Back)
_HOW = Carried(1, needs=Needs.name, out=Out.name, take=Take.name, back=Back.name)
CARRIED = {DOCUMENT: _HOW, LIBRARY_FILE: _HOW}
