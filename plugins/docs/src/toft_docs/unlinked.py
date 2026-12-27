"""The texts that say a document's title in plain words, for its page (`docs.unlinked`), and the
link that one press makes of one of those places (`docs.link_mention`).

**Which texts.** Those of the call's level, as they are now, unsaved words too; the last changed
first. One in the trash or put away is left out, and personal's from a tenant: nothing could be
linked there. The search index says which may have the words, and `toft_docs.plain_words` where.

**Exactly the place that was shown.** It is told with the text's `edit`, which every change raises:
a text that anybody wrote in since is refused, and nothing is guessed. The link is a version of its
own, as an entry of a daily log is (`toft_docs.entries`): a text that somebody types meanwhile gets
the link too (`toft_docs.meanwhile`), and `docs.undo` has the words back, for an hour."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from itertools import islice
from typing import Any

from toft.core.ages import stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.mentions import escaped
from toft.core.params import Params
from toft.core.personal import PREFIX, own_part
from toft.dispatch import Outcome, Request
from toft_docs import clock
from toft_docs.base import DocsChange, DocsRead
from toft_docs.carrying import KEPT_FOR
from toft_docs.catalog import CarriedRow, Current, DocsCatalog, DocumentRow
from toft_docs.documents import Document, Documents
from toft_docs.kinds import kind_of
from toft_docs.params import DOCUMENT
from toft_docs.plain_words import LEADS, Linked, Title, is_looked_for, put_link
from toft_docs.sentences import sentence
from toft_docs.writing import checked_text, revise

OF_ONE = 5  # places of one text: the rest are counted
MOST = 200  # texts of one answer
MOST_READ = 8_000_000  # characters that are looked in for one: a second or two

type Place = tuple[int, int]


@dataclass(frozen=True, kw_only=True)
class UnlinkedParams(Params):
    of: str = field(metadata={"help": "The document whose title is looked for: its id."})
    limit: int = field(default=50, metadata={"help": f"Texts to tell of, at most {MOST}."})


class Unlinked(DocsRead):
    """Say where other texts have a document's title in plain words, with the sentence around it."""

    name = "docs.unlinked"
    params_cls = UnlinkedParams
    hidden = True
    left = 0  # characters that this call may still look in

    def on_handle(self, request: Request[UnlinkedParams]) -> Outcome:
        p, documents = request.params, self.documents
        if not 1 <= p.limit <= MOST:
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`limit` is {p.limit}",
                f"Pass a number from 1 to {MOST}.",
            )
        found = documents.named(p.of)
        if not is_looked_for(own_part(found.title)):
            return self.told([], why="no_letters")
        catalog = documents.catalog()
        if catalog is None:
            return self.told([])
        with catalog:
            texts = self.texts(catalog, found)
            told: list[dict[str, Any]] = []
            self.left = MOST_READ
            while len(told) <= p.limit and (some := list(islice(texts, p.limit + 1))):
                active = self.active([now.row.id for now, _ in some])
                told += [
                    self.row(now, places, active[now.row.id])
                    for now, places in some
                    if now.row.id in active
                ]
        if told and lead_to(documents, found, told[0]["id"]) is None:
            return self.told([], why="another")
        return self.told(told[: p.limit], more=len(told) > p.limit or self.left <= 0)

    def told(self, rows: list[dict[str, Any]], *, why: str | None = None, more=False) -> Outcome:
        tenant = self.documents.tenant
        return Outcome(
            report={
                "looked": why is None,
                "why": why,
                "read_only": tenant.read_only or tenant.archived,
                "documents": rows,
                "more": more,
            }
        )

    def texts(self, catalog: DocsCatalog, found: Document) -> Iterator[tuple[Current, list[Place]]]:
        """Those that say the title, but for its own, as far as `left` goes."""
        name = own_part(found.title)
        title = Title(name)
        for id_ in catalog.may_say(name):
            if id_ == found.id and not found.personal:
                continue
            if self.left <= 0:
                return
            now = catalog.current(id_)
            self.left -= 0 if now is None else len(now.text)
            if now is not None and (places := list(title.places(now.text))):
                yield now, places

    def active(self, ids: list[str]) -> dict[str, Mapping[str, Any]]:
        """Those of `ids` that are not put away, with what lists say of each."""
        found = self.documents.context.dispatch(
            "artifacts.find", type=DOCUMENT, ids=ids, limit=len(ids), wide=True
        )
        return {str(one["id"]): one for one in found.report["artifacts"]}

    def row(self, now: Current, places: list[Place], its: Mapping[str, Any]) -> dict[str, Any]:
        lines = []
        for start, end in places[:OF_ONE]:
            before, after = sentence(now.text, start, end)
            words = now.text[start:end]
            lines.append(
                {"start": start, "end": end, "before": before, "words": words, "after": after}
            )
        return {
            "id": now.row.id,
            "title": its["name"],
            "kind": kind_of(its["kind"]).name,
            "edit": now.row.edit,
            "places": lines,
            "more": len(places) - len(lines),
        }


@dataclass(frozen=True, kw_only=True)
class LinkMentionParams(Params):
    doc: str = field(metadata={"help": "The document whose text is changed: its id."})
    to: str = field(metadata={"help": "The document that the words are the title of: its id."})
    edit: int = field(metadata={"help": "The `edit` of the text as it was told (docs.unlinked)."})
    start: int = field(metadata={"help": "Where the words start in it."})
    end: int = field(metadata={"help": "Where they end."})


class LinkMention(DocsChange):
    """Make a link of a document's title where another text says it in plain words.

    Refused when that text was changed since it was looked at."""

    name = "docs.link_mention"
    params_cls = LinkMentionParams
    hidden = True
    history_keys = ("id", "of", "version")

    def change(self, request: Request[LinkMentionParams]) -> Outcome:
        p, documents = request.params, self.documents
        within = documents.to_change(p.doc, self.name)
        within.whole  # noqa: B018 - refused when it has no text
        to = documents.named(p.to)
        lead = lead_to(documents, to, within.id)
        if lead is None:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "NAME_LEADS_ELSEWHERE",
                "another document has that title, and a link by it leads there",
                "Give one of them another title (toft docs rename), and link it then.",
            )
        name = own_part(to.title)
        title, done, edit = Title(name), Linked("", ""), 0

        def change(now: Current) -> str:
            nonlocal done
            is_there = now.row.edit == p.edit and (p.start, p.end) in title.places(now.text)
            made = put_link(now.text, p.start, p.end, lead, name) if is_there else None
            if made is None:
                raise HandlerError(
                    ErrorCategory.CONFLICT,
                    "MENTION_CHANGED",
                    "that text was changed since it was looked at, so nothing was linked",
                    "Look at the places as they are now, and link the one you mean.",
                )
            done = made
            return checked_text(made.text, self.settings.max_text_bytes)

        def also(row: DocumentRow, is_new: bool) -> None:
            nonlocal edit
            edit, now = row.edit, clock.now()
            catalog.forget_carried(stamp(now - KEPT_FOR))
            catalog.keep_carried(
                CarriedRow(
                    document_id=within.id, edit=edit, run_id=request.run_id, undoes=None,
                    version=row.latest, at=p.start, length=len(done.link), made_at=stamp(now),
                )
            )  # fmt: skip

        with documents.to_write() as catalog:
            version = revise(catalog, within.id, change, also)
        assert version is not None  # there is a text to write, or it was refused
        report = {
            "id": within.id,
            "of": to.ref,
            "version": version.version,
            "edit": edit,
            "start": p.start,
            "grew": len(done.link) - (p.end - p.start),  # by how much what is behind it moved
        }
        if request.caller is None:
            report["undo"] = request.run_id
        warnings = documents.tell(within.id)
        return Outcome(report=report, warnings=warnings, artifacts=(within.id,))


def lead_to(documents: Documents, found: Document, within: str) -> str | None:
    """What has to stand before the title for a link in the text of `within` to lead to `found`:
    nothing, where no other thing of the name comes before it. None when no link does."""
    leads = [f"{PREFIX if found.personal else ''}{lead}" for lead in LEADS]
    links = {lead: f"{lead}{escaped(own_part(found.title))}" for lead in leads}
    asked = {within: list(links.values())}
    (said,) = documents.context.dispatch("artifacts.mentioned", texts=asked).report["texts"]
    for lead, link in links.items():
        its = said["means"].get(link)
        if its is not None and its["id"] == found.ref and its["heading"] is None:
            return lead
    return None


HANDLERS = (Unlinked, LinkMention)
