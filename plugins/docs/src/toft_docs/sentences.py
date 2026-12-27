"""Where the texts of documents link to an artifact, each link with the sentence around it: on a
document's page and on a library file's (`docs.backlinks`, `docs.library_uses`).

What a link means is asked of the artifacts module (`artifacts.mentioned`), so one is found by a
name that the artifact had, too. The text is a document's last version, which its links are of; a
draft is nobody's to read elsewhere, until it is kept. One in the trash is left out: nobody reads
it. A sentence is the owner's text: it is in the answer and nowhere else."""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping
from itertools import islice
from typing import Any

from toft.core.mentions import SHOWS, mentions_in
from toft.core.personal import PREFIX, own_part
from toft_docs.documents import Documents
from toft_docs.linking import AT_ONCE

AROUND = 160  # characters of a sentence on each side of a link
MOST_PLACES = 20  # of a text's links to one artifact, the first
# how a sentence ends within its line: its sign, and what closes behind it
_END = re.compile(r"[.!?\u2026][\"'\u201d\u2019\u00bb)\]*_]*(?=\s)")
# what a line of Markdown may start with, before its first word
_POINT = re.compile(r"\s*(?:(?:>|\||#{1,6}\s|[-*+]\s(?:\[[ xX]\]\s)?|\d{1,9}[.)]\s)\s*)*")
_ROW_ENDS = re.compile(r"\s*\|\s*\Z")

type Links = dict[str, dict[str, list[str]]]  # of each text, those that mean each artifact


def links_of(documents: Documents, sources: Collection[str]) -> Links:
    """For each of these documents, but for those in the trash, the links of its text
    (`Mention.link`) by the artifacts that they mean."""
    links: dict[str, list[str]] = {}
    for personal, ids in by_level(sources).items():
        catalog = documents.catalog(personal=personal)
        if catalog is None:
            continue
        with catalog:
            gone = catalog.trashed()
            for some in chunks([id_ for id_ in ids if id_ not in gone]):
                for id_, its in catalog.targets(some).items():
                    links[PREFIX + id_ if personal else id_] = its
    means: Links = {}
    for some in chunks(links):
        asked = {ref: links[ref] for ref in some}
        found = documents.context.dispatch("artifacts.mentioned", texts=asked).report["texts"]
        for text in found:
            its = means.setdefault(str(text["id"]), {})
            for link, one in text["means"].items():
                if one is not None:
                    its.setdefault(str(one["id"]), []).append(link)
    return means


def places(documents: Documents, said: Mapping[str, Collection[str]]) -> dict[str, dict[str, Any]]:
    """Where each document's last version has one of the links that are given for it: each with the
    sentence around it, and how many there are."""
    found = {}
    for personal, ids in by_level(said).items():
        catalog = documents.catalog(personal=personal)
        if catalog is None:
            continue
        with catalog:
            for id_ in ids:
                ref = PREFIX + id_ if personal else id_
                found[ref] = places_in(catalog.last_text(id_) or "", said[ref])
    return found


def places_in(text: str, links: Collection[str]) -> dict[str, Any]:
    wanted = set(links)
    found = [one for one in mentions_in(text) if one.link in wanted]
    lines = []
    for one in found[:MOST_PLACES]:
        start = one.start - (len(SHOWS) if one.shows else len("[["))
        before, after = sentence(text, start, one.end + len("]]"))
        here = text[start : one.end + len("]]")]
        lines.append({"before": before, "link": here, "after": after, "shows": one.shows})
    return {"places": lines, "times": len(found)}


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
    """What is before and after `text[start:end]` in its sentence: in its line at most (a row of a
    table is one), and no more than `AROUND` on a side, where `...` stands for the rest."""
    line = max(text.rfind("\n", 0, start), text.rfind("\r", 0, start)) + 1
    before = text[max(line, start - AROUND) : start]
    after, more = re.split(r"[\r\n]", text[end : end + AROUND + 1], maxsplit=1)[0], ""
    if len(after) > AROUND:
        after, more = after[:AROUND], "..."
    is_row = text[line:start].lstrip().startswith("|")
    cut = max((one.end() for one in _END.finditer(before)), default=0)
    if cut:  # nothing is before one that begins its sentence
        before = before[cut:].lstrip()
    elif start - AROUND > line:
        before = f"...{before}"
    else:
        before = _POINT.sub("", before, count=1)
    if stop := _END.search(after):
        after, more = after[: stop.end()], ""
    if is_row and not more:
        after = _ROW_ENDS.sub("", after)
    return before, f"{after}{more}".rstrip()
