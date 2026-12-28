"""One tag, one spelling: a tag that the level has in another case, or with a mark written another
way, is that one, and is not to stand beside it.

`oracle` and `Oracle` are one tag to every filter, but two in a list of tags, each with a part of
what has them. So a tag that is typed is saved as the level spells it already, and a nested one
(`Oracle/new`) as the level spells the part that is there (`oracle/new`). Where a level has two
spellings from before, the very one that is typed stays, else the one that more has is taken.

What a script calls keeps the tag that it gave (`artifacts.tag`, and what makes an artifact with
tags): the operations of many at once spell it so, and the console, as somebody types there."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence

from toft.artifacts.catalog import ArtifactCatalog, Filter
from toft.artifacts.fields import name_key
from toft.artifacts.reads import above


def spelled(cat: ArtifactCatalog, tags: Sequence[str]) -> list[str]:
    """`tags` as the level spells them, each once: those of what is archived count too."""
    there: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for each, artifacts in cat.tagged(Filter(status=None)):
        for one in {part for tag in each for part in above(tag)}:
            there[name_key(one)][one] += artifacts
    kept: dict[str, str] = {}
    for tag in tags:
        its = _as_known(there, tag)
        kept.setdefault(name_key(its), its)
        for part in above(its):  # for the next one that is typed beside it
            there[name_key(part)][part] += 0
    return list(kept.values())


def _as_known(there: dict[str, Counter[str]], tag: str) -> str:
    for part in above(tag):
        spellings = there.get(name_key(part))
        if spellings:
            known = part if part in spellings else min(spellings, key=lambda s: (-spellings[s], s))
            return known + tag[len(part) :]
    return tag
