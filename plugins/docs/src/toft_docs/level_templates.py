"""Which templates a level uses: its own where it has one, else the built-in ones.

**A level's own template is an artifact** of type `template`, called `decision template`, so it can
be found, linked and copied to a tenant as anything else (Use here). Its texts are the docs
catalog's (`toft_docs.templates_catalog`). It is used while the artifact is active: one that is
archived is kept with every version it had, and the built-in one is used again. An active one with
no text was made only halfway: it counts for nothing, and the next save finishes it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from toft.core.markdown import outline_of
from toft.core.personal import from_tenant, own_part
from toft_docs import clock
from toft_docs.catalog import DocsCatalog
from toft_docs.design_templates import Section, Template
from toft_docs.documents import Documents
from toft_docs.fill_ins import filled
from toft_docs.kinds import KINDS, Kind, KindField
from toft_docs.own_fields import fields_of
from toft_docs.templates import TEMPLATES
from toft_docs.templates_catalog import TemplateRow

TEMPLATE_TYPE = "template"  # the artifact's
_CALLED = " template"


def artifact_name(template: str) -> str:
    """What the artifact of a template is called: `decision` alone would be taken for a document's
    title where a text says `[[decision]]`."""
    return template + _CALLED


@dataclass(frozen=True)
class InUse:
    """What a new document starts from: the built-in template, or the version `row` of the level's
    own, whose artifact is `about` (as `artifacts.find` gives it)."""

    builtin: Template
    row: TemplateRow | None = None
    about: Mapping[str, Any] | None = None

    @property
    def text(self) -> str:
        return self.builtin.text if self.row is None else self.row.text

    @property
    def version(self) -> int | None:
        return None if self.row is None else self.row.version

    @property
    def own_fields(self) -> tuple[KindField, ...]:
        return () if self.row is None else fields_of(self.row.fields)

    @property
    def kind(self) -> Kind:
        """The kind of its documents, with the fields that the template adds."""
        kind = KINDS[self.builtin.kind]
        return replace(kind, fields=(*kind.fields, *self.own_fields)) if self.row else kind

    @property
    def sections(self) -> tuple[Section, ...]:
        """Its sections; one of the built-in template's is for what it is for there."""
        if self.row is None:
            return self.builtin.sections
        about = {one.title.casefold(): one.about for one in self.builtin.sections}
        titles = [one.title for one in outline_of(self.row.text).headings if one.level == 2]
        return tuple(Section(title, about.get(title.casefold(), "")) for title in titles)

    def begins(self, title: str, *, initiative: str | None = None, day: date | None = None) -> str:
        """The text of a document that starts from it, made on `day` (today). A built-in one has no
        fill-in."""
        if self.row is None:
            return self.builtin.text
        return filled(self.row.text, day=day or clock.today(), title=title, initiative=initiative)


def version_in(catalog: DocsCatalog, template: Template, version: int | None) -> InUse:
    """The very template that a document was made of: the built-in one, or that version of the
    level's own (the built-in one too, when that is not there: a catalog of another computer)."""
    row = None if version is None else catalog.template_version(template.name, version)
    return InUse(template, row)


def templates_in(documents: Documents, *, personal: bool = False) -> dict[str, InUse]:
    """Every template of the call's level, or of personal's from a tenant, by its name."""
    found = {name: InUse(builtin) for name, builtin in TEMPLATES.items()}
    catalog = documents.catalog(personal=personal)
    rows: dict[str, TemplateRow] = {}
    if catalog is not None:
        with catalog:
            rows = catalog.own_templates()
    if rows:  # so a level with none of its own asks for no artifact
        for about in artifacts(documents, personal=personal, ids=list(rows)):
            row = rows[own_part(about["id"])]
            if row.template in found:  # else one that another toft had
                found[row.template] = replace(found[row.template], row=row, about=about)
    return found


def artifacts(
    documents: Documents, *, personal: bool = False, status: str = "active", **which: Any
) -> list[Mapping[str, Any]]:
    """The artifacts of the level's own templates."""
    level = "personal" if personal or not from_tenant(documents.tenant) else "tenant"
    limit = max(len(which.get("ids") or ()), len(TEMPLATES))
    return list(
        documents.context.read(
            "artifacts.find", type=TEMPLATE_TYPE, status=status, level=level, wide=True,
            limit=limit, **which,
        ).report["artifacts"]
    )  # fmt: skip


def kinds_in(templates: Mapping[str, InUse]) -> dict[str, Kind]:
    """The kinds of document, each with the fields that the level's own template adds. A design has
    five templates and none that adds one, so its kind is as it is built in."""
    return {name: templates[name].kind if name in templates else KINDS[name] for name in KINDS}
