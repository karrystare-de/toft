"""Which documents show a library file (`![[it]]`) or name it (`[[it]]`), and where: for a whole
list in one read, and for one file with the sentence around each.

Which documents they are is what the artifacts module keeps of their last versions
(`artifacts.mentioning`); how each says it is asked of the same links, so a file is found by the
name it had too. One in the trash is left out: nobody reads it."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, field
from itertools import islice
from typing import Any

from toft.core.mentions import SHOWS, mentions_in, shows
from toft.core.params import Params
from toft.core.personal import PREFIX, own_part
from toft.dispatch import Outcome, Request
from toft_docs.documents import Documents
from toft_docs.library import LibraryRead
from toft_docs.linking import AT_ONCE

AROUND = 160  # characters of a sentence on each side of a link
PLACES = 20  # of a document's links to a file, the first
_ENDS = (". ", "! ", "? ")  # how a sentence ends within its line
# what a line of Markdown may start with, before its first word
_POINT = re.compile(r"\s*(?:(?:>|#{1,6}\s|[-*+]\s(?:\[[ xX]\]\s)?|\d{1,9}[.)]\s)\s*)*")

type Links = Mapping[str, Collection[str]]  # the links of each document that mean the file


@dataclass(frozen=True, kw_only=True)
class LibraryUsesParams(Params):
    files: list[str] = field(metadata={"help": "Library files, by their ids."})
    sentences: bool = field(
        default=False, metadata={"help": "Also the sentence around each place.", "unrecorded": True}
    )


class LibraryUses(LibraryRead):
    """Say which documents show or name each of these library files, for a page."""

    name = "docs.library_uses"
    params_cls = LibraryUsesParams
    hidden = True

    def on_handle(self, request: Request[LibraryUsesParams]) -> Outcome:
        p = request.params
        refs = list(dict.fromkeys(p.files))
        found = self.context.dispatch("artifacts.mentioning", ids=refs).report["mentioning"]
        sources = {str(one["id"]): one for rows in found.values() for one in rows}
        said = self.said(sources)
        uses: dict[str, list[dict[str, Any]]] = {}
        for ref, rows in found.items():
            uses[ref] = []
            for one in rows:
                links = said.get(str(one["id"]), {}).get(ref)
                if links is None:  # in the trash, or its text was saved just now
                    continue
                use = {
                    "id": one["id"],
                    "title": one["name"],
                    "kind": one["kind"],
                    "status": one["status"],
                    "shows": any(map(shows, links)),
                }
                if p.sentences:
                    use |= self.places(str(one["id"]), links)
                uses[ref].append(use)
        return Outcome(report={"uses": uses})

    def said(self, sources: Collection[str]) -> dict[str, dict[str, list[str]]]:
        """For each of these documents, but for those in the trash, the links of its text by what
        they mean."""
        links: dict[str, list[str]] = {}
        for personal, ids in by_level(sources).items():
            catalog = self.documents.catalog(personal=personal)
            if catalog is None:
                continue
            with catalog:
                gone = catalog.trashed()
                for some in chunks([id_ for id_ in ids if id_ not in gone]):
                    for id_, its in catalog.targets(some).items():
                        links[PREFIX + id_ if personal else id_] = its
        means: dict[str, dict[str, list[str]]] = {}
        for some in chunks(links):
            asked = {ref: links[ref] for ref in some}
            for text in self.context.dispatch("artifacts.mentioned", texts=asked).report["texts"]:
                its = means.setdefault(str(text["id"]), {})
                for link, found in text["means"].items():
                    if found is not None:
                        its.setdefault(str(found["id"]), []).append(link)
        return means

    def places(self, ref: str, links: Collection[str]) -> dict[str, Any]:
        """Where a document's last version has one of these links: each with the sentence around
        it, and how many there are."""
        personal = ref.startswith(PREFIX)
        catalog = Documents(self.context).catalog(personal=personal)
        text = ""
        if catalog is not None:
            with catalog:
                text = catalog.last_text(own_part(ref)) or ""
        wanted = set(links)
        found = [one for one in mentions_in(text) if one.link in wanted]
        places = []
        for one in found[:PLACES]:
            start = one.start - (len(SHOWS) if one.shows else len("[["))
            before, after = sentence(text, start, one.end + len("]]"))
            here = text[start : one.end + len("]]")]
            places.append({"before": before, "link": here, "after": after, "shows": one.shows})
        return {"places": places, "times": len(found)}


def by_level(refs: Collection[str]) -> dict[bool, list[str]]:
    """These ids at their own levels: the call's (False), and personal's, from a tenant."""
    found: dict[bool, list[str]] = {}
    for ref in refs:
        found.setdefault(ref.startswith(PREFIX), []).append(own_part(ref))
    return found


def chunks(ids: Collection[str]) -> Iterator[list[str]]:
    left = iter(ids)
    while some := list(islice(left, AT_ONCE)):
        yield some


def sentence(text: str, start: int, end: int) -> tuple[str, str]:
    """What is before and after `text[start:end]` in its sentence: in its line at most, and no more
    than `AROUND` on a side, where `...` stands for the rest."""
    line = text.rfind("\n", 0, start) + 1
    before = text[max(line, start - AROUND) : start]
    after = text[end : end + AROUND].partition("\n")[0]
    cut = max((at + len(mark) for mark in _ENDS if (at := before.rfind(mark)) >= 0), default=0)
    stop = min((at + 1 for mark in _ENDS if (at := after.find(mark)) >= 0), default=0)
    if cut:
        before = before[cut:]
    elif start - AROUND > line:
        before = f"...{before}"
    else:
        before = _POINT.sub("", before, count=1)
    if stop:
        after = after[:stop]
    elif len(after) == AROUND and text[end + AROUND : end + AROUND + 1] not in ("", "\n"):
        after = f"{after}..."
    return before, after.rstrip()


HANDLERS = (LibraryUses,)
