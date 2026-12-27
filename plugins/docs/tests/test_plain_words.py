"""A title that a text says in plain words: where it does, the link that is put there, and the same
in a text that somebody typed meanwhile."""

from __future__ import annotations

import time

import pytest

from toft.core.mentions import mentions_in
from toft_docs.plain_words import (
    Title,
    is_looked_for,
    link_of,
    link_too,
    put_link,
    unlink,
    words_of,
)


def said(title: str, text: str) -> list[str]:
    """The text with a bar on both sides of each place."""
    return [f"{text[:a]}|{text[a:b]}|{text[b:]}" for a, b in Title(title).places(text)]


@pytest.mark.parametrize(
    ("title", "text", "found"),
    [
        ("Orders", "The orders of a day", "The |orders| of a day"),
        ("Đối soát", "xem doi  soat đơn", "xem |doi  soat| đơn"),
        ("Đối soát", "xem Đo\u0302\u0301i soa\u0301t.", "xem |Đo\u0302\u0301i soa\u0301t|."),
        ("Straße 5", "in strasse 5!", "in |strasse 5|!"),
        ("Orders", "**Orders**, (orders)", "**|Orders|**, (orders)"),
        ("Orders", "_Orders_", "_|Orders|_"),
        ("C# notes", "my c# notes", "my |c# notes|"),
        ("Orders", "| orders | x |", "| |orders| | x |"),
        ("Orders", "- [ ] ask of orders", "- [ ] ask of |orders|"),
        ("Orders", "> orders", "> |orders|"),
        ("Orders", "of orders- and", "of |orders|- and"),
        ("Orders", "[a](b_(c)) of orders", "[a](b_(c)) of |orders|"),
        ("Orders", "🙂 orders", "🙂 |orders|"),
        ("Orders", "read [this] of orders", "read [this] of |orders|"),
    ],
)
def test_whole_words_are_found_without_case_and_marks(title, text, found):
    assert said(title, text)[0] == found


@pytest.mark.parametrize(
    "text",
    [
        "reorders and orders2, orders-based, pre-orders",
        "[a [b]](c) [orders of](https://x.y/a_(orders)) [a\\] orders](b)",
        "raw_orders, orders_raw, orders.csv, data/orders, orders/x, #orders, a@orders",
        "`orders` and ``x orders``",
        "```\norders\n```",
        "    orders",
        "[[Orders]] ![[Orders]] [[Plan|the orders]] [[Plan of orders]]",
        "[the orders](https://x.y/orders) [orders][ref] ![orders](a.png)",
        "<https://x.y/ orders> https://x.y/?a=orders&b www.orders.no me@orders.no",
        "[orders]: https://x.y",
        "# Orders",
        "Orders\n======",
        "> ## The orders",
        "---\ntitle: orders\n---\ntext",
        "!orders [[orders",
        "[orders]",
        "ord\ners",
        "<b title='orders'>x</b>",
    ],
)
def test_what_is_code_a_link_an_address_a_heading_or_part_of_a_name_is_none(text):
    assert said("Orders", text) == []


@pytest.mark.parametrize("title", ["2026-12-24", "...", "12", "a | b", ""])
def test_a_title_without_a_letter_or_with_a_bar_is_not_looked_for(title):
    assert not is_looked_for(title)


@pytest.mark.parametrize(
    "part",
    ["orders ", "orders [", "<orders ", "[[orders ", "[a](orders ", "a\norders\n", "a:/", "\r"],
)
def test_a_long_text_is_read_in_a_time_that_grows_with_its_length(part):
    began = time.process_time()  # of this program alone, whatever else the computer does
    list(Title("Orders").places(f"{part * 40_000} orders"))
    assert time.process_time() - began < 10


@pytest.mark.parametrize(
    ("name", "words", "in_row", "link"),
    [
        ("Orders", "Orders", False, "[[Orders]]"),
        ("Orders", "orders", False, "[[Orders|orders]]"),
        ("Orders", "orders", True, r"[[Orders\|orders]]"),
        ("Orders", "Orders", True, "[[Orders]]"),
        ("personal:Orders", "Orders", False, "[[personal:Orders]]"),
        ("document:Orders", "ORDERS", False, "[[document:Orders|ORDERS]]"),
        ("[x] y", "[x] Y", False, r"[[\[x\] y|\[x\] Y]]"),
        ("C# notes", "c# notes", False, "[[C# notes|c# notes]]"),
        ("a: b", "a: b", False, "[[a: b]]"),
    ],
)
def test_a_link_says_the_words_as_they_stood_and_gives_them_back(name, words, in_row, link):
    lead, _, title = name.partition(":") if name.startswith(("personal", "document")) else ("",) * 3
    made = link_of(f"{lead}:" if lead else "", title or name, words, in_row=in_row)
    assert made == link and words_of(made) == words
    (one,) = mentions_in(made)
    assert one.sure


def test_words_that_no_link_could_give_back_are_not_offered():
    assert link_of("", "a\\", "a\\", in_row=False) is not None
    assert link_of("", "x" * 600, "X" * 600, in_row=False) is None  # longer than a link may be


def linked(text: str, words: str = "orders", nth: int = 0) -> tuple[str, str, int, int]:
    """The text, what it is with the link in it, and where and how long that is."""
    at = -1
    for _ in range(nth + 1):
        at = text.index(words, at + 1)
    done = put_link(text, at, at + len(words), "", "Orders")
    assert done is not None
    return text, done.text, at, len(done.link)


LINK = "[[Orders|orders]]"
TEXT = "One of orders here.\nTwo of orders there.\nThree\n"


@pytest.mark.parametrize(
    ("typed", "then"),
    [
        (TEXT, TEXT),
        ("New. " + TEXT, "New. " + TEXT),
        (TEXT + "More", TEXT + "More"),
        (TEXT.replace("Three", "Four"), TEXT.replace("Three", "Four")),
        (f"X {TEXT.replace('Three', 'Four')}", f"X {TEXT.replace('Three', 'Four')}"),
        # the line itself was typed in, on one side of it alone
        (TEXT.replace("Two of", "Both of"), TEXT.replace("Two of", "Both of")),
        (TEXT.replace(" there", " where"), TEXT.replace(" there", " where")),
    ],
)
def test_a_text_that_was_typed_meanwhile_gets_the_link_at_the_same_place(typed, then):
    _, after, at, length = linked(TEXT, nth=1)
    told = [at for at in range(len(then)) if then.startswith("orders", at)][1]
    assert link_too(typed, after, at, length) == f"{then[:told]}{LINK}{then[told + 6 :]}"


@pytest.mark.parametrize(
    "typed",
    [
        TEXT.replace("Two of orders", "Two of ORDERS"),
        TEXT.replace("Two of orders", "Two of orders2"),
        TEXT.replace("Two of orders", "Two of reorders"),
        TEXT.replace("Two of orders there.\n", ""),
        "",
        TEXT.replace("Two of orders", "Two of orders orders"),  # which of them it was isn't known
        "X " + TEXT.replace("Two of orders there", "Both of orders where") + "Y",
        TEXT.replace("Two of orders", "Two of `orders").replace("there.", "there`."),
    ],
)
def test_and_stays_as_it_was_typed_when_the_place_is_not_known(typed):
    _, after, at, length = linked(TEXT, nth=1)
    assert link_too(typed, after, at, length) == typed


def test_the_link_is_taken_out_again_and_the_words_are_as_they_were_letter_for_letter():
    for words in ("orders", "ORDERS", "Orders"):
        text = TEXT.replace("orders", words)
        _, after, at, length = linked(text, words, nth=1)
        out = unlink(after, after, at, length)
        assert (out.text, out.gone, out.stay) == (text, 1, 0)
        out = unlink("New. " + after + "More", after, at, length)
        assert out.text == "New. " + text + "More"


def test_a_link_that_was_changed_or_that_another_like_it_came_beside_stays():
    _, after, at, length = linked(TEXT, nth=1)
    for now in (after.replace("|orders", "|those"), after.replace(LINK, ""), ""):
        out = unlink(now, after, at, length)
        assert (out.text, out.gone, out.stay) == (now, 0, 1)
    both = f"X {LINK} {after.replace('there', 'where')}Y"  # one of them was put there by its writer
    out = unlink(both, after, at, length)
    assert (out.text, out.gone, out.is_sure) == (both, 0, False)
    moved = f"X {after.replace('there', 'where')}Y"  # it is the only one there is
    assert unlink(moved, after, at, length).text == moved.replace(LINK, "orders")
