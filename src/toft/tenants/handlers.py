"""The tenant commands, and promote (`toft.tenants.promote`), which runs in the tenant it takes
from. The commands are the only operations without a tenant context. They run on a
Dispatcher with no tenant (`needs_tenant = False`) and are refused on a tenant's, so a session
in one tenant cannot see, archive or make another. Only a tenant's own settings can be read and
changed in its session too: the console does it there, so that no other level's session ever
holds a tenant's promote words."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import PERSONAL
from toft.core.tenant import TenantColour, toft_home
from toft.dispatch import Handler, HandlerContext, Outcome, Request, refuse_unless_caller
from toft.tenants import marks, service, settings
from toft.tenants.base import TenantCommand
from toft.tenants.configs import TenantConfig
from toft.tenants.elsewhere import Elsewhere
from toft.tenants.overview import Overview
from toft.tenants.picked import WHAT_QUALIFIES
from toft.tenants.promote import Promote
from toft.tenants.reported import FINDINGS, NOTES, THINGS
from toft.tenants.use_here import MadeFrom, PersonalThings, UseHere
from toft.tenants.week import Week
from toft.tenants.written import KINDS

# what archiving warns of
RUNS_GO_ON = "RUNS_GO_ON"
JOBS_WAIT = "JOBS_WAIT"
SECRETS_STAY = "SECRETS_STAY"

_NAME = {"help": "The tenant's name.", "positional": True, "complete": "tenant"}
IN_USE = "tenant_in_use"  # those that can be archived, or whose settings change: not personal
ARCHIVED = "archived_tenant"


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = field(metadata=_NAME)


@dataclass(frozen=True, kw_only=True)
class InUseParams(NameParams):
    name: str = field(metadata=_NAME | {"offers": IN_USE})


@dataclass(frozen=True, kw_only=True)
class ArchivedParams(NameParams):
    name: str = field(metadata=_NAME | {"offers": ARCHIVED})


@dataclass(frozen=True, kw_only=True)
class CreateParams(Params):
    name: str = field(
        metadata={
            "help": "The new tenant's name: lower-case letters, digits, `_` and `-`.",
            "positional": True,
        }
    )
    display_name: str | None = field(
        default=None,
        metadata={
            "help": "A name to show for it, such as `Acme Corp`: at most "
            f"{service.DISPLAY_NAME_MAX} characters."
        },
    )


@dataclass(frozen=True, kw_only=True)
class SetColourParams(NameParams):
    colour: TenantColour = field(
        metadata={"help": f"One of {', '.join(TenantColour)}.", "positional": True}
    )
    swap_with: str | None = field(
        default=None,
        metadata={
            "help": "The tenant to swap with, when several have the colour. Left out: the active "
            "one with the lowest number.",
            "complete": "tenant",
            "unrecorded": True,  # a tenant's history, which its backup has too, names no other
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only say which tenant it would swap with."}
    )


@dataclass(frozen=True, kw_only=True)
class SetPromoteWordsParams(InUseParams):
    words: list[str] = field(
        metadata={
            "help": "The words, names and codes that give the tenant away, in place of the list "
            'there is: one each, quoted when it has a space ("Acme Retail"); - reads one a line '
            "from stdin, and '[]' clears the list.",
            "positional": True,
            "unrecorded": True,  # run history says how many there were, never one of them
            "piped": True,
        }
    )
    add: bool = field(
        default=False, metadata={"help": "Keep the words there are too, and add these to them."}
    )
    base: int | None = field(
        default=None,
        metadata={
            "help": "The `edit` of the list yours was made from (tenant settings gives it): "
            "refused when the list was changed since. Left out: replaces whatever is there."
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Only say how many words would come and go."}
    )


@dataclass(frozen=True, kw_only=True)
class UndoSettingsParams(InUseParams):
    run_id: str = field(
        metadata={
            "help": "The run that made the last change: its whole id (`undo` in tenant settings, "
            "or in the change's report).",
            "positional": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class PromoteParams(Params):
    items: list[str] = field(
        metadata={
            "help": "What to take with you: document:TITLE, query:NAME, pipeline:NAME, "
            "preset:NAME, project:SCOPE, or an artifact's id.",
            "positional": True,
            "unrecorded": True,  # a title may say anything
        }
    )
    rename: Mapping[str, str] = field(
        default_factory=dict,
        metadata={
            "help": "What a copy is called in personal, by the thing as you named it: "
            "query:orders=orders_by_day.",
            "unrecorded": True,
        },
    )
    replace: Mapping[str, str] = field(
        default_factory=dict,
        metadata={
            "help": "What to put in place of a text, everywhere in the copies: Contoso=shop.",
            "unrecorded": True,
        },
    )
    copies: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "Copies as you edited them, by thing: {name, parts: {PART: its whole text}, "
            "leave_out, seen}. `texts` gives the parts.",
            "unrecorded": True,
        },
    )
    texts: bool = field(
        default=False,
        metadata={
            "help": "Give each copy whole too, as `copies` takes it: its parts with their texts, "
            "credentials covered."
        },
    )
    confirm: bool = field(
        default=False,
        metadata={"help": "Make the copies, once nothing is found. Without it nothing is copied."},
    )


class _TenantHandler(TenantCommand):
    params_cls = NameParams


class Create(_TenantHandler):
    """Create a tenant with its folders; the first one also creates personal, your own level."""

    name = "tenant.create"
    params_cls = CreateParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        return Outcome(report=service.create(toft_home(), p.name, p.display_name))


class ListTenants(_TenantHandler):
    """List the tenants by their numbers, personal first, and mark the current one.

    It warns of each whose folder is gone, as `tenant.show` does."""

    name = "tenant.list"
    params_cls = Params
    safety_tier = "S0"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        tenants = service.list_tenants(toft_home())
        return Outcome(report={"tenants": tenants}, warnings=service.missing(toft_home(), tenants))


class Show(_TenantHandler):
    """Show one tenant: its status, when it was created and archived, and its folder."""

    name = "tenant.show"
    safety_tier = "S0"
    reads_only = True

    def on_handle(self, request: Request) -> Outcome:
        report = service.show(toft_home(), request.params.name)
        return Outcome(report=report, warnings=service.missing(toft_home(), [report]))


class Archive(_TenantHandler):
    """Archive a tenant: sessions opened in it from now on can read but not change it.

    What still runs in it runs to its end: it says how many do. A job that has ended with its
    session closed waits, with what it made, until the tenant is brought back. The secrets of its
    profiles stay in the OS keyring."""

    name = "tenant.archive"
    params_cls = InUseParams
    full_help = True
    safety_tier = "S1"
    history_keys = ("already", "running", "waiting")

    def on_handle(self, request: Request) -> Outcome:
        name = request.params.name
        report = service.set_archived(toft_home(), name, True)
        if report["already"]:
            return Outcome(report=report)
        counts, said = self._goes_on(name)
        return Outcome(report={**report, **counts}, warnings=(*said, _secrets_stay(name)))

    def _goes_on(self, name: str) -> tuple[Mapping[str, int], list[Issue]]:
        """How many runs still go on in `name`, how many jobs wait there, and what to say of
        them. It is archived by now, so what can't be told is a warning, never a failure."""
        config: TenantConfig = self.context.config  # type: ignore[assignment]
        if config.goes_on is None:
            return {}, []
        try:
            counts = config.goes_on(name)
        except HandlerError as exc:
            what = f"what still runs in {name} could not be read ({exc.code}): {exc.message}"
            return {}, [Issue(RUNS_GO_ON, what, exc.hint)]
        said = []
        if running := counts["running"]:
            said.append(_runs_go_on(name, running))
        if waiting := counts["waiting"]:
            said.append(_jobs_wait(name, waiting))
        return counts, said


def _runs_go_on(name: str, count: int) -> Issue:
    return Issue(
        RUNS_GO_ON,
        f"{count} run{' still goes' if count == 1 else 's still go'} on in {name}, to the end",
        f"See {'it' if count == 1 else 'them'}: toft --tenant {name} runs list --status running. "
        "A job that ends after its session has closed waits, with what it made, until you bring "
        f"{name} back.",
    )


def _jobs_wait(name: str, count: int) -> Issue:
    return Issue(
        JOBS_WAIT,
        f"{count} job{' has' if count == 1 else 's have'} ended and "
        f"{'waits' if count == 1 else 'wait'} to be collected: "
        f"{'it stays' if count == 1 else 'they stay'} until you bring {name} back",
        f"To have what {'it' if count == 1 else 'they'} made now: toft tenant unarchive {name}, "
        f"then open a session in it (toft --tenant {name} sessions list does).",
    )


def _secrets_stay(name: str) -> Issue:
    return Issue(
        SECRETS_STAY,
        f"the secrets of {name}'s profiles, if it has any, stay in the OS keyring",
        f"When you are done with them for good: toft tenant unarchive {name}, archive each profile "
        f"(toft --tenant {name} vault archive PROFILE), then archive {name} again.",
    )


class Unarchive(_TenantHandler):
    """Unarchive a tenant, so its sessions can change it again."""

    name = "tenant.unarchive"
    params_cls = ArchivedParams
    safety_tier = "S1"
    history_keys = ("already",)

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report=service.set_archived(toft_home(), request.params.name, False))


class SetColour(_TenantHandler):
    """Change the colour that tells a tenant from the others in the console.

    A colour that another tenant has, an archived one too, is swapped with it, so no two are
    alike as long as there are colours for all. To swap them back, run it with the colour that it
    `was`, and --swap-with the tenant that it was `swapped_with`."""

    name = "tenant.set_colour"
    full_help = True
    params_cls = SetColourParams
    safety_tier = "S1"
    # not `swapped_with`: a tenant's own history names no other tenant
    history_keys = ("colour", "was", "changed", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        report = marks.set_colour(
            toft_home(), p.name, p.colour, swap_with=p.swap_with, dry_run=p.dry_run
        )
        return Outcome(report=report)


class _SettingsHandler(_TenantHandler):
    """An operation on one tenant's settings: on a Dispatcher with no tenant, and in that
    tenant's own session, which reaches no other tenant's."""

    def on_init(self, context: HandlerContext) -> None:
        pass  # which tenant it is for is in the call's params

    def on_handle(self, request: Request) -> Outcome:
        here, name = self.context.tenant, request.params.name
        if here is not None and here.name != name:
            # before the lookup, so not even whether there is such a tenant comes out
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "TENANT_COMMAND_IN_TENANT",
                f"a session in {here.name} reaches the settings of {here.name} alone",
                f"Pass {here.name}, or run it on its own, outside a session: toft "
                f"{self.name.replace('.', ' ', 1).replace('_', '-')} NAME",
            )
        return self.run(request)

    def run(self, request: Request) -> Outcome:
        raise NotImplementedError


class Settings(_SettingsHandler):
    """Show a tenant's settings: the promote word list, which promote looks for in your work."""

    name = "tenant.settings"
    safety_tier = "S0"
    reads_only = True
    history_keys = ("word_count",)

    def run(self, request: Request) -> Outcome:
        return Outcome(report=settings.show(toft_home(), request.params.name))


class SetPromoteWords(_SettingsHandler):
    """Replace a tenant's promote word list: its companies, systems, hosts and codes.

    Promote looks for each in any case and inside longer words. What the list held can be put
    back for an hour (toft tenant undo-settings)."""

    name = "tenant.set_promote_words"
    full_help = True
    params_cls = SetPromoteWordsParams
    safety_tier = "S1"
    history_keys = ("word_count", "added", "removed", "changed", "dry_run")

    def run(self, request: Request) -> Outcome:
        p = request.params
        report, warnings = settings.set_words(
            toft_home(),
            p.name,
            p.words,
            add=p.add,
            base=p.base,
            dry_run=p.dry_run,
            run_id=request.run_id,
            operation=self.name,
        )
        return Outcome(report=report, warnings=warnings)


class UndoSettings(_SettingsHandler):
    """Undo the last change of a tenant's settings, within an hour of it.

    It is refused once a later change came, and can be undone itself."""

    name = "tenant.undo_settings"
    full_help = True
    params_cls = UndoSettingsParams
    safety_tier = "S1"
    history_keys = ("setting", "word_count", "added", "removed", "undone")

    def run(self, request: Request) -> Outcome:
        p = request.params
        undone = p.run_id.strip().upper()
        report = settings.undo(
            toft_home(), p.name, undone, run_id=request.run_id, operation=self.name
        )
        return Outcome(report=report)


class PromoteHere(Handler):
    """Copy what you wrote here to personal, once nothing in it gives this tenant away.

    It looks for the tenant's names and word list, credentials, email and IP addresses, and
    hostnames. By default it only says what it found, and copies nothing. Change the copies until
    it finds nothing (the originals stay as they are), then run it again with confirm."""

    name = "tenant.promote"
    module = "tenant"
    full_help = True
    params_cls = PromoteParams
    safety_tier = "S1"
    changes_tenant = False  # what it changes is in personal, so an archived tenant can be left
    history_keys = ("picked", "found", "open", "copied")
    tables = {"things": THINGS, "findings": FINDINGS, "notes": NOTES}

    def on_handle(self, request: Request) -> Outcome:
        p, here = request.params, self.context.tenant
        assert here is not None  # the operation needs a tenant
        if request.caller is not None:
            raise HandlerError(
                ErrorCategory.PERMISSION,
                "PROMOTE_IS_YOURS",
                "only you promote: no module, plugin or job does",
                "Run it yourself: toft --tenant NAME tenant promote THING",
            )
        if here.name == PERSONAL:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "PROMOTE_FROM_TENANT",
                "this is personal, where promote takes things",
                "Run it in the tenant that has them: toft --tenant NAME tenant promote THING. "
                + WHAT_QUALIFIES.replace("toft artifacts", "toft --tenant NAME artifacts"),
            )
        return Promote(self.context).run(
            p.items,
            rename=p.rename,
            replace=p.replace,
            copies=p.copies,
            texts=p.texts,
            confirm=p.confirm,
        )


class PromoteKinds(Handler):
    """List the kinds of things that promote takes, for a page that shows them (hidden)."""

    name = "tenant.promote_kinds"
    module = "tenant"
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True
    tables = {"kinds": {"type": str, "many": str, "makes": str}}

    def on_handle(self, request: Request) -> Outcome:
        kinds = [{"type": k.type, "many": k.many, "makes": k.makes} for k in KINDS.values()]
        return Outcome(report={"kinds": kinds})


class CopySettings(_SettingsHandler):
    """Give a tenant's settings, number and colour to its backup (a step of toft backup create)."""

    name = "tenant.copy_settings"
    safety_tier = "S0"
    hidden = True
    child_only = True

    def run(self, request: Request) -> Outcome:
        refuse_unless_caller(
            request,
            self.name,
            ("backup",),
            "Back the tenant up: toft backup create. See its settings: toft tenant settings NAME.",
        )
        copy, report = settings.copied(toft_home(), request.params.name)
        return Outcome(value=copy, report=report)


@dataclass(frozen=True, kw_only=True)
class RestoreSettingsParams(NameParams):
    number: int | None = field(default=None, metadata={"help": "The number the backup has."})
    colour: str | None = field(default=None, metadata={"help": "The colour the backup has."})
    dry_run: bool = field(default=False, metadata={"help": "Only say what would change."})


class RestoreSettings(_SettingsHandler):
    """Put back a tenant's settings, number and colour (a step of toft backup restore)."""

    name = "tenant.restore_settings"
    params_cls = RestoreSettingsParams
    safety_tier = "S1"
    hidden = True
    child_only = True
    history_keys = ("word_count", "added", "removed", "changed", "dry_run")

    def run(self, request: Request) -> Outcome:
        refuse_unless_caller(
            request,
            self.name,
            ("backup",),
            "Restore the tenant: toft backup restore NAME. To set its words: toft tenant "
            "set-promote-words NAME WORDS.",
        )
        p = request.params
        report, warnings = settings.put_back(
            toft_home(),
            p.name,
            request.value,
            number=p.number,
            colour=p.colour,
            dry_run=p.dry_run,
            run_id=request.run_id,
            operation=self.name,
        )
        return Outcome(report=report, warnings=warnings)


HANDLERS = (
    Create,
    ListTenants,
    Overview,
    Week,
    Show,
    Archive,
    Unarchive,
    SetColour,
    Settings,
    SetPromoteWords,
    UndoSettings,
    PromoteHere,
    PromoteKinds,
    UseHere,
    PersonalThings,
    MadeFrom,
    Elsewhere,
    CopySettings,
    RestoreSettings,
)
