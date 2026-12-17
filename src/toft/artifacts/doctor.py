"""`artifacts.doctor`: what is out of step in a level's artifacts, each with how to fix it.

- ARTIFACT_LINKS_BROKEN: a link whose target artifact is gone (removed by its module).
- ARTIFACT_MISSING: a scope with no artifact (registering it failed, and so did the undo).
- ARTIFACT_STALE: a scope whose artifact has another name or classification (a rename or a
  mark whose artifact update failed).
- ARTIFACT_INACTIVE: a scope whose artifact is archived.
- ARTIFACT_ORPHANED: an active scope artifact whose scope is gone.

A plain run changes nothing: it lists what it found, which is what `--repair` would change.
`--repair` drops the broken links, archives the orphaned artifacts, brings the stale ones in
step, makes the inactive ones active and registers the missing ones. It is refused where any
change is: in an archived tenant and on personal read from a tenant. Links to runs are not
checked: a run's history is the runs module's to keep."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.artifacts.catalog import ArtifactCatalog, ArtifactRow, now
from toft.artifacts.handlers import REPAIR, STORAGE, WARNINGS, ArtifactsHandler, Report
from toft.artifacts.levels import RUN, Levels
from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.params import Params
from toft.core.personal import personal_read_only
from toft.dispatch import Request, tenant_archived

# a scope's kind -> the type of its artifact; other kinds are toft's own (runtime, store, temp)
SCOPE_TYPES = {"folder": "scope", "project": "project", "lake": "lake"}

ORDER = (
    "ARTIFACT_LINKS_BROKEN", "ARTIFACT_MISSING", "ARTIFACT_STALE", "ARTIFACT_INACTIVE",
    "ARTIFACT_ORPHANED",
)  # fmt: skip


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(
        default=False,
        metadata={"help": "Fix what is found; without it, only list it and how to fix it."},
    )


@dataclass(frozen=True)
class Finding:
    """One thing out of step: its code, the link's or scope's id, a name, what is wrong, the
    fix a person runs, and the step `--repair` takes (what it does, and to which id)."""

    code: str
    id: str
    name: str
    what: str
    fix: str
    step: tuple[str, str]

    def report(self) -> Report:
        return {
            "code": self.code,
            "id": self.id,
            "name": self.name,
            "what": self.what,
            "fix": self.fix,
        }


class Doctor(ArtifactsHandler):
    """List broken links and scopes out of step with their artifacts; --repair fixes them."""

    name = "artifacts.doctor"
    params_cls = DoctorParams
    safety_tier = "S0"  # a plain run reads; --repair refuses where a change is refused
    history_keys = ("found",)
    touches = False

    def writes(self, params: Any) -> bool:
        return bool(params.repair) and not self.refused()

    def refused(self) -> HandlerError | None:
        tenant = self.context.tenant
        assert tenant is not None  # artifacts operations need a tenant
        if tenant.read_only:
            return personal_read_only(tenant.name, f"{self.name} --repair")
        if tenant.archived:
            return tenant_archived(tenant.name, f"{self.name} --repair")
        return None

    def run(self, levels: Levels, p: DoctorParams, r: Request) -> Report:
        if p.repair and (refusal := self.refused()) is not None:
            raise refusal
        scopes = self.scopes()
        findings = broken_links(levels) + out_of_step(levels.own, scopes)
        findings.sort(key=lambda f: ORDER.index(f.code))
        report: Report = {"found": len(findings), "findings": [f.report() for f in findings]}
        if p.repair:
            return report | {"repaired": repair(self.catalog(levels), findings, scopes)}
        report[WARNINGS] = summary(findings)
        return report

    def scopes(self) -> dict[str, dict[str, Any]]:
        """The level's scopes that are artifacts, by id."""
        rows = self.context.dispatch("storage.list").report["scopes"]
        return {str(s["id"]): dict(s) for s in rows if s["kind"] in SCOPE_TYPES}


def summary(findings: list[Finding]) -> tuple[Issue, ...]:
    """A warning for each finding: what is wrong, and its fix (and the fix for them all)."""
    return tuple(
        Issue(f.code, f.what, f.fix if f.fix == REPAIR else f"{f.fix}; or fix all: {REPAIR}")
        for f in findings
    )


def broken_links(levels: Levels) -> list[Finding]:
    cat = levels.own
    if cat is None:
        return []
    found = []
    for link in cat.links("1 = 1"):
        if link.target.startswith(RUN) or levels.find(link.target) is not None:
            continue
        source = cat.artifact(link.source_id)
        name = source.name if source is not None else link.source_id
        what = f"{name} {link.type} {link.target}, which is gone"
        fix = f"toft artifacts unlink {link.id}"
        found.append(
            Finding("ARTIFACT_LINKS_BROKEN", link.id, name, what, fix, ("unlink", link.id))
        )
    return found


def out_of_step(cat: ArtifactCatalog | None, scopes: dict[str, dict[str, Any]]) -> list[Finding]:
    """The scopes and their artifacts out of step."""
    marks = ", ".join("?" * len(SCOPE_TYPES))
    rows = (
        []
        if cat is None
        else cat.artifacts(f"module = ? AND type IN ({marks})", (STORAGE, *SCOPE_TYPES.values()))
    )
    have = {r.id: r for r in rows}
    found = []
    for sid, scope in scopes.items():
        row, name = have.get(sid), str(scope["name"])
        if row is None:
            what = f"scope {name} has no artifact"
            found.append(Finding("ARTIFACT_MISSING", sid, name, what, REPAIR, ("register", sid)))
            continue
        if row.name != name or row.classification != scope["classification"]:
            level = row.classification or "no classification"
            what = f"scope {name}'s artifact says {row.name}, {level}"
            found.append(Finding("ARTIFACT_STALE", sid, name, what, REPAIR, ("update", sid)))
        if row.status == "archived":
            what, fix = (
                f"scope {name}'s artifact is archived",
                f"toft artifacts set_status {sid} active",
            )
            found.append(Finding("ARTIFACT_INACTIVE", sid, name, what, fix, ("activate", sid)))
    for aid, row in have.items():
        if aid not in scopes and row.status == "active":
            what = f"{row.type} {row.name} is active, and its scope is gone"
            fix = f"toft artifacts set_status {aid} archived"
            found.append(Finding("ARTIFACT_ORPHANED", aid, row.name, what, fix, ("archive", aid)))
    return found


def repair(
    cat: ArtifactCatalog, findings: list[Finding], scopes: dict[str, dict[str, Any]]
) -> dict[str, int]:
    """Fix `findings`, in an order where one fix frees what the next needs: an orphaned
    artifact's name is free once it is archived."""
    done = {"removed_links": 0, "registered": 0, "updated": 0, "reactivated": 0, "archived": 0}
    steps: dict[str, list[str]] = {}
    for f in findings:
        steps.setdefault(f.step[0], []).append(f.step[1])
    with cat.transaction():
        for link_id in steps.get("unlink", []):
            cat.drop_link(link_id)
            done["removed_links"] += 1
        for aid in steps.get("archive", []):
            cat.change(aid, status="archived")
            done["archived"] += 1
        for sid in steps.get("update", []):
            scope = scopes[sid]
            cat.change(sid, name=scope["name"], classification=scope["classification"])
            done["updated"] += 1
        for sid in steps.get("activate", []):
            cat.change(sid, status="active", superseded_by=None)
            done["reactivated"] += 1
        for sid in steps.get("register", []):
            cat.add(scope_row(sid, scopes[sid]))
            done["registered"] += 1
    return done


def scope_row(sid: str, scope: dict[str, Any]) -> ArtifactRow:
    """The artifact of a scope, as storage registers it."""
    at = now()
    return ArtifactRow(
        id=sid, type=SCOPE_TYPES[scope["kind"]], module=STORAGE, name=str(scope["name"]),
        made_in="main", description=scope.get("purpose"), tags=(),
        classification=scope["classification"], status="active", superseded_by=None,
        stage=None, unsorted=False, created_at=at, updated_at=at,
    )  # fmt: skip
