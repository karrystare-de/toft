"""What a page that lists profiles says of them, and of one: reads that change nothing and
are no run (the console's screen 30 is made from them).

- `vault.overview`: every profile of the level, the archived ones too, with its settings and those
  that its platform needs and it lacks, whether it has a secret, and how its last test went.
- `vault.named_by`: the pipelines, presets and projects that name a profile, and would fail
  without it. Each module says what it keeps itself (`<module>.names_profile`,
  `toft.dispatch.profiles.NamesProfile`), and what of it it can't read: a warning, never "nothing".
- `vault.forms`: what a form asks for a profile on each platform, in the platform's own words
  (`<module>.connector_schema`). `vault.asks` is it for one that is being typed in a terminal.
- `vault.whereabouts`: whether the profile of an artifact is there, or was archived, which nothing
  takes back.
- `vault.check_settings`: whether settings that are typed in a form may be kept, by the rule that
  `vault.add` holds them to, before a page shows them anywhere else (as a command, say).

**None of them asks the OS keyring anything.** Whether a profile has a secret is what its row says;
that the keyring has lost it is known from its last test, which was refused for it. So a page can
be opened, and open itself again every few seconds, with no secret read for it."""

from __future__ import annotations

from collections.abc import Callable, Container, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from toft.contracts import Issue
from toft.core.ages import time_of
from toft.core.params import Params
from toft.core.personal import PERSONAL, level_catalog
from toft.dispatch import (
    Handler,
    HandlerContext,
    Outcome,
    Request,
    Where,
    Whereabouts,
    WhereaboutsParams,
)
from toft.dispatch.needed_runs import NeedsRuns
from toft.dispatch.profiles import NAMES_NOT_TOLD, NAMES_PROFILE
from toft.vault.catalog import Profile, ProfileRow, VaultCatalog
from toft.vault.handlers import NAMED_BY, NameParams, NoParams, VaultHandler, refuse_taken
from toft.vault.profiles import check_settings, lacking, merged

TEST, ADD, EDIT = "vault.test", "vault.add", "vault.edit"
BY_NAME = {"key": "name", "param": "name"}  # how `runs.latest` finds the runs of each profile
LAST_TESTS = {"operations": [TEST], **BY_NAME}
UPGRADE = f"toft --tenant {PERSONAL} vault list"  # brings personal's catalog up to date
LOST = "SECRET_UNAVAILABLE"  # what a call is refused with when the keyring has no entry
Ran = Mapping[str, Any]  # a run, as `runs.latest` tells of it


class SecretState(StrEnum):
    """What is known of a profile's secret without asking for it."""

    SET = "set"
    NOT_SET = "not_set"
    NEEDS_NONE = "needs_none"  # its platform has no secret: a file on this machine
    GONE = "gone"  # the profile has one, and its last test found none in the keyring
    DELETED = "deleted"  # with the profile, when it was archived


@dataclass(frozen=True, kw_only=True)
class LastTest:
    """A profile's newest test: the run, how it ended, and the first code of one that failed."""

    run_id: str
    status: str
    started_at: str
    finished_at: str | None
    code: str | None


@dataclass(frozen=True, kw_only=True)
class ProfileLine:
    """A profile as a page lists it. `changed`: since its last test began. `lacks`: the settings
    that its platform needs and it has not; none of an archived one, nor when no platform of the
    name is installed."""

    id: str
    artifact_id: str | None
    name: str
    platform: str
    environment: str | None
    classification: str
    settings: Mapping[str, Any]
    lacks: list[str]
    connector: Mapping[str, Any]
    secret: SecretState
    created_at: str
    updated_at: str
    archived_at: str | None
    last_test: LastTest | None
    changed: bool


class _PageRead(VaultHandler):
    params_cls = NoParams
    history_keys = ()
    hidden = True
    reads_only = True


class Overview(_PageRead):
    """Tell of each profile what a page that lists them shows, archived ones too. When the history
    can't be read, no profile has a last test, and `tests_known` is false."""

    name = "vault.overview"

    def on_handle(self, request: Request) -> Outcome:
        cat = VaultCatalog.existing(self.tenant)
        if cat is None:  # no profile was ever added, and a read makes no catalog
            return Outcome(report={"profiles": [], "tests_known": True})
        with cat:
            rows = cat.every()
        tests = _last(self.context, TEST)
        # the changes are held against the tests, so with no test none is asked for
        ran = [tests, *(_last(self.context, one) for one in (ADD, EDIT))] if tests else []
        asked = {row.platform for row in rows if row.archived_at is None or not row.has_secret}
        forms = {one["name"]: one["form"] for one in forms_of(self.context, only=asked)}
        lines = [
            _line(row, forms.get(row.platform), *((of or {}).get(row.name.lower()) for of in ran))
            for row in rows
        ]
        report = {"profiles": [asdict(line) for line in lines], "tests_known": tests is not None}
        return Outcome(report=report)


def _line(
    row: ProfileRow,
    form: Mapping[str, Any] | None,
    tested: Ran | None = None,
    added: Ran | None = None,
    edited: Ran | None = None,
) -> ProfileLine:
    """`tested`, `added` and `edited`: the newest run of each that names the profile."""
    # a test before the profile was added was of another, whose name it has; and what an
    # archived one's last test said is of no use: a newer profile may have the name
    if row.archived_at is not None or _came_first(tested, row.created_at, added):
        tested = None
    last = max((run for run in (added, edited) if run), key=lambda run: run["came"], default=None)
    changed = _came_first(tested, row.updated_at, last)
    test = None if tested is None else _as_test(tested)
    if row.archived_at is not None:
        secret = SecretState.DELETED if row.has_secret else SecretState.NOT_SET
    elif not row.has_secret:
        none = form is not None and form["secret"] is None
        secret = SecretState.NEEDS_NONE if none else SecretState.NOT_SET
    else:
        lost = test is not None and test.code == LOST and not changed
        secret = SecretState.GONE if lost else SecretState.SET
    return ProfileLine(
        id=row.id,
        artifact_id=row.artifact_id,
        name=row.name,
        platform=row.platform,
        environment=row.environment,
        classification=row.classification.value,
        settings=row.settings,
        lacks=[] if form is None or row.archived_at else lacking(form, row.settings),
        connector=row.connector,
        secret=secret,
        created_at=row.created_at,
        updated_at=row.updated_at,
        archived_at=row.archived_at,
        last_test=test,
        changed=changed,
    )


def _came_first(test: Ran | None, at: str, change: Ran | None) -> bool:
    """Whether there is a test, and it began before the profile was changed, which was `at`.

    Of the two runs history says which came first, whatever the clock said: it may have stood still,
    or been put back. `change` is the run that changed the profile when that was while it ran. Else
    the change is of no run that names the profile (an import, a restore), or its run is not kept
    any more, and the times say it: in the moment of the test it counts as later, so that the
    profile is tested again."""
    if test is None:
        return False
    if change is not None and _runs_at(change, time_of(at)):
        return test["came"] < change["came"]
    return test["started_at"] < at


def _runs_at(run: Ran, at: str) -> bool:
    return run["finished_at"] is not None and run["started_at"] <= at <= run["finished_at"]


def _as_test(run: Ran) -> LastTest:
    said = {key: run[key] for key in ("run_id", "status", "started_at", "finished_at")}
    return LastTest(**said, code=next(iter(run["codes"]), None))


def _last(context: HandlerContext, operation: str) -> dict[str, Ran] | None:
    """The newest run of the operation for each profile, by its name in lower case; a failed one is
    found by its param, as it kept no report. None when the history can't be read: a page has its
    other facts."""
    found = context.read("runs.latest", check=False, operations=[operation], **BY_NAME)
    if not found.ok:
        return None
    ran = (*found.report["latest"], *found.report["by_param"])
    # the last one stays
    return {one["value"].lower(): one for one in sorted(ran, key=lambda run: run["came"])}


class NeedsRunsOfTests(NeedsRuns):
    """Tell the last test of each profile, which its page shows."""

    name = "vault.needs_runs"
    module = "vault"

    def needed(self) -> list[str]:
        return self.last_runs(**LAST_TESTS)


class NamedBy(_PageRead):
    """Tell what names a profile, and would fail without it: pipelines, presets, projects."""

    name = NAMED_BY
    params_cls = NameParams

    def on_handle(self, request: Request[NameParams]) -> Outcome:
        profile = request.params.name
        named: list[Mapping[str, Any]] = []
        total, warnings = 0, []
        for spec in self.context.dispatcher.modules():
            asks = f"{spec.name}.{NAMES_PROFILE}"
            if asks not in {handler.name for handler in spec.handlers}:
                continue
            said = self.context.read(asks, check=False, profile=profile)
            if said.ok:
                named += said.report["named"]
                total += said.report["total"]
                warnings += said.warnings  # of what it could not read
            else:  # never told as nothing: the profile may be named there
                warnings.append(_not_told(spec.name, said.errors))
        return Outcome(
            report={"name": profile, "named": named, "total": total}, warnings=tuple(warnings)
        )


def _not_told(module: str, errors: Iterable[Issue]) -> Issue:
    why = next(iter(errors))
    return Issue(
        NAMES_NOT_TOLD,
        f"{module} can't say whether something of its own names the profile: {why.message}",
        why.hint,
    )


@dataclass(frozen=True, kw_only=True)
class AsksParams(Params):
    platform: str = field(metadata={"help": "The new profile's platform."})
    name: str | None = field(default=None, metadata={"help": "Its name."})
    settings: Mapping[str, Any] = field(
        default_factory=dict, metadata={"help": "The settings given so far.", "names_only": True}
    )


class Asks(_PageRead):
    """Tell what a terminal still asks for a new profile, by what is typed so far.

    What `vault.add` would refuse of that is refused here too, before anything more is typed."""

    name = "vault.asks"
    params_cls = AsksParams
    recorded = False  # the call that it asks for is the run

    def on_handle(self, request: Request[AsksParams]) -> Outcome:
        p = request.params
        cat = None if p.name is None else VaultCatalog.existing(self.tenant)
        if cat is not None:
            with cat:
                refuse_taken(cat, p.name or "")
        profile = Profile(name=p.name or "new", platform=p.platform, settings=p.settings)
        _, form = self.check_new(profile, secret=None, empty_secret_hint="")
        lacks = lacking(form, p.settings)
        # what is optional is asked of one of which nothing is given yet
        optional = [one["name"] for one in form["settings"] if not (p.settings or one["required"])]
        by = {one["name"]: one for one in (*form["settings"], *form["more"])}
        wanted = [
            {"name": name, "help": _said(by[name]), "required": name in lacks}
            | {"number": by[name]["number"]}
            for name in (*lacks, *optional)
        ]
        secret = form["secret"]
        asks = {"settings": wanted, "secret": None if secret is None else {"help": secret}}
        also = [] if p.settings else [{"name": m["name"], "help": _said(m)} for m in form["more"]]
        return Outcome(report={"asks": asks, "also": {"settings": also}})


def _said(setting: Mapping[str, Any]) -> str:
    """A setting's help, with its example."""
    example = f"E.g. {setting['example']}" if setting["example"] else ""
    return " ".join(part for part in (setting["help"], example) if part)


class Forms(_PageRead):
    """Tell what a form asks for a profile on each platform there is."""

    name = "vault.forms"

    def on_handle(self, request: Request) -> Outcome:
        by = self.config.classification_by_environment
        return Outcome(
            report={
                "platforms": forms_of(self.context),
                "classification_by_environment": {name: level.value for name, level in by.items()},
            }
        )


def forms_of(context: HandlerContext, only: Container[str] | None = None) -> list[dict[str, Any]]:
    """Each platform, or those of `only`: its name, the module that has it, its form and its
    connector's fields."""
    found = [
        {"name": platform, "module": spec.name}
        | {
            key: context.read(f"{spec.name}.connector_schema", platform=platform).report[key]
            for key in ("form", "fields")
        }
        for spec in context.dispatcher.modules()
        for platform in spec.connector_configs
        if only is None or platform in only
    ]
    return sorted(found, key=lambda one: str(one["name"]))


@dataclass(frozen=True, kw_only=True)
class SettingsParams(Params):
    settings: Mapping[str, Any] = field(metadata={"help": "KEY=VALUE; `null` takes one away."})


class CheckSettings(_PageRead):
    """Say whether settings may be kept with a profile: no credential is among them."""

    name = "vault.check_settings"
    params_cls = SettingsParams

    def on_handle(self, request: Request[SettingsParams]) -> Outcome:
        settings = request.params.settings
        check_settings(merged({}, settings))  # one that is taken away has only a name
        return Outcome(report={"settings": dict(settings)})


class WhereIs(_PageRead):
    """Where profiles are: each there, or gone since it was archived.

    Its secret was deleted then, so nothing makes that profile active again."""

    name = "vault.whereabouts"
    params_cls = WhereaboutsParams
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        p: WhereaboutsParams = request.params
        cat = level_catalog(VaultCatalog, self.tenant, UPGRADE, personal=p.personal)
        rows: list[ProfileRow] = []
        if cat is not None:
            with cat:
                rows = cat.all()

        def where(there: Container[str | None]) -> Callable[[str], Whereabouts]:
            return lambda one: Whereabouts(Where.THERE if one in there else Where.GONE)

        ids, names = {row.artifact_id for row in rows}, {row.name for row in rows}
        return Outcome(report=p.told(where(ids), where(names)))


HANDLERS: tuple[type[Handler], ...] = (
    Overview, NamedBy, NeedsRunsOfTests, Forms, Asks, CheckSettings, WhereIs,
)  # fmt: skip
