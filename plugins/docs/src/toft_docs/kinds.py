"""The kinds of document (the design, "Documents"): what each is for, the sections its template
starts a new one with, and the fields it has of its own.

A document's kind and its stage are its artifact's, which any search and filter of artifacts
reads; its other fields are in the docs catalog. A field nobody set has its default."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Literal, get_args

from toft.core.errors import ErrorCategory, HandlerError, with_names
from toft_docs.design_templates import DESIGN, QUESTIONS, SECTIONS, SYSTEM

NOTE = "note"
STAGE = "stage"  # the one field the artifact keeps
# the stages an artifact has, in their order: `artifacts.set_stage`'s, which a test holds these to
StageName = Literal[
    "captured", "researching", "designed", "building", "validated", "reusable", "in_use",
    "archived",
]  # fmt: skip


def _refused(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


@dataclass(frozen=True)
class KindField:
    """A field a kind has of its own: a form shows its choices, the default one first given."""

    name: str
    help: str
    choices: tuple[str, ...]
    default: str
    own: bool = False  # the level's own template added it (`toft_docs.own_fields`)

    def taken(self, given: str) -> str | None:
        """The choice that `given` is, in any case, with a `-` or a `_` for a blank; None: none."""
        plain = as_word(given)
        return next((one for one in self.choices if as_word(one) == plain), None)

    def line(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "help": self.help,
            "choices": list(self.choices),
            "default": self.default,
            "own": self.own,
        }

    @property
    def usage(self) -> str:
        """How a call gives it: `status=proposed|accepted|superseded|rejected`."""
        return f"{self.name}={'|'.join(self.choices)}"


@dataclass(frozen=True)
class Kind:
    """A kind of document. `template` is the text a new one starts with: its sections, or what
    is `begun` in them too. One that is `dated` is of a day or a week, and toft makes it: no
    capture is filed as one, and nobody is asked whether it is still right, as that time is over."""

    name: str
    about: str
    sections: tuple[str, ...]
    fields: tuple[KindField, ...] = ()
    begun: str | None = None
    dated: bool = False

    @property
    def template(self) -> str:
        return self.begun or "\n\n".join(f"## {section}" for section in self.sections) + "\n"

    def field(self, name: str) -> KindField | None:
        return next((f for f in self.fields if f.name == name), None)

    def value(self, name: str, given: str) -> str:
        """What was `given` for the field `name`, as the field takes it; INVALID_PARAMS for a
        field the kind hasn't, or a value the field doesn't take."""
        field = self.field(name)
        if field is None:
            has = "; ".join(f.usage for f in self.fields)
            raise _refused(
                f"a document of kind `{self.name}` has no such field",
                f"Its fields: {has}."
                if has
                else "That kind has no fields of its own; a decision has a status, an idea "
                "and a design a stage (toft docs kinds).",
            )
        if field.own and not given.strip():
            return ""  # not set, as in a document from before the field
        taken = field.taken(given)
        if taken is None:
            what = "that field" if field.own else f"`{field.name}`"  # its name is the owner's word
            unset = f", or {field.name}= for none" if field.own else ""
            raise _refused(f"{what} does not take that value", f"Pass {field.usage}{unset}.")
        return taken

    @property
    def kept(self) -> tuple[KindField, ...]:
        """The fields the docs catalog keeps: all but the stage."""
        return tuple(f for f in self.fields if f.name != STAGE)

    @property
    def own(self) -> dict[str, str]:
        """What a new document has of the fields that the level's own template added."""
        return {f.name: f.default for f in self.fields if f.own}

    def values(self, kept: Mapping[str, str], stage: str | None) -> dict[str, str]:
        """Its built-in fields' values: those `kept` in the docs catalog and the artifact's
        `stage`, each its default where there is none, or one an older toft took and this one
        doesn't."""
        found = {**kept, STAGE: stage}
        return {
            f.name: value if (value := found.get(f.name)) in f.choices else f.default
            for f in self.fields
            if not f.own
        }


_STAGE = KindField(
    STAGE, "How far it has come; archived archives the document.", get_args(StageName), "captured"
)
_STATUS = KindField(
    "status",
    "Whether it was decided so.",
    ("proposed", "accepted", "superseded", "rejected"),
    "proposed",
)
_ALL = (
    Kind(NOTE, "Anything written down.", ("Notes",)),
    Kind("daily log", "What a day held.", ("Plan", "Log", QUESTIONS), dated=True),
    Kind(
        "concept",
        "What something is and how it works.",
        ("What it is", "How it works", "Example", "See also"),
    ),
    Kind("article", "A longer text to read.", ("Summary", "Text", "Sources")),
    Kind(
        "idea", "Something worth trying.", ("Problem", "Approach", "Next steps"), fields=(_STAGE,)
    ),
    Kind(
        "problem",
        "Something that went wrong, and why.",
        ("Symptoms", "Cause", "Fix", "Prevention"),
    ),
    Kind(
        "research",
        "A question looked into.",
        ("Question", "Findings", "Conclusion", "Sources"),
    ),
    Kind(
        DESIGN,
        "How something will be built.",
        SECTIONS,
        fields=(_STAGE,),
        begun=SYSTEM.text,  # each of the five templates of one: `toft_docs.design_templates`
    ),
    Kind(
        "decision",
        "What was decided, and why.",
        ("Context", "Options", "Decision", "Consequences"),
        fields=(_STATUS,),
    ),
    Kind(
        "pattern",
        "A solution to use again.",
        ("Problem", "Solution", "When to use it", "Example"),
    ),
    Kind(
        "runbook",
        "The steps of a task someone runs.",
        ("When to use it", "Before you start", "Steps", "How to tell it worked", "If it fails"),
    ),
    Kind(
        "case study",
        "What was done once, and what came of it.",
        ("Situation", "What was done", "Result", "Lessons"),
    ),
    Kind(
        "meeting notes",
        "What was said and agreed.",
        ("People", "Agenda", "Notes", "Decisions", "Actions"),
    ),
    Kind("reference", "Facts to look up.", ("Summary", "Details", "Source")),
    Kind("snippet", "Code to copy.", ("What it does", "Code", "Notes")),
    Kind(
        "review",
        "What a week held, as its review was finished (toft day week-finish).",
        ("Notes", "Done", "Dropped", "Planned", "Written", "Failed"),
        dated=True,
    ),
)
KINDS: Mapping[str, Kind] = MappingProxyType({kind.name: kind for kind in _ALL})


def as_word(text: str) -> str:
    """A kind's or a template's name, however it was typed: in any case, with a `-` or a `_` for a
    space (`daily-log`)."""
    return " ".join(text.replace("-", " ").replace("_", " ").casefold().split())


def kind_named(text: str) -> Kind:
    """The kind `text` names (`as_word`); KIND_UNKNOWN, with the closest one and every one there
    is."""
    name = as_word(text)
    if name in KINDS:
        return KINDS[name]
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "KIND_UNKNOWN",
        "a document has no such kind",
        with_names("", name, KINDS, kind="Kinds"),
    )


def kind_asked(text: str | None) -> str | None:
    """The name of the kind that a filter names, if it names one."""
    return None if text is None else kind_named(text).name


def kind_of(name: str | None) -> Kind:
    """The kind an artifact has: a note when it has none, or one this toft does not know."""
    return KINDS.get(name or NOTE, KINDS[NOTE])
