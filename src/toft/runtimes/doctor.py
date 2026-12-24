"""`runtimes doctor`: with a name, the worker's doctor in that runtime (`RuntimeUse.doctor_in`,
under a use lock); without, what is wrong with the tenant's runtimes, each with the command
that fixes it, for `toft doctor` (the design, "Settled when it was built (Task 16b)"). The
overview changes nothing: it reads the runtimes catalog, each ready runtime's
`storage.env_status` and the package store's size (`storage.show --size`), and keeps no lock: of a
runtime whose row says that it is being changed, it looks whether someone holds its change lock.

The temp scopes a call could not discard are storage's to report (`storage.doctor`).

Ported from debox 1291f13: src/debox/runtimes/doctor.py, with debox's `runtimes check` as
`doctor NAME`: `toft doctor` runs every module's doctor with no params, so the one operation
takes NAME as an option."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.shell import quoted
from toft.core.sizes import human_size
from toft.dispatch import Outcome
from toft.runtimes import locks
from toft.runtimes.catalog import RuntimeCatalog, RuntimeRow
from toft.runtimes.common import REMOVING
from toft.runtimes.ensure import behind
from toft.runtimes.maintenance import GcRules, RuntimeUse
from toft.runtimes.names import ARTIFACT_TYPE, STORE
from toft.runtimes.select import expired

# past this the package store is a finding: gc frees the wheels no runtime uses
STORE_LARGE_BYTES = 2 * 1024**3
GC = "See what it removes: toft runtimes gc --dry-run; then: toft runtimes gc"


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    name: str | None = field(
        default=None,
        metadata={
            "help": "A runtime to run the worker's doctor in (its imports and versions, under "
            "a use lock). Default: look over every runtime and the package store.",
            "positional": True,
            "complete": ARTIFACT_TYPE,
        },
    )


@dataclass(frozen=True)
class Finding:
    """One thing wrong, and the command that fixes it. `runtime` is None for the store's."""

    runtime: str | None
    code: str
    why: str
    fix: str

    def issue(self) -> Issue:
        # storage's own warnings name the runtime already
        if self.runtime is None or self.why.startswith(f"runtime {self.runtime}"):
            return Issue(self.code, self.why, self.fix)
        return Issue(self.code, f"runtime {self.runtime}: {self.why}", self.fix)


class Doctor(GcRules, RuntimeUse):
    """Look over the runtimes and the package store, each problem with the command that fixes it.

    Half-removed, expired, unused, broken or stale runtimes, packages no lock pins, and the
    store's size; it changes nothing. With NAME, run the worker's doctor in that runtime."""

    name = "runtimes.doctor"
    params_cls = DoctorParams
    safety_tier = "S0"
    history_keys = ("name", "ok", "runtimes", "found")
    tables = {"findings": {"runtime": str, "code": str, "why": str, "fix": str}}

    def run(self, cat: RuntimeCatalog, p: DoctorParams) -> Outcome:
        if p.name is not None:
            return self.doctor_in(cat, p.name)
        now = datetime.now(UTC)
        found: list[Finding] = []
        every = cat.all()
        for row in every:
            try:
                found += self.findings(cat, row, now)
            except HandlerError as exc:  # storage or artifacts could not say: kept, unjudged
                why = f"could not be looked at: {exc.message}"
                found.append(Finding(row.name, exc.code, why, exc.hint or ""))
        size, store = self.store()
        found += store
        report: dict[str, Any] = {
            "runtimes": len(every),
            "findings": [asdict(f) for f in found],
            "found": len(found),
            "store_bytes": size,
            "store_size": None if size is None else human_size(size),
        }
        return Outcome(report=report, warnings=tuple(f.issue() for f in found))

    def findings(self, cat: RuntimeCatalog, row: RuntimeRow, now: datetime) -> list[Finding]:
        """What is wrong with runtime `row`: its first problem, as a call or gc meets it."""
        name = row.name
        if row.last_error_code == REMOVING:  # calls refuse it until a remove finishes it
            why = "a remove is running or stopped part-way, so calls refuse it"
            fix = (
                "If a remove is running, wait for it; otherwise finish it: "
                f"toft runtimes remove {name} (or: toft runtimes gc)"
            )
            return [Finding(name, "RUNTIME_HALF_REMOVED", why, fix)]
        gone = self.why(row, now)  # gc's reason to remove it
        if expired(row, now):
            when = f" on {row.expires_at[:10]}" if row.expires_at else ""
            if gone is None:  # default and pipeline runtimes: rebuilt before their next use
                why = f"it expired{when}; its next use rebuilds it first"
                fix = f"Rebuild it now: toft runtimes reset {name}"
            else:
                why = f"it expired{when}, so no call picks it"
                fix = f"{GC}. To keep it, rebuild it: toft runtimes reset {name}"
            return [Finding(name, "RUNTIME_EXPIRED", why, fix)]
        if gone is not None:
            return [Finding(name, "RUNTIME_UNUSED", gone, GC)]
        if row.status == "broken":
            why = f"its last change failed ({row.last_error_code or 'UNEXPECTED_ERROR'})"
            fix = f"Rebuild it from its runtime.toml: toft runtimes reset {name} "
            fix += f"(see it first: toft runtimes show {name})"
            return [Finding(name, "RUNTIME_BROKEN", why, fix)]
        if row.status == "building":
            if locks.being_changed(locks.folder(self.tenant, name)) or cat.get(name) != row:
                return []  # a change of it runs, or one ended just now
            why = "a change of it was stopped part-way, so its next use rebuilds it first"
            fix = f"Rebuild it now: toft runtimes reset {name}"
            return [Finding(name, "RUNTIME_BROKEN", why, fix)]
        return self.ready_findings(row)

    def ready_findings(self, row: RuntimeRow) -> list[Finding]:
        """A ready runtime, against its files: what storage could not read, stale, or
        packages no lock pins."""
        name = row.name
        seen = self.context.dispatch("storage.env_status", scope=row.scope)
        status = seen.report
        out = [Finding(name, w.code, w.message, w.hint or "") for w in seen.warnings]
        rebuild, sync = behind(row, status)
        if rebuild or sync:
            then = "rebuilds" if rebuild else "syncs"
            fix = f"Rebuild it: toft runtimes reset {name} (its next use {then} it first anyway)"
            out.append(Finding(name, "RUNTIME_STALE", rebuild or sync, fix))
        # unread pins make every package look loose: storage's warning says what to fix
        if status["pins_read"] and (loose := list(status["not_pinned"])):
            out.append(Finding(name, "RUNTIME_UNPINNED", *_unpinned(name, loose, status)))
        return out

    def store(self) -> tuple[int | None, list[Finding]]:
        """The package store's size (None: no runtime was ever made), and a finding when it
        is past STORE_LARGE_BYTES."""
        seen = self.context.dispatch("storage.show", check=False, scope=STORE, size=True)
        if not seen.ok:
            if seen.errors[0].code == "SCOPE_NOT_FOUND":
                return None, []
            error = seen.errors[0]
            why = f"the package store's size is unknown: {error.message}"
            return None, [Finding(None, error.code, why, error.hint or "")]
        size = int(seen.report["bytes"])
        if size <= STORE_LARGE_BYTES:
            return size, []
        limit = human_size(STORE_LARGE_BYTES)
        why = f"the package store takes {human_size(size)} (over {limit})"
        fix = f"{GC} (it frees the wheels no runtime uses)"
        return size, [Finding(None, "STORE_LARGE", why, fix)]


def _unpinned(name: str, loose: list[str], status: Mapping[str, Any]) -> tuple[str, str]:
    """Why packages `loose` of runtime `name` are a finding, and the command that pins them:
    at the version its uv.lock installs, when the lock names one for each."""
    it = "it" if len(loose) == 1 else "them"
    why = f"{', '.join(loose)}: no lock pins {it}, so a rebuild can install another version"
    install = f"toft runtimes install {name}"
    pins = status["pin_now"]
    if unknown := [s for s in loose if s not in pins]:  # uv.lock unread, or it lacks them
        fix = f"Pin each at one version: {install} --package {quoted('NAME==VERSION')} "
        fix += f"(its uv.lock gives no installed version for {', '.join(unknown)})"
        return why, fix
    said = " ".join(f"--package {quoted(pins[s])}" for s in loose)
    return why, f"Pin {it} at the version installed now: {install} {said}"


HANDLERS = (Doctor,)
