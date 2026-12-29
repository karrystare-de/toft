"""Params of the docs operations (light: no driver).

A document's title, like its text, is the owner's: run history keeps the length of either, never
the words (`unrecorded`). Nor a kind or a field as it was typed, which may be a title given in the
wrong place: the report has the one that was taken."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft.dispatch.writing import Writing
from toft_docs.kinds import NOTE, StageName

DOCUMENT = "document"  # the `complete` type of a document: `artifacts.names` lists the titles
# those that a call to bring one back takes, by their ids: a title may be another document's by now
TRASHED_DOCUMENT = "trashed_document"
ARCHIVED_DOCUMENT = "archived_document"
KIND = "document_kind"  # and of a kind: `docs.kinds` lists them
WITHOUT_KIND = {"help": "Every kind but this one ('daily log').", "complete": KIND}
TEMPLATE = "document_template"  # and of a template: `docs.templates` does
LISTED = 100
PLACE_MAX = 1_000_000_000  # lines, or letters of one: more than any text has

DOC: dict[str, Any] = {
    "help": "A document: its title in any case, its id, or @last.",
    "positional": True,
    "complete": DOCUMENT,
    "unrecorded": True,
}
# of an operation that only reads
READ_DOC = DOC | {"help": f"{DOC['help']} From a tenant, personal:TITLE is one of personal's."}
_FREE = "one line, that of no other document here, but for one archived or in the trash."
TITLE_HELP = f"Its title: {_FREE}"
KIND_HELP = "What kind of document it is (docs kinds lists them); its template starts the text."
TEXT_HELP = "Its text in Markdown, kept exactly as given."
BASE_HELP = (
    "The `edit` the text was made from, as show, draft and save give it: a document edited since "
    "then is not changed (DRAFT_STALE)."
)


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def _doc() -> Any:
    return field(metadata=DOC)


def _title(*, help: str = TITLE_HELP) -> Any:
    return field(metadata={"help": help, "positional": True, "unrecorded": True})


def _kind(help: str) -> Any:
    metadata = {"help": help, "complete": KIND, "unrecorded": True}
    return field(default=NOTE, metadata=metadata)


def _tags() -> Any:
    return field(
        default=None,
        metadata={
            "help": "Tags, comma-separated or one a flag; nest one with / (oracle/scn).",
            "complete": "tag",
            "unrecorded": True,
        },
    )


def _description() -> Any:
    return field(default=None, metadata={"help": "What it is about.", "unrecorded": True})


@dataclass(frozen=True, kw_only=True)
class DocParams(Params):
    doc: str = _doc()


@dataclass(frozen=True, kw_only=True)
class ReadDocParams(DocParams):
    doc: str = field(metadata=READ_DOC)


@dataclass(frozen=True, kw_only=True)
class NewParams(Params):
    title: str = _title()
    kind: str | None = field(
        default=None,
        metadata={
            "help": f"{KIND_HELP} Default: a note, or what --template is of.",
            "complete": KIND,
            "unrecorded": True,
        },
    )
    template: str | None = field(
        default=None,
        metadata={
            "help": "The template it starts from (docs templates lists them): a design has five, "
            "each with a review checklist. Default: its kind's; a design's is system.",
            "complete": TEMPLATE,
            "unrecorded": True,
        },
    )
    text: str | None = field(
        default=None,
        metadata={
            "help": f"{TEXT_HELP} Without it, the template's.",
            "unrecorded": True,
            "piped": True,
        },
    )
    checklist: str | None = field(
        default=None,
        metadata={
            "help": "For a design that goes on from another: lines of its review checklist, "
            "`- [x] TEXT` or `- [ ] TEXT` each, under `## TOPIC`. One the template has is ticked, "
            "or not; any other is added.",
            "unrecorded": True,
        },
    )
    derived_from: str | None = field(
        default=None,
        metadata={
            "help": "The document it comes from, an idea say: it is linked to that one, and its "
            "Context starts with what that one says first.",
            "complete": DOCUMENT,
            "unrecorded": True,
        },
    )
    initiative: str | None = field(
        default=None,
        metadata={
            "help": "The initiative it is made for: it belongs to that one then, and a template's "
            "{{initiative}} says its name.",
            "complete": "initiative",
            "unrecorded": True,
        },
    )
    tags: list[str] | None = _tags()
    description: str | None = _description()
    dry_run: bool = field(
        default=False, metadata={"help": "Only say whether the document would be made."}
    )
    unsorted: bool = field(
        default=False, metadata={"help": "It waits in the Inbox, to be sorted later."}
    )
    numbered: bool = field(
        default=False,
        metadata={
            "help": "When another document has the title, put a number after it: `Call Anna (2)`.",
            "internal": True,
        },
    )


@dataclass(frozen=True, kw_only=True)
class AddParams(Params):
    file: OutsidePath = field(
        metadata={
            "help": "A UTF-8 text file outside toft. It stays where it is, unless --mode move.",
            "positional": True,
            "unrecorded": True,  # its name is the title
            "outside": Outside(write=True),  # a move removes it, nothing else changes it
        }
    )
    title: str | None = field(
        default=None,
        metadata={"help": f"{TITLE_HELP} Default: the file's name.", "unrecorded": True},
    )
    kind: str = _kind("What kind of document it is (docs kinds lists them).")
    tags: list[str] | None = _tags()
    description: str | None = _description()
    mode: Literal["copy", "move"] = field(
        default="copy",
        metadata={
            "help": "copy leaves the file as it is; move deletes it once its text is kept.",
            "asks_first": {"move": "The file is deleted once its text is kept."},
        },
    )


@dataclass(frozen=True, kw_only=True)
class ListParams(Params):
    kind: str | None = field(default=None, metadata={"help": "Only this kind.", "complete": KIND})
    without_kind: str | None = field(default=None, metadata=WITHOUT_KIND)
    title: str | None = field(
        default=None,
        metadata={
            "help": "Words of the title, in any order and case, with or without their marks.",
            "unrecorded": True,
        },
    )
    tags: list[str] | None = field(
        default=None,
        metadata={
            "help": "Only those with each of these tags, or one nested under it.",
            "complete": "tag",
            "unrecorded": True,
        },
    )
    stage: StageName | None = field(
        default=None, metadata={"help": "Only ideas and designs at this stage."}
    )
    status: Literal["active", "archived", "superseded", "trashed", "all"] = field(
        default="active",
        metadata={
            "help": "Only this status (default active); all has every one but those in the trash."
        },
    )
    level: Literal["tenant", "personal"] | None = field(
        default=None,
        metadata={"help": "Only this level's (default: from a tenant, personal's too)."},
    )
    sort: Literal["updated", "title"] = field(
        default="updated", metadata={"help": "The last changed first (default), or by title."}
    )
    limit: int = field(default=LISTED, metadata={"help": f"At most this many (default {LISTED})."})


@dataclass(frozen=True, kw_only=True)
class DesignsParams(Params):
    stages: list[StageName] | None = field(
        default=None,
        metadata={"help": "Only designs at these stages (default: every one but archived)."},
    )
    project: str | None = field(
        default=None,
        metadata={
            "help": "Only those this project implements, by its name.",
            "complete": "project",
        },
    )
    implemented: Literal["yes", "no"] | None = field(
        default=None,
        metadata={"help": "yes: only those a project implements; no: those that none does yet."},
    )
    among: list[str] | None = field(
        default=None,
        metadata={
            "help": "Only these, each by its whole id: those of an initiative, say, which "
            "another plugin knows."
        },
    )
    title: str | None = field(
        default=None,
        metadata={
            "help": "Words of the title, in any order and case, with or without their marks.",
            "unrecorded": True,
        },
    )
    level: Literal["tenant", "personal"] | None = field(
        default=None,
        metadata={"help": "Only this level's (default: from a tenant, personal's too)."},
    )
    sort: Literal["updated", "title", "stage", "checklist"] = field(
        default="updated",
        metadata={
            "help": "The last changed first (default), by title, by stage, or the furthest "
            "through its review checklist first."
        },
    )
    limit: int = field(default=LISTED, metadata={"help": f"At most this many (default {LISTED})."})

    def __post_init__(self) -> None:
        if self.project is not None and self.implemented == "no":
            raise invalid(
                "`project` asks for the designs one implements, and `implemented` no for those "
                "none does",
                "Pass one of them.",
            )


@dataclass(frozen=True, kw_only=True)
class SearchParams(Params):
    text: str = field(
        metadata={
            "help": "The words to look for in the text; each must be there, in any case and with "
            "or without its marks. A word that starts with - goes after --: search -- -draft.",
            "positional": True,
            "unrecorded": True,
        }
    )
    part: bool = field(
        default=False,
        metadata={"help": "The start of a word is enough, as while you type."},
    )
    kind: str | None = field(
        default=None,
        metadata={"help": "Only this kind.", "complete": KIND, "unrecorded": True},
    )
    without_kind: str | None = field(default=None, metadata={**WITHOUT_KIND, "unrecorded": True})
    tags: list[str] | None = field(
        default=None,
        metadata={
            "help": "Only those with each of these tags, or one nested under it.",
            "complete": "tag",
            "unrecorded": True,
        },
    )
    level: Literal["tenant", "personal"] | None = field(
        default=None,
        metadata={"help": "Only this level's (default: from a tenant, personal's too)."},
    )
    stage: StageName | None = field(
        default=None, metadata={"help": "Only ideas and designs at this stage."}
    )
    since: str | None = field(
        default=None,
        metadata={"help": "Only those changed (--date created: made) since an age (2d) or a time."},
    )
    before: str | None = field(
        default=None,
        metadata={"help": "Only those changed (--date created: made) before an age or a time."},
    )
    date: Literal["updated", "created"] | None = field(
        default=None,
        metadata={"help": "The date --since and --before compare: updated (default) or created."},
    )
    unsorted: bool | None = field(
        default=None, metadata={"help": "Only those in the inbox (--unsorted), or the sorted ones."}
    )
    status: Literal["active", "archived", "superseded", "all"] = field(
        default="all",
        metadata={"help": "Only this status (default all). None in the trash is found."},
    )
    beyond_titles: bool = field(
        default=False,
        metadata={
            "help": "Leave out those whose title has all of the words: docs list --title has them."
        },
    )
    limit: int = field(default=20, metadata={"help": "At most this many (default 20)."})


@dataclass(frozen=True, kw_only=True)
class ShowParams(ReadDocParams):
    from_version: int | None = field(
        default=None,
        metadata={
            "help": "The text of version N (default: the draft, or the last version).",
            "revision_of": "doc",
        },
    )
    unless_edit: int | None = field(
        default=None,
        metadata={
            "help": "Leave the text out while the document is still this `edit`, as show, draft "
            "and save gave it: for a page that asks again and again."
        },
    )

    def __post_init__(self) -> None:
        if self.from_version is not None and self.unless_edit is not None:
            raise invalid(
                "`unless_edit` is of the text there is now, and `from_version` asks for another",
                "Pass one of them, or none.",
            )


@dataclass(frozen=True, kw_only=True)
class VersionsParams(ReadDocParams):
    limit: int = field(
        default=LISTED,
        metadata={"help": f"At most this many (default {LISTED})."},
    )


@dataclass(frozen=True, kw_only=True)
class DiffParams(ReadDocParams):
    a: int | None = field(
        default=None,
        metadata={
            "help": "The older version (default: the one before b).",
            "positional": True,
            "revision_of": "doc",
        },
    )
    b: int | None = field(
        default=None,
        metadata={
            "help": "The newer version (default: the last).",
            "positional": True,
            "revision_of": "doc",
        },
    )
    context: int = field(
        default=3, metadata={"help": "Unchanged lines around each change (default 3; 0 for none)."}
    )


@dataclass(frozen=True, kw_only=True)
class DraftParams(Writing):
    id: str = field(
        metadata={"help": "The document's id, as list and show give it.", "positional": True}
    )
    text: str = field(metadata={"help": TEXT_HELP, "unrecorded": True, "piped": True})
    base: int = field(metadata={"help": BASE_HELP})


@dataclass(frozen=True, kw_only=True)
class PlaceParams(Params):
    id: str = field(
        metadata={"help": "The document's id, as list and show give it.", "positional": True}
    )
    line: int = field(metadata={"help": "The line its cursor is in, from 1."})
    letter: int = field(metadata={"help": "How many letters of that line are before it."})

    def __post_init__(self) -> None:
        if not (1 <= self.line <= PLACE_MAX and 0 <= self.letter <= PLACE_MAX):
            raise invalid(
                "a text has no such place",
                f"`line` counts from 1 and `letter` from 0, both up to {PLACE_MAX}.",
            )


@dataclass(frozen=True, kw_only=True)
class SaveParams(DocParams, Writing):
    base: int | None = field(default=None, metadata={"help": BASE_HELP})
    name: str | None = field(
        default=None,
        metadata={"help": "A name for the version, to find it by.", "unrecorded": True},
    )
    text: str | None = field(
        default=None,
        metadata={
            "help": f"{TEXT_HELP} Without it (nor --file, nor --from-version), the draft is kept.",
            "unrecorded": True,
            "piped": True,
        },
    )
    file: OutsidePath | None = field(
        default=None,
        metadata={
            "help": "A UTF-8 text file outside toft with the text.",
            "unrecorded": True,
            "outside": Outside(),
        },
    )
    from_version: int | None = field(
        default=None,
        metadata={"help": "Make the text of version N the last one again.", "revision_of": "doc"},
    )
    aside: bool = field(
        default=False,
        metadata={
            "help": "Keep the text as a version before the document's own, which stays its text."
        },
    )

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.aside:
            if self.text is None and self.file is None and self.from_version is None:
                raise invalid("`aside` keeps a text, and none is given", "Pass `text` or `file`.")
            if self.base is not None or self.writer is not None:
                raise invalid(
                    "`aside` goes with neither `base` nor `writer`",
                    "Leave them out: a text kept aside takes the place of none.",
                )
        if sum(given is not None for given in (self.text, self.file, self.from_version)) > 1:
            raise invalid(
                "`text`, `file` and `from_version` each give the text", "Pass one of them, or none."
            )


@dataclass(frozen=True, kw_only=True)
class NameVersionParams(DocParams):
    of_version: int = field(
        metadata={"help": "Which version.", "positional": True, "revision_of": "doc"}
    )
    name: str = field(
        metadata={
            "help": "Its name, to find it by: one line. It takes the place of one it has.",
            "positional": True,
            "unrecorded": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class RenameParams(DocParams):
    to: str = _title(help=f"The new title: {_FREE}")
    dry_run: bool = field(
        default=False,
        metadata={"help": "List the documents whose text would say the new title; change nothing."},
    )


@dataclass(frozen=True, kw_only=True)
class KindParams(DocParams):
    kind: str = field(
        metadata={
            "help": "The new kind (docs kinds lists them). A text that is still the old kind's "
            "template becomes the new one's; any other stays as it is.",
            "positional": True,
            "complete": KIND,
            "unrecorded": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class FieldsParams(DocParams):
    fields: Mapping[str, str] = field(
        metadata={
            "help": "The fields to set, each a value it takes (docs kinds lists both): "
            "status=accepted for a decision, stage=building for an idea or a design.",
            "unrecorded": True,
        }
    )
    earlier: bool = field(
        default=False,
        metadata={
            "help": "Also take a field, or a choice, that the template has no more, as an earlier "
            "version of it gave it: to put back what the document had."
        },
    )


@dataclass(frozen=True, kw_only=True)
class RestoreParams(DocParams):
    doc: str = field(
        metadata={
            **DOC,
            "help": "A document in the trash: its id or its title.",
            "offers": TRASHED_DOCUMENT,
        }
    )
    as_: str | None = field(
        default=None,
        metadata={"help": "Bring it back under this title.", "unrecorded": True},
    )


@dataclass(frozen=True, kw_only=True)
class UnarchiveParams(DocParams):
    doc: str = field(metadata={**DOC, "offers": ARCHIVED_DOCUMENT})


@dataclass(frozen=True, kw_only=True)
class GcParams(Params):
    dry_run: bool = field(
        default=False, metadata={"help": "List what would go, by title, and delete none."}
    )


@dataclass(frozen=True, kw_only=True)
class DoctorParams(Params):
    repair: bool = field(
        default=False,
        metadata={"help": "Fix what is found; without it, only list it and how to fix it."},
    )
