"""Params of the operations on templates (light: no driver)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.params import Params
from toft_docs.own_fields import EXAMPLE
from toft_docs.params import LISTED, TEMPLATE, invalid

_WHICH = (
    "A template, by its name (docs templates lists them): a kind of document, or one of the five "
    "of a design."
)


def _template(help: str = "") -> Any:
    return field(
        metadata={
            "help": f"{_WHICH}{help}",
            "positional": True,
            "complete": TEMPLATE,
            "unrecorded": True,
        }
    )


def _after() -> Any:
    return field(
        default=None,
        metadata={
            "help": "The version you started from, as template-show gives it (0: the built-in "
            "one). When another is used by now, nothing changes (TEMPLATE_CHANGED)."
        },
    )


def _dry_run() -> Any:
    return field(default=False, metadata={"help": "Only say what would change."})


def _words(help: str) -> Any:
    return field(default=None, metadata={"help": help, "unrecorded": True})


@dataclass(frozen=True, kw_only=True)
class ListTemplatesParams(Params):
    level: Literal["tenant", "personal"] | None = field(
        default=None,
        metadata={"help": "personal: from a tenant, personal's, to read (default: this level's)."},
    )


@dataclass(frozen=True, kw_only=True)
class ShowTemplateParams(Params):
    template: str = _template(" From a tenant, personal:NAME is one of personal's, to read.")
    from_version: int | None = field(
        default=None, metadata={"help": "Version N of the level's own, whether it is used or not."}
    )
    builtin: bool = field(
        default=False, metadata={"help": "The built-in one, also when the level has its own."}
    )
    title: str | None = _words(
        "Also the text that a document of this title, made today, begins with (`begins`)."
    )

    def __post_init__(self) -> None:
        if self.builtin and self.from_version is not None:
            raise invalid("`builtin` and `from_version` each say which one", "Pass one of them.")


@dataclass(frozen=True, kw_only=True)
class TemplateVersionsParams(Params):
    template: str = _template(" From a tenant, personal:NAME is one of personal's.")
    limit: int = field(default=LISTED, metadata={"help": f"At most this many (default {LISTED})."})


@dataclass(frozen=True, kw_only=True)
class SaveTemplateParams(Params):
    template: str = _template()
    text: str | None = field(
        default=None,
        metadata={
            "help": "Its text in Markdown: a ## heading begins a section. {{date}}, {{title}} and "
            "{{initiative}} are filled in as a document is made. Default: as it is.",
            "unrecorded": True,
            "piped": True,
        },
    )
    from_version: int | None = field(
        default=None,
        metadata={"help": "Use version N of the level's own again, its text and its fields."},
    )
    fields: Mapping[str, str] | None = _words(
        f"Fields to add to the kind, or to change, each with its choices: {EXAMPLE}. A new "
        "document starts with the first."
    )
    starts: Mapping[str, str] | None = _words(
        "The choice that a new document starts with, when it is not the first: --starts "
        "outcome=dropped"
    )
    field_help: Mapping[str, str] | None = _words(
        'What a field says: --field-help "outcome=How it ended"'
    )
    drop: list[str] | None = _words(
        "Fields of the level's own to take out, by name. A document that has one keeps it."
    )
    after: int | None = _after()
    dry_run: bool = _dry_run()
    always: bool = field(
        default=False,
        metadata={
            "help": "Keep it as the level's own also when it says what the built-in one does.",
            "internal": True,
        },
    )

    def __post_init__(self) -> None:
        others = (self.text, self.fields, self.starts, self.field_help, self.drop)
        if self.from_version is not None and any(given is not None for given in others):
            raise invalid(
                "`from_version` brings the text and the fields of that version back",
                "Bring it back first, then change what is to be another way.",
            )


@dataclass(frozen=True, kw_only=True)
class ResetTemplateParams(Params):
    template: str = _template()
    after: int | None = _after()
    dry_run: bool = _dry_run()
