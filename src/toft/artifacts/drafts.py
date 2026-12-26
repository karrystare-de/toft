"""What was typed and is not saved: the draft of a text of an artifact, or of the form that makes
one. The console keeps in it what is typed for a task, an initiative, a table's note and a
description (screens only; a document and a query keep their own in the same way).

**A draft is of the operation that would save it** (`save`: `work.update`) and of the thing it
changes (`of`): an artifact by its id, a lake table by its name, or nothing for what that operation
would make. It holds what was typed for that operation's params, each by its name, beside what
they were when it was begun (`was`). What says what it was then is no part of it, and a draft with
nothing left is none.

**Nothing typed is lost, and nothing replaced unnoticed.** A text takes the place of another when
it was made from that one, or is a newer one of the same writer (`toft.dispatch.writing`); any
other is refused as DRAFT_STALE. An artifact that is archived keeps its draft. One that has a draft
is marked by it (`artifacts.marks`), so the undo of its making does not take the draft away
unseen.

**A save takes its draft along.** Whoever saves a text drops the draft of it, with the number after
that text's: so a text that comes late does not bring it back. The text that a run is about to save
is made the draft first, with that run (`run_id`): when nobody was left to drop it, history says
whether it is saved. The console looks there (`toft.console.screens.drafts`), and this module does
not.

**No password.** The lines of a text that hold a credential are not kept, or the whole text when it
still holds one without them; what is left is the draft, and the answer says both (`left_out`). A
password that is typed slowly costs its own line and no more, and what was kept of it before goes
from the file too.

A draft is no run, and no search finds it."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from toft.artifacts.base import WARNINGS, ArtifactsHandler, Report
from toft.artifacts.catalog import ArtifactCatalog, DraftRow, Texts
from toft.artifacts.fields import NAME_MAX, invalid
from toft.artifacts.levels import Levels
from toft.artifacts.reads import Read
from toft.contracts import Issue
from toft.core.descriptions import looks_secret, one_line
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.params import FieldInfo, Params, describe
from toft.core.personal import personal_part, refuse_change
from toft.core.redact import unmistakable_credentials
from toft.dispatch import Request
from toft.dispatch.named import ranges
from toft.dispatch.writing import Writing, follows, goes_over, is_late

BYTES_MAX = 1_000_000  # of a draft: a task's description may be 100,000 characters
A_SECRET = "what looks like a password or a token"

_SAVE: dict[str, Any] = {"help": "The operation that would save it (work.update)."}
_OF: dict[str, Any] = {
    "help": "What it is of: an artifact's whole id, a lake table's own id or its name, or nothing "
    "for what `save` would make."
}


@dataclass(frozen=True, kw_only=True)
class TypedParams(Params):
    save: str = field(metadata=_SAVE)
    of: str = field(
        default="",
        metadata={"help": f"{_OF['help']} One without a draft is found by a name that `was` has."},
    )


@dataclass(frozen=True, kw_only=True)
class DraftParams(Writing):
    save: str = field(metadata=_SAVE)
    of: str = field(default="", metadata=_OF)
    texts: dict[str, Any] | None = field(
        default=None,
        metadata={
            "help": "What was typed for the operation's params, by name. Without it, the draft is "
            "thrown away.",
            "unrecorded": True,
        },
    )
    was: dict[str, Any] | None = field(
        default=None,
        metadata={"help": "What they were when it was begun, by name.", "unrecorded": True},
    )
    run_id: str | None = field(
        default=None, metadata={"help": "The run that was started to save these texts."}
    )


@dataclass(frozen=True)
class LeftOut:
    """What of some texts holds a credential: lines of one, from 1, and whole ones."""

    lines: Mapping[str, tuple[int, ...]]
    texts: tuple[str, ...]
    of: str = "`{}`"  # how it calls one of them

    @property
    def issue(self) -> Issue:
        """The warning that the draft has none of it."""
        what = [
            f"line{'s' if len(lines) > 1 else ''} {ranges(lines)} of {self.of.format(name)}"
            for name, lines in self.lines.items()
        ] + [self.of.format(name) for name in self.texts]
        some = len(what) > 1 or any(len(lines) > 1 for lines in self.lines.values())
        return Issue(
            "SECRET_IN_TEXT",
            f"{' and '.join(what)} {'hold' if some else 'holds'} {A_SECRET}: the draft is kept "
            f"without {'them' if some else 'it'}",
            "Take it out, and keep it in the vault (toft vault).",
        )


class Draft(ArtifactsHandler):
    """Keep what was typed as the draft, or throw the draft away (screens only).

    It is made to be called every few seconds: it takes the id alone, adds nothing to run history,
    and changes one row."""

    name = "artifacts.draft"
    params_cls = DraftParams
    hidden = True
    recorded = False
    touches = False

    def run(self, levels: Levels, p: DraftParams, r: Request) -> Report:
        personal = personal_part(p.of)
        refuse_change(personal is not None and levels.from_tenant, self.name)
        cat, of = self.catalog(levels), p.of if personal is None else personal
        params = self.params_of(p.save)
        refuse_unknown(cat, of)
        if p.run_id is not None and (p.texts is None or not is_id(p.run_id)):
            raise invalid("`run_id` is the run that saves `texts`", "Pass both, or neither.")
        rest, was, left_out, old = None, None, None, None
        if p.texts is not None:
            fields = {f.name: f for f in describe(params)}
            was = checked(p.was or {}, fields)
            typed = {
                name: text
                for name, text in checked(p.texts, fields).items()
                if text != was.get(name, "") and text not in ([], [""])
            }
            rest, left_out = without_credentials(typed)
            was, old = without_credentials(was)
        row, kept, late, went = keep(cat, p.save, of, rest, was, p)
        if cat.log_is_due or (went and left_out is not None):
            cat.empty_log(waits=False)  # it is overwritten in the file, and the log still has it
        report: Report = {
            "kept": kept,
            "draft": row.texts is not None,
            "edit": row.edit,
            "typed_at": row.typed_at,
            "left_out": None,
        }
        warnings = [_late(row)] if late and not kept else []
        if left_out is not None:
            lines = {name: list(of_it) for name, of_it in left_out.lines.items()}
            report["left_out"] = {"lines": lines, "texts": list(left_out.texts), "rest": rest or {}}
            warnings.append(left_out.issue)
        if old is not None:
            warnings.append(dataclasses.replace(old, of="what `{}` was before").issue)
        return {**report, WARNINGS: warnings}

    def params_of(self, save: str) -> type[Params]:
        """The params class of the operation."""
        for module in self.context.dispatcher.modules():
            for handler in module.handlers:
                if handler.name == save:
                    return handler.params_cls
        raise invalid("`save` names no operation", "Pass one of toft's operations: work.update.")


class TypedTexts(Read):
    """What was typed for an artifact, or for one that is not there yet, and is not saved (screens
    only)."""

    name = "artifacts.typed"
    params_cls = TypedParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: TypedParams, r: Request) -> Report:
        personal = personal_part(p.of)
        of, row = p.of if personal is None else personal, None
        # one of personal's is typed on in personal alone
        if levels.own is not None and not (personal is not None and levels.from_tenant):
            row = levels.own.draft(p.save, of)
            if of and row.texts is None and not is_id(of):  # by its name: it may be gone by now
                row = levels.own.draft_named(p.save, of) or row
            if levels.own.log_is_due:  # another was reading as a password went from the drafts
                levels.own.empty_log(waits=False)
        row = row or DraftRow(save=p.save, of=of)
        return {
            "save": row.save,
            "of": row.of,
            "texts": row.texts,
            "was": row.was,
            "edit": row.edit,
            "typed_at": row.typed_at,
            "writer": row.writer,
            "number": row.number,
            "run_id": row.run_id,
        }


@dataclass(frozen=True, kw_only=True)
class DraftsParams(Params):
    save: str = field(metadata=_SAVE)


class Drafts(Read):
    """Every draft that is there for one operation, the first typed first (screens only)."""

    name = "artifacts.drafts"
    params_cls = DraftsParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: DraftsParams, r: Request) -> Report:
        rows = [] if levels.own is None else levels.own.drafts(p.save)
        names = ("of", "texts", "was", "edit", "typed_at", "run_id")
        return {"drafts": [{name: getattr(row, name) for name in names} for row in rows]}


def refuse_unknown(cat: ArtifactCatalog, of: str) -> None:
    """Refuse what a draft can't be of: an id that no artifact here has, or no name."""
    if is_id(of):
        if cat.artifact(of) is None:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "ARTIFACT_NOT_FOUND",
                "no artifact of this level has that id",
                "What it was typed for is gone. Copy the text, and make it anew.",
            )
    elif of and (looks_secret(of) or len(of) > NAME_MAX or one_line(of, "of", NAME_MAX) != of):
        raise invalid("`of` is no name", "Pass an artifact's id, or a lake table's name.")


def keep(
    cat: ArtifactCatalog,
    save: str,
    of: str,
    texts: Texts | None,
    was: Texts | None,
    sent: DraftParams,
) -> tuple[DraftRow, bool, bool, bool]:
    """Make `texts` the draft, or drop the one there is (None or none), by the rules above. The
    draft then; whether it is that text, or is dropped as it asked; whether it came late; and
    whether the text of before went."""
    texts = texts or None
    with cat.transaction():
        row = cat.draft(save, of)
        same = row.texts == texts
        if is_late(sent, row):
            return row, same, True, False
        if row.texts is not None and not (same or goes_over(sent, row)):
            raise _stale(row)
        if not same or follows(sent, row) or row.texts is None or sent.run_id:
            run_id = sent.run_id if texts else None
            cat.put_draft(row, texts, was if texts else None, sent.writer, sent.number, run_id)
        return cat.draft(save, of), True, False, row.texts is not None and not same


def checked(given: Mapping[str, Any], fields: Mapping[str, FieldInfo]) -> Texts:
    """What was typed, once it is something a catalog can hold: a text for each param, or a list of
    them; none is for a password."""
    for name, text in given.items():
        if name not in fields or fields[name].secret:
            raise invalid(
                "a draft has what is typed for the operation's own params alone", "Reload the page."
            )
        if not all(isinstance(one, str) for one in (text if isinstance(text, list) else [text])):
            raise invalid(
                f"what is typed for `{name}` is a text, or a list of them", "Reload the page."
            )
    try:
        size = len(json.dumps(given, ensure_ascii=False).encode("utf-8"))
    except UnicodeEncodeError:
        raise invalid("what was typed is no text", "Give it as UTF-8 text.") from None
    if size > BYTES_MAX:
        raise invalid(
            f"what was typed is over {BYTES_MAX:,} bytes, and a draft holds no more",
            "Keep it in a document (toft docs new TITLE), and link that.",
        )
    return dict(given)


def without_credentials(texts: Texts) -> tuple[Texts, LeftOut | None]:
    """The texts without what holds a credential, and what that is."""
    rest: Texts = {}
    lines, whole = {}, []
    for name, text in texts.items():
        if isinstance(text, list):
            held, left = any(looks_secret(one) for one in text), text
        else:
            each, out = text.split("\n"), _lines_with_one(text)
            left = "\n".join(line for n, line in enumerate(each, 1) if n not in out)
            held = looks_secret(left) or bool(out and not left.strip())
            if out and not held:
                lines[name] = tuple(out)
        if held:
            whole.append(name)
        else:
            rest[name] = left
    return rest, LeftOut(lines, tuple(whole)) if lines or whole else None


def _lines_with_one(text: str) -> list[int]:
    """The lines of `text`, from 1, that a credential stands on: a private key has several."""
    lines = {n for n, line in enumerate(text.split("\n"), 1) if looks_secret(line)}
    for start, end in unmistakable_credentials(text):
        lines.update(range(text.count("\n", 0, start) + 1, text.count("\n", 0, end) + 2))
    return sorted(lines)


def _late(row: DraftRow) -> Issue:
    return Issue(
        "TEXT_NOT_KEPT",
        "the text was not kept: its writer sent a later one, or a discard, before it",
        f"To write over what is there, send it with a number above {row.number}.",
    )


def _stale(row: DraftRow) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "DRAFT_STALE",
        f"another text was typed meanwhile (at {row.typed_at}), so it was not written over",
        f"Nothing is lost: read it (artifacts.typed), and send yours with base {row.edit}.",
    )


HANDLERS = (Draft, Drafts, TypedTexts)
