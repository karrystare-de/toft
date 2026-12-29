"""A document's links in a copy for personal, and in one for a tenant."""

from __future__ import annotations

import time

import pytest

from toft.tenants.links import Unlinked, linked_back, links_of, unlinked


@pytest.mark.parametrize(
    ("text", "wanted"),
    [
        ("no link", Unlinked("no link")),
        ("see [[Order rules]].", Unlinked("see Order rules.", links=1)),
        ("[[a#Flow]] and [[query:b]]", Unlinked("a#Flow and query:b", links=2)),
        ("[[personal:MERGE notes]]", Unlinked("[[MERGE notes]]")),
        ("![[flow.png]] ![[personal:map.pdf]]", Unlinked("flow.png ![[map.pdf]]", shown=1)),
        # apart in the text, one word in the copy: the scan has to read the copy
        ("[[Con]]toso", Unlinked("Contoso", links=1)),
        ("`[[ -f x ]]` [[y]]", Unlinked("`[[ -f x ]]` y", links=1)),
        ("``a ` [[x]]`` [[y]]", Unlinked("``a ` [[x]]`` y", links=1)),
        ("```sh\n[[ -f x ]]\n```\n[[y]]", Unlinked("```sh\n[[ -f x ]]\n```\ny", links=1)),
        ("~~~\n[[x]]", Unlinked("~~~\n[[x]]")),
        ("[[a\nb]] [[]] [x]", Unlinked("[[a\nb]] [[]] [x]")),
        ("[[[x]]]", Unlinked("[x]", links=1)),
        # the words a link shows are what a reader saw of it
        ("[[Order rules#Flow|the rules]]", Unlinked("the rules", links=1)),
        ("[[a|]] [[a| ]]", Unlinked("a| a|", links=2)),
        (r"[[a \[b\] \| c]]", Unlinked("a [b] | c", links=1)),
        ("[[ personal:a|b]]", Unlinked("[[a|b]]")),
        # in a table's row, `\|` starts the words, and a bar in the copy would start a cell
        (
            r"""| x | [[Order rules\|the rules]] |
| - | - |
| [[a\|b]] | [[c]] |""",
            Unlinked(
                """| x | the rules |
| - | - |
| b | c |""",
                links=3,
            ),
        ),
        (
            "a | b\n- | -\n" r"[[c\|d \| e]] | [[f\|]]" "\n",
            Unlinked("a | b\n- | -\n" r"d \| e | f\|" "\n", links=2),
        ),
        (r"\[[a]] and \\[[b]]", Unlinked(r"\[[a]] and \\b", links=1)),
        (r"a \| [[c\|d]]", Unlinked(r"a \| c|d", links=1)),  # no cell ends there
        # what another reader takes for code stays as it is
        ("\t[[a]]\n\n    [[b]]\n", Unlinked("\t[[a]]\n\n    [[b]]\n")),
    ],
)
def test_a_link_to_the_tenants_own_things_becomes_its_text(text, wanted):
    assert unlinked(text) == wanted


@pytest.mark.parametrize(
    ("text", "wanted", "links"),
    [
        ("no link", "no link", 0),
        ("see [[Order rules]].", "see [[personal:Order rules]].", 1),
        ("[[a#Flow|its flow]] ![[b.png]]", "[[personal:a#Flow|its flow]] ![[personal:b.png]]", 2),
        ("[[query:orders]]", "[[personal:query:orders]]", 1),
        ("[[personal:a]] [[ personal:b]]", "[[personal:a]] [[ personal:b]]", 2),
        ("[[#Flow]]", "[[#Flow]]", 0),
        ("`[[ -f x ]]` [[y]]", "`[[ -f x ]]` [[personal:y]]", 1),
        ("```sh\n[[ -f x ]]\n```\n", "```sh\n[[ -f x ]]\n```\n", 0),
    ],
)
def test_a_link_of_personals_names_personals_thing_in_a_tenant(text, wanted, links):
    assert linked_back(text) == (wanted, links)


@pytest.mark.parametrize("part", ["`", "``` ", "```\n", "[[", "[[x", "![[", "``x`", "~~~\n[["])
def test_a_text_made_to_be_slow_is_not(part):
    begun = time.perf_counter()
    unlinked(part * 100_000)
    links_of(part * 100_000)
    linked_back(part * 100_000)
    assert time.perf_counter() - begun < 5
