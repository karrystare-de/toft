"""`docs.doctor`, which `toft doctor` runs: what is out of step between a level's documents and
their artifacts."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import partial
from typing import Any

from toft.contracts import Issue, Status
from toft.core.errors import HandlerError
from toft.core.personal import from_tenant, personal_catalog
from toft.dispatch import Outcome, Request, refuse_changes
from toft.dispatch.doctor import DoctorNote
from toft_docs.catalog import DocsCatalog
from toft_docs.documents import REPAIR, TRASH_DAYS, UPGRADE, Documents, left_halfway, past_restoring
from toft_docs.handlers import DocsHandler
from toft_docs.kinds import KINDS, NOTE, kind_of
from toft_docs.making import NewDocument, add_text, register
from toft_docs.params import DOCUMENT, DoctorParams
from toft_docs.unsaved import unsaved_texts

EVERY = 2**31  # as a limit of artifacts: all there are


@dataclass(frozen=True)
class Finding:
    """One thing out of step: its code, what is wrong, how to fix it, and what `--repair` does
    about it (None: only a person can)."""

    code: str
    what: str
    fix: str
    mend: Callable[[], None] | None = None

    def issue(self) -> Issue:
        return Issue(self.code, self.what, self.fix)

    def repaired(self) -> Issue | None:
        """Mend it; what is still wrong, or None. One that fails keeps no other from it."""
        if self.mend is None:
            return self.issue()
        try:
            self.mend()
        except HandlerError as exc:
            return Issue.from_error(exc)
        return None


class Doctor(DocsHandler):
    """List what is out of step in the level's documents, each with its fix; --repair fixes it.

    DOCUMENT_UNFINISHED: a document has no text, as making it stopped halfway; repair gives it
    its kind's template. DOCUMENT_UNREGISTERED: a text's artifact is gone, and its title with
    it; repair lists it again as "Recovered document ID". DOCUMENT_TRASH_STALE: a document in
    the trash is still listed as an artifact; repair takes it out. DOCUMENT_TEXT_UNSAVED: what
    docs edit could not keep in a document is still in its file, for you to open. From a
    tenant, also why personal's documents can't be read, such as CATALOG_OUTDATED. A document
    past restoring is a note: docs gc deletes it."""

    name = "docs.doctor"
    params_cls = DoctorParams
    safety_tier = "S0"
    history_keys = ("found",)

    def on_handle(self, request: Request[DoctorParams]) -> Outcome:
        documents, repair = self.documents, request.params.repair
        if repair:
            refuse_changes(documents.tenant, self.name)
        findings = list(self.findings(documents))
        listed = [{"code": f.code, "what": f.what, "fix": f.fix} for f in findings]
        report: dict[str, Any] = {"found": len(findings), "findings": listed}
        notes = self.notes(documents)
        if notes:
            report["notes"] = notes
        if not repair:
            return Outcome(report=report, warnings=tuple(f.issue() for f in findings))
        done = [(f, f.repaired()) for f in findings]
        report["repaired"] = [
            {"code": f.code, "outcome": "failed" if e else "fixed", "hint": e.hint if e else None}
            for f, e in done
        ]
        errors = tuple(e for _, e in done if e is not None)
        return Outcome(Status.PARTIAL if errors else Status.SUCCESS, report, errors=errors)

    def findings(self, documents: Documents) -> Iterator[Finding]:
        found = self.context.dispatch(
            "artifacts.find", type=DOCUMENT, status="all", wide=True, limit=EVERY,
            level="tenant" if from_tenant(documents.tenant) else "personal",
        )  # fmt: skip
        artifacts = {one["id"]: one for one in found.report["artifacts"]}
        catalog = documents.catalog()
        ids, trashed, past = [], {}, {}
        if catalog is not None:
            with catalog:
                ids, trashed = catalog.ids(), catalog.trashed()
                past = catalog.trashed(before=past_restoring())
        for id_ in sorted(artifacts.keys() - set(ids)):
            if not left_halfway(artifacts[id_]["created_at"]):
                continue
            yield Finding(
                "DOCUMENT_UNFINISHED",
                f"the document {id_} has no text: making it stopped halfway",
                REPAIR,
                partial(add_text, documents, id_, kind_of(artifacts[id_]["kind"]).template),
            )
        for id_ in ids:
            if id_ not in artifacts and id_ not in past:  # gc was half done with those
                yield Finding(
                    "DOCUMENT_UNREGISTERED",
                    f"the document {id_} has its text, but no artifact, so nothing lists it",
                    REPAIR,
                    partial(recover, documents, id_, trashed=id_ in trashed),
                )
        for id_ in trashed:
            if id_ in artifacts and artifacts[id_]["status"] == "active":
                yield Finding(
                    "DOCUMENT_TRASH_STALE",
                    f"the document {id_} is in the trash, but still listed as an artifact",
                    REPAIR,
                    partial(documents.hide, id_),
                )
        for path in unsaved_texts(self.context):
            yield Finding(
                "DOCUMENT_TEXT_UNSAVED",
                "a text typed in docs edit, which its document could not take, is in a file",
                f"Open {path}, and delete it when you have what you need.",
            )
        if from_tenant(documents.tenant):
            yield from of_personal()

    @staticmethod
    def notes(documents: Documents) -> list[DoctorNote]:
        catalog = documents.catalog()
        if catalog is None:
            return []
        with catalog:
            past = len(catalog.trashed(before=past_restoring()))
        if not past:
            return []
        return [
            {
                "code": "DOCUMENTS_PAST_RESTORING",
                "message": f"{past} document(s) were deleted more than {TRASH_DAYS} days ago",
                "hint": "Delete them for good: toft docs gc",
            }
        ]


def recover(documents: Documents, id_: str, *, trashed: bool) -> None:
    """List a text whose artifact is gone again, under a new id: only storage's artifacts keep
    an id they are given."""
    title = f"Recovered document {id_}"
    try:
        to = register(documents, NewDocument(title=title, kind=KINDS[NOTE], text=""))
    except HandlerError as exc:
        if exc.code != "ARTIFACT_EXISTS":
            raise
        rows = documents.with_title(title)  # a repair that stopped halfway made it
        to = next(r["id"] for r in rows if r["status"] == "active")
    with documents.to_write() as catalog:
        catalog.rekey(id_, to)
    if trashed:
        documents.hide(to)


def of_personal() -> Iterator[Finding]:
    """From a tenant: why personal's documents can't be read."""
    try:
        catalog = personal_catalog(DocsCatalog, UPGRADE)
    except HandlerError as exc:
        yield Finding(exc.code, f"personal's documents are left out: {exc.message}", exc.hint or "")
        return
    if catalog is not None:
        catalog.close()
