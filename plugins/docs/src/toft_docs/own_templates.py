"""The operations on a level's templates (`toft_docs.level_templates` says which one is used): show
one, save the level's own, go back to the built-in one, and list its versions.

**Nothing that was written goes.** A save is another version, "back to the built-in one" archives
the artifact with all of them, and the Undo of a save is a version again. Every document stays as it
is: a template is read as one is made, and never after.

**A save** makes the artifact first and its version after that. Killed in between, the artifact has
no text and the built-in template is used; the same save made again finishes it.

**Which one is used stands in two catalogs:** the artifact's status, and the last version here. So
each looks at the other one after it wrote its own: a save at the status, and `put_away` at the
version. Of a save and a reset at once never both say that it was done.

A template's text and its fields are the owner's words: no run, log or message has one. Its name is
toft's own."""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from itertools import zip_longest
from typing import Any

from toft.contracts import Issue
from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.markdown import outline_of, section_in
from toft.core.personal import PREFIX, from_tenant, own_part, refuse_change
from toft.core.search import check_limit
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange, DocsRead
from toft_docs.catalog import size
from toft_docs.design_templates import CONTEXT, DESIGN, QUESTIONS, Template
from toft_docs.documents import Documents, left_halfway
from toft_docs.fill_ins import refuse_unknown, used_in
from toft_docs.kinds import KINDS, KindField
from toft_docs.level_templates import (
    TEMPLATE_TYPE,
    InUse,
    artifact_name,
    artifacts,
    templates_in,
)
from toft_docs.own_fields import changed_fields, fields_of
from toft_docs.params import invalid
from toft_docs.template_params import (
    ListTemplatesParams,
    ResetTemplateParams,
    SaveTemplateParams,
    ShowTemplateParams,
    TemplateVersionsParams,
)
from toft_docs.templates import TEMPLATES, lines_of, template_named
from toft_docs.templates_catalog import KeptChange, TemplateRow
from toft_docs.writing import checked_text

BYTES_MAX = 100_000  # every page that offers templates reads them all
# the sections that toft itself reads or writes in a document, and what it does without them
USED = {
    "daily log": {
        "Plan": "lines that are carried over go to the top of the log",
        "Log": "the first line that is added makes that section again, at the end",
        QUESTIONS: "the Review queue finds no open question in one",
    },
    DESIGN: {
        CONTEXT: "a design made of an idea does not start with what that one says",
        QUESTIONS: "its page and the Review queue find no open question in one",
    },
    "review": {
        "Notes": "the notes of a finished week stand last in its review",
        "Done": "a finished review does not say which tasks got done",
        "Dropped": "a finished review does not say which tasks were dropped",
        "Planned": "a finished review does not say what was planned then",
        "Written": "a finished review does not say what was written",
        "Failed": "a finished review does not say what failed",
    },
}
type Report = dict[str, Any]


# -- reading ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Asked:
    """The template a call names, and whether it is personal's, read from a tenant."""

    template: Template
    personal: bool

    @property
    def name(self) -> str:
        return PREFIX + self.template.name if self.personal else self.template.name


def asked_for(documents: Documents, given: str) -> Asked:
    personal = documents.is_personal(given.strip())
    return Asked(template_named(own_part(given.strip()) if personal else given), personal)


def line_of(one: InUse, *, personal: bool = False) -> Report:
    """What `docs.templates` and `docs.template_show` say of one."""
    row, about = one.row, one.about
    prefix = PREFIX if personal else ""
    return {
        "name": prefix + one.builtin.name,
        "kind": one.builtin.kind,
        "about": one.builtin.about,
        "own": row is not None,
        "version": one.version,
        "saved_at": None if row is None else row.saved_at,
        "id": None if about is None else about["id"],
        "sections": [{"title": s.title, "about": s.about} for s in one.sections],
        "fields": [field.line() for field in one.kind.fields],
        "fill_ins": used_in(one.text) if row is not None else [],
        "diagrams": list(one.builtin.diagrams),
        "checklist": [{"topic": line.topic, "text": line.text} for line in lines_of(one.builtin)],
        "text": one.text,
    }


class TemplatesList(DocsRead):
    """List what a new document can start from: each kind's template, and the five of a design.

    The level's own have a version and the time they were saved; the others are built in."""

    name = "docs.templates"
    params_cls = ListTemplatesParams
    tables = {
        "templates": {
            "name": str, "kind": str, "own": bool, "version": int, "saved_at": str, "about": str,
        }
    }  # fmt: skip

    def on_handle(self, request: Request[ListTemplatesParams]) -> Outcome:
        documents, level = self.documents, request.params.level
        tenant = from_tenant(documents.tenant)
        if level == "tenant" and not tenant:
            raise invalid(
                "a personal session has no tenant level: it reads only personal's templates",
                "Leave out `level`; a tenant's are read in its own session.",
            )
        personal = tenant and level == "personal"
        found = templates_in(documents, personal=personal)
        rows = [line_of(one, personal=personal) for one in found.values()]
        return Outcome(report={"templates": rows}, metrics={"templates": len(rows)})


class ShowTemplate(DocsRead):
    """Show what a new document of a kind starts from: its text, its sections and its fields.

    The level's own when it has one, else the built-in one (--builtin: that one in any case)."""

    name = "docs.template_show"
    params_cls = ShowTemplateParams
    tables = {"sections": {"title": str, "about": str}}

    def on_handle(self, request: Request[ShowTemplateParams]) -> Outcome:
        p, documents = request.params, self.documents
        asked = asked_for(documents, p.template)
        used = templates_in(documents, personal=asked.personal)[asked.template.name]
        shown = used
        if p.builtin:
            shown = InUse(asked.template)
        elif p.from_version is not None:
            shown = InUse(asked.template, version_of(documents, asked, p.from_version))
        report = line_of(shown, personal=asked.personal) | {
            "id": None if used.about is None else used.about["id"],
            "in_use": used.version,
            "latest": last_of(documents, asked),
            "builtin_sections": [one.title for one in asked.template.sections],
            "level": "personal" if asked.personal or not from_tenant(documents.tenant)
            else "tenant",
            "read_only": asked.personal
            or documents.tenant.read_only
            or documents.tenant.archived,
        }  # fmt: skip
        if p.title is not None:
            report["begins"] = shown.begins(p.title)
        return Outcome(report=report)


def version_of(documents: Documents, asked: Asked, version: int) -> TemplateRow:
    """Version `version` of the level's own; VERSION_NOT_FOUND, with those there are."""
    catalog, row, last = documents.catalog(personal=asked.personal), None, 0
    if catalog is not None:
        with catalog:
            row = catalog.template_version(asked.template.name, version)
            last = catalog.last_template(asked.template.name)
    if row is not None:
        return row
    has = "The level never had one of its own" if not last else f"It has versions 1 to {last}"
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "VERSION_NOT_FOUND",
        "that template has no such version",
        f"{has}: toft docs template-versions {word(asked.name)}",
    )


def last_of(documents: Documents, asked: Asked) -> int:
    catalog = documents.catalog(personal=asked.personal)
    if catalog is None:
        return 0
    with catalog:
        return catalog.last_template(asked.template.name)


class TemplateVersions(DocsRead):
    """List the versions of a template of the level's own, the newest first.

    Also those of one that went back to the built-in one."""

    name = "docs.template_versions"
    params_cls = TemplateVersionsParams
    tables = {
        "versions": {"version": int, "in_use": bool, "saved_at": str, "bytes": int, "fields": int}
    }

    def on_handle(self, request: Request[TemplateVersionsParams]) -> Outcome:
        p, documents = request.params, self.documents
        check_limit(p.limit)
        asked = asked_for(documents, p.template)
        used = templates_in(documents, personal=asked.personal)[asked.template.name].version
        catalog, rows = documents.catalog(personal=asked.personal), []
        if catalog is not None:
            with catalog:
                rows = catalog.template_versions(asked.template.name, p.limit)
        lines = [
            {
                "version": row.version,
                "in_use": row.version == used,
                "saved_at": row.saved_at,
                "bytes": row.bytes,
                "fields": len(row.fields),
            }
            for row in rows
        ]
        return Outcome(report={"versions": lines}, metrics={"versions": len(lines)})


# -- changing ---------------------------------------------------------------------------------


def word(name: str) -> str:
    """A template's name as a command takes it: `data-pipeline`."""
    return name.replace(" ", "-")


def refuse_other(used: InUse, after: int | None) -> None:
    """TEMPLATE_CHANGED when another version than `after` is used by now."""
    if after is not None and after != (used.version or 0):
        now = "the built-in one" if used.version is None else f"version {used.version}"
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "TEMPLATE_CHANGED",
            f"the template was changed since: {now} is used now, and nothing was changed",
            f"Read it (toft docs template-show {word(used.builtin.name)}), then change what is "
            "there now.",
        )


class TemplateChange(DocsChange):
    """Base of what changes which template is used."""

    def asked(self, given: str) -> Template:
        refuse_change(self.documents.is_personal(given.strip()), self.name)
        return template_named(given)


class SaveTemplate(TemplateChange):
    """Save a template of the level's own, which new documents of its kind start from.

    Those that are there stay as they are. Give a text, fields, or both; what is not given stays.
    Changing a built-in template makes one of the level's own. Every version is kept: --from-version
    brings one back, and docs template-reset goes back to the built-in one."""

    name = "docs.template_save"
    params_cls = SaveTemplateParams
    history_keys = ("id", "template", "version", "was", "changed", "bytes", "dry_run")

    def change(self, request: Request[SaveTemplateParams]) -> Outcome:
        p, documents = request.params, self.documents
        documents.unsaid(*words_given(p))
        template = self.asked(p.template)
        used = templates_in(documents)[template.name]
        refuse_other(used, p.after)
        text, fields = self.wanted(p, used)
        report: Report = {
            "id": None if used.about is None else used.about["id"],
            "template": template.name,
            "kind": template.kind,
            "version": used.version,
            "was": used.version,
            "changed": (text, fields) != (used.text, used.own_fields)
            or (p.always and used.version is None),
            "bytes": size(text),
            "fields": len(fields),
            "dry_run": p.dry_run,
        }
        warnings = without(template, text)
        if not report["changed"]:
            note = "it was so already; nothing changed"
            return Outcome(report=report | {"note": note}, warnings=warnings)
        if p.dry_run:
            return Outcome(report=report, warnings=warnings)
        done = keep(documents, used, text, fields, request)
        report |= {"id": done.artifact_id, "version": done.version}
        if request.caller is None:
            report["undo"] = request.run_id
        return Outcome(report=report, warnings=warnings, artifacts=(done.artifact_id,))

    def wanted(self, p: SaveTemplateParams, used: InUse) -> tuple[str, tuple[KindField, ...]]:
        """The text and the fields it is to have, each as it may be kept."""
        if p.from_version is not None:
            row = version_of(self.documents, Asked(used.builtin, personal=False), p.from_version)
            return row.text, fields_of(row.fields)
        text = used.text if p.text is None else checked(p.text)
        fields = changed_fields(
            KINDS[used.builtin.kind], used.own_fields,
            fields=p.fields, starts=p.starts, helps=p.field_help, drop=p.drop,
        )  # fmt: skip
        return text, fields


def words_given(p: SaveTemplateParams) -> list[str]:
    """The words of a call that may stand in what a refusal says."""
    given = [p.fields or {}, p.starts or {}, p.field_help or {}]
    words = [word for each in given for pair in each.items() for word in pair]
    return [word for word in (*words, *(p.drop or ())) if word]


def checked(text: str) -> str:
    """A text that a template can have, with its line ends as `\\n`."""
    if len(text) > BYTES_MAX or size_of(text) > BYTES_MAX:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "TEMPLATE_TOO_LARGE",
            f"a template has at most {BYTES_MAX:,} bytes",
            "Keep the long part in a document of its own, and link to it: [[its title]].",
        )
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    refuse_unknown(text)
    for heading in outline_of(text).headings:
        if not heading.title:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "SECTION_UNNAMED",
                f"line {heading.line + 1} begins a section that has no name",
                "Type its name after the #, or take the line out.",
            )
    return text


def begins_at(text: str) -> tuple[int, int] | None:
    """The line, from 1, and the letter at which the reader of a new document begins to write: under
    its first heading that has nothing under it yet, not even a smaller heading. None when that is
    the first one of the text, where the page of any document opens."""
    lines = re.split(r"\r\n|\r|\n", text)
    headings = outline_of(text).headings
    for heading, after in zip_longest(headings, headings[1:]):
        if after is not None and after.level > heading.level:
            continue
        if not "".join(lines[heading.end : after and after.line]).strip():
            if heading is headings[0]:
                return None
            if heading.end < len(lines):
                return heading.end + 1, 0
            return len(lines), len(lines[-1].encode("utf-16-le")) // 2  # as an editor counts them
    return None


def size_of(text: str) -> int:
    return size(checked_text(text, 4 * BYTES_MAX))


def without(template: Template, text: str) -> tuple[Issue, ...]:
    """What toft does without the sections it uses itself, of those that `text` hasn't."""
    used = USED.get(template.kind, {})
    gone = {name: what for name, what in used.items() if section_in(text, name) is None}
    if not gone:
        return ()
    *others, last = (f"“{name}”" for name in gone)
    names = f"{', '.join(others)} and {last}" if others else last
    return (
        Issue(
            "SECTION_USED",
            f"toft itself uses the section{'s' if len(gone) > 1 else ''} {names}, which this "
            "template has not",
            "Put it back if you miss it: "
            + "; ".join(f"without “{name}” {what}" for name, what in gone.items())
            + ".",
        ),
    )


def keep(
    documents: Documents,
    used: InUse,
    text: str,
    fields: tuple[KindField, ...],
    request: Request[Any] | None,
) -> TemplateRow:
    """Keep the text as the next version of the level's own template, which is made when there is
    none; TEMPLATE_CHANGED when another call changed it meanwhile, or put it away: the version is
    kept then, and the refusal says which it is. `request`: whose change it is, for Undo (None: it
    is one)."""
    id_ = artifact_of(documents, used)
    with documents.to_write() as catalog, catalog.transaction():
        last = catalog.own_templates().get(id_)
        if (last.version if last else None) != used.version:
            raise changed_meanwhile(used)
        row = TemplateRow(
            template=used.builtin.name,
            version=catalog.last_template(used.builtin.name) + 1,
            artifact_id=id_,
            saved_at=stamp(clock.now()),
            fields=tuple(one.line() for one in fields),
            bytes=size(text),
            text=text,
        )
        catalog.add_template(row)
        if request is not None:
            became = {"id": id_, "version": row.version}
            remember(catalog, request, id_, version_used(used), became)
    if not artifacts(documents, ids=[id_]):
        if request is not None:
            with documents.to_write() as catalog:
                catalog.drop_kept_change(request.run_id)
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "TEMPLATE_CHANGED",
            "another call went back to the built-in template at the same time; this one is kept as "
            f"version {row.version}, and may not be the one that is used",
            f"See which one is: toft docs template-show {word(used.builtin.name)}. To use this "
            f"one: toft docs template-save {word(used.builtin.name)} --from-version {row.version}",
        )
    if used.version is not None:
        documents.tell(id_)
    return row


def artifact_of(documents: Documents, used: InUse) -> str:
    """The artifact of the level's own template: the one it has, or a new one."""
    if used.about is not None:
        return str(used.about["id"])
    name = artifact_name(used.builtin.name)
    half = artifacts(documents, name=name, exact=True)  # its making stopped before it had a text
    if half:
        return str(half[0]["id"])
    try:
        made = documents.context.dispatch(
            "artifacts.register", type=TEMPLATE_TYPE, name=name, kind=used.builtin.kind
        )
    except HandlerError as exc:
        if exc.code != "ARTIFACT_EXISTS":
            raise
        raise changed_meanwhile(used) from None
    return str(made.report["id"])


def without_text(documents: Documents) -> list[str]:
    """The artifacts of templates whose making stopped before they had a text (`docs.doctor`): the
    built-in one is used, and another call is told that the level has its own."""
    catalog = documents.catalog()
    has: Collection[str] = ()
    if catalog is not None:
        with catalog:
            has = catalog.own_templates()
    return [
        str(one["id"])
        for one in artifacts(documents)
        if one["id"] not in has and left_halfway(one["created_at"])
    ]


def changed_meanwhile(used: InUse) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "TEMPLATE_CHANGED",
        "another call changed the template just now, and nothing was changed",
        f"Read it (toft docs template-show {word(used.builtin.name)}), then save again.",
    )


class ResetTemplate(TemplateChange):
    """Go back to the built-in template: new documents of the kind start from that one again.

    The level's own is put away with every version it had. Undo brings it back within the hour, and
    docs template-save NAME --from-version N at any time."""

    name = "docs.template_reset"
    params_cls = ResetTemplateParams
    history_keys = ("id", "template", "was", "changed", "dry_run")

    def change(self, request: Request[ResetTemplateParams]) -> Outcome:
        p, documents = request.params, self.documents
        template = self.asked(p.template)
        used = templates_in(documents)[template.name]
        refuse_other(used, p.after)
        report: Report = {
            "id": None if used.about is None else used.about["id"],
            "template": template.name,
            "kind": template.kind,
            "was": used.version,
            "changed": used.version is not None,
            "dry_run": p.dry_run,
        }
        if used.about is None:
            return Outcome(report=report | {"note": "it is the built-in one already"})
        if p.dry_run:
            return Outcome(report=report)
        id_ = str(used.about["id"])
        # what Undo takes back is kept first: without it nothing would say that it can be
        with documents.to_write() as catalog, catalog.transaction():
            remember(catalog, request, id_, version_used(used), None)
        if not put_away(documents, used):
            with documents.to_write() as catalog:
                catalog.drop_kept_change(request.run_id)
            raise changed_meanwhile(used)
        if request.caller is None:
            report["undo"] = request.run_id
        return Outcome(report=report, artifacts=(id_,))


def put_away(documents: Documents, used: InUse) -> bool:
    """Use the built-in template in the place of `used`, which is kept with every version. False
    when another call saved one meanwhile: that is used then, as nobody asked for it to go."""
    assert used.about is not None
    id_, dispatch = str(used.about["id"]), documents.context.dispatch
    dispatch("artifacts.set_status", id=id_, status="archived")
    with documents.to_write() as catalog:
        last = catalog.own_templates()[id_].version
    if last == used.version:
        return True
    dispatch("artifacts.set_status", id=id_, status="active")
    return False


# -- undo -------------------------------------------------------------------------------------

type Used = Mapping[str, Any] | None  # which is used: the artifact's `id` and the `version`


def version_used(used: InUse) -> Used:
    """What is used, as a change is kept: None is the built-in one."""
    if used.about is None:
        return None
    return {"id": str(used.about["id"]), "version": used.version}


def remember(catalog: Any, request: Request[Any], id_: str, was: Used, became: Used) -> None:
    """Keep a change of the owner's for Undo."""
    now = clock.now()
    catalog.forget_kept_changes(stamp(now - clock.UNDO_FOR))
    if request.caller is None:
        catalog.keep_change(
            KeptChange(
                run_id=request.run_id, operation=request.operation, artifact_id=id_, was=was,
                became=became, made_at=stamp(now),
            )
        )  # fmt: skip


def as_left(row: TemplateRow | None) -> tuple[Any, ...] | None:
    return None if row is None else (row.artifact_id, row.text, row.fields)


def changed_since(template: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CHANGED_SINCE",
        "it can't be undone any more: the template was changed since",
        f"Change it as you want it now; how it is: toft docs template-show {word(template)}. "
        f"Its versions: toft docs template-versions {word(template)}",
    )


def take_back_template(documents: Documents, done: KeptChange) -> Report:
    """Use again what was used before a save or a reset. The text a save replaced is a new version,
    so the one that is taken back stays readable too."""
    with documents.to_write() as catalog:
        template = catalog.own_templates()[done.artifact_id].template
        left = None
        if done.became is not None:
            left = catalog.template_version(template, done.became["version"])
    used = templates_in(documents)[template]
    # by what each says: the Undo of a later save is a version of its own
    if as_left(used.row) != as_left(left):
        raise changed_since(template)
    report: Report = {"undone": done.operation, "template": template, "id": done.artifact_id}
    dispatch = documents.context.dispatch
    if done.was is None:
        if not put_away(documents, used):
            raise changed_since(template)
        report["version"] = None
    elif done.became is None:
        dispatch("artifacts.set_status", id=done.artifact_id, status="active")
        report["version"] = done.was["version"]
    else:
        asked = Asked(TEMPLATES[template], personal=False)
        was = version_of(documents, asked, done.was["version"])
        row = keep(documents, used, was.text, fields_of(was.fields), None)
        report["version"] = row.version
    with documents.to_write() as catalog:
        catalog.drop_kept_change(done.run_id)
    return report


HANDLERS = (TemplatesList, ShowTemplate, TemplateVersions, SaveTemplate, ResetTemplate)
