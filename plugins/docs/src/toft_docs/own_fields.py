"""The fields that a level's own template gives a kind of document, beside the built-in ones. Each
is a choice of a few words: `outcome=kept|dropped`, of which a new document starts with the first
or with the one that `starts` says.

**A document keeps what it has.** What it starts with is written down as it is made, so a later
change of the template changes no document. One that was there before has the field not set, and
one whose field, or choice, was taken out since still says what it said: that can be cleared, and
only its Undo puts it back.

A field's name, its choices and what is said of it are the owner's words: no message has one, and a
hint that does marks them first."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from typing import Any

from toft.core.descriptions import one_line
from toft.core.errors import HandlerError
from toft_docs.design_templates import DESIGN
from toft_docs.kinds import Kind, KindField, as_word
from toft_docs.params import invalid

FIELDS_MAX, CHOICES_MAX = 20, 30
NAME_MAX, CHOICE_MAX, HELP_MAX = 40, 60, 200  # characters
_NAME = re.compile(rf"[a-z][a-z0-9_]{{0,{NAME_MAX - 1}}}")
# what every document has, or a page shows of it, under a name of its own
EVERY_DOCUMENTS = frozenset(
    ("title", "kind", "template", "text", "tags", "description", "level", "initiative", "stage")
    + ("status", "state", "fields", "id", "version", "draft", "created", "updated")
)
EXAMPLE = '--fields "outcome=kept|dropped"'


def fields_of(lines: Iterable[Mapping[str, Any]]) -> tuple[KindField, ...]:
    """Those the catalog keeps with a template (`KindField.line`)."""
    return tuple(
        KindField(one["name"], one["help"], tuple(one["choices"]), one["default"], own=True)
        for one in lines
    )


def changed_fields(
    kind: Kind,
    was: Collection[KindField],
    *,
    fields: Mapping[str, str] | None = None,
    starts: Mapping[str, str] | None = None,
    helps: Mapping[str, str] | None = None,
    drop: Collection[str] | None = None,
) -> tuple[KindField, ...]:
    """The own fields of a template of `kind`: those there `was`, without those to `drop`, and with
    `fields`, each `ONE|TWO|THREE`: one with the name of another takes its place."""
    if kind.name == DESIGN and (fields or starts or helps or drop):
        raise invalid(
            "a design has no fields of its own to add: its five templates share the built-in one",
            "Leave the fields out. Its stage says how far it has come, and tags say the rest.",
        )
    now = {one.name: one for one in was}
    for name in drop or ():
        if kind.field(name) is not None:
            raise invalid("`drop` names a built-in field, which toft reads itself", "It stays.")
        if now.pop(name, None) is None:
            raise _not_there("drop")
    for n, (name, said) in enumerate((fields or {}).items(), start=1):
        _refuse_name(kind, name, n)
        choices = _choices(said, n)
        before = now.get(name)
        default = None if before is None else _same(before.default, choices)
        help_ = "" if before is None else before.help
        now[name] = KindField(name, help_, choices, default or choices[0], own=True)
    for name, said in (starts or {}).items():
        if name not in now:
            raise _not_there("starts")
        if (default := now[name].taken(said)) is None:
            raise invalid("`starts` gives a field what is none of its choices", "Pick one of them.")
        now[name] = replace(now[name], default=default)
    for name, said in (helps or {}).items():
        if name not in now:
            raise _not_there("field_help")
        now[name] = replace(now[name], help=one_line(said, "field_help", HELP_MAX) if said else "")
    if len(now) > FIELDS_MAX:
        raise invalid(
            f"a kind has at most {FIELDS_MAX} fields of its own",
            "Take one out first (--drop NAME), or use tags for what few documents have.",
        )
    return tuple(now.values())


def value_given(
    kind: Kind, name: str, given: str, had: Collection[str], earlier: Iterable[KindField] = ()
) -> str:
    """What was `given` for the field `name` of a document of `kind`, as it is kept. The document
    `had` a value of these: one that the template has no more can be cleared. `earlier`: the fields
    that earlier versions of the template gave, whose words are taken too."""
    field = kind.field(name)
    if field is None and name in had and not given.strip():
        return ""
    if field is None or (field.own and given.strip() and field.taken(given) is None):
        words = (one.taken(given) for one in earlier if one.name == name)
        if (taken := next(filter(None, words), None)) is not None:
            return taken
    return kind.value(name, given)


def _refuse_name(kind: Kind, name: str, n: int) -> None:
    where = f"field {n} of `fields`"
    if not _NAME.fullmatch(name):
        raise invalid(
            f"{where} has no name that a field can have",
            f"Small letters, digits and _ only, a letter first, at most {NAME_MAX} characters: "
            f"{EXAMPLE}",
        )
    if kind.field(name) is not None:
        raise invalid(
            f"{where} is one that this kind has built in, which toft reads itself",
            "Pick another name.",
        )
    if name in EVERY_DOCUMENTS:
        raise invalid(f"{where} is one that every document has already", "Pick another name.")


def _choices(said: str, n: int) -> tuple[str, ...]:
    try:
        choices = tuple(one_line(one, "fields", CHOICE_MAX) for one in said.split("|"))
    except HandlerError as exc:
        exc.message = f"field {n} of `fields`, a choice of it: {exc.message}"
        raise
    if not 2 <= len(choices) <= CHOICES_MAX:
        raise invalid(
            f"field {n} of `fields` has {len(choices)} choice(s), and takes 2 to {CHOICES_MAX}",
            f"Give them with a | between: {EXAMPLE}",
        )
    if len({as_word(one) for one in choices}) < len(choices):
        raise invalid(
            f"field {n} of `fields` has a choice twice (in any case, and with a - or a _ for a "
            "blank)",
            "Take one of them out.",
        )
    return choices


def _same(choice: str, choices: Collection[str]) -> str | None:
    return next((one for one in choices if as_word(one) == as_word(choice)), None)


def _not_there(param: str) -> HandlerError:
    return invalid(
        f"`{param}` names a field that the template does not have",
        f"See its fields: toft docs template-show TEMPLATE. Add one: {EXAMPLE}",
    )


def own_words(kind: Kind) -> list[str]:
    """Every word of the owner's in a kind's own fields, to keep out of history."""
    return [
        word
        for one in kind.fields
        if one.own
        for word in (one.name, one.help, *one.choices)
        if word
    ]
