"""`vault.restore_secrets`: the secrets of a restored level, back under their profiles' ids.

`vault.import` would make new profiles, with new ids. A restore puts the vault's catalog back
as it was, ids and all, so only the secrets are missing: the backup module gives the export it
kept (`vault.export`'s bytes, as the call's value: no run keeps them) and its passphrase, and
each entry's secret goes to the store under the entry's own id, when an active profile has it.
An entry with no such profile is named and written nowhere. One secret the store refuses
stops none of the others. `dry_run` opens the export and tries the store, before a restore
changes anything."""

from __future__ import annotations

from dataclasses import dataclass, field

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.dispatch import Outcome, Request, refuse_unless_caller
from toft.vault import portable, profiles
from toft.vault.catalog import VaultCatalog
from toft.vault.handlers import VaultHandler


@dataclass(frozen=True, kw_only=True)
class RestoreSecretsParams(Params):
    passphrase: str = field(metadata={"help": "The export's passphrase.", "secret": True})
    dry_run: bool = field(
        default=False, metadata={"help": "Only open the export, and see that the store works."}
    )


class RestoreSecrets(VaultHandler):
    """Put each secret of an export back under its profile's id (a step of toft backup restore)."""

    name = "vault.restore_secrets"
    params_cls = RestoreSecretsParams
    safety_tier = "S1"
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
        if not isinstance(request.value, bytes):
            raise HandlerError(
                ErrorCategory.INTERNAL,
                "INVALID_PARAMS",
                "the call's value is not an export's bytes",
                "This is a bug in toft: a restore gives the export it kept as the call's value.",
            )
        entries = portable.read(request.value, p.passphrase).entries
        for entry in entries:
            if entry.secret:
                self.context.mark_secret(entry.secret)
        if p.dry_run:
            self.refuse_unusable(entries)
            return Outcome(
                report={
                    "dry_run": True,
                    "profiles": len(entries),
                    "with_secret": [e.name for e in entries if e.secret is not None],
                    "needs_secret": [e.name for e in entries if e.needs_secret],
                }
            )
        return self.restore(entries)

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

    def restore(self, entries: tuple[portable.Entry, ...]) -> Outcome:
        restored: list[str] = []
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
                    self.store.set(self.service, row.id, entry.secret)
                except HandlerError as exc:
                    errors.append(Issue(exc.code, f"{row.name}: {exc.message}", exc.hint))
                    continue
                if not row.has_secret:
                    cat.update(row.id, has_secret=True)
                restored.append(row.name)
            left = [row.name for row in cat.all() if row.has_secret and self.lacks(row.id)]
        report = {
            "dry_run": False,
            "profiles": len(entries),
            "restored": restored,
            "no_profile": no_profile,
            "without_secret": left,
        }
        status = Status.PARTIAL if errors else Status.SUCCESS
        return Outcome(status, report, _warnings(no_profile, left), tuple(errors))

    def lacks(self, profile_id: str) -> bool:
        """Whether the store has no entry for the profile. One it can't read counts as there:
        it said so when the secret was put back, or nobody asked it to be."""
        try:
            secret = self.store.get(self.service, profile_id)
        except HandlerError:
            return False
        if secret:
            self.context.mark_secret(secret)
        return secret is None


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
                f"Set each one's secret: {fixes}" + (" (and so on)" if len(left) > 3 else ""),
            )
        )
    return tuple(found)


HANDLERS = (RestoreSecrets,)
