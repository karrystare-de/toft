"""Levels as the artifacts module reads them: the catalog of the level a call runs at, and,
from a tenant, personal's, read-only. `personal:<name or id>` names one of personal's
artifacts from a tenant; at personal itself (a personal session, or personal read from a
tenant) the prefix names its own. A personal session reads no tenant: nothing here opens one.

Resolving a reference (`resolve`) takes an id, a unique first part of one, or a unique name
(in any case), and gives a `Found`: the row and whether it is personal's, read from a tenant.
Such an artifact is reported with `personal:` before its id and its name, so what a report
shows can be passed back to any field as it is.

A tenant reads personal's catalog read-only, so it never brings an older one up to date: a
call from a tenant then leaves personal out, with one warning (CATALOG_OUTDATED) that names
the command which does (`UPGRADE`); only a reference to a personal artifact stops with it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from toft.artifacts.catalog import MAIN, ArtifactCatalog, ArtifactRow
from toft.artifacts.fields import invalid, name_key, shown
from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.personal import PERSONAL, personal_read_only
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Level, Tenant

PREFIX = "personal:"
RUN = "run:"
# opens personal's catalog where it can be written, which brings it up to date
UPGRADE = f"toft --tenant {PERSONAL} artifacts doctor"
UNREAD = "unread"  # the status of a link's end a call could not read (personal left out)


def personal_part(ref: str) -> str | None:
    """What follows `personal:` in `ref`, or None when it names no personal artifact."""
    return ref[len(PREFIX) :] if ref.startswith(PREFIX) else None


def as_seen(end: str, personal: bool) -> str:
    """A link's end, kept in personal's catalog when `personal`, as a tenant names it, with
    `personal:` before it: an artifact's id, or a run's (`personal:run:<id>`), which is in
    personal's run history, not the tenant's."""
    return f"{PREFIX}{end}" if personal and not end.startswith(PREFIX) else end


def is_run(ref: str) -> bool:
    """Whether a link's end names a run (`run:<id>`), the call's own or, from a tenant,
    personal's (`personal:run:<id>`): never a node of the graph."""
    return ref.startswith((RUN, PREFIX + RUN))


@dataclass(frozen=True)
class Found:
    """An artifact a reference named: its row, and whether it is personal's, read from a
    tenant (`personal`)."""

    row: ArtifactRow
    personal: bool = False

    @property
    def ref(self) -> str:
        """Its id as a link keeps it, and as any field takes it back."""
        return f"{PREFIX}{self.row.id}" if self.personal else self.row.id

    @property
    def name(self) -> str:
        return f"{PREFIX}{self.row.name}" if self.personal else self.row.name

    @property
    def label(self) -> str:
        return f"{self.ref} ({self.row.type} {self.name})"

    def report(self) -> dict[str, Any]:
        out = self.row.report()
        if self.personal:
            out |= {"id": self.ref, "name": self.name, "level": PERSONAL}
            if self.row.superseded_by:
                out["superseded_by"] = f"{PREFIX}{self.row.superseded_by}"
        return out

    def refuse_change(self, operation: str) -> None:
        """PERSONAL_READ_ONLY for a change to a personal artifact read from a tenant."""
        if self.personal:
            raise personal_read_only(PERSONAL, operation)


@dataclass(frozen=True)
class Where:
    """Where a reference points: the catalog to look in (None when that level has none yet),
    the reference there (empty for a whole catalog), and whether it is personal's, read from
    a tenant."""

    catalog: ArtifactCatalog | None
    key: str
    personal: bool


class Levels:
    """The catalog of the call's level (`own`, None when it has none yet), and personal's,
    opened read-only on first need from a tenant."""

    def __init__(self, tenant: Tenant, own: ArtifactCatalog | None) -> None:
        self.tenant = tenant
        self.own = own
        self._personal: ArtifactCatalog | None = None
        self._opened = False
        self.left_out: HandlerError | None = None  # why personal is left out, if it is
        self.warnings: list[Issue] = []  # the call's warnings: what it left out, and why

    @property
    def from_tenant(self) -> bool:
        """Whether the call runs in a tenant, from which `personal:` reaches personal."""
        return self.tenant.name != PERSONAL

    def level_of(self, found: Found) -> Level:
        """The level `found` belongs to: personal (read from a tenant, or in a personal
        session), or tenant."""
        return "personal" if found.personal or not self.from_tenant else "tenant"

    def readable(self, level: Level | None = None) -> list[Where]:
        """Each catalog a call reads (of `level`, or of both) that exists yet, with whether it
        is personal's read from a tenant: the call's own level's, then, from a tenant,
        personal's (unless it is left out). A personal session's is its own: no tenant is
        ever opened."""
        own: Level = "tenant" if self.from_tenant else "personal"
        found = []
        if self.own is not None and level in (None, own):
            found.append(Where(self.own, "", False))
        if self.from_tenant and level in (None, "personal"):
            personal = self.personal()
            if personal is not None:
                found.append(Where(personal, "", True))
        return found

    def personal(self) -> ArtifactCatalog | None:
        """Personal's catalog, read-only (None when it has none yet, or it is left out); its
        own at personal."""
        if not self.from_tenant:
            return self.own
        if not self._opened:
            self._opened = True
            self._personal = self._open_personal()
        return self._personal

    def _open_personal(self) -> ArtifactCatalog | None:
        catalog = ArtifactCatalog.existing(TenantContext.at(toft_home(), PERSONAL, read_only=True))
        if catalog is None:
            return None
        try:
            catalog.open()
        except HandlerError as exc:
            if exc.code != "CATALOG_OUTDATED":
                raise
            self.left_out = HandlerError(
                exc.category,
                exc.code,
                f"personal's artifacts catalog is older than this toft, which reads it "
                f"read-only from a tenant: {exc.message}",
                f"Bring it up to date: {UPGRADE} (a personal session opens it to write).",
            )
            self.warnings.append(
                Issue(exc.code, f"personal's artifacts are left out: {self.left_out.message}",
                      self.left_out.hint)
            )  # fmt: skip
            return None
        return catalog

    def unread(self, ref: str) -> bool:
        """Whether `ref` names one of personal's artifacts, and this call left personal out."""
        if personal_part(ref) is None or not self.from_tenant:
            return False
        return self.personal() is None and self.left_out is not None

    def stop_if_left_out(self, at: Where) -> None:
        """CATALOG_OUTDATED (with the command that fixes it) when `at` is in personal's
        catalog and this call left personal out: a reference to one of its artifacts."""
        if at.personal and at.catalog is None and self.left_out is not None:
            raise self.left_out

    def close(self) -> None:
        if self._personal is not None:
            self._personal.close()
            self._personal = None

    def where(self, ref: str) -> Where:
        """The catalog `ref` points into: personal's for `personal:...` from a tenant (the
        rest of it the key there), else the call's own (at personal, without the prefix)."""
        part = personal_part(ref)
        if part is None:
            return Where(self.own, ref, personal=False)
        if not self.from_tenant:
            return Where(self.own, part, personal=False)
        return Where(self.personal(), part, personal=True)

    def resolve(self, ref: str) -> Found:
        """The artifact `ref` names (see the module)."""
        at = self.where(ref.strip())
        self.stop_if_left_out(at)
        level = PREFIX if at.personal else ""
        return Found(resolve(at.catalog, at.key, level=level), personal=at.personal)

    def find(self, target: str) -> Found | None:
        """The artifact a link's target holds, if it is still there: an id at the call's
        level, or `personal:<id>`."""
        at = self.where(target)
        row = at.catalog.artifact(at.key) if at.catalog is not None else None
        return Found(row, personal=at.personal) if row is not None else None

    def touched(self, artifact_id: str) -> Found | None:
        """The artifact a run of this level's history touched: the level's own, or, from a
        tenant, personal's (a call at personal through `s.personal` is kept in the tenant's
        history), if it is still there."""
        found = self.find(artifact_id)
        if found is None and self.from_tenant and personal_part(artifact_id) is None:
            found = self.find(PREFIX + artifact_id)
        return found

    def made_in(self, found: Found) -> str:
        """Where `found` was made, by name: `main`, or its project's name now (its id when
        the project is gone)."""
        made_in = found.row.made_in
        if made_in == MAIN:
            return MAIN
        cat = self.personal() if found.personal else self.own
        project = cat.artifact(made_in) if cat is not None else None
        return project.name if project is not None else made_in


def resolve(cat: ArtifactCatalog | None, ref: str, *, level: str = "") -> ArtifactRow:
    """An artifact by its id, its unique name in any case (an active one before an archived
    one), or a unique first part of its id, in any case. `level` is the prefix the refusals
    name it with (`personal:`)."""
    key = ref.strip()
    if not key:
        raise invalid("the artifact is empty", "Pass an id or a name (toft artifacts find).")
    rows: list[ArtifactRow] = []
    if cat is not None:
        found = cat.artifact(key.upper())
        if found is not None:
            return found
        rows = cat.named(name_key(key))
        active = [r for r in rows if r.status == "active"]
        rows = active or rows
        if not rows:
            rows = cat.starting(key.upper())
    if len(rows) == 1:
        return rows[0]
    if rows:
        listed = ", ".join(f"{level}{r.id} ({r.type} {level}{r.name})" for r in rows[:5])
        same_name = len({r.name_key for r in rows}) == 1
        how = (
            "Pass its id, or its type and name: --type TYPE --name NAME (toft artifacts get)"
            if same_name
            else "Type more of the id"
        )
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "ARTIFACT_ID_AMBIGUOUS",
            f"several artifacts match {shown(level + key)}",
            f"{how}; it matches {listed}.",
        )
    near = did_you_mean(key, cat.names() if cat is not None else [])
    where = "personal" if level else "here"
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "ARTIFACT_NOT_FOUND",
        f"no artifact {shown(level + key)} {where}",
        f"{near} Find them: toft artifacts find".lstrip() + (" --name personal:" if level else ""),
    )
