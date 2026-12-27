"""What a page that lists profiles says of them, and of one: reads that change nothing and
are no run (the console's screen 30 is made from them).

- `vault.overview`: every profile of the level, the archived ones too, with its settings, whether
  it has a secret, and how its last test went.
- `vault.named_by`: the pipelines, presets and projects that name a profile, and would fail
  without it. Each module says what it keeps itself (`<module>.names_profile`,
  `toft.dispatch.profiles.NamesProfile`), and what of it it can't read: a warning, never "nothing".
- `vault.forms`: what a form asks for a profile on each platform, in the platform's own words
  (`<module>.connector_schema`).
- `vault.whereabouts`: whether the profile of an artifact is there, or was archived, which nothing
  takes back.
- `vault.check_settings`: whether settings that are typed in a form may be kept, by the rule that
  `vault.add` holds them to, before a page shows them anywhere else (as a command, say).

**None of them asks the OS keyring anything.** Whether a profile has a secret is what its row says;
that the keyring has lost it is known from its last test, which was refused for it. So a page can
be opened, and open itself again every few seconds, with no secret read for it."""

from __future__ import annotations

from collections.abc import Container, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from toft.contracts import Issue
from toft.core.params import Params
from toft.dispatch import (
    Handler,
    HandlerContext,
    Outcome,
    Request,
    Where,
    Whereabouts,
    WhereaboutsParams,
)
from toft.dispatch.profiles import NAMES_NOT_TOLD, NAMES_PROFILE
from toft.vault.catalog import ProfileRow, VaultCatalog
from toft.vault.handlers import NameParams, NoParams, VaultHandler
from toft.vault.profiles import check_settings, merged

TEST = "vault.test"
LOST = "SECRET_UNAVAILABLE"  # what a call is refused with when the keyring has no entry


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
    """A profile as a page lists it. `changed`: since its last test began."""

    id: str
    artifact_id: str | None
    name: str
    platform: str
    environment: str | None
    classification: str
    settings: Mapping[str, Any]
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
    """Tell of each profile what a page that lists them shows, archived ones too."""

    name = "vault.overview"

    def on_handle(self, request: Request) -> Outcome:
        cat = VaultCatalog.existing(self.tenant)
        if cat is None:  # no profile was ever added, and a read makes no catalog
            return Outcome(report={"profiles": []})
        with cat:
            rows = cat.every()
        tests = _last_tests(self.context)
        without = {row.platform for row in rows if not row.has_secret}
        asked = _forms(self.context, only=without) if without else []
        none_needed = {one["name"] for one in asked if one["form"]["secret"] is None}
        lines = [_line(row, tests.get(row.name.lower()), none_needed) for row in rows]
        return Outcome(report={"profiles": [asdict(line) for line in lines]})


def _line(row: ProfileRow, test: LastTest | None, none_needed: set[str]) -> ProfileLine:
    # a test before the profile was added was of another, whose name it has; and what an
    # archived one's last test said is of no use: a newer profile may have the name
    if row.archived_at is not None or (test and _moment(test.started_at) < _moment(row.created_at)):
        test = None
    changed = test is not None and _moment(test.started_at) < _moment(row.updated_at)
    if row.archived_at is not None:
        secret = SecretState.DELETED if row.has_secret else SecretState.NOT_SET
    elif not row.has_secret:
        none = row.platform in none_needed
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
        connector=row.connector,
        secret=secret,
        created_at=row.created_at,
        updated_at=row.updated_at,
        archived_at=row.archived_at,
        last_test=test,
        changed=changed,
    )


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _last_tests(context: HandlerContext) -> dict[str, LastTest]:
    """The newest test of each profile, by its name in lower case; a failed one is found by its
    param, as it kept no report. A history that can't be read leaves every profile untested here,
    and a page with its other facts."""
    found = context.read("runs.latest", check=False, operations=[TEST], key="name", param="name")
    if not found.ok:
        return {}
    newest: dict[str, LastTest] = {}
    for one in (*found.report["latest"], *found.report["by_param"]):
        test = LastTest(
            run_id=one["run_id"],
            status=one["status"],
            started_at=one["started_at"],
            finished_at=one["finished_at"],
            code=next(iter(one["codes"]), None),
        )
        name = one["value"].lower()
        if name not in newest or _moment(newest[name].started_at) < _moment(test.started_at):
            newest[name] = test
    return newest


class NamedBy(_PageRead):
    """Tell what names a profile, and would fail without it: pipelines, presets, projects."""

    name = "vault.named_by"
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


class Forms(_PageRead):
    """Tell what a form asks for a profile on each platform there is."""

    name = "vault.forms"

    def on_handle(self, request: Request) -> Outcome:
        by = self.config.classification_by_environment
        return Outcome(
            report={
                "platforms": _forms(self.context),
                "classification_by_environment": {name: level.value for name, level in by.items()},
            }
        )


def _forms(context: HandlerContext, only: Container[str] | None = None) -> list[dict[str, Any]]:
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
    """Where the profile of an artifact is: there, or gone since it was archived.

    Its secret was deleted then, so nothing makes that profile active again."""

    name = "vault.whereabouts"
    params_cls = WhereaboutsParams
    recorded = False

    def on_handle(self, request: Request) -> Outcome:
        id_ = request.params.id
        cat = VaultCatalog.existing(self.tenant)
        rows: list[ProfileRow] = []
        if cat is not None:
            with cat:
                rows = cat.every()
        there = any(row.artifact_id == id_ and row.archived_at is None for row in rows)
        at = Whereabouts(Where.THERE if there else Where.GONE)
        return Outcome(report={"id": id_, **at.report()})


HANDLERS: tuple[type[Handler], ...] = (Overview, NamedBy, Forms, CheckSettings, WhereIs)
