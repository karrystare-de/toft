"""The saved pipelines of a call's level: what `pipeline.save`, `load`, `list`, `show`, `diff`
and a rename do, for the operations to call. A handler makes one from its context:
`SavedPipelines(self.context)`.

**Two catalogs.** A pipeline's name and status are its artifact's, in the artifacts catalog;
its revisions are in `PipelineCatalog`, under the artifact's id. The first save registers the
artifact, and then keeps the revision, holding the pipeline catalog's write lock for that alone.
Two saves of a new name make one pipeline: the artifacts catalog takes a name once, and the save
that comes second uses the artifact that is there (`toft.dispatch.named`). A first save that
fails, or whose process dies, between the two leaves an artifact with no revision, which has a
name: a listing shows it and says so, and the next save of that name completes it.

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
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast

from toft.contracts import Issue, json_value
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.personal import (
    PERSONAL,
    PREFIX,
    LevelName,
    level_catalog,
    level_name,
    read_levels,
    refuse_change,
)
from toft.core.search import check_limit
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext
from toft.dispatch.named import NamedArtifact, NamedArtifacts, ranges
from toft_pipeline import report
from toft_pipeline._common import is_name, refused
from toft_pipeline.catalog import (
    INTERRUPTED,
    RUNNING,
    LastRun,
    PipelineCatalog,
    RevisionRow,
    RunRow,
)
from toft_pipeline.dates import is_date, own_text
from toft_pipeline.diff import Change, changes
from toft_pipeline.document import (
    PipelineDocument,
    Step,
    digest,
    read_json,
    refuse_version,
    unknown_fields,
)
from toft_pipeline.inputs import IN_PERSONAL, UNREAD, Inputs, in_words, inputs_of
from toft_pipeline.ops import OPS
from toft_pipeline.own_runtime import ARTIFACT_TYPE, refuse_conflict, runs_in
from toft_pipeline.touches import touched
from toft_pipeline.validation import source_binds

SHOWN_REVISIONS = 20  # of a pipeline, unless `show` is asked for more
LIST = "toft artifacts find --type pipeline"  # the level's own
LIST_PERSONAL = f"{LIST} --name {PREFIX}"
# opens personal's catalog where it can be written, which brings it up to date
UPGRADE = f"toft --tenant {PERSONAL} pipeline list"
_RESTORE = "restore the level from a backup (toft backup restore NAME)"
_EVERY_RUN = 1_000_000  # more than a pipeline has


@dataclass(frozen=True, kw_only=True)
class SavedRevision:
    """What a save kept: the pipeline (its artifact's id and its name), the revision that
    holds the document, whether the save made it (`new`), and whether another one is the latest
    than before (`changed`)."""

    id: str
    name: str
    rev: int
    sha256: str
    saved_at: str
    new: bool
    changed: bool
    warnings: tuple[Issue, ...] = ()


@dataclass(frozen=True, kw_only=True)
class LoadedPipeline:
    """A saved revision: its document, under the name the pipeline has now. `sha256` is of the
    text as it was saved, so it is the revision's, not always the document's: that one may have
    another name, and lacks the fields this toft does not know (`unread`). `latest` is the number
    of the revision that loading its name gives. `warnings` tell of the unread fields, and why a
    document that does not validate any more can be read, and not run."""

    id: str
    name: str
    rev: int
    latest: int | None
    sha256: str
    saved_at: str
    document: PipelineDocument
    unread: tuple[str, ...] = ()
    warnings: tuple[Issue, ...] = ()


@dataclass(frozen=True, kw_only=True)
class PipelineLine:
    """A pipeline as a listing shows it: its latest revision, or why it can't be loaded
    (`problem`, with the code loading it gives and a hint), as far as that is known without
    reading its document; its last real run, None when it never ran; and what is known of its
    `inputs` (`toft_pipeline.inputs`) when that was asked for: in a line for people, and all of it,
    by kind and by name, for programs (`inputs_detail`)."""

    id: str
    name: str
    rev: int | None
    description: str | None
    saved_at: str | None
    problem: Issue | None
    last_run: str | None = None
    last_status: str | None = None
    last_started: str | None = None
    inputs: str | None = None
    inputs_detail: Inputs | None = None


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
    loaded, if it can't (`problem`: what loading it is refused with)."""

    rev: int
    sha256: str
    saved_at: str
    description: str | None
    steps: tuple[StepLine, ...] | None
    problem: Issue | None


@dataclass(frozen=True, kw_only=True)
class ShownStep(StepLine):
    """A step with what its op is given: its args, without the SQL it is known by the sha256
    of; None for an op this toft does not have, which can't say which arg that is. Of what is
    outside the pipeline it names the lake table it `reads`, the one it `writes` and the saved
    `query` it runs. `makes` is what it keeps for the steps after it, as they name it: `:ids`, or
    `big` for a temporary table, which a step may have among its `inputs`."""

    args: Mapping[str, Any] | None
    reads: str | None
    writes: str | None
    query: str | None
    makes: str | None


@dataclass(frozen=True, kw_only=True)
class VariableLine:
    """A variable, or a bind of a source (`kind`), with its value in the document; `required`: it
    has none, so each run gives it one. A slice's has none either, and no run needs to give it one:
    its rows do. A bind that two steps give other values has a line for each. `is_date`: a run gives
    it a day or a date word, and nothing else (`toft_pipeline.dates.is_date`)."""

    name: str
    kind: str
    value: Any
    required: bool
    is_date: bool


@dataclass(frozen=True, kw_only=True)
class ShownPipeline:
    """A pipeline: revision `rev` of it, as its steps and variables say it, with `graph`, a line
    for each step and what it takes; then its revisions, the newest first. `count` there are,
    and `revisions` holds as many as were asked for, with the latest and `rev` among them.
    `latest` is the one loading its name gives; `problem` says why there is none, when it was
    lost. `runs_in` says where a run of revision `rev` runs, `main` or `runtime`, and `runtime` is
    the one its document names, if it does. A revision that can't be read has no steps here, and
    its own `problem` says why."""

    id: str
    name: str
    rev: int | None
    latest: int | None
    count: int
    description: str | None
    runs_in: str | None
    runtime: str | None
    graph: str
    steps: tuple[ShownStep, ...]
    variables: tuple[VariableLine, ...]
    revisions: tuple[RevisionLine, ...]
    problem: Issue | None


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
        self.named = NamedArtifacts(
            context, ARTIFACT_TYPE, "PIPELINE_NOT_FOUND", LIST, personal_listing=LIST_PERSONAL
        )

    # -- changes -----------------------------------------------------------------------------

    def save(self, given: Mapping[str, Any], *, new_only: bool = False) -> SavedRevision:
        """Validate a document and keep it as a revision of the pipeline it names, the latest
        from now on. The first of a name makes the pipeline and its artifact. A document the
        pipeline has kept before is that revision again: nothing new is stored. A field no
        document has is refused, as is anything `validate` refuses. What its steps name and others
        may change is pinned first (`Op.pin`): a saved query, at the revision it is at now. With
        `new_only` a name that a pipeline has is PIPELINE_EXISTS, and nothing is kept."""
        name, document, moved = self._to_save(given)
        # the catalog opens first: one that can't registers no name
        with (
            PipelineCatalog.for_tenant(self.tenant) as catalog,
            self.named.for_save(name) as pipeline,
            catalog.transaction(),
        ):
            # read under the lock: another save may have completed a name that was just made
            was = catalog.latest(pipeline.id)
            taken = new_only and was is not None
            kept = None if taken else catalog.keep(pipeline.id, document)
        if kept is None:  # after the block, whose hint is for a name not completed
            raise _exists(name)
        row, new = kept
        return SavedRevision(
            id=row.pipeline_id,
            name=name.name,
            rev=row.rev,
            sha256=row.sha256,
            saved_at=row.saved_at,
            new=new,
            changed=row.rev != was,
            warnings=moved,
        )

    def look(
        self, given: Mapping[str, Any], *, new_only: bool = False
    ) -> tuple[dict[str, Any], tuple[Issue, ...]]:
        """What `save` would do and warn of, or its refusal: nothing is kept, and no name is
        registered."""
        name, document, moved = self._to_save(given)
        found, sha256 = self.named.look(name), document.sha256()
        rev, kept = 1, None
        if found is not None:
            catalog = level_catalog(PipelineCatalog, self.tenant, UPGRADE, personal=False)
            if catalog is not None:
                with catalog:
                    if new_only and catalog.latest(found.id) is not None:
                        raise _exists(name)
                    rev, kept = catalog.next_rev(found.id), catalog.holding(found.id, sha256)
        return {
            "id": found.id if found is not None else None,
            "name": name.name,
            "rev": kept if kept is not None else rev,
            "sha256": sha256,
            "new": kept is None,
        }, moved

    def _to_save(
        self, given: Mapping[str, Any]
    ) -> tuple[LevelName, PipelineDocument, tuple[Issue, ...]]:
        """The name a document is saved under and the document with its pins, once it is fit to be
        saved, and what moved since the latest revision. One that could never run, as no runtime
        can have what it needs, is ENV_CONFLICT."""
        document = PipelineDocument.from_dict(given, strict=True)
        name = self._name(document.name)
        refuse_change(name.personal, "pipeline.save")
        document = _under(document, name.name)
        document.validate()
        document, moved = self._pinned(document, name)
        refuse_conflict(document, self.context)
        return name, document, moved

    def _pinned(
        self, document: PipelineDocument, name: LevelName
    ) -> tuple[PipelineDocument, tuple[Issue, ...]]:
        """The document with what each step pins, and what moved since the latest revision."""
        pins = {step.id: pin for step in document.steps if (pin := OPS[step.op].pin) is not None}
        if not pins:
            return document, ()

        def ask(operation: str, /, **params: Any) -> Mapping[str, Any]:
            return self.context.dispatch(operation, **params).report

        before, steps, moved = self._latest_args(name), [], []
        for step in document.steps:
            pin, op = pins.get(step.id), OPS[step.op]
            if pin is not None:
                who = f"step `{step.id}` ({op.name})"
                try:
                    kept, said = pin(step.read, before.get(step.id, {}), ask)
                except HandlerError as exc:
                    raise HandlerError(
                        exc.category, exc.code, f"{who}: {exc.message}", exc.hint
                    ) from None
                step = dataclasses.replace(step, args={**step.args, **kept})
                if said is not None:
                    moved.append(dataclasses.replace(said, message=f"{who}: {said.message}"))
            steps.append(step)
        return dataclasses.replace(document, steps=tuple(steps)), tuple(moved)

    def _latest_args(self, name: LevelName) -> Mapping[Any, Mapping[str, Any]]:
        """The args of each step in the pipeline's latest revision, by the step's id; none of a
        pipeline that is new, or whose revision can't be read."""
        pipeline = self.named.active(name)
        if pipeline is None:
            return {}
        with PipelineCatalog.for_tenant(self.tenant) as catalog:
            latest = catalog.latest(pipeline.id)
            row = None if latest is None else catalog.revision(pipeline.id, latest)
            document = None if row is None else _readable(catalog, row, pipeline)
        return {} if document is None else {step.id: step.args for step in document.steps}

    def rename(self, name: str, to: str) -> tuple[str, str]:
        """Give a pipeline another name, in the artifacts catalog; its id, and that name. Its
        revisions are not touched. A name another active pipeline has is ARTIFACT_EXISTS."""
        new = self._name(to)
        return self.named.rename(self._name(name), new).id, new.name

    # -- reads -------------------------------------------------------------------------------

    def refuse_personal(self, name: str) -> None:
        """PERSONAL_NOT_COPIED for the name of one of personal's, to run it in a tenant: a
        tenant's runs use only its own, so changing personal's changes none of them."""
        named = self._name(name)
        if named.personal:
            raise self.named.not_copied(named)

    def load(self, name: str, rev: int | None = None) -> LoadedPipeline:
        """The pipeline's latest revision, or revision `rev`. A stored text that is not the one
        saved is PIPELINE_CORRUPT. A document that doesn't validate (any more) is given with a
        warning: no rule that came later takes what was saved from whoever saved it."""
        pipeline = self.named.found(self._name(name))
        shown = pipeline.name.shown
        with self._catalog(pipeline) as catalog:
            row = self._revision(catalog, pipeline, rev)
            latest = catalog.latest(pipeline.id)
            data, document = _read(catalog, row, pipeline)
        unread = tuple(str(field) for field in unknown_fields(data))
        warnings = ignored(shown, row.rev, unread)
        try:
            with about(shown, row.rev):
                document.validate()
        except HandlerError as exc:
            warnings += (Issue(exc.code, exc.message, exc.hint),)
        return LoadedPipeline(
            id=pipeline.shown_id,
            name=shown,
            rev=row.rev,
            latest=latest,
            sha256=row.sha256,
            saved_at=row.saved_at,
            document=_under(document, shown),
            unread=unread,
            warnings=warnings,
        )

    def listing(self, *, inputs: bool = False) -> Listing:
        """The active pipelines by name: the level's own, then, from a tenant, personal's. An
        archived or superseded one is left out, as artifacts leaves it out. With `inputs` each
        says whether what it reads is newer than its last good run."""
        lines: list[PipelineLine] = []
        warnings: list[Issue] = []
        for level in read_levels(PipelineCatalog, self.tenant, UPGRADE, "pipelines"):
            if why := level.left_out:
                warnings.append(Issue(why.code, why.message, why.hint))
                continue
            pipelines, left_out = self.named.every(personal=level.personal)
            warnings.extend(left_out)
            catalog = level.catalog
            rows = catalog.every_latest() if catalog is not None else {}
            runs = catalog.every_recent_run(1) if catalog is not None else {}
            found: list[PipelineLine] = []
            for pipeline in sorted(pipelines, key=lambda p: p.name.name):
                line = self._line(catalog, pipeline, *rows.get(pipeline.id, (None, None)))
                last = next(iter(runs.get(pipeline.id, ())), None)
                found.append(self._with_last_run(line, last, level.personal))
            lines += found if not inputs else self._with_inputs(found, catalog, level.personal)
        return Listing(pipelines=tuple(lines), warnings=tuple(warnings))

    def _with_inputs(
        self, lines: Sequence[PipelineLine], catalog: PipelineCatalog | None, personal: bool
    ) -> list[PipelineLine]:
        known: Mapping[str, Inputs] = {}
        if catalog is not None and not personal:
            rows = catalog.every_latest()
            read = [(one, catalog.steps(rows.get(one.id, (None, None))[1])) for one in lines]
            known = inputs_of(self.context, catalog, read)
        other, now = IN_PERSONAL if personal else UNREAD, datetime.now(UTC)
        told = [(one, known.get(one.id, other)) for one in lines]
        return [
            dataclasses.replace(one, inputs=in_words(inputs, now), inputs_detail=inputs)
            for one, inputs in told
        ]

    def _line(
        self,
        catalog: PipelineCatalog | None,
        pipeline: NamedArtifact,
        latest: int | None,
        row: RevisionRow | None,
    ) -> PipelineLine:
        problem = None
        try:
            if row is None:
                raise self._no_latest(catalog, pipeline)
            _refuse_by_columns(row, pipeline)
        except HandlerError as exc:
            problem = Issue.from_error(exc)
        return PipelineLine(
            id=pipeline.shown_id,
            name=pipeline.name.shown,
            rev=latest,
            description=row.description if row is not None else None,
            saved_at=row.saved_at if row is not None else None,
            problem=problem,
        )

    def _with_last_run(
        self, line: PipelineLine, run: LastRun | None, personal: bool
    ) -> PipelineLine:
        if run is None:
            return line
        status = self.standing(run.run_id, run.status, personal)[0]
        return dataclasses.replace(
            line, last_run=run.run_id, last_status=status, last_started=run.started_at
        )

    def standing(self, run_id: str, status: str, personal: bool) -> tuple[str, Any]:
        """How a run stands, and what a job of it has done so far, as it says itself (None: it
        is no job that runs). The index says `running` of one whose process was killed too, until
        a session finishes what that one left; run history tells them apart. It keeps no run of
        personal's for a tenant."""
        if status != RUNNING or personal:
            return status, None
        try:
            shown = self.context.read("runs.show", run_id=run_id).report
        except HandlerError as exc:
            return (INTERRUPTED if exc.code == "RUN_NOT_FOUND" else status), None
        return str(shown["status"]), shown.get("progress")

    def runs(self, name: str, limit: int) -> tuple[str, str, list[RunRow]]:
        """The pipeline's id and name, and its real runs, the newest first, up to `limit`."""
        pipeline = self.named.found(self._name(name))
        with self._catalog(pipeline) as catalog:
            rows = catalog.runs(pipeline.id, min(limit, _EVERY_RUN))
        personal = pipeline.name.personal
        return pipeline.shown_id, pipeline.name.shown, [self.now(row, personal) for row in rows]

    def now(self, row: RunRow, personal: bool) -> RunRow:
        """A run as it stands. What a job's steps did is in the index once it is over: until then
        the job says it."""
        status, progress = self.standing(row.run_id, row.status, personal)
        if not isinstance(progress, Mapping):
            return dataclasses.replace(row, status=status)
        steps, writes = report.kept(progress)
        return dataclasses.replace(row, status=status, steps=tuple(steps), writes=tuple(writes))

    def show(
        self, name: str, rev: int | None = None, limit: int = SHOWN_REVISIONS
    ) -> ShownPipeline:
        """Revision `rev` of the pipeline (its latest) with its steps as they run, and its newest
        revisions, up to `limit`, each with its steps' ops and inputs. One that can't be read or
        loaded is shown with why."""
        check_limit(limit)
        pipeline = self.named.found(self._name(name))
        with self._catalog(pipeline) as catalog:
            numbers = catalog.numbers(pipeline.id)
            if not numbers:
                raise self._no_latest(catalog, pipeline)
            rows = catalog.revisions(pipeline.id, min(limit, len(numbers)))
            latest = catalog.latest(pipeline.id)
            loaded = None if latest is None else catalog.revision(pipeline.id, latest)
            row = loaded if rev is None else self._revision(catalog, pipeline, rev)
            rows += [one for one in dict.fromkeys((row, loaded)) if one and one not in rows]
            rows.sort(key=lambda one: one.rev, reverse=True)
            document = None if row is None else _readable(catalog, row, pipeline)
            return ShownPipeline(
                id=pipeline.shown_id,
                name=pipeline.name.shown,
                rev=None if row is None else row.rev,
                latest=latest,
                count=len(numbers),
                description=None if document is None else document.description,
                runs_in=None if document is None else runs_in(document),
                runtime=None if document is None else document.runtime,
                graph="" if document is None else "\n".join(document.graph()),
                steps=() if document is None else tuple(map(_shown_step, document.shown_order())),
                variables=() if document is None else _variables(document),
                revisions=tuple(_revision_line(catalog, row, pipeline) for row in rows),
                problem=None if loaded else Issue.from_error(self._no_latest(catalog, pipeline)),
            )

    def diff(self, name: str, a: int, b: int) -> PipelineDiff:
        """What changed from revision `a` to revision `b`. They need not validate: a pipeline
        this toft can't run any more is still compared."""
        pipeline = self.named.found(self._name(name))
        shown = pipeline.name.shown
        with self._catalog(pipeline) as catalog:
            rows = [self._revision(catalog, pipeline, rev) for rev in (a, b)]
            before, after = (_with_ids(*_read(catalog, row, pipeline)) for row in rows)
        return PipelineDiff(
            id=pipeline.shown_id, name=shown, a=a, b=b, changes=changes(before, after)
        )

    # -- which pipeline ------------------------------------------------------------------------

    def _name(self, text: str) -> LevelName:
        return level_name(text, "the pipeline's name", from_tenant=self.named.from_tenant)

    # -- which revision ------------------------------------------------------------------------

    def _catalog(self, pipeline: NamedArtifact) -> PipelineCatalog:
        """The catalog the pipeline's revisions are in, for the caller to open and close."""
        personal = pipeline.name.personal
        catalog = level_catalog(PipelineCatalog, self.tenant, UPGRADE, personal=personal)
        if catalog is None:
            raise self._no_latest(None, pipeline)
        return catalog

    def _revision(
        self, catalog: PipelineCatalog, pipeline: NamedArtifact, rev: int | None
    ) -> RevisionRow:
        """Revision `rev`, or the latest; PIPELINE_NOT_FOUND, listing those there are."""
        wanted = catalog.latest(pipeline.id) if rev is None else rev
        row = None if wanted is None else catalog.revision(pipeline.id, wanted)
        if row is not None:
            return row
        numbers = catalog.numbers(pipeline.id)
        if rev is None or not numbers:
            raise self._no_latest(catalog, pipeline)
        raise self.named.not_found(
            f"the pipeline `{pipeline.name.shown}` has no revision {rev}",
            f"Its revisions: {ranges(numbers)}.",
        )

    def _no_latest(self, catalog: PipelineCatalog | None, pipeline: NamedArtifact) -> HandlerError:
        """Why there is no revision to load by the pipeline's name: its first save has not
        finished (nothing in `catalog` ever had a number for it), or something outside toft took
        its latest revision, all of them, or the row that says which is the latest."""
        if catalog is None or catalog.next_rev(pipeline.id) == 1:
            return self.named.not_found(
                f"the pipeline `{pipeline.name.shown}` has no revision: its first save has not "
                "finished",
                f"Save it again as {pipeline.where}, which completes it, or archive it: "
                f"{pipeline.artifacts} set_status {pipeline.id} archived",
            )
        latest, numbers = catalog.latest(pipeline.id), catalog.numbers(pipeline.id)
        if not numbers:
            what = "all its revisions are gone"
        elif latest is None:
            what = "the record of its latest revision is lost"
        else:
            what = f"its latest revision, {latest}, is gone"
        load = f"Load one by its number ({ranges(numbers)}). " if numbers else ""
        return _corrupt(
            f"the pipeline `{pipeline.name.shown}`: {what}",
            f"Something outside toft changed its catalog. {load}Save its document again as "
            f"{pipeline.where}, and that name loads it; or {_RESTORE}.",
        )


# -- one pipeline ----------------------------------------------------------------------------


def _exists(name: LevelName) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "PIPELINE_EXISTS",
        f"there is a pipeline `{name.name}` here already",
        f"Pick another name, or rename that one first: toft pipeline rename {name.name} NAME",
    )


def _under(document: PipelineDocument, name: str) -> PipelineDocument:
    """The document under the pipeline's name now: it was saved under another when the
    pipeline was renamed since."""
    return document if document.name == name else dataclasses.replace(document, name=name)


# -- one revision, read ----------------------------------------------------------------------


def _read(
    catalog: PipelineCatalog, row: RevisionRow, pipeline: NamedArtifact
) -> tuple[dict[str, Any], PipelineDocument]:
    """A revision's JSON and the document read from it. Its bytes are hashed first: another
    text than was saved is PIPELINE_CORRUPT."""
    stored = catalog.document(row)
    text = _text(stored) if digest(stored) == row.sha256 else None
    if text is None:
        others = [n for n in catalog.numbers(row.pipeline_id) if n != row.rev]
        load = f"load another by its number ({ranges(others)}), or " if others else ""
        raise _corrupt(
            f"{_which(row, pipeline)} is not the text that was saved: it does not match its sha256",
            f"Something outside toft changed it. Save its document again as {pipeline.where}: "
            f"that name then loads it, as revision {row.rev} if only its text was changed and "
            f"the pipeline was not renamed since, else as a new one. Or {load}{_RESTORE}.",
        )
    with about(pipeline.name.shown, row.rev):
        data = read_json(text)
        document = PipelineDocument.from_dict(data)
        if document.schema_version != data["schema_version"]:  # an old one's texts, as they are now
            data = {**data, **document.to_dict()}
        return data, document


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
def about(name: str, rev: int) -> Iterator[None]:
    """Say which revision a refusal of its document is about."""
    try:
        yield
    except HandlerError as exc:
        message = f"{_revision_of(name, rev)}: {exc.message}"
        raise HandlerError(exc.category, exc.code, message, exc.hint) from None


def _which(row: RevisionRow, pipeline: NamedArtifact) -> str:
    return _revision_of(pipeline.name.shown, row.rev)


def _revision_of(name: str, rev: int) -> str:
    return f"revision {rev} of the pipeline `{name}`"


def ignored(name: str, rev: int, fields: Sequence[str]) -> tuple[Issue, ...]:
    """A warning when a revision has `fields` this toft does not know (`LoadedPipeline.unread`):
    reading leaves them out, and a save of what was read would lose them."""
    if not fields:
        return ()
    listed = ", ".join(fields[:5]) + (", ..." if len(fields) > 5 else "")
    return (
        Issue(
            "PIPELINE_FIELDS_IGNORED",
            f"{_revision_of(name, rev)} has fields this toft does not know, and ignores: {listed}",
            "A newer toft saved it. Upgrade toft before you run it or save it again: a save "
            "from here leaves them out.",
        ),
    )


# -- what a listing and a show say of one ------------------------------------------------------


def _refuse_by_columns(row: RevisionRow, pipeline: NamedArtifact) -> None:
    """Refuse a revision this toft can't load, as far as its columns tell: one of another
    schema version, or with an op this toft does not have."""
    with about(pipeline.name.shown, row.rev):
        refuse_version({"schema_version": row.schema_version})
        unknown = [op for op in row.ops if op not in OPS]
        if unknown:
            named = ", ".join(f"`{op}`" for op in unknown if is_name(op))
            raise refused(
                f"it uses ops this toft does not have: {named}".rstrip(": "),
                "Upgrade toft if a newer one saved it, or save it with the ops this one has: "
                f"{', '.join(sorted(OPS))}.",
            )


def _revision_line(
    catalog: PipelineCatalog, row: RevisionRow, pipeline: NamedArtifact
) -> RevisionLine:
    steps, problem = None, None
    try:
        document = _read(catalog, row, pipeline)[1]
        steps = tuple(_step_line(step) for step in document.steps)
        with about(pipeline.name.shown, row.rev):
            document.validate()
    except HandlerError as exc:
        problem = Issue.from_error(exc)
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


def _shown_step(step: Step) -> ShownStep:
    op, args = OPS.get(step.op), None
    if op is not None:
        args = {name: value for name, value in json_value(step.args).items() if name != op.sql}
    makes = None if step.made is None else step.made.called
    return ShownStep(**vars(_step_line(step)), args=args, **vars(touched(step)), makes=makes)


def _variables(document: PipelineDocument) -> tuple[VariableLine, ...]:
    lines = [
        _variable(name, "list" if isinstance(value, list) else "scalar", value)
        for name, value in json_value(document.vars).items()
    ]
    for made in (step.made for step in document.steps):
        if made is not None and not made.is_table:
            value = json_value(made.value)
            lines.append(_variable(made.name, str(made.kind), value, cut=not made.constant))
    for name, values in json_value(source_binds(document.steps)).items():
        # by its type too, as 1 == True
        held = {(type(v), v): v for v in values}.values()
        date = is_date(values)
        lines += [
            dataclasses.replace(_variable(name, report.BIND, value), is_date=date) for value in held
        ]
    return tuple(lines)


def _variable(name: str, kind: str, value: Any, *, cut: bool = False) -> VariableLine:
    return VariableLine(
        name=name,
        kind=kind,
        value=own_text(value),
        required=value is None and not cut,
        is_date=is_date(value),
    )


def _readable(
    catalog: PipelineCatalog, row: RevisionRow, pipeline: NamedArtifact
) -> PipelineDocument | None:
    """The document of `row`, or None when it can't be read: its line says why."""
    try:
        return _read(catalog, row, pipeline)[1]
    except HandlerError:
        return None


# -- refusals ----------------------------------------------------------------------------------


def _corrupt(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.RESOURCE, "PIPELINE_CORRUPT", message, hint)
