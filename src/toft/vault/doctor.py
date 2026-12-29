"""`vault doctor`: what is wrong with the tenant's profiles, each with the command that fixes it,
for `toft doctor`. It reads, never writes, and never shows a secret: it asks the secret store
whether it can keep secrets and whether each profile's entry is there, each platform's plugin
whether the connector values and the settings still pass (`connector_schema`), and the artifacts
catalog whether each profile's artifact is there."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.dispatch import DoctorNote, Outcome, platform_owner
from toft.vault import profiles
from toft.vault.catalog import ProfileRow, VaultCatalog
from toft.vault.handlers import NoParams, ProfileHandler
from toft.vault.overview import forms_of


@dataclass(frozen=True)
class Finding:
    """One thing wrong, and the command that fixes it. `profile` is None for the store's."""

    profile: str | None
    code: str
    why: str
    fix: str

    def issue(self) -> Issue:
        if self.profile is None:
            return Issue(self.code, self.why, self.fix)
        return Issue(self.code, f"profile {self.profile} needs a look: {self.why}", self.fix)


class Doctor(ProfileHandler):
    """List what is wrong with the profiles and the secret store, each with its fix.

    It looks at the store, each secret's entry, each platform's plugin, the connector values and
    each profile's artifact, and changes nothing."""

    name = "vault.doctor"
    params_cls = NoParams
    history_keys = ("profiles", "found")

    def run(self, cat: VaultCatalog, p: NoParams) -> Outcome:
        rows = cat.all()
        store = self.store_state()
        holders = sum(r.has_secret for r in rows)
        found: list[Finding] = []
        if store is not None and holders:  # a store with no secret to keep is a note only
            why = f"{store.why}, and {holders} profile(s) have a secret it should keep"
            found.append(replace(store, why=why))
        ask_store = store is None  # an unusable store is one finding, not one per profile
        for row in rows:
            found += self.findings(row)
            if ask_store and row.has_secret:
                got = self.secret_findings(row)
                found += got
                ask_store = all(f.profile is not None for f in got)
        report: dict[str, Any] = {
            "profiles": len(rows),
            "secret_store": {
                "usable": store is None,
                "code": None if store is None else store.code,
                "why": None if store is None else store.why,
                "fix": None if store is None else store.fix,
            },
            "findings": [asdict(f) for f in found],
            "found": len(found),
            "notes": self.without_secret([row for row in rows if not row.has_secret]),
        }
        return Outcome(report=report, warnings=tuple(f.issue() for f in found))

    def without_secret(self, rows: Sequence[ProfileRow]) -> list[DoctorNote]:
        """NO_SECRET, a note: the profiles that have none on a platform whose form asks for one, as
        after a restore without the secrets. Only the system knows whether it needs one."""
        asked = {row.platform for row in rows}
        forms = {one["name"]: one["form"] for one in forms_of(self.context, only=asked)}
        names = [r.name for r in rows if r.platform in forms and forms[r.platform]["secret"]]
        if not names:
            return []
        fixes = "; ".join(profiles.set_secret(name) for name in names[:3])
        return [
            DoctorNote(
                code="NO_SECRET",
                message=f"{len(names)} profile(s) have no secret set: {', '.join(names)}",
                hint=f"If the system asks for one, set it: {fixes}"
                + (" (and so on)" if len(names) > 3 else ""),
            )
        ]

    def store_state(self) -> Finding | None:
        """Why the store can keep no secret (keyring's fail or null backend, one that does
        not load, or no keyring at all), or None when it can. It is a finding only when a
        profile has a secret to keep: a fresh machine without a keyring and without such a
        profile is not "something found" (`toft doctor` exits 5 on any warning)."""
        try:
            why = self.store.unusable()
        except HandlerError as exc:  # keyring is not installed
            return Finding(None, exc.code, exc.message, exc.hint or "")
        if why is None:
            return None
        fix = (
            "Use a keyring this system has (see: keyring --list-backends), e.g. set "
            "PYTHON_KEYRING_BACKEND to one; a server without a desktop needs a backend such as "
            "keyrings.alt."
        )
        return Finding(None, "SECRET_STORE_UNUSABLE", why, fix)

    def secret_findings(self, row: ProfileRow) -> list[Finding]:
        """SECRET_UNAVAILABLE: the profile has a secret, and the store has no entry for it.
        A store that fails to answer is the store's finding, once."""
        try:
            there = self.store.get(self.service, row.id) is not None
        except HandlerError as exc:
            return [Finding(None, exc.code, exc.message, exc.hint or "")]
        if there:
            return []
        why = "it has a secret, but the secret store has no entry for it"
        fix = f"Set it again: {profiles.set_secret(row.name)}"
        return [Finding(row.name, "SECRET_UNAVAILABLE", why, fix)]

    def findings(self, row: ProfileRow) -> list[Finding]:
        """What is wrong with the profile itself: its platform, connector values, artifact."""
        return [*self.platform_findings(row), *self.artifact_findings(row)]

    def platform_findings(self, row: ProfileRow) -> list[Finding]:
        """PROFILE_PLATFORM_UNOWNED (PLATFORM_REMOVED for the old `local`): no installed plugin
        provides its platform (one was removed). PROFILE_CONNECTOR_INVALID: its plugin refuses
        its connector values now (a plugin upgrade). SETTINGS_INVALID: it has settings that its
        platform has not, or of another kind than it says (a login that is kept as a number), from
        the time when any was taken."""
        dispatcher = self.context.dispatcher
        try:
            platform_owner(dispatcher.modules(), row.platform, row.name)
        except HandlerError as exc:
            why = f"no installed plugin provides its platform {row.platform!r}"
            fix = f"{exc.hint} Or archive it: toft vault archive {row.name}"
            return [Finding(row.name, exc.code, why, fix)]
        try:
            self.check_connector(row.name, row.platform, row.connector)
        except HandlerError as exc:
            fix = (
                f"Fix its values: toft vault edit {row.name} --connector KEY=VALUE "
                f"(KEY=null removes one). {exc.hint or ''}"
            ).strip()
            # INVALID_CONFIG is the values'; another code (a plugin without the schema
            # operation) is the plugin's, and keeps its own code
            code = "PROFILE_CONNECTOR_INVALID" if exc.code == "INVALID_CONFIG" else exc.code
            return [Finding(row.name, code, exc.message, fix)]
        odd = self.odd_settings(row.name, row.platform, row.settings)
        return [Finding(row.name, one.code, one.message, one.hint or "") for one in odd]

    def artifact_findings(self, row: ProfileRow) -> list[Finding]:
        """PROFILE_ARTIFACT_MISSING: the profile has no artifact, so `@last` and completion
        miss it."""
        if row.artifact_id is not None:
            got = self.context.dispatch("artifacts.get", check=False, id=row.artifact_id)
            if got.ok:
                return []
        why = "it has no artifact, so @last and completion miss it"
        fix = (
            "See what the artifacts catalog says: toft artifacts doctor; to register it "
            f"again, archive the profile and add it anew (toft vault archive {row.name}, "
            f"then toft vault add {row.name} --platform {row.platform})."
        )
        return [Finding(row.name, "PROFILE_ARTIFACT_MISSING", why, fix)]


HANDLERS = (Doctor,)
