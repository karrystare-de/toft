"""`vault.restore_secrets`: the secrets of a restored level, back under their profiles' ids.

`vault.import` would make new profiles, with new ids. A restore puts the vault's catalog back
as it was, ids and all, so only the secrets are missing: the backup module gives the export it
kept (`vault.export`'s bytes, as the call's value: no run keeps them) and its passphrase, and
each entry's secret goes to the store under the entry's own id, when an active profile has it.
An entry with no such profile is named and written nowhere. One secret the store refuses
stops none of the others. `dry_run` opens the export and tries the store, before a restore
changes anything.

The OS keyring is one for every `TOFT_HOME`, and a level's catalog may be damaged, so the store
can hold a secret that is newer than the backup's and that nobody has a copy of. Such a one is
**never written over**: the call's value also has the export of the level as it was before the
restore, and a secret that is neither in it nor the backup's own stays, and is named (`kept`).
Another one that is in it is written over, and named too (`replaced`): that export is its copy.
`profile` writes that one profile's whatever the store has: a person asked for it.

`vault.secrets_here` is for a restore that leaves the secrets out: it says which profiles have
theirs in the store on this computer, writes nothing there and gives no value away. A keyring has
no other way to say that an entry is there than to give it, so each one read is marked, as every
secret is that toft reads. `vault.note_secrets` asks the same of the level after that restore, and
has its catalog say of each profile without one that it has none: the vault's list and page, and a
call that needs it, go by that, and would take such a login for one that works."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.level_copy import UNREADABLE
from toft.core.params import Params
from toft.dispatch import Outcome, Request, refuse_unless_caller
from toft.vault import portable, profiles
from toft.vault.catalog import ProfileRow, VaultCatalog
from toft.vault.handlers import NoParams, VaultHandler


@dataclass(frozen=True, kw_only=True)
class RestoreSecretsParams(Params):
    passphrase: str = field(metadata={"help": "The export's passphrase.", "secret": True})
    profile: str | None = field(
        default=None,
        metadata={"help": "Only this profile's, in place of whatever the store has for it."},
    )
    dry_run: bool = field(
        default=False,
        metadata={
            "help": "Only open the export, and see that the store works. For one profile, or "
            "beside the export of the level as it was: say what the call would do, too."
        },
    )


class StoreHandler(VaultHandler):
    """What reads the store for the backup module."""

    def there(self, profile_id: str) -> str | None:
        """What the store has for a profile."""
        secret = self.store.get(self.service, profile_id)
        if secret:
            self.context.mark_secret(secret)
        return secret


class RestoreSecrets(StoreHandler):
    """Put each secret of an export back under its profile's id (a step of toft backup restore)."""

    name = "vault.restore_secrets"
    params_cls = RestoreSecretsParams
    safety_tier = "S1"
    level_may_be_gone = True
    hidden = True
    child_only = True
    history_keys = ("profiles", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        refuse_unless_caller(
            request,
            self.name,
            ("backup",),
            "Restore the level: toft backup restore NAME. To add an export's profiles as new "
            "ones: toft vault import --path FILE.",
        )
        p: RestoreSecretsParams = request.params
        export, before = request.value if isinstance(request.value, tuple) else (request.value, b"")
        if not (isinstance(export, bytes) and isinstance(before, bytes)):
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "INVALID_PARAMS",
                "the call's value is not an export's bytes",
                "This is a bug in toft: a restore gives the export it kept as the call's value, "
                "alone or with the export of the level as it was.",
            )
        entries = self.entries(export, p.passphrase)
        if p.dry_run:
            self.refuse_unusable(entries)
        if p.profile is not None:
            return self.take(entries, p.profile, p.dry_run)
        if p.dry_run and not isinstance(request.value, tuple):
            return Outcome(
                report={
                    "dry_run": True,
                    "profiles": len(entries),
                    "with_secret": [e.name for e in entries if e.secret is not None],
                    "needs_secret": [e.name for e in entries if e.needs_secret],
                    **self.would_differ(entries),
                }
            )
        known = self.entries(before, p.passphrase) if before else ()
        was = {e.id: e.secret for e in known if e.id is not None}
        return self.restore(entries, was, p.dry_run)

    def entries(self, export: bytes, passphrase: str) -> tuple[portable.Entry, ...]:
        found = portable.read(export, passphrase).entries
        for entry in found:
            if entry.secret:
                self.context.mark_secret(entry.secret)
        return found

    def would_differ(self, entries: tuple[portable.Entry, ...]) -> dict[str, list[str]]:
        """The profiles whose secret in the store is another than the backup's, as far as can be
        told before the restore: those it would write over (`replaced`), and those it would keep
        (`kept`), as the level as it is now has no profile for them."""
        try:
            with VaultCatalog.for_tenant(self.tenant) as cat:
                ours = {row.id for row in cat.all() if row.has_secret}
        except HandlerError as exc:
            if exc.code not in UNREADABLE:
                raise
            ours = set()
        wanted = [e for e in entries if e.secret is not None and e.id]
        other = [e for e in wanted if self.there(e.id or "") not in (None, e.secret)]
        return {
            "replaced": [e.name for e in other if e.id in ours],
            "kept": [e.name for e in other if e.id not in ours],
        }

    def take(self, entries: tuple[portable.Entry, ...], name: str, dry_run: bool) -> Outcome:
        """One profile's secret, in place of whatever the store has for it (`replaced`, when that
        is another one)."""
        with_secret = {e.name: e for e in entries if e.secret is not None}
        entry = with_secret.get(name)
        if entry is None or entry.secret is None:
            near = did_you_mean(name, list(with_secret))
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "SECRET_NOT_IN_BACKUP",
                "the backup has no secret of a profile with that name",
                f"{near} It has one of: {', '.join(sorted(with_secret)) or 'none'}.".lstrip(),
            )
        with VaultCatalog.for_tenant(self.tenant) as cat:
            row = next((r for r in cat.all() if r.id == entry.id), None)
            if row is None:
                raise HandlerError(
                    ErrorCategory.NOT_FOUND,
                    "PROFILE_NOT_FOUND",
                    "the level has no longer the profile that the backup's secret belongs to",
                    "Add it again with toft vault add, or restore the backup first.",
                )
            replaced = [row.name] if self.there(row.id) not in (None, entry.secret) else []
            if not dry_run:
                self.store.set(self.service, row.id, entry.secret)
                if not row.has_secret:
                    cat.update(row.id, has_secret=True)
        return Outcome(report={"dry_run": dry_run, "restored": [row.name], "replaced": replaced})

    def refuse_unusable(self, entries: tuple[portable.Entry, ...]) -> None:
        """SECRET_STORE_UNUSABLE before anything is restored, when it would keep no secret."""
        if not any(e.secret is not None for e in entries):
            return
        why = self.store.unusable()
        if why is not None:
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "SECRET_STORE_UNUSABLE",
                why,
                "toft vault doctor says what to change; then restore again.",
            )

    def restore(
        self,
        entries: tuple[portable.Entry, ...],
        before: Mapping[str, str | None],
        dry_run: bool,
    ) -> Outcome:
        """Each secret under its profile's id, but over none that `before`, the secrets of the
        level as it was by their profiles' ids, does not have."""
        restored: list[str] = []
        had: list[str] = []
        replaced: list[str] = []
        kept: list[str] = []
        no_profile: list[str] = []
        errors: list[Issue] = []
        with VaultCatalog.for_tenant(self.tenant) as cat:
            active = {row.id: row for row in cat.all()}
            for entry in entries:
                if entry.secret is None:
                    continue
                row = active.get(entry.id) if entry.id is not None else None
                if row is None:
                    no_profile.append(entry.name)
                    continue
                try:
                    there = self.there(row.id)
                    if there in (None, before.get(row.id)):
                        if not dry_run:
                            self.store.set(self.service, row.id, entry.secret)
                        if there not in (None, entry.secret):
                            replaced.append(row.name)
                    elif there != entry.secret:
                        kept.append(row.name)
                    if there == entry.secret:
                        had.append(row.name)
                except HandlerError as exc:
                    errors.append(
                        Issue(
                            exc.code,
                            f"profile {row.name} was not restored: {exc.message}",
                            exc.hint,
                        )
                    )
                    continue
                if not row.has_secret and not dry_run:
                    cat.update(row.id, has_secret=True)
                if row.name not in kept:
                    restored.append(row.name)
            left = [row.name for row in cat.all() if row.has_secret and self.lacks(row.id)]
        if dry_run:
            left = [name for name in left if name not in restored]
        report = {
            "dry_run": dry_run,
            "profiles": len(entries),
            "restored": restored,
            "had": had,  # of those: the store had the very one
            "replaced": replaced,
            "kept": kept,
            "no_profile": no_profile,
            "without_secret": left,
        }
        status = Status.PARTIAL if errors else Status.SUCCESS
        return Outcome(status, report, _warnings(no_profile, left), tuple(errors))

    def lacks(self, profile_id: str) -> bool:
        """Whether the store has no entry for the profile. One it can't read counts as there:
        it said so when the secret was put back, or nobody asked it to be."""
        try:
            return self.there(profile_id) is None
        except HandlerError:
            return False


class SecretsHere(StoreHandler):
    """Say which profiles of a backup have their secret in the OS keyring (for a dry run of toft
    backup restore). Its vault catalog's bytes are the call's value.

    `here` names them, `lacks` has the command that sets each one that is not there, and `untold`
    names those that the keyring would not tell of. It never fails for the keyring's sake: its
    refusal is a warning, and it is asked no more, as it may ask its owner for a password each
    time."""

    name = "vault.secrets_here"
    params_cls = NoParams
    safety_tier = "S0"
    level_may_be_gone = True
    reads_only = True
    hidden = True
    child_only = True

    def on_handle(self, request: Request) -> Outcome:
        refuse_unless_caller(
            request,
            self.name,
            ("backup",),
            "To see how the level's own logins are: toft vault doctor.",
        )
        rows = self.with_secret(request.value)
        here, lacks, why = self.told(rows)
        named = {*here, *lacks}
        return Outcome(
            report={
                "here": here,
                "lacks": {name: profiles.set_secret(name) for name in lacks},
                "untold": [row.name for row in rows if row.name not in named],
            },
            warnings=() if why is None else (why,),
        )

    def with_secret(self, image: Any) -> list[ProfileRow]:
        """The profiles that say they have a secret, in the catalog whose bytes are `image`."""
        if not isinstance(image, bytes):
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "INVALID_PARAMS",
                "the call's value is not a catalog's bytes",
                "This is a bug in toft: a restore gives the vault catalog of its backup.",
            )
        with VaultCatalog.in_memory(image) as cat:
            return [row for row in cat.all() if row.has_secret]

    def told(self, rows: Sequence[ProfileRow]) -> tuple[list[str], list[str], Issue | None]:
        """The names of those that have their secret here, of those that have not, and what the
        store said that kept it from telling, or that keeps every secret from being there."""
        here: list[str] = []
        lacks: list[str] = []
        try:
            unusable = self.store.unusable() if rows else None
            if unusable is not None:
                hint = "toft vault doctor says what to change, before any secret can be set."
                return here, [r.name for r in rows], Issue("SECRET_STORE_UNUSABLE", unusable, hint)
            for row in rows:
                (lacks if self.there(row.id) is None else here).append(row.name)
        except HandlerError as exc:
            return here, lacks, Issue.from_error(exc)
        return here, lacks, None


class NoteSecrets(SecretsHere):
    """Say which profiles of the level have their secret in the OS keyring, and note which have none
    (a step of toft backup restore).

    Nothing is noted when the keyring keeps no secrets, or would not tell of one of them: then
    they may be there none the less."""

    name = "vault.note_secrets"
    safety_tier = "S1"
    level_may_be_gone = False
    reads_only = False

    def with_secret(self, image: Any) -> list[ProfileRow]:
        with VaultCatalog.for_tenant(self.tenant) as cat:
            return [row for row in cat.all() if row.has_secret]

    def told(self, rows: Sequence[ProfileRow]) -> tuple[list[str], list[str], Issue | None]:
        here, lacks, why = super().told(rows)
        if why is None and lacks:
            now = profiles.timestamp()  # its last test was of one that had a secret
            with VaultCatalog.for_tenant(self.tenant) as cat:
                still = cat.all()  # one may have got its secret while the keyring was asked
                for row in rows:
                    if row.name in lacks and row in still:
                        cat.update(row.id, has_secret=False, updated_at=now)
        return here, lacks, why


def _warnings(no_profile: list[str], left: list[str]) -> tuple[Issue, ...]:
    found = []
    if no_profile:
        found.append(
            Issue(
                "SECRET_WITHOUT_PROFILE",
                f"{len(no_profile)} secret(s) of the backup have no profile in it: "
                f"{', '.join(no_profile)}",
                "Their profiles changed while the backup was made: add each one again with toft "
                "vault add.",
            )
        )
    if left:
        fixes = "; ".join(profiles.set_secret(n) for n in left[:3])
        found.append(
            Issue(
                "NEEDS_SECRET",
                f"{len(left)} profile(s) are left without the secret they need: {', '.join(left)}",
                f"Set the secret of each: {fixes}" + (" (and so on)" if len(left) > 3 else ""),
            )
        )
    return tuple(found)


HANDLERS = (RestoreSecrets, SecretsHere, NoteSecrets)
