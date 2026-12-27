"""The templates a new document can start from, each by its name: a kind's own is called as the
kind is, and a design's five have names of their own (`toft_docs.design_templates`), so a name
says which one it is."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from toft.core.errors import ErrorCategory, HandlerError, with_names
from toft_docs.catalog import LineRow
from toft_docs.design_templates import DESIGN, DESIGNS, SYSTEM, Section, Template
from toft_docs.kinds import KINDS, NOTE, Kind, as_word, kind_named
from toft_docs.params import invalid


def _of(kind: Kind) -> Template:
    return Template(kind.name, kind.name, kind.about, tuple(map(Section, kind.sections)))


TEMPLATES: Mapping[str, Template] = MappingProxyType(
    {
        one.name: one
        for kind in KINDS.values()
        for one in (DESIGNS if kind.name == DESIGN else (_of(kind),))
    }
)


def template_named(text: str) -> Template:
    """The template `text` names, as a kind is named; TEMPLATE_UNKNOWN, with the closest one and
    every one there is."""
    name = as_word(text)
    if name in TEMPLATES:
        return TEMPLATES[name]
    hint = with_names("", name, TEMPLATES, kind="Templates (toft docs templates)")
    if name == DESIGN:  # a kind, whose own name is no template's
        names = ", ".join(one.name for one in DESIGNS)
        hint = f"A design has {len(DESIGNS)} templates. Name one of them: {names}."
    raise HandlerError(
        ErrorCategory.INVALID_INPUT, "TEMPLATE_UNKNOWN", "there is no such template", hint
    )


def template_of(kind: Kind) -> Template:
    """What a document of the kind starts from when no template is asked for."""
    return SYSTEM if kind.name == DESIGN else TEMPLATES[kind.name]


def design_template(name: str) -> Template:
    """The template a design was made of, by the `name` kept with it; the first, when this toft has
    none of that name."""
    found = TEMPLATES.get(name)
    return found if found is not None and found.kind == DESIGN else SYSTEM


def template_for(template: str | None, kind: str | None) -> Template:
    """The template a new document starts from: the one it asks for, or its kind's (a note's);
    INVALID_PARAMS for the template of another kind."""
    if template is None:
        return template_of(kind_named(kind or NOTE))
    asked = template_named(template)
    if kind is not None and kind_named(kind).name != asked.kind:
        raise invalid(
            "that template is of another kind of document",
            f"Leave out the kind, which is {asked.kind} then, or the template.",
        )
    return asked


def lines_of(template: Template) -> list[LineRow]:
    """A template's review checklist, as a new design gets it."""
    said = [(topic, text) for topic, texts in template.checklist for text in texts]
    return [LineRow(line=n, topic=topic, text=text) for n, (topic, text) in enumerate(said, 1)]
