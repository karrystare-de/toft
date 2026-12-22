"""The saved pipelines of a call's level: what `pipeline.save`, `load`, `list`, `show`, `diff`
and a rename do, for the operations to call. A handler makes one from its context:
`SavedPipelines(self.context)`.

**Two catalogs.** A pipeline's name and status are its artifact's, in the artifacts catalog;
its revisions are in `PipelineCatalog`, under the artifact's id. The first save registers the
artifact and then keeps the revision, holding the pipeline catalog's write lock over both, so
two saves of a new name make one pipeline. A save that dies between the two leaves an artifact
with no revision, which has a name: a listing shows it and says so, and the next save of that
name completes it.

**What is stored is not trusted.** Loading hashes the stored text before it is read, and
validates the document, so a changed row or one this toft can't run is refused before
anything runs. A listing reads no document, so it never fails on one; it says what a
revision's columns tell (another schema version, an op this toft does not have).

**Levels.** From a tenant, `personal:NAME` is one of personal's, read-only. A document is
given back under the name it was asked for by: a pipeline that was renamed goes by its new
name, and one of personal's by `personal:NAME`, so saving it again from a tenant is refused.

Messages name pipelines, steps, fields and numbers, never what an arg holds. `diff` alone
gives values: they are its answer to the owner, so its operation lets run history keep the
names and how many changes there are (`history_keys`), never the changes."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, cast

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.personal import (
    OUTDATED,
    PERSONAL,
    PREFIX,
    LevelName,
    from_tenant,
    level_catalog,
    level_name,
    personal_part,
    read_levels,
    refuse_change,
)
from toft.core.search import check_limit
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext
from toft_pipeline._common import is_name
from toft_pipeline.catalog import PipelineCatalog, RevisionRow
from toft_pipeline.diff import Change, changes
from toft_pipeline.document import (
    PIPELINE_SCHEMA_VERSION,
    PipelineDocument,
    Step,
    digest,
    read_json,
    unknown_fields,
)
from toft_pipeline.ops import OPS

ARTIFACT_TYPE = "pipeline"
SHOWN_REVISIONS = 20  # of a pipeline, unless `show` is asked for more
FIND = "toft artifacts find --type pipeline"
# opens personal's catalog where it can be written, which brings it up to date
UPGRADE = f"toft --tenant {PERSONAL} pipeline list"
_EVERY = 1_000_000  # artifacts.find's limit: every pipeline a level has


@dataclass(frozen=True, kw_only=True)
class SavedRevision:
    """What a save kept: the pipeline (its artifact's id and its name), the revision that
    holds the document, and whether the save made it (`new`)."""

    id: str
    name: str
    rev: int
    sha256: str
    saved_at: str
    new: bool


@dataclass(frozen=True, kw_only=True)
class LoadedPipeline:
    """A saved revision, validated: its document, under the name the pipeline has now. `sha256`
    is of the text as it was saved, so it is the revision's, not always the document's: that
    one may have another name, and lacks the fields this toft does not know (`warnings`)."""

    id: str
    name: str
    rev: int
    sha256: str
    saved_at: str
    document: PipelineDocument
    warnings: tuple[Issue, ...] = ()


@dataclass(frozen=True, kw_only=True)
class PipelineLine:
    """A pipeline as a listing shows it: its latest revision, or why it can't be loaded
    (`problem`), as far as that is known without reading its document."""

    id: str
    name: str
    rev: int | None
    description: str | None
    saved_at: str | None
    problem: str | None


@dataclass(frozen=True, kw_only=True)
class Listing:
    pipelines: tuple[PipelineLine, ...]
    warnings: tuple[Issue, ...] = ()


@dataclass(frozen=True, kw_only=True)
class StepLine:
    """A step in a few words: its op, the steps it takes rows from, and the sha256 of its SQL
    when it holds one."""

    id: str
    op: str
    inputs: tuple[str, ...]
    sql_sha256: str | None = None


@dataclass(frozen=True, kw_only=True)
class RevisionLine:
    """A revision with its steps (None when its document can't be read), and why it can't be
    loaded, if it can't (`problem`)."""

    rev: int
    sha256: str
    saved_at: str
    description: str | None
    steps: tuple[StepLine, ...] | None
    problem: str | None


@dataclass(frozen=True, kw_only=True)
class ShownPipeline:
    """A pipeline with its revisions, the newest first: `count` there are, and `revisions`
    holds as many as were asked for. `latest` is the one loading its name gives."""

    id: str
    name: str
    latest: int
    count: int
    revisions: tuple[RevisionLine, ...]


@dataclass(frozen=True, kw_only=True)
class PipelineDiff:
    """What changed from revision `a` of a pipeline to revision `b`."""

    id: str
    name: str
    a: int
    b: int
    changes: tuple[Change, ...]


class SavedPipelines:
    """The saved pipelines a handler reaches from its call's level (see the module)."""

    def __init__(self, context: HandlerContext) -> None:
        self.context = context
        self.tenant = cast(TenantContext, context.tenant)  # every pipeline operation needs one
        self.from_tenant = from_tenant(self.tenant)

    # -- changes -----------------------------------------------------------------------------

    def save(self, given: PipelineDocument | Mapping[str, Any]) -> SavedRevision:
        """Validate a document and keep it as a revision of the pipeline it names, the latest
        from now on. The first of a name makes the pipeline and its artifact. A document the
        pipeline has kept before is that revision again: nothing new is stored. A field no
        document has is refused, as is anything `validate` refuses."""
        if isinstance(given, PipelineDocument):
            document = given
        else:
            document = PipelineDocument.from_dict(given, strict=True)
        at = self._name(document.name)
        refuse_change(at.personal, "pipeline.save")
        document = _named(document, at.name)
        document.validate()
        with PipelineCatalog.for_tenant(self.tenant) as catalog, catalog.transaction():
            # the lock first: another save of this name waits, and then finds the artifact
            pipeline_id = self._active(self._artifacts(at)) or self._register(at.name)
            row, new = catalog.keep(pipeline_id, document)
        return SavedRevision(
            id=pipeline_id,
            name=at.name,
            rev=row.rev,
            sha256=row.sha256,
            saved_at=row.saved_at,
            new=new,
        )

    def rename(self, name: str, to: str) -> str:
        """Give a pipeline another name, in the artifacts catalog; its id. Its revisions are
        not touched. A name another active pipeline has is ARTIFACT_EXISTS."""
        at, target = self._name(name), self._name(to)
        refuse_change(at.personal or target.personal, "pipeline.rename")
        pipeline_id = self._found(at)
        self.context.dispatch("artifacts.rename", id=pipeline_id, name=target.name)
        return pipeline_id

    # -- reads -------------------------------------------------------------------------------

    def load(self, name: str, rev: int | None = None) -> LoadedPipeline:
        """The pipeline's latest revision, or revision `rev`, fit to run. A stored text that is
        not the one saved is PIPELINE_CORRUPT, and a document that doesn't validate (any
        more) INVALID_PIPELINE."""
        at = self._name(name)
        pipeline_id = self._found(at)
        with self._catalog(at, pipeline_id) as catalog:
            row = self._revision(catalog, at, pipeline_id, rev)
            data, document = _read(catalog, row, at.shown)
        with _about(row, at.shown):
            document.validate()
        return LoadedPipeline(
            id=pipeline_id,
            name=at.shown,
            rev=row.rev,
            sha256=row.sha256,
            saved_at=row.saved_at,
            document=_named(document, at.shown),
            warnings=_ignored(data, row, at.shown),
        )

    def listing(self) -> Listing:
        """The active pipelines by name: the level's own, then, from a tenant, personal's. An
        archived or superseded one is left out, as artifacts leaves it out."""
        lines: list[PipelineLine] = []
        warnings: list[Issue] = []
        for level in read_levels(PipelineCatalog, self.tenant, UPGRADE, "pipelines"):
            if why := level.left_out:
                warnings.append(Issue(why.code, why.message, why.hint))
                continue
            held = self._artifacts(LevelName("", level.personal), status="active", into=warnings)
            rows = level.catalog.every_latest() if level.catalog is not None else {}
            for artifact in sorted(held, key=lambda a: a["name"]):
                lines.append(_line(artifact, rows.get(_bare(artifact["id"]))))
        return Listing(pipelines=tuple(lines), warnings=tuple(warnings))

    def show(self, name: str, limit: int = SHOWN_REVISIONS) -> ShownPipeline:
        """The pipeline's newest revisions, up to `limit`, each with its steps' ops and
        inputs. One that can't be read or loaded is shown with why."""
        check_limit(limit)
        at = self._name(name)
        pipeline_id = self._found(at)
        with self._catalog(at, pipeline_id) as catalog:
            latest = catalog.latest(_bare(pipeline_id))
            if latest is None:
                raise _no_revision(at, pipeline_id)
            rows = catalog.revisions(_bare(pipeline_id), min(limit, _EVERY))
            return ShownPipeline(
                id=pipeline_id,
                name=at.shown,
                latest=latest,
                count=len(catalog.numbers(_bare(pipeline_id))),
                revisions=tuple(_revision_line(catalog, row, at.shown) for row in rows),
            )

    def diff(self, name: str, a: int, b: int) -> PipelineDiff:
        """What changed from revision `a` to revision `b`. They need not validate: a pipeline
        this toft can't run any more is still compared."""
        at = self._name(name)
        pipeline_id = self._found(at)
        with self._catalog(at, pipeline_id) as catalog:
            rows = [self._revision(catalog, at, pipeline_id, rev) for rev in (a, b)]
            before, after = (_with_ids(*_read(catalog, row, at.shown)) for row in rows)
        return PipelineDiff(id=pipeline_id, name=at.shown, a=a, b=b, changes=changes(before, after))

    # -- which pipeline ------------------------------------------------------------------------

    def _name(self, text: str) -> LevelName:
        return level_name(text, "the pipeline's name", from_tenant=self.from_tenant)

    def _artifacts(
        self, at: LevelName, *, status: str = "all", into: list[Issue] | None = None
    ) -> list[dict[str, Any]]:
        """The artifacts of the pipeline `at` names, or, with no name, of every one of its
        level, the newest change first. An outdated personal gives none: a warning in `into`,
        or without one CATALOG_OUTDATED."""
        exact = {"name": at.shown, "exact": True} if at.name else {"name": at.shown or None}
        result = self.context.dispatch(
            "artifacts.find", type=ARTIFACT_TYPE, status=status, limit=_EVERY, **exact
        )
        for warning in result.warnings:
            if into is None and warning.code == OUTDATED:
                raise HandlerError(
                    ErrorCategory.UNSUPPORTED, OUTDATED, warning.message, warning.hint
                )
        if into is not None:
            into.extend(result.warnings)
        return list(result.report["artifacts"])

    @staticmethod
    def _active(artifacts: Iterable[Mapping[str, Any]]) -> str | None:
        """The id of the active one: a name is that of one active pipeline at most."""
        return next((str(a["id"]) for a in artifacts if a["status"] == "active"), None)

    def _register(self, name: str) -> str:
        made = self.context.dispatch("artifacts.register", type=ARTIFACT_TYPE, name=name)
        return str(made.report["id"])

    def _found(self, at: LevelName) -> str:
        """The id of the active pipeline `at` names; PIPELINE_NOT_FOUND, saying what became of
        one archived or superseded, or with the closest name."""
        held = self._artifacts(at)
        pipeline_id = self._active(held)
        if pipeline_id is None:
            raise _inactive(at, held[0]) if held else self._unknown(at)
        return pipeline_id

    def _unknown(self, at: LevelName) -> HandlerError:
        ignored: list[Issue] = []  # an outdated personal: the hint can't read it
        theirs = LevelName(at.name, personal=True)
        if (
            self.from_tenant
            and not at.personal
            and self._active(self._artifacts(theirs, into=ignored))
        ):
            near = f"Did you mean `{theirs.shown}`?"
        else:
            level = LevelName("", at.personal)
            held = self._artifacts(level, status="active", into=ignored)
            near = did_you_mean(at.shown, [str(a["name"]) for a in held])
        where = "in personal" if at.personal else "here"
        listed = f"{FIND} --name {PREFIX}" if at.personal else FIND
        return _not_found(
            f"there is no pipeline `{at.shown}` {where}", f"{near} List them: {listed}".lstrip()
        )

    # -- which revision ------------------------------------------------------------------------

    def _catalog(self, at: LevelName, pipeline_id: str) -> PipelineCatalog:
        """The catalog the pipeline's revisions are in, for the caller to open and close."""
        catalog = level_catalog(PipelineCatalog, self.tenant, UPGRADE, personal=at.personal)
        if catalog is None:
            raise _no_revision(at, pipeline_id)
        return catalog

    def _revision(
        self, catalog: PipelineCatalog, at: LevelName, pipeline_id: str, rev: int | None
    ) -> RevisionRow:
        """Revision `rev`, or the latest; PIPELINE_NOT_FOUND, listing those there are."""
        bare = _bare(pipeline_id)
        latest = catalog.latest(bare)
        if latest is None:
            raise _no_revision(at, pipeline_id)
        row = catalog.revision(bare, latest if rev is None else rev)
        if row is not None:
            return row
        numbers = _ranges(catalog.numbers(bare))
        if rev is None:
            raise _corrupt(
                f"the pipeline `{at.shown}`: {_gone(latest)}",
                f"Load another by its number (it has {numbers}), or save the document again.",
            )
        raise _not_found(
            f"the pipeline `{at.shown}` has no revision {rev}", f"Its revisions: {numbers}."
        )


def _named(document: PipelineDocument, name: str) -> PipelineDocument:
    return document if document.name == name else dataclasses.replace(document, name=name)


def _bare(pipeline_id: str) -> str:
    """The id as its own level's catalogs keep it: without `personal:`."""
    return personal_part(pipeline_id) or pipeline_id


# -- one revision, read ----------------------------------------------------------------------


def _read(
    catalog: PipelineCatalog, row: RevisionRow, name: str
) -> tuple[dict[str, Any], PipelineDocument]:
    """A revision's JSON and the document read from it. Its bytes are hashed first: another
    text than was saved is PIPELINE_CORRUPT."""
    stored = catalog.document(row)
    text = _text(stored) if digest(stored) == row.sha256 else None
    if text is None:
        others = [n for n in catalog.numbers(row.pipeline_id) if n != row.rev]
        load = f"load another revision ({_ranges(others)}), " if others else ""
        raise _corrupt(
            f"{_which(row, name)} is not the text that was saved: it does not match its sha256",
            f"Something outside toft changed it. Save the same document again to put it back, "
            f"{load}or restore the catalog from a backup (toft backup restore NAME).",
        )
    with _about(row, name):
        data = read_json(text)
        return data, PipelineDocument.from_dict(data)


def _with_ids(data: dict[str, Any], document: PipelineDocument) -> dict[str, Any]:
    """The JSON with the id of every step: a save always writes them, a hand may not."""
    pairs = zip(data["steps"], document.steps, strict=True)
    return {**data, "steps": [{**step, "id": read.id} for step, read in pairs]}


def _text(stored: bytes) -> str | None:
    try:
        return stored.decode("utf-8")
    except UnicodeDecodeError:  # never toft's: its text and its sha256 were both changed
        return None


@contextmanager
def _about(row: RevisionRow, name: str) -> Iterator[None]:
    """Say which revision a refusal of its document is about."""
    try:
        yield
    except HandlerError as exc:
        message = f"{_which(row, name)}: {exc.message}"
        raise HandlerError(exc.category, exc.code, message, exc.hint) from None


def _which(row: RevisionRow, name: str) -> str:
    return f"revision {row.rev} of the pipeline `{name}`"


def _ignored(data: Mapping[str, Any], row: RevisionRow, name: str) -> tuple[Issue, ...]:
    """A warning when the document has fields this toft does not know: reading leaves them
    out, and a save of what was read would lose them."""
    fields = [str(field) for field in unknown_fields(data)]
    if not fields:
        return ()
    listed = ", ".join(fields[:5]) + (", ..." if len(fields) > 5 else "")
    return (
        Issue(
            "PIPELINE_FIELDS_IGNORED",
            f"{_which(row, name)} has fields this toft does not know, and ignores: {listed}",
            "A newer toft saved it. Upgrade toft before you run it or save it again: a save "
            "from here leaves them out.",
        ),
    )


# -- what a listing and a show say of one ------------------------------------------------------


def _line(artifact: Mapping[str, Any], held: tuple[int, RevisionRow | None] | None) -> PipelineLine:
    latest, row = held if held is not None else (None, None)
    return PipelineLine(
        id=artifact["id"],
        name=artifact["name"],
        rev=latest,
        description=row.description if row is not None else None,
        saved_at=row.saved_at if row is not None else None,
        problem=_problem(latest, row),
    )


def _problem(latest: int | None, row: RevisionRow | None) -> str | None:
    """Why the latest revision can't be loaded, as far as its columns tell."""
    if latest is None:
        return "it has no revision (its first save has not finished): save it again"
    if row is None:
        return _gone(latest)
    if row.schema_version != PIPELINE_SCHEMA_VERSION:
        return (
            f"another toft saved it: its schema version is {row.schema_version}, and this toft "
            f"reads {PIPELINE_SCHEMA_VERSION}"
        )
    unknown = [op for op in row.ops if op not in OPS]
    if unknown:
        named = ", ".join(f"`{op}`" for op in unknown if is_name(op))
        return f"it uses ops this toft does not have: {named}".rstrip(": ")
    return None


def _gone(latest: int) -> str:
    return f"its latest revision, {latest}, is gone"


def _revision_line(catalog: PipelineCatalog, row: RevisionRow, name: str) -> RevisionLine:
    steps, problem = None, None
    try:
        document = _read(catalog, row, name)[1]
        steps = tuple(_step_line(step) for step in document.steps)
        document.validate()
    except HandlerError as exc:
        problem = f"{exc.code}: {exc.message}"
    return RevisionLine(
        rev=row.rev,
        sha256=row.sha256,
        saved_at=row.saved_at,
        description=row.description,
        steps=steps,
        problem=problem,
    )


def _step_line(step: Step) -> StepLine:
    op = OPS.get(step.op)
    sql = step.args.get(op.sql) if op is not None and op.sql is not None else None
    sha256 = digest(sql.encode("utf-8")) if isinstance(sql, str) else None
    return StepLine(id=str(step.id), op=step.op, inputs=step.inputs, sql_sha256=sha256)


# -- refusals ----------------------------------------------------------------------------------


def _not_found(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.NOT_FOUND, "PIPELINE_NOT_FOUND", message, hint)


def _corrupt(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.RESOURCE, "PIPELINE_CORRUPT", message, hint)


def _inactive(at: LevelName, artifact: Mapping[str, Any]) -> HandlerError:
    """The pipeline `at` names is archived or superseded, so its name is free: it is loaded
    again once it is active."""
    change = "toft --tenant personal artifacts" if at.personal else "toft artifacts"
    bare = _bare(artifact["id"])
    see = f"{change} get {bare} shows what replaced it. "
    return _not_found(
        f"the pipeline `{at.shown}` is {artifact['status']}",
        (see if artifact["status"] == "superseded" else "")
        + f"Make it active again: {change} set_status {bare} active",
    )


def _no_revision(at: LevelName, pipeline_id: str) -> HandlerError:
    change = "toft --tenant personal artifacts" if at.personal else "toft artifacts"
    return _not_found(
        f"the pipeline `{at.shown}` has no revision: its first save has not finished",
        "Save it again, which completes it, or archive it: "
        f"{change} set_status {_bare(pipeline_id)} archived",
    )


def _ranges(numbers: Iterable[int]) -> str:
    """Revision numbers in a few words: `1-7, 9`."""
    runs: list[list[int]] = []
    for number in numbers:
        if runs and number == runs[-1][1] + 1:
            runs[-1][1] = number
        else:
            runs.append([number, number])
    return ", ".join(f"{a}-{b}" if b > a else str(a) for a, b in runs)
