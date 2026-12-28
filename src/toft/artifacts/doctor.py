"""`artifacts.doctor`: what is out of step in a level's artifacts, each with how to fix it.

- SEARCH_INDEX_STALE: the search index is missing, a trigger that keeps it in step is gone,
  it is damaged (FTS5's integrity check fails), or it holds other text than the artifacts (a
  VACUUM renumbered their rows, say); repair makes it again from them.
- ARTIFACT_ORPHANED: an active scope artifact whose scope is gone.
- ARTIFACT_MISSING: a scope with no artifact (registering it failed, and so did the undo).
- ARTIFACT_STALE: a scope whose artifact has another name or classification (a rename or a
  mark whose artifact update failed).
- ARTIFACT_INACTIVE: a scope back from the trash whose artifact is still archived because
  the scope went. One a person or module archived (or superseded) is theirs: never listed.
- ARTIFACT_SUPERSEDER_GONE: an artifact superseded by one that is gone (removed).
- ARTIFACT_LINKS_BROKEN: a link whose target is gone. A live scope's id is alive, even when
  its artifact is missing: repair registers that again under the same id.
- CATALOG_OUTDATED: from a tenant, personal's catalog is older than this toft, so every read
  leaves personal out. Only a personal session can bring it up to date (`UPGRADE`): repair
  can't, and a link to a personal artifact is never taken for broken meanwhile.
- LEVEL_MISSING: from a tenant, personal's folder is gone, so every read leaves personal out just
  so. Only the owner can put it back.

A plain run changes nothing: it lists what it found, which is what `--repair` would change.
`--repair` fixes each finding on its own, in the order above (what mends the others writes to the
index, and an orphan archived frees its name for the scope that needs it), and reports how each
went; one that fails leaves the rest fixed, and the run partial. A scope's artifact is registered
and brought in step by storage (`storage.sync_artifact`), as only storage changes it. `--repair` is
refused where any change is: in an archived tenant and on personal read from a tenant. Links to runs
are left alone: a run's history is the runs module's to keep."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from toft.artifacts.base import ERRORS, REPAIR, WARNINGS, ArtifactsHandler, Report, move, writer
from toft.artifacts.catalog import SEARCH, ArtifactCatalog
from toft.artifacts.fields import name_key
from toft.artifacts.levels import RUN, UPGRADE, Found, Levels
from toft.artifacts.whereabouts import whereabouts
from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.personal import MISSING
from toft.dispatch import Request, Where

STORAGE = "storage"  # the module whose scopes are artifacts
GONE = "gone"  # why storage archived an artifact: its scope went


class Action(StrEnum):
    """What `--repair` does for a finding, in the order it does them."""

    REINDEX = "reindex"  # the search index out of step with the rows: each other one writes to it
    ARCHIVE = "archive"  # an orphaned scope artifact
    REGISTER = "register"  # a missing one, through storage
    SYNC = "sync"  # a stale one, through storage
    ACTIVATE = "activate"  # a scope's, archived because its scope went, the scope back
    CLEAR = "clear"  # a superseded_by that names nothing
    UNLINK = "unlink"  # a broken link
    UPGRADE = "upgrade"  # personal's catalog, older than this toft: a personal session's
    PUT_BACK = "put_back"  # personal's folder, which is gone: the owner's


CODES = {
    Action.REINDEX: "SEARCH_INDEX_STALE",
    Action.ARCHIVE: "ARTIFACT_ORPHANED",
    Action.REGISTER: "ARTIFACT_MISSING",
    Action.SYNC: "ARTIFACT_STALE",
    Action.ACTIVATE: "ARTIFACT_INACTIVE",
    Action.CLEAR: "ARTIFACT_SUPERSEDER_GONE",
    Action.UNLINK: "ARTIFACT_LINKS_BROKEN",
    Action.UPGRADE: "CATALOG_OUTDATED",
    Action.PUT_BACK: MISSING,
}
ORDER = tuple(Action)


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(
        default=False,
        metadata={
            "help": "Fix what is found; without it, only list it and how to fix it.",
            "asks_first": {
                True: "A link whose other end is gone is deleted, and toft keeps no copy of it."
            },
        },
    )


@dataclass(frozen=True)
class Scope:
    """A live scope that is an artifact, as storage lists it."""

    id: str
    name: str
    artifact_type: str
    classification: str | None


@dataclass(frozen=True)
class Finding:
    """One thing out of step: what `--repair` does about it, the link's or artifact's id, a
    name, what is wrong, and the fix a person runs. `titled`: where `what` names an artifact that
    may be no scope, as it does so: that may be a title, which run history doesn't keep."""

    action: Action
    id: str
    name: str
    what: str
    fix: str = REPAIR
    titled: str = ""

    @property
    def code(self) -> str:
        return CODES[self.action]

    def report(self) -> Report:
        return {"code": self.code, "id": self.id, "name": self.name, "what": self.what,
                "fix": self.fix}  # fmt: skip


@dataclass(frozen=True)
class Repaired:
    """How `--repair` went for one finding: what it did, or the error and how to fix it."""

    finding: Finding
    what_was_done: str | None = None
    error: HandlerError | None = None

    def report(self) -> Report:
        f, e = self.finding, self.error
        return {
            "code": f.code, "id": f.id, "name": f.name,
            "outcome": "failed" if e else "fixed", "what_was_done": self.what_was_done,
            "error": e.code if e else None, "hint": e.hint if e else None,
        }  # fmt: skip


class Doctor(ArtifactsHandler):
    """List broken links and scopes out of step with their artifacts; --repair fixes them."""

    name = "artifacts.doctor"
    params_cls = DoctorParams
    safety_tier = "S0"  # a plain run reads; --repair is refused where a change is refused
    changes_with = ("--repair",)
    history_keys = ("found",)
    touches = False

    def changes(self, params: Any) -> bool:
        return bool(params.repair)

    def run(self, levels: Levels, p: DoctorParams, r: Request) -> Report:
        scopes = self.scopes()
        levels.personal()  # from a tenant: one left out is a finding, not a warning
        findings = find(levels, scopes)
        for one in findings:
            if one.titled:
                self.context.mark_secret(one.titled)
        levels.warnings.clear()
        report: Report = {"found": len(findings), "findings": [f.report() for f in findings]}
        if not p.repair:
            report[WARNINGS] = summary(findings)
            return report
        done = [self.repair(self.catalog(levels), f, scopes, r) for f in findings]
        failed = [d for d in done if d.error is not None]
        report[ERRORS] = tuple(
            Issue(d.error.code, f"{d.finding.what}: {d.error.message}", d.error.hint or "")
            for d in failed
            if d.error is not None
        )
        return report | {"repaired": [d.report() for d in done]}

    def scopes(self) -> dict[str, Scope]:
        """The level's live scopes that are artifacts, by id."""
        rows = self.context.dispatch("storage.list").report["scopes"]
        return {
            str(s["id"]): Scope(str(s["id"]), str(s["name"]), s["artifact_type"],
                                s["classification"])
            for s in rows
            if s["artifact_type"] is not None
        }  # fmt: skip

    def repair(
        self, cat: ArtifactCatalog, f: Finding, scopes: dict[str, Scope], r: Request
    ) -> Repaired:
        """Fix one finding; a failure is its outcome, never the run's."""
        try:
            return Repaired(f, self.fix(cat, f, r))
        except HandlerError as exc:
            if exc.code == "ARTIFACT_EXISTS" and f.action in (Action.REGISTER, Action.SYNC):
                exc = clash(cat, f, scopes, exc)
            return Repaired(f, error=exc)

    def fix(self, cat: ArtifactCatalog, f: Finding, r: Request) -> str:
        """Fix `f`; what was done."""
        if f.action is Action.UNLINK:
            cat.drop_link(f.id)
            return "dropped the link"
        if f.action is Action.REINDEX:
            cat.rebuild_index()
            return "made the search index again from the artifacts"
        if f.action is Action.UPGRADE:
            raise HandlerError(
                ErrorCategory.UNSUPPORTED,
                "CATALOG_OUTDATED",
                "a tenant reads personal's catalog read-only, so it can't bring it up to date",
                f"Run {UPGRADE}: a personal session opens it to write.",
            )
        if f.action is Action.PUT_BACK:
            raise HandlerError(ErrorCategory.NOT_FOUND, MISSING, "toft can't put it back", f.fix)
        if f.action in (Action.REGISTER, Action.SYNC):
            synced = self.context.dispatch("storage.sync_artifact", scope=f.name)
            return f"storage {synced.report['done']}"
        row = cat.artifact(f.id)
        assert row is not None  # found a moment ago, and doctor removes none
        archive = f.action is Action.ARCHIVE
        if f.action is Action.CLEAR:  # one in the trash is active once it is restored
            archive = whereabouts(self.context, Found(row)).state is not Where.THERE
        status, because = ("archived", GONE) if archive else ("active", "chosen")
        with cat.transaction():
            move(cat, row, writer(r), status=status, because=because)
        if f.action is Action.CLEAR:
            now = "archived, as it is not there" if archive else "active again"
            return f"cleared superseded_by {row.superseded_by}: it is {now}"
        return f"made it {status}"


def find(levels: Levels, scopes: dict[str, Scope]) -> list[Finding]:
    """Everything out of step, in the order `--repair` fixes it."""
    cat = levels.own
    found: list[Finding] = []
    if cat is not None:
        found = out_of_step(cat, scopes) + superseder_gone(cat) + broken_links(levels, scopes)
        problem = cat.index_problem()
        if problem is not None:
            what = f"{problem}: search may miss artifacts, or fail; the artifacts are whole"
            found.append(Finding(Action.REINDEX, SEARCH, "search index", what))
    if levels.left_out is not None and levels.left_out.code == MISSING:
        what = f"a tenant leaves personal out: {levels.left_out.message}"
        put_back = levels.left_out.hint or ""
        found.append(Finding(Action.PUT_BACK, "personal", "personal's artifacts", what, put_back))
    elif levels.left_out is not None:
        what = "personal's catalog is older than this toft: a tenant leaves personal out"
        found.append(Finding(Action.UPGRADE, "personal", "personal's artifacts", what, UPGRADE))
    return sorted(found, key=lambda f: ORDER.index(f.action))


def summary(findings: list[Finding]) -> tuple[Issue, ...]:
    """A warning for each finding: what is wrong, and its fix (and the fix for them all,
    when `--repair` can fix it)."""
    return tuple(Issue(f.code, f.what, fix(f)) for f in findings)


def fix(f: Finding) -> str:
    if f.fix == REPAIR or f.action in (Action.UPGRADE, Action.PUT_BACK):
        return f.fix
    return f"{f.fix}; or fix all: {REPAIR}"


def out_of_step(cat: ArtifactCatalog, scopes: dict[str, Scope]) -> list[Finding]:
    """The scopes and their artifacts out of step."""
    have = {r.id: r for r in cat.of_module(STORAGE)}
    found = []
    for sid, scope in scopes.items():
        row = have.get(sid)
        if row is None:
            what = f"scope {scope.name} has no artifact"
            found.append(Finding(Action.REGISTER, sid, scope.name, what))
            continue
        if row.name != scope.name or row.classification != scope.classification:
            level = row.classification or "no classification"
            what = f"scope {scope.name}'s artifact says {row.name}, {level}"
            found.append(Finding(Action.SYNC, sid, scope.name, what))
        if row.status == "archived" and row.archived_because == GONE:
            what = f"scope {scope.name} is back, and its artifact is still archived"
            found.append(Finding(Action.ACTIVATE, sid, scope.name, what))
    for aid, row in have.items():
        if aid not in scopes and row.status == "active":
            what = f"{row.type} {row.name} is active, and its scope is gone"
            fix = f"toft artifacts set_status {aid} archived"
            found.append(Finding(Action.ARCHIVE, aid, row.name, what, fix))
    return found


def superseder_gone(cat: ArtifactCatalog) -> list[Finding]:
    found = []
    for row in cat.superseded_by_nothing():
        named = f"{row.type} {row.name}"
        what = f"{named} is superseded by {row.superseded_by}, which is gone"
        found.append(Finding(Action.CLEAR, row.id, row.name, what, titled=named))
    return found


def broken_links(levels: Levels, scopes: dict[str, Scope]) -> list[Finding]:
    cat = levels.own
    assert cat is not None  # `find` returns early without one
    found = []
    for link in cat.every_link():
        alive = link.target.startswith(RUN) or link.target in scopes
        if alive or levels.unread(link.target) or levels.find(link.target) is not None:
            continue
        source = cat.artifact(link.source_id)
        name = source.name if source is not None else link.source_id
        named = f"{name} {link.type}"
        what = f"{named} {link.target}, which is gone"
        fix = f"toft artifacts unlink {link.id}"
        found.append(Finding(Action.UNLINK, link.id, name, what, fix, titled=named))
    return found


def clash(
    cat: ArtifactCatalog, f: Finding, scopes: dict[str, Scope], exc: HandlerError
) -> HandlerError:
    """ARTIFACT_EXISTS for scope `f.name`'s artifact, with a hint that says what to rename:
    when another scope's artifact holds the name (their names swapped), rename that scope
    out of the way, repair, and rename it back."""
    scope = scopes[f.id]
    holder = cat.active_named(scope.artifact_type, name_key(scope.name))
    if holder is None:
        return exc
    other = scopes.get(holder.id)
    if other is None:
        hint = (
            f"{holder.id} ({holder.type} {holder.name}) holds the name: archive it "
            f"(toft artifacts set_status {holder.id} archived) or rename scope {scope.name} "
            f"(toft storage rename {scope.name} NEW), then {REPAIR}"
        )
    else:
        free = f"{other.name}-renaming"
        hint = (
            f"Scope {other.name}'s artifact holds the name {scope.name}: rename scope "
            f"{other.name} out of the way and back: toft storage rename {other.name} {free}, "
            f"then {REPAIR}, then toft storage rename {free} {other.name}"
        )
    return HandlerError(exc.category, exc.code, exc.message, hint)
