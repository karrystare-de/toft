"""The operations of Use here (`toft.tenants.using`), in the tenant that takes a copy."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import PERSONAL, PREFIX, from_tenant, personal_part
from toft.dispatch import Handler, Outcome, Request
from toft.tenants.using import EARLIER, NEEDED, PIN, USED, Using, original_of

PERSONAL_THING = "personal_thing"  # the `complete` type of what Use here takes
_MOST = 1000  # names a Tab lists


@dataclass(frozen=True, kw_only=True)
class UseHereParams(Params):
    name: str = field(
        metadata={
            "help": "Which of personal's: personal:NAME, or personal: and its id.",
            "positional": True,
            "complete": PERSONAL_THING,
            "unrecorded": True,  # a document's title may say anything
        }
    )
    to: str | None = field(
        default=None,
        metadata={
            "help": "What the copy is called here (default: as in personal).",
            "ask_after": ("USE_NAME_TAKEN",),
            "unrecorded": True,
        },
    )
    type: Literal["document", "query", "pipeline", "preset", "template"] | None = field(
        default=None,
        metadata={
            "help": "Which one, when personal has several things of that name.",
            "ask_after": ("USE_AMBIGUOUS",),
        },
    )
    dry_run: bool = field(
        default=False,
        metadata={
            "help": "Only say what would be copied, under which name, and what it names that is "
            "not here."
        },
    )


class UseHere(Handler):
    """Take a copy of something of personal's into this tenant, to run or to change it here.

    A tenant runs only what is its own: a query, a pipeline, a preset, a document or a document's
    template of personal's is copied first, and the copy says which it was made of. Neither changes
    the other after that. The short way to type it is toft use personal:NAME."""

    name = "tenant.use_here"
    module = "tenant"
    full_help = True
    params_cls = UseHereParams
    safety_tier = "S1"
    history_keys = ("type", "id", "from", "revision", "dry_run", "taken")
    tables = {"names": NEEDED, "pins": PIN, "notes": {"note": str}, "earlier": EARLIER}

    def on_handle(self, request: Request) -> Outcome:
        p, here = request.params, self.context.tenant
        assert here is not None  # the operation needs a tenant
        if request.caller is not None:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "USE_IS_YOURS",
                "only you take a copy of personal's: no module, plugin or job does",
                "Take it yourself: toft --tenant NAME use personal:NAME",
            )
        if here.name == PERSONAL:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "USE_IN_TENANT",
                "this is personal, which has its things already",
                "Run it in the tenant that needs a copy: toft --tenant NAME use personal:NAME",
            )
        using = Using(self.context)
        report = using.run(p.name, p.type, p.to, dry_run=p.dry_run)
        made = () if report["id"] is None else (report["id"],)
        return Outcome(report=report, warnings=tuple(using.warnings), artifacts=made)


@dataclass(frozen=True, kw_only=True)
class PersonalThingsParams(Params):
    typed: str = field(default="", metadata={"help": "Words of the name.", "unrecorded": True})


class PersonalThings(Handler):
    """List personal's names that `toft use` takes, for completion (hidden)."""

    name = "tenant.personal_things"
    module = "tenant"
    params_cls = PersonalThingsParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True
    tables = {"things": {"name": str, "type": str}}

    def on_handle(self, request: Request) -> Outcome:
        here, typed = self.context.tenant, request.params.typed
        assert here is not None  # the operation needs a tenant
        if not from_tenant(here):  # personal has nothing to take from itself
            return Outcome(report={"things": []})
        start = personal_part(typed) or ""  # nothing of it is typed yet, or less than the prefix
        found = [
            {"name": one["name"], "type": one["type"]}
            for type_ in USED
            for one in self.context.read(
                "artifacts.find", type=type_, name=f"{PREFIX}{start}", limit=_MOST
            ).report["artifacts"]
        ]
        return Outcome(report={"things": found})


@dataclass(frozen=True, kw_only=True)
class MadeFromParams(Params):
    id: str = field(metadata={"help": "The artifact's id.", "positional": True})


class MadeFrom(Handler):
    """Say what of personal's an artifact is a copy of, and whether that changed since (hidden)."""

    name = "tenant.made_from"
    module = "tenant"
    params_cls = MadeFromParams
    safety_tier = "S0"
    reads_only = True
    hidden = True

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"original": original_of(self.context, request.params.id)})
