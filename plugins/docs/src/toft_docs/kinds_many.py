"""The kind of many documents, set in one change: `docs.set_kind` for each, and one undo for all.

Which are changed is as for many artifacts (`toft.artifacts.many`): **named by hand**, all of them
change or none; **picked from a list**, one that changed since it was `seen`, or went, is left as it
is and told, and the rest goes through. A design is left too, as its review checklist and its
baseline are its kind's, and so is a log or a week's review, which toft made for its day.

The texts that are still a template are made anew first, each by itself, as `docs.set_kind` does it,
and then the kinds are set, in one transaction (`artifacts.set_kinds`). So a call that was ended
halfway is finished by the same call once more; and when one of them is refused, the texts that were
made are put back. What each was is written down before the first, and for its text which version of
it that is: an undo gives that text back, whatever the template says by then."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import is_id
from toft.core.params import Params
from toft.core.undo_store import changed_since, is_as_seen
from toft.dispatch import Outcome, Request
from toft_docs.base import DocsChange
from toft_docs.documents import Document, Documents
from toft_docs.handlers import Beginning, begin_as, beginning, make_anew
from toft_docs.kinds import DESIGN, STAGE, Kind, kind_named
from toft_docs.own_templates import remember, templates_in
from toft_docs.params import DOC, KIND, invalid
from toft_docs.templates_catalog import KeptChange
from toft_docs.writing import Text, cut

type Report = dict[str, Any]

AT_ONCE = 200  # documents that one call changes: as many as artifacts takes
NAMED = 5  # of those that keep an undo from being made, so many are named
CHANGED, TRASHED = "changed meanwhile", "in the trash"
OF_KIND = ("kind", "stage")  # what an artifact keeps of a document's kind


@dataclass(frozen=True, kw_only=True)
class KindManyParams(Params):
    kind: str = field(
        metadata={
            "help": "The new kind of each (docs kinds lists them). A text that is still the old "
            "kind's template becomes the new one's; any other stays as it is.",
            "positional": True,
            "complete": KIND,
            "unrecorded": True,
        }
    )
    docs: list[str] = field(
        metadata=DOC | {"help": f"The documents, up to {AT_ONCE}: each its title or its id."}
    )
    seen: Mapping[str, str] = field(
        default_factory=dict,
        metadata={
            "help": "How you saw each: its id, and its `mark` in the list (toft --json docs "
            "list). One that changed since is left as it is and told, and the rest goes through.",
            "unrecorded": True,
        },
    )
    dry_run: bool = field(
        default=False, metadata={"help": "Say what would change, and change nothing."}
    )


@dataclass(frozen=True)
class Left:
    """A document that is left as it is, and why. `found`: as it is now, None when it is gone."""

    id: str
    why: str
    found: Document | None = None


class SetKindMany(DocsChange):
    """Make many documents another kind, in one change that one undo takes back.

    Each text stays, unless it is still the old template. A design and a log keep their kind, which
    is said. --dry-run says what would change."""

    name = "docs.set_kind_many"
    params_cls = KindManyParams
    history_keys = ("kind", "changed", "unchanged", "left", "dry_run")
    tables = {
        "documents": {"id": str, "title": str, "was": str, "kind": str, "changes": bool,
                      "why": str}
    }  # fmt: skip

    def change(self, request: Request[KindManyParams]) -> Outcome:
        p, documents = request.params, self.documents
        kind = kind_to_give(p.kind)
        found = named(documents, p, self.name)
        turned = [one for one in found if isinstance(one, Document) and one.kind != kind]
        left = [one for one in found if isinstance(one, Left)]
        report: Report = {
            "kind": kind.name,
            "changed": len(turned),
            "unchanged": len(found) - len(turned) - len(left),
            "left": len(left),
            "dry_run": p.dry_run,
            "documents": [line(one, kind) for one in found],
        }
        warnings = told(left)
        if p.dry_run or not turned:
            return Outcome(report=report, warnings=warnings)
        templates = templates_in(documents)
        new = {one.id: beginning(documents, one, kind, templates) for one in turned}
        was = {one.id: held(one) | version_of(new[one.id]) for one in turned}
        now = {one.id: held(one) | given(one, kind) | text_of(new[one.id]) for one in turned}
        with documents.to_write() as catalog:
            remember(catalog, request, turned[0].id, was, now)
        made: list[str] = []
        try:
            for id_, begun in new.items():
                if begun is not None and make_anew(documents, id_, begun) is not None:
                    made.append(id_)
            marks = set_kinds(documents, was, now)
        except HandlerError:
            give_texts_back(documents, was, now, made)
            begin_as_now(documents, [one for one in turned if one.id in made])
            with documents.to_write() as catalog:
                catalog.drop_kept_change(request.run_id)
            raise
        keep_marks(documents, request.run_id, now, marks)
        if request.caller is None:
            report["undo"] = request.run_id
        return Outcome(report=report, warnings=warnings, artifacts=tuple(was))


def kind_to_give(text: str) -> Kind:
    """The kind that many can be given: INVALID_PARAMS for one that toft makes for a day or a week,
    and for a design, which starts with a checklist of its own."""
    kind = kind_named(text)
    if kind.dated:
        raise invalid(
            f"a {kind.name} is of its day, and toft makes it: no document becomes one",
            "Pick another kind: toft docs kinds",
        )
    if kind.name == DESIGN:
        raise invalid(
            "documents become a design one by one, as each starts a review checklist",
            "Make one a design: toft docs set_kind DOC design",
        )
    return kind


def named(documents: Documents, p: KindManyParams, operation: str) -> list[Document | Left]:
    """Each that `docs` names, once, in their order."""
    if not 0 < len(p.docs) <= AT_ONCE:
        raise invalid(
            f"`docs` takes 1 to {AT_ONCE} documents", "Pass the id of each: toft docs list"
        )
    known = by_ids(documents, [one for one in p.docs if is_id(one)])
    found: dict[str, Document | Left] = {}
    for at, given_ in enumerate(p.docs, 1):
        there = known.get(given_)
        if given_ in p.seen and is_id(given_) and (there is None or there.trashed):
            found.setdefault(given_, Left(given_, "gone" if there is None else TRASHED, there))
            continue  # and no title is looked for that says what an id does
        try:
            is_here = there is not None and not there.trashed
            one = there if there and is_here else documents.to_change(given_, operation)
            if p.seen and one is not there:  # found by its title, which says no mark
                one = by_ids(documents, [one.id]).get(one.id, one)
            one.whole  # noqa: B018 - one made halfway has no text to look at
        except HandlerError as exc:
            if len(p.docs) > 1:
                exc.message = f"document {at} of {len(p.docs)}: {exc.message}"
            raise
        why = why_left(one, p)
        found.setdefault(one.id, one if why is None else Left(one.id, why, one))
    if p.seen.keys() - found.keys():
        raise invalid(
            "`seen` has a key that is the id of none of `docs`",
            "Give it the `id` and the `mark` that the list has: toft --json docs list",
        )
    return list(found.values())


def why_left(one: Document, p: KindManyParams) -> str | None:
    seen = p.seen.get(one.id)
    # with no mark here it went for good since its title was looked up: that is a change too
    if seen is not None and not is_as_seen(seen, one.about.get("mark", "")):
        return CHANGED
    if one.kind.name == DESIGN or one.kind.dated:
        return f"a {one.kind.name} keeps its kind"
    return None


def by_ids(documents: Documents, ids: Sequence[str]) -> dict[str, Document]:
    """Those of the level that these ids name, also in the trash: 200 of them take one read of each
    catalog, and not one each."""
    if not ids:
        return {}
    found = documents.context.dispatch(
        "artifacts.find", type=documents.TYPE, level=documents.level(False), status="all",
        ids=list(ids), wide=True, limit=len(ids),
    )  # fmt: skip
    about = {str(one["id"]): one for one in found.report["artifacts"]}
    documents.unsaid(*(str(one["name"]) for one in about.values()))
    catalog = documents.catalog()
    if catalog is None:
        return {}
    with catalog:
        rows = catalog.documents(list(about))
    every = {id_: Document(one, False, rows.get(id_)) for id_, one in about.items()}
    return {id_: one for id_, one in every.items() if one.row is not None}


# -- what is set ----------------------------------------------------------------------------------


def held(one: Document) -> dict[str, Any]:
    return {name: one.about[name] for name in OF_KIND}


def given(one: Document, kind: Kind) -> dict[str, str | None]:
    """What is new of that: the kind, and the first stage of one that has none yet. An archived one
    gets it when it is active again, as it is with `docs.set_kind`."""
    stage = kind.field(STAGE)
    begins = stage is not None and one.about["stage"] is None and one.about["status"] == "active"
    return {"kind": kind.name} | ({"stage": stage.default} if stage and begins else {})


def version_of(begun: Beginning | None) -> dict[str, Any]:
    """Which version of a text that is made anew has it as it was."""
    return {} if begun is None else {"version": begun.was}


def begin_as_now(documents: Documents, those: Sequence[Document]) -> None:
    """Another call gave some of them a kind while this one had made their texts, and so left these
    alone: they begin as that kind does."""
    now = by_ids(documents, [one.id for one in those])
    for was in those:
        if (one := now.get(was.id)) and one.kind != was.kind and not one.trashed:
            begin_as(documents, was, one.kind)


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def text_of(begun: Beginning | None) -> dict[str, Any]:
    """What tells the text that it is made: as long as it is the one there, nobody wrote since."""
    return {} if begun is None else {"text": digest(begun.text)}


def set_kinds(
    documents: Documents,
    was: Mapping[str, Any],
    now: Mapping[str, Any],
    takes_back: Mapping[str, Sequence[str]] | None = None,
) -> dict[str, list[str]]:
    """Set each one's kind and stage, all or none; the mark that each had before that, and has by
    it. `takes_back`: those marks of the change that this one takes back."""

    def of_kind(what: Mapping[str, Any]) -> dict[str, Any]:
        return {name: what[name] for name in OF_KIND}

    kinds = {id_: {"was": of_kind(was[id_]), "now": of_kind(now[id_])} for id_ in now}
    done = documents.context.dispatch(
        "artifacts.set_kinds", kinds=kinds, takes_back=dict(takes_back or {})
    )
    return dict(done.report["marks"])


def keep_marks(
    documents: Documents, run_id: str, now: Mapping[str, Any], marks: Mapping[str, Any]
) -> None:
    """Keep the marks of each, for its undo: it has the one of before then."""
    with documents.to_write() as catalog:
        catalog.became(run_id, {id_: one | {"at": marks[id_]} for id_, one in now.items()})


def give_texts_back(
    documents: Documents, was: Mapping[str, Any], became: Mapping[str, Any], ids: Iterable[str]
) -> None:
    """Each text that was made anew as it was before, from its version; one that somebody wrote in
    since stays, and so does one that was not made."""
    with documents.to_write() as catalog:
        for id_ in ids:
            made, current = became[id_].get("text"), catalog.current(id_)
            if made is None or current is None or digest(current.text) != made:
                continue
            text = catalog.text(id_, was[id_]["version"])
            if text is None:
                continue
            try:
                cut(catalog, id_, Text(text=text, base=current.row.edit), None)
            except HandlerError as exc:
                if exc.code != "DRAFT_STALE":
                    raise


# -- what is said ---------------------------------------------------------------------------------


def line(one: Document | Left, kind: Kind) -> Report:
    found = one.found if isinstance(one, Left) else one
    was = None if found is None else found.kind.name
    is_left = isinstance(one, Left)
    return {
        "id": one.id,
        "title": None if found is None else found.title,
        "was": was,
        "kind": was if is_left else kind.name,
        "changes": not is_left and was != kind.name,
        "why": one.why if isinstance(one, Left) else None,
    }


def told(left: Sequence[Left]) -> tuple[Issue, ...]:
    """That some were left as they are, and why; not which, as a title is the owner's."""
    if not left:
        return ()
    whys = Counter(one.why for one in left)
    why = ", ".join(f"{n} {why}" for why, n in whys.items()) if len(whys) > 1 else left[0].why
    many = "1 document was left as it is"
    if len(left) > 1:
        many = f"{len(left)} documents were left as they are"
    hint = "See them as they are now: toft docs list --status all"
    return (Issue("DOCUMENTS_LEFT", f"{many}: {why}", hint, ErrorCategory.CONFLICT),)


# -- undo -----------------------------------------------------------------------------------------


def take_back_kinds(documents: Documents, done: KeptChange) -> Report:
    """Give each the kind and the text it had, all or none; one that has them again already is
    passed over, and so is one that is gone for good. A stage that was set since stays, and so does
    a text that was written since."""
    was, became = done.was, done.became
    known = by_ids(documents, list(was))
    if not known:
        raise changed_since("it is gone" if len(was) == 1 else "they are all gone")
    wrong = {id_: why for id_, one in known.items() if (why := why_not(one, was, became))}
    if wrong:
        raise not_as_left(wrong, len(was))
    back = [one for one in known.values() if one.about["kind"] != was[one.id]["kind"]]
    now = {
        one.id: {"kind": was[one.id]["kind"], "stage": stage_back(one, was[one.id], became[one.id])}
        for one in back
    }
    if now:
        marks = {id_: became[id_]["at"] for id_ in now if "at" in became[id_]}
        set_kinds(documents, {one.id: held(one) for one in back}, now, marks)
    give_texts_back(documents, was, became, known)
    with documents.to_write() as catalog:
        catalog.drop_kept_change(done.run_id)
    return {"undone": done.operation, "id": next(iter(known)), "documents": len(known),
            "gone": len(was) - len(known)}  # fmt: skip


def why_not(one: Document, was: Mapping[str, Any], became: Mapping[str, Any]) -> str | None:
    if one.trashed:
        return f"it is {TRASHED}"
    if one.about["kind"] not in (was[one.id]["kind"], became[one.id]["kind"]):
        return "its kind was changed again"
    return None


def stage_back(one: Document, was: Mapping[str, Any], became: Mapping[str, Any]) -> str | None:
    stage: str | None = one.about["stage"]
    return was["stage"] if stage == became["stage"] else stage


def not_as_left(wrong: Mapping[str, str], many: int) -> HandlerError:
    """CHANGED_SINCE, with how many are not as the change left them, and which."""
    ids, (first, *_) = list(wrong), wrong.values()
    if many == 1:
        return changed_since(first)
    are = "is not as the change left it" if len(ids) == 1 else "are not as the change left them"
    exc = changed_since(first)
    exc.message = f"{len(ids)} of the {many} {are}, so none was changed. Of the first: {first}"
    more = f" and {len(ids) - NAMED} more" if len(ids) > NAMED else ""
    exc.hint = f"{exc.hint.rstrip('.')}. The ones to look at: {', '.join(ids[:NAMED])}{more}."
    return exc


HANDLERS = (SetKindMany,)
