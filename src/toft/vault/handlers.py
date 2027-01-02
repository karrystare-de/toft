"""The vault's operations (the design, "Vault and connectors"): profiles per tenant,
their secrets in a `SecretStore`, and the answers the planner and storage rely on.

- `add`, `edit`, `show`, `list`, `archive`, `test` and `copy` are for people. A profile is an
  artifact of type `profile` (`@last`, completion). Connector values are checked by the module
  that owns the platform (`<module>.connector_schema`, child dispatch), never by importing it,
  and `test` child-dispatches that module's `probe`, which runs in a runtime. `export` and
  `import` are in `exports.py`, `doctor` in `doctor.py`. They share `VaultHandler` (the store,
  the checks of a new profile, adding one); those that work on the catalog are
  `ProfileHandler`s.
- `resolve`, `secret` and `secret_env` are child-only: the planner asks `resolve` and `secret`
  for a runtime call's profile (`planner.profile`), storage asks `secret_env` for a project's
  task. Each applies the environment rule, so a profile of another environment fails when the
  call is planned, before any worker starts. A secret is in `secret`'s report and
  `secret_env`'s value only: run history keeps neither, and each secret read is marked
  (`HandlerContext.mark_secret`), so the call's log and its runs are redacted of it.
"""

from __future__ import annotations

import math
from abc import abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Literal, TypeVar, cast

from toft.contracts import Issue
from toft.core.ages import time_of
from toft.core.classification import Classification
from toft.core.config import is_setting
from toft.core.errors import ErrorCategory, HandlerError, add_hint
from toft.core.ids import new_id
from toft.core.params import AskedBy, Params
from toft.core.personal import from_tenant, personal_part
from toft.core.tenant import TenantContext
from toft.dispatch import Handler, HandlerContext, Outcome, Request, platform_owner
from toft.vault import clipboard as clipboards
from toft.vault import profiles
from toft.vault.catalog import Profile, ProfileRow, VaultCatalog
from toft.vault.clipboard import CLEAR_AFTER_S, Clipboard, CopyState, system_clipboard
from toft.vault.configs import VaultConfig
from toft.vault.store import SecretStore, default_store, service_for

MODULE_NAME = "vault"
ARTIFACT_TYPE = "profile"

NAME_ARG = {"help": "The profile's name.", "positional": True, "complete": ARTIFACT_TYPE}
_SECRET_HELP = "Its secret (password, token), kept in the OS keyring, never in a report."
# the profile's environment: the param is `tag` because `--environment` is the CLI's global
# flag, the session's own (the design, "Settled when it was built (Task 17a)")
_TAG_HELP = (
    "The environment it belongs to, e.g. prod: only a session with that environment "
    "(--environment prod) uses it. Without one, every session does."
)
# the refusal a secret in its own field puts right: a form shows it there
_SECRET_CODES = ("SECRET_IN_SETTINGS",)
_CLASS_HELP = "How sensitive its data is: public, internal, confidential or restricted."


# -- params -----------------------------------------------------------------------------------


_ASKS = AskedBy("vault.asks", ("name", "platform", "settings"))  # what a terminal asks for
NAMED_BY = "vault.named_by"  # what would fail without a profile (`toft.vault.overview`)


@dataclass(frozen=True, kw_only=True)
class NameParams(Params):
    name: str = field(metadata=NAME_ARG)


@dataclass(frozen=True, kw_only=True)
class ArchiveParams(NameParams):
    id: str | None = field(
        default=None,
        metadata={
            "help": "Archive it only while it is the profile with this id (`id` of toft vault "
            "show): refused when another one has the name by now."
        },
    )
    dry_run: bool = field(
        default=False,
        metadata={"help": "Only say which profile it would be, and what names it."},
    )


@dataclass(frozen=True, kw_only=True)
class AddParams(Params):
    name: str = field(
        metadata={
            "help": "A new profile's name: letters, digits, '_', '.' or '-'.",
            "positional": True,
        }
    )
    platform: str = field(
        metadata={
            "help": "What it is for: oracle, postgres, sqlite, http, sftp, owa or ews, or a kit "
            "with settings or a secret, such as pdftools. Tab lists them.",
            "complete": "platform",
        }
    )
    settings: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "Settings that are no secret, one text, number or true/false each, e.g. "
            "host=db1 (a project gets them). `toft vault platforms PLATFORM` names those of a "
            "platform; a terminal asks for what it needs.",
            "names_only": True,
            "complete": "setting",
            "asked_by": _ASKS,
        },
    )
    secret: str | None = field(
        default=None,
        metadata={
            "help": _SECRET_HELP,
            "secret": True,
            "ask": True,
            "asked_by": _ASKS,
            "mends": _SECRET_CODES,
        },
    )
    tag: str | None = field(default=None, metadata={"help": _TAG_HELP, "complete": "environment"})
    connector: Mapping[str, Any] = field(
        default_factory=dict,
        metadata={
            "help": "Connector values for the platform's plugin, e.g. retries=2.",
            "names_only": True,
        },
    )
    classification: Classification | None = field(
        default=None,
        metadata={"help": _CLASS_HELP + " Default: by its tag (prod: confidential), or internal."},
    )

    def profile(self) -> Profile:
        return Profile(
            name=self.name,
            platform=self.platform,
            environment=self.tag,
            settings=self.settings,
            connector=self.connector,
            classification=self.classification,
        )


@dataclass(frozen=True, kw_only=True)
class EditParams(Params):
    name: str = field(metadata=NAME_ARG)
    settings: Mapping[str, Any] | None = field(
        default=None,
        metadata={
            "help": "Settings to change, e.g. host=db2; KEY=null removes one.",
            "names_only": True,
        },
    )
    secret: str | None = field(
        default=None,
        metadata={
            "help": "A new secret (- to type it hidden).",
            "secret": True,
            "mends": _SECRET_CODES,
        },
    )
    connector: Mapping[str, Any] | None = field(
        default=None,
        metadata={
            "help": "Connector values to change, e.g. retries=3; KEY=null removes one.",
            "names_only": True,
        },
    )
    tag: str | None = field(
        default=None,
        metadata={
            "help": "A new environment; '' makes it none (every session).",
            "complete": "environment",
        },
    )
    classification: Classification | None = field(default=None, metadata={"help": _CLASS_HELP})


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    tag: str | None = field(
        default=None,
        metadata={"help": "Only the profiles of this environment.", "complete": "environment"},
    )


@dataclass(frozen=True, kw_only=True)
class CopyParams(Params):
    profile: str = field(metadata=NAME_ARG)
    field: Literal["secret"] = field(
        default="secret",
        metadata={"help": "What to copy: its secret, the one thing toft never shows."},
    )


@dataclass(frozen=True, kw_only=True)
class SecretEnvParams(Params):
    names: Mapping[str, str] = field(
        metadata={"help": "Variable prefix -> profile name, e.g. {'API': 'fx-api'}."}
    )


@dataclass(frozen=True, kw_only=True)
class NoParams(Params):
    pass


_P = TypeVar("_P", bound=Profile)


# -- the shared base --------------------------------------------------------------------------


class VaultHandler(Handler):
    """The vault's operations: the secret store, the checks of a new profile and adding one.
    Each implements `on_handle`; `ProfileHandler` opens the catalog for one."""

    module = MODULE_NAME
    params_cls = NameParams
    safety_tier = "S0"
    history_keys = ("name",)

    store: SecretStore

    def on_init(self, context: HandlerContext) -> None:
        given = self.config.secret_store
        self.store = default_store() if given is None else given

    @property
    def config(self) -> VaultConfig:
        return cast(VaultConfig, self.context.config)  # the Dispatcher checked its class

    @property
    def clipboard(self) -> Clipboard:
        given = self.config.clipboard
        return system_clipboard() if given is None else given

    @property
    def tenant(self) -> TenantContext:
        return cast(TenantContext, self.context.tenant)  # every vault operation needs one

    @property
    def service(self) -> str:
        return service_for(self.tenant.name)

    @property
    def environment(self) -> str | None:
        return self.tenant.environment

    def read_secret(self, row: ProfileRow) -> str | None:
        """The store's entry for `row`, or None when there is none. A secret read is marked
        for this call first (`mark_secret`): its log and its runs are redacted of it."""
        value = self.store.get(self.service, row.id)
        if value:
            self.context.mark_secret(value)
        return value

    def check_new(
        self, profile: _P, *, secret: str | None, empty_secret_hint: str, known: bool = True
    ) -> tuple[_P, Mapping[str, Any]]:
        """The checks every new profile passes, from `vault.add` or `vault.import`: its name,
        environment, settings and secret, and its connector values by the plugin that
        provides its platform; and unless `known` is false, that the platform has each setting,
        and that one which it says is a number can be one. Returns `profile` with its environment
        and settings as the vault keeps them, each the text or the number that the platform says
        it is, and what a form asks for on its platform."""
        profiles.check_profile_name(profile.name)
        environment = profiles.check_environment_name(profile.environment)
        settings = profiles.check_settings(profile.settings)
        check_secret(secret, empty_secret_hint)
        names = settings if known else None
        form = self.check_connector(profile.name, profile.platform, profile.connector, names)
        settings = (profiles.checked_by_form if known else profiles.by_form)(form, settings)
        return replace(profile, environment=environment, settings=settings), form

    def check_connector(
        self,
        name: str | None,
        platform: str,
        values: Mapping[str, Any],
        settings: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        """Connector values, and the names of `settings`, tested by the module that owns
        `platform` (its `connector_schema`, which `Dispatcher.register` makes sure it has;
        child dispatch): its INVALID_CONFIG and SETTINGS_INVALID name a close one. An unowned
        platform is PROFILE_PLATFORM_UNOWNED (the old `local`: PLATFORM_REMOVED), said of no
        profile without a `name`. Returns what a form asks for there."""
        op = self._schema_of(name, platform)
        given = {} if settings is None else {"settings": dict(settings)}
        found = self.context.dispatch(op, platform=platform, values=dict(values), **given)
        return cast(Mapping[str, Any], found.report["form"])

    def _schema_of(self, name: str | None, platform: str) -> str:
        owner = platform_owner(self.context.dispatcher.modules(), platform, name)
        return f"{owner.name}.connector_schema"

    def odd_settings(
        self, name: str, platform: str, settings: Mapping[str, Any]
    ) -> tuple[Issue, ...]:
        """What is wrong with the settings of a profile: those that its platform has not, and those
        whose value is of another kind than it says, each with the command that mends all of them.
        `vault.add` took any until 2026-12-29, and kept each as the kind it was typed in."""
        op = self._schema_of(name, platform)
        schema = self.context.read(op, platform=platform).report
        issues: list[Issue] = []
        found = self.context.read(op, check=False, platform=platform, settings=dict(settings))
        if not found.ok:
            error = found.errors[0]
            known = {one["name"] for one in schema.get("settings", ())}
            odd = [key for key in settings if not is_setting(key, known)]
            message = f"{error.message}, so no call can use it as it is"
            fix = f"Take that away, or give what was meant: {profiles.without_settings(name, odd)}."
            issues.append(Issue(error.code, message, f"{fix} {error.hint or ''}".rstrip()))
        if wrong := profiles.of_another_kind(schema["form"], settings):
            named = ", ".join(f"`{key}`" for key in wrong)
            kinds = "; ".join(f"`{key}`: {kind}" for key, kind in wrong.items())
            its = "is" if len(wrong) == 1 else "are"
            issues.append(
                Issue(
                    "SETTINGS_INVALID",
                    f"{named} {its} kept as another kind of value than {platform} takes ({kinds}), "
                    "so a call that uses the profile may fail",
                    f"Give what was meant: {profiles.set_settings(name, list(wrong))}. What is "
                    f"kept now: toft vault show {name}",
                )
            )
        return tuple(issues)

    def secret_of(self, row: ProfileRow) -> str | None:
        """The profile's secret: None when it never had one; SECRET_UNAVAILABLE when its
        store entry is gone."""
        if not row.has_secret:
            return None
        value = self.read_secret(row)
        if value is None:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "SECRET_UNAVAILABLE",
                f"profile {row.name!r} has a secret, but the OS keyring has no entry for it",
                f"Set it again: {profiles.set_secret(row.name)}",
            )
        return value

    def new_row(self, profile: Profile, *, has_secret: bool) -> ProfileRow:
        """A new profile's row, checked by the caller (`check_new`); its classification
        defaults by its environment."""
        now = profiles.timestamp()
        level = profile.classification or profiles.default_classification(
            profile.environment, self.config.classification_by_environment
        )
        return ProfileRow(
            name=profile.name,
            platform=profile.platform,
            environment=profile.environment,
            settings=dict(profile.settings),
            connector=dict(profile.connector),
            classification=level,
            id=new_id(),
            has_secret=has_secret,
            created_at=now,
            updated_at=now,
        )

    def insert(self, cat: VaultCatalog, row: ProfileRow, secret: str | None) -> str:
        """Add a new profile (`vault.add`, `vault.import`): its row, its secret and its
        artifact, all or nothing. Returns the artifact's id."""
        try:
            cat.add(row)
        except HandlerError as exc:  # the name was taken meanwhile, by another process
            if exc.code != "CATALOG_DUPLICATE":
                raise
            held = cat.active(row.name)
            raise exists(row.name, row.name if held is None else held.name) from None
        return self.keep(cat, row, secret)

    def keep(self, cat: VaultCatalog, row: ProfileRow, secret: str | None) -> str:
        """The new profile's secret, its artifact, then the artifact's id on the row; when
        any step fails, what was done is undone (row, secret, artifact), so a failed add
        leaves nothing."""
        stored = False
        artifact_id: str | None = None
        try:
            if secret is not None:
                self.store.set(self.service, row.id, secret)
                stored = True
            artifact_id = self.context.dispatch(
                "artifacts.register",
                type=ARTIFACT_TYPE,
                name=row.name,
                description=f"{row.platform} profile",
                classification=row.classification,
            ).report["id"]
            cat.update(row.id, artifact_id=artifact_id)
        except BaseException as exc:  # Ctrl-C too: no half-made profile stays
            cat.delete(row.id)
            if stored:
                self.forget(row, exc)
            if artifact_id is not None:
                self.unregister(artifact_id, exc)
            raise
        return str(artifact_id)

    def forget(self, row: ProfileRow, exc: BaseException) -> None:
        """Undo a stored secret; when that fails too, the error says where it was left."""
        try:
            self.store.delete(self.service, row.id)
        except HandlerError:
            add_hint(
                exc,
                f"The new secret may be left in the OS keyring under service {self.service}, "
                f"user {row.id}; remove it with your keyring's tool.",
            )

    def unregister(self, artifact_id: str, exc: BaseException) -> None:
        """Undo a registered artifact; when that fails too, the error says which is left."""
        got = self.context.dispatch("artifacts.remove", check=False, id=artifact_id)
        if not got.ok:
            add_hint(
                exc,
                f"Its artifact {artifact_id} may be left; archive it: toft artifacts "
                f"set_status {artifact_id} archived",
            )

    def archive_artifact(self, row: ProfileRow) -> tuple[Issue, ...]:
        """Archive an archived profile's artifact; ARTIFACT_NOT_ARCHIVED when that fails."""
        if row.artifact_id is None:
            return ()
        got = self.context.dispatch(
            "artifacts.set_status", check=False, id=row.artifact_id, status="archived"
        )
        if got.ok:
            return ()
        why = got.errors[0]
        return (
            Issue(
                "ARTIFACT_NOT_ARCHIVED",
                f"profile {row.name} is archived, but its artifact is not: {why.message}",
                f"Archive it: toft artifacts set_status {row.artifact_id} archived",
            ),
        )

    def delete_secret(self, row: ProfileRow) -> tuple[Issue, ...]:
        """Delete an archived profile's keyring entry: nothing reads an archived profile's
        secret again. SECRET_NOT_DELETED when the store refuses: a warning, never a lost
        archive."""
        if not row.has_secret:  # no entry to delete: a store without a keyring is not asked
            return ()
        try:
            self.store.delete(self.service, row.id)
        except HandlerError as exc:
            return (
                Issue(
                    "SECRET_NOT_DELETED",
                    f"profile {row.name} is archived, but its secret is still in the OS "
                    f"keyring: {exc.message}",
                    "Remove it with your keyring's tool (Credential Manager, Keychain Access, "
                    f"secret-tool): service {self.service}, user {row.id}.",
                ),
            )
        return ()


_EMPTY_SECRET_ADD = (
    "Give the secret (--secret - types it hidden), or leave --secret out for a profile without one."
)
_EMPTY_SECRET_EDIT = (
    "Give the new secret (--secret - types it hidden), or leave --secret out to keep the one "
    "it has."
)


def check_secret(secret: str | None, hint: str) -> None:
    if secret == "":
        raise HandlerError(
            ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", "a secret cannot be empty", hint
        )
    if secret is not None and not _is_text(secret):
        # a lone surrogate: Credential Manager keeps it but can never give it back, and
        # keyring re-reads the tenant's entry on every later write, so it would block them all
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SECRET_NOT_TEXT",
            "the secret holds half of a character (a lone surrogate), which is not text",
            "Type or paste the secret again: a broken paste, or bytes that are not UTF-8, can "
            "leave half of a character in it.",
        )


def _is_text(value: str) -> bool:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def refuse_taken(cat: VaultCatalog, name: str) -> None:
    held = cat.active(name)
    if held is not None:
        raise exists(name, held.name)


def exists(name: str, held: str) -> HandlerError:
    """PROFILE_EXISTS for `name`, which the active profile `held` has (in another case, it
    may be: names are compared without case)."""
    if name == held:
        return HandlerError(
            ErrorCategory.CONFLICT,
            "PROFILE_EXISTS",
            f"profile `{name}` already exists",
            f"Change it: toft vault edit {name} --settings KEY=VALUE (see toft vault edit "
            f"--help); or archive it first: toft vault archive {name}",
        )
    return HandlerError(
        ErrorCategory.CONFLICT,
        "PROFILE_EXISTS",
        f"profile `{name}` is taken by `{held}`: profile names are compared without case",
        f"Choose another name, or change the one here: toft vault edit {held} --settings "
        "KEY=VALUE (see toft vault edit --help)",
    )


class ProfileHandler(VaultHandler):
    """A vault operation on the catalog: `run` gets it open, and gives the call's outcome."""

    def on_handle(self, request: Request) -> Outcome:
        with VaultCatalog.for_tenant(self.tenant) as cat:
            return self.run(cat, request.params)

    @abstractmethod
    def run(self, cat: VaultCatalog, p: Any) -> Outcome: ...


# -- for people -------------------------------------------------------------------------------


class Add(ProfileHandler):
    """Add a profile: its platform, settings, connector values and secret."""

    name = "vault.add"
    params_cls = AddParams
    safety_tier = "S1"
    history_keys = ("name", "platform", "environment", "artifact_id")

    def run(self, cat: VaultCatalog, p: AddParams) -> Outcome:
        refuse_taken(cat, p.name)  # first: the rest can't help a taken name
        given = p.profile()
        profile, form = self.check_new(given, secret=p.secret, empty_secret_hint=_EMPTY_SECRET_ADD)
        row = self.new_row(profile, has_secret=p.secret is not None)
        artifact_id = self.insert(cat, row, p.secret)
        report = profiles.summary(profiles.find(cat, p.name))
        notes = []
        if lacks := profiles.lacking(form, profile.settings):
            report["lacks"] = lacks
            notes.append(f"it needs more: {profiles.set_settings(p.name, lacks)}")
        if p.secret is None and form["secret"] is not None:
            set_it = profiles.set_secret(p.name)
            notes.append(f"it has no secret, so give it one with {set_it} if it needs one")
        if p.tag is None and (says := profiles.says_production(p.name, profile.settings)):
            tag_it = f"toft vault edit {p.name} --tag prod"
            notes.append(
                f"its {says} says prod, and it has no tag: with {tag_it} the console asks before "
                "it uses it, its data is confidential, and only a session with --environment prod "
                "uses it"
            )
        if notes:
            report["note"] = "; ".join(notes)
        return Outcome(report=report, artifacts=(artifact_id,))


class Edit(ProfileHandler):
    """Change a profile's settings, connector values, secret, environment or classification."""

    name = "vault.edit"
    asks_first = (
        "What you give replaces what the profile has now. toft keeps no copy of that, nor of "
        "a secret it replaces."
    )
    params_cls = EditParams
    safety_tier = "S1"
    history_keys = ("name", "environment", "artifact_id")

    def run(self, cat: VaultCatalog, p: EditParams) -> Outcome:
        row = profiles.find(cat, p.name)
        changes: dict[str, Any] = {}
        if p.settings is not None:
            changes["settings"] = profiles.check_settings(profiles.merged(row.settings, p.settings))
        if p.connector is not None:
            changes["connector"] = profiles.merged(row.connector, p.connector)
        if p.settings is not None or p.connector is not None:
            # only what is given: one the platform has no more is no reason to refuse another
            given = {k: v for k, v in (p.settings or {}).items() if v is not None}
            values = changes.get("connector", row.connector)
            form = self.check_connector(row.name, row.platform, values, given)
            if p.settings is not None:
                changes["settings"] |= profiles.checked_by_form(form, given)
        if p.tag is not None:
            changes["environment"] = profiles.check_environment_name(p.tag)
        if p.classification is not None:
            changes["classification"] = p.classification
        elif "environment" in changes:  # a new environment never lowers it: lower it on purpose
            by = self.config.classification_by_environment
            changes["classification"] = profiles.raised(
                row.classification, changes["environment"], by
            )
        check_secret(p.secret, _EMPTY_SECRET_EDIT)
        if not changes and p.secret is None:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"nothing to change in profile {row.name!r}",
                f"Pass what to change, e.g. toft vault edit {row.name} --settings host=db2 "
                "(or --connector KEY=VALUE, --secret -, --tag TAG, --classification LEVEL).",
            )
        if p.secret is None:
            cat.update(row.id, **changes, updated_at=profiles.timestamp())
        else:
            changes["has_secret"] = True
            self.replace_secret(cat, row, p.secret, changes)
        now = profiles.find(cat, row.name)
        warnings = self.reclassify(row, now)
        changed = [k for k, v in changes.items() if k != "has_secret" and getattr(row, k) != v]
        if p.secret is not None:
            changed.append("secret")
        report = {**profiles.summary(now), "changed": sorted(changed)}
        artifacts = (now.artifact_id,) if now.artifact_id else ()
        return Outcome(report=report, warnings=warnings, artifacts=artifacts)

    def replace_secret(
        self, cat: VaultCatalog, row: ProfileRow, secret: str, changes: Mapping[str, Any]
    ) -> None:
        """Keep the new secret, then make the row's `changes`. The secret goes first: if the
        store refuses, nothing has changed. If the update fails, the old secret is put back
        (the entry is deleted when there was none), so the profile and its secret agree."""
        old = self.read_secret(row)
        self.store.set(self.service, row.id, secret)
        try:
            cat.update(row.id, **changes, updated_at=profiles.timestamp())
        except BaseException as exc:  # Ctrl-C too
            try:
                if old is None:
                    self.store.delete(self.service, row.id)
                else:
                    self.store.set(self.service, row.id, old)
            except HandlerError:
                add_hint(
                    exc,
                    f"The new secret is in the OS keyring under service {self.service}, user "
                    f"{row.id}, and the profile was not changed; set the secret you want "
                    f"again: {profiles.set_secret(row.name)}",
                )
            raise

    def reclassify(self, old: ProfileRow, new: ProfileRow) -> tuple[Issue, ...]:
        """Keep the profile's artifact at its classification."""
        if new.classification == old.classification or new.artifact_id is None:
            return ()
        got = self.context.dispatch(
            "artifacts.set_classification",
            check=False,
            id=new.artifact_id,
            level=new.classification,
        )
        if got.ok:
            return ()
        why = got.errors[0]
        return (
            Issue(
                "ARTIFACT_NOT_UPDATED",
                f"profile {new.name}'s artifact still has its old classification: {why.message}",
                why.hint or "Fix it: toft artifacts doctor --repair",
            ),
        )


class Show(ProfileHandler):
    """Show a profile, never its secret: only whether it has one."""

    name = "vault.show"
    reads_only = True

    def run(self, cat: VaultCatalog, p: NameParams) -> Outcome:
        # a read touches no artifact: @last never moves on a read (artifacts/reads.py)
        return Outcome(report=profiles.summary(profiles.find(cat, p.name)))


class ListProfiles(VaultHandler):
    """List the profiles: platform, environment, classification, and whether each has a secret."""

    name = "vault.list"
    params_cls = ListParams
    history_keys = ()
    reads_only = True
    tables = {
        "profiles": {
            "name": str,
            "platform": str,
            "environment": str,
            "classification": str,
            "has_secret": bool,
            "updated_at": str,
        }
    }

    def on_handle(self, request: Request[ListParams]) -> Outcome:
        environment = profiles.check_environment_name(request.params.tag)
        cat = VaultCatalog.existing(self.tenant)
        if cat is None:  # no profile was ever added, and a read makes no catalog
            return Outcome(report={"profiles": []}, metrics={"profiles": 0})
        with cat:
            found = cat.all(environment)
        rows = [
            {
                "name": r.name,
                "platform": r.platform,
                "environment": r.environment,
                "classification": r.classification,
                "has_secret": r.has_secret,
                "updated_at": r.updated_at,
            }
            for r in found
        ]
        return Outcome(report={"profiles": rows}, metrics={"profiles": len(rows)})


class Archive(ProfileHandler):
    """Archive a profile: no call can use it, and its secret is deleted from the OS keyring.

    Its name is free again."""

    name = "vault.archive"
    params_cls = ArchiveParams
    asks_first = (
        "No call can use the profile any more, and its secret is deleted from the OS keyring."
    )
    deletes_for_good = ()
    safety_tier = "S1"
    history_keys = ("name", "dry_run")

    def run(self, cat: VaultCatalog, p: ArchiveParams) -> Outcome:
        row = profiles.find(cat, p.name)
        if p.id is not None and p.id != row.id:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "PROFILE_CHANGED",
                f"the profile {row.name!r} is another one than you saw: that one was archived, and "
                "this one was added under its name since",
                f"See what it is, then archive that: toft vault show {row.name} (in the "
                "console, reload the page).",
            )
        if p.dry_run:
            named = self.context.dispatch(NAMED_BY, name=row.name)
            report = {"dry_run": True, "id": row.id, **profiles.summary(row)}
            report["used_by"] = named.report["named"]
            return Outcome(report=report, warnings=tuple(named.warnings))
        when = profiles.timestamp()
        at = time_of(when)
        cat.update(row.id, archived_at=at, updated_at=when)
        warnings = (*self.archive_artifact(row), *self.delete_secret(row))
        report = {"dry_run": False, "name": row.name, "id": row.id, "archived_at": at}
        return Outcome(report=report, warnings=warnings)


class Test(ProfileHandler):
    """Test a profile: the plugin that provides its platform connects with it, in a runtime."""

    name = "vault.test"
    history_keys = ("name", "platform", "ok")

    def run(self, cat: VaultCatalog, p: NameParams) -> Outcome:
        row = profiles.find(cat, p.name)
        # a runtime call like any other: planning it resolves the profile, applies the
        # environment rule and puts the secret in the ticket; a failure is the probe's own
        probe = self.probe_of(row)
        got = self.context.dispatch(probe, profile=row.name).report
        if not isinstance(got.get("ok"), bool):  # never assumed: the probe says
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "PROBE_REPORT_INVALID",
                f"{probe} reported no yes/no `ok` for profile {row.name!r}",
                "A plugin's probe reports `ok`, true or false (plugins/README.md): report this "
                "to the plugin's authors.",
            )
        report = {"name": row.name, "platform": row.platform, "ok": got["ok"]}
        return Outcome(report={**report, **{k: v for k, v in got.items() if k not in report}})

    def probe_of(self, row: ProfileRow) -> str:
        """`<module>.probe` of the module that owns the profile's platform; PROBE_MISSING when
        it has none."""
        owner = platform_owner(self.context.dispatcher.modules(), row.platform, row.name)
        probe = f"{owner.name}.probe"
        if probe in {h.name for h in owner.handlers}:
            return probe
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "PROBE_MISSING",
            f"platform {row.platform!r} comes from {owner.name}, which has no probe operation",
            f"The {owner.name} plugin does not support `vault test` yet: try profile {row.name} "
            "in a call instead.",
        )


class CopySecret(ProfileHandler):
    """Put a profile's secret on the clipboard for 30 seconds, and show it nowhere."""

    name = "vault.copy"
    params_cls = CopyParams
    safety_tier = "S1"
    history_keys = ("profile", "field")

    def run(self, cat: VaultCatalog, p: CopyParams) -> Outcome:
        row = profiles.find(cat, p.profile)
        if not row.has_secret:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "NO_SECRET",
                f"profile {row.name!r} has no secret to copy",
                f"Give it one: {profiles.set_secret(row.name)}",
            )
        copy = clipboards.copy(
            self.clipboard,
            lambda: cast(str, self.secret_of(row)),
            tenant=self.tenant.name,
            profile=row.name,
            field=p.field,
        )
        report = {
            "profile": row.name,
            "field": p.field,
            "copy": copy.id,
            "clears_in_s": CLEAR_AFTER_S,
            "note": f"it is on the clipboard for {CLEAR_AFTER_S} seconds, and shown nowhere: "
            "paste it now. toft then takes it off, unless you copy something else first",
        }
        warnings = (_ends_with_main(),) if copy.held.ends_with_main else ()
        return Outcome(report=report, warnings=warnings)


def _ends_with_main() -> Issue:
    return Issue(
        "COPY_ENDS_WITH_MAIN",
        "what takes the secret off the clipboard ends if the terminal that toft runs in does: that "
        "is in a Windows job object (a launcher's, an IDE's) that lets no process break away",
        f"Keep that terminal open for the next {CLEAR_AFTER_S} seconds. If it closes sooner, copy "
        "something else: nothing takes the secret off then.",
    )


class Copied(VaultHandler):
    """Tell what became of the last secret copied at this level: on the clipboard, or not."""

    name = "vault.copied"
    params_cls = NoParams
    history_keys = ()
    hidden = True
    reads_only = True

    def on_handle(self, request: Request[NoParams]) -> Outcome:
        copy = clipboards.latest(self.clipboard)
        report: dict[str, Any] = {"copy": None, "profile": None, "field": None, "state": None}
        left = 0
        if copy is not None and copy.tenant == self.tenant.name:
            state = CopyState(copy.held.state())
            report = {"copy": copy.id, "profile": copy.profile, "field": copy.field, "state": state}
            left = math.ceil(copy.held.left_s()) if state is CopyState.ON else 0
        return Outcome(report={**report, "left_s": left})


@dataclass(frozen=True, kw_only=True)
class PlatformsParams(Params):
    platform: str | None = field(
        default=None,
        metadata={
            "help": "One platform: each of its settings, and what it is.",
            "positional": True,
            "complete": "platform",
        },
    )
    brief: bool = field(
        default=False,
        metadata={"help": "Only each one's name and the module that has it, as completion does."},
    )


class Platforms(VaultHandler):
    """Tell which platforms a profile may be on, and the settings that each takes."""

    name = "vault.platforms"
    params_cls = PlatformsParams
    history_keys = ()
    reads_only = True
    recorded = False  # completion's too: a Tab press is no run

    def on_handle(self, request: Request[PlatformsParams]) -> Outcome:
        p = request.params
        if p.platform is not None:
            form = self.check_connector(None, p.platform, {})
            rows = [
                {"name": one["name"], "needed": one["required"], "example": one["example"]}
                | {"help": one["help"]}
                for one in (*form["settings"], *form["more"])
            ]
            return Outcome(
                report={"platform": p.platform, "secret": form["secret"], "settings": rows}
            )
        found: list[dict[str, Any]] = [
            {"name": platform, "module": spec.name}
            for spec in self.context.dispatcher.modules()
            for platform in spec.connector_configs
        ]
        found.sort(key=lambda one: str(one["name"]))
        if not p.brief:
            for one in found:
                one |= self.names_of(one["name"])
        return Outcome(report={"platforms": found})

    def names_of(self, platform: str) -> dict[str, Any]:
        form = self.check_connector(None, platform, {})
        needs = [one["name"] for one in form["settings"] if one["required"]]
        takes = [one["name"] for one in (*form["settings"], *form["more"])]
        return {
            "needs": ", ".join(needs),
            "takes_too": ", ".join(name for name in takes if name not in needs),
            "secret": form["secret"],
        }


# -- answers for the planner and storage ------------------------------------------------------


class _Answer(ProfileHandler):
    """What the planner and storage ask: child-only, hidden, read-only. A tenant is answered
    with its own profiles only."""

    hidden = True
    child_only = True

    def usable(self, cat: VaultCatalog, name: str) -> ProfileRow:
        """The profile `name`, for this session's environment. One named as personal's is
        PERSONAL_NOT_COPIED in a tenant, by the name alone, whether or not personal has it."""
        if personal_part(name) is not None and from_tenant(self.tenant):
            raise profiles.not_copied(name)
        return profiles.check_environment(profiles.find(cat, name), self.environment)


class Resolve(_Answer):
    """Resolve a profile for a call: platform, settings, connector values, classification,
    and whether it has a secret (never the secret), so a plan refuses one without."""

    name = "vault.resolve"
    reads_only = True
    history_keys = ()  # the ticket: no answer keeps any of its report

    def run(self, cat: VaultCatalog, p: NameParams) -> Outcome:
        row = self.usable(cat, p.name)
        report = {
            "platform": row.platform,
            "settings": row.settings,
            "connector": row.connector,
            "classification": row.classification,
            "environment": row.environment,
            "has_secret": row.has_secret,
        }
        return Outcome(report=report)


class Secret(_Answer):
    """Give a profile's secret to the planner (None for a profile without one)."""

    name = "vault.secret"
    history_keys = ()  # the report is the secret: run history never keeps it

    def run(self, cat: VaultCatalog, p: NameParams) -> Outcome:
        return Outcome(report={"secret": self.secret_of(self.usable(cat, p.name))})


class SecretEnv(_Answer):
    """Give a project's task the variables of its approved profiles (names in the report)."""

    name = "vault.secret_env"
    params_cls = SecretEnvParams
    history_keys = ()

    def run(self, cat: VaultCatalog, p: SecretEnvParams) -> Outcome:
        env: dict[str, str] = {}
        given_by: dict[str, tuple[str, str]] = {}  # variable -> (prefix, profile)
        for prefix, name in sorted(p.names.items()):
            row = self.usable(cat, name)
            for var, value in profiles.secret_env(prefix, row, self.secret_of(row)).items():
                if var in given_by:  # API + x_host and API_X + host: never overwrite one
                    raise profiles.env_clash(var, given_by[var], (prefix, name))
                env[var], given_by[var] = value, (prefix, name)
        # the value holds the secrets: the Dispatcher never records a value
        return Outcome(report={"names": sorted(env)}, value=env)


HANDLERS: tuple[type[Handler], ...] = (
    Add,
    Edit,
    Show,
    ListProfiles,
    Archive,
    Test,
    CopySecret,
    Copied,
    Platforms,
    Resolve,
    Secret,
    SecretEnv,
)
