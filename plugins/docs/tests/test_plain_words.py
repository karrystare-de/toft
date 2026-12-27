"""A title that a text says in plain words: where it does, the link that is put there, and the same
in a text that somebody typed meanwhile."""

from __future__ import annotations

import random
import time

import pytest

from toft.core.mentions import mentions_in
from toft_docs import plain_words
from toft_docs.checklist import Taken
from toft_docs.plain_words import (
    Linked,
    Title,
    is_link,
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
        (
            "Orders",
            "a [b\n\norders of](c)",
            "a [b\n\n|orders| of](c)",
        ),  # two paragraphs are no link
        ("Orders", "a <!-- x --> orders", "a <!-- x --> |orders|"),
        (
            "Orders",
            "<details>\n\nof orders\n\n</details>",
            "<details>\n\nof |orders|\n\n</details>",
        ),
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
        "orders(1), orders[2]",  # behind a link either is where Markdown's own link goes
        "ord\ners",
        "<b title='orders'>x</b>",
        # over more than one line of a paragraph
        "[the\norders list](https://x.y) and [of\r\norders][ref] and [x](<a\norders>)",
        "Text <!-- a\norders --> and <a\ntitle='of orders'>",
        "<!--\n\norders\n\n-->\n",
        "<details>\n<summary>x</summary>\nof orders\n</details>\n",
        "- a\n\n  <div>\n  orders\n  </div>\n",
        "See [[Plan [draft] for orders 2026]] first.",  # brackets of its own, as core reads it
        "![[Plan [draft] for orders 2026]]",
        "When a<b use `x`, and check orders.",  # for another reader it may be code
    ],
)
def test_what_is_code_a_link_an_address_a_heading_or_part_of_a_name_is_none(text):
    assert said("Orders", text) == []


@pytest.mark.parametrize("title", ["2026-12-24", "...", "12", "a | b", ""])
def test_a_title_without_a_letter_or_with_a_bar_is_not_looked_for(title):
    assert not is_looked_for(title)


@pytest.mark.parametrize(
    "part",
    ["orders ", "orders [", "<orders ", "[[orders ", "[a](orders ", "a\norders\n", "a:/", "\r"]
    + ["<!-- orders ", "[orders\n", "[a](orders\n", "<a orders\n", "[a][b\n", "](a(\n"],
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


def test_a_bar_on_either_side_makes_the_line_a_row():
    for text, row in (
        ("a | orders", "a | [[Orders\\|orders]]"),
        ("orders | a", "[[Orders\\|orders]] | a"),
    ):
        at = text.index("orders")
        done = put_link(text, at, at + 6, "", "Orders")
        assert done is not None and done.text == row


@pytest.mark.parametrize(
    ("text", "at"),
    [
        ("`orders`", 1),
        ("See [[Plan [draft] for orders 2026]].", 23),
        ("When a<b use `x`, and check orders.", 28),
        ("# orders", 2),
        ("raw_orders", 4),
        ("of orders", 2),  # no whole words of the title
    ],
)
def test_no_link_is_put_where_none_is_offered(text, at):
    assert put_link(text, at, at + 6, "", "Orders") is None


@pytest.mark.parametrize("sign", "!([`")
def test_a_title_that_ends_with_a_backslash_takes_no_other_ones_meaning(sign):
    assert said("end\\", f"the end\\{sign}[a]]") == []


BITS = (
    *("orders", "Orders", "see orders now", "\nsee orders now\n", "x", "a", "🙂"),
    *(" ", "\n", "|", "`", "[", "]", "[[", "]]", "![[", "\\", ".", "- ", "    ", "```\n", "#"),
    *("(", ")", "<", ">", "[[Orders]]", "[[Plan [a] orders]]"),
)


def test_what_is_offered_can_be_linked_and_every_other_link_is_as_it_was():
    rnd = random.Random(137)
    many = 0
    for _ in range(3_000):
        text = "".join(rnd.choices(BITS, k=rnd.randint(2, 18)))
        links = [one.link for one in mentions_in(text)]
        for start, end in Title("Orders").places(text):
            many += 1
            done = put_link(text, start, end, "", "Orders")
            assert done is not None, text
            now = [(one.start - 2, one.link) for one in mentions_in(done.text)]
            assert (start, done.link[2:-2]) in now, text
            now.remove((start, done.link[2:-2]))
            assert [link for _, link in now] == links, text
    assert many > 1_000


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
        # the line itself was typed in, on one side of it alone, or was cut in two there
        (TEXT.replace("Two of", "Both of"), TEXT.replace("Two of", "Both of")),
        (TEXT.replace(" there", " where"), TEXT.replace(" there", " where")),
        (TEXT.replace("Two of", "Two more of"), TEXT.replace("Two of", "Two more of")),
        (TEXT.replace("Two of", "of"), TEXT.replace("Two of", "of")),
        (TEXT.replace(" there", ""), TEXT.replace(" there", "")),
        (TEXT.replace("Two of", "Two\n\nof"), TEXT.replace("Two of", "Two\n\nof")),
        (TEXT.replace(" there", " over there"), TEXT.replace(" there", " over there")),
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
        # and where no link would be offered in what was typed
        TEXT.replace("Two of orders", "Two of orders.csv"),
        TEXT.replace("Two of orders", "Two of #orders"),
        TEXT.replace("Two of orders", "Two of /orders"),
        TEXT.replace("Two of orders", "Two of raw_orders"),
        TEXT.replace("Two of orders", "# Two of orders"),
        TEXT.replace("Two of orders", "[two]: Two of orders"),
        TEXT.replace("Two of orders there.", "Two of orders there. | x"),  # a cell would end
    ],
)
def test_and_stays_as_it_was_typed_when_the_place_is_not_known(typed):
    _, after, at, length = linked(TEXT, nth=1)
    assert link_too(typed, after, at, length) == typed


@pytest.mark.parametrize(
    ("was", "nth", "typed"),
    [
        # the line that was pressed is gone, and the one above it ends as it did
        ("- check orders\n- count orders\n", 1, "- check orders\n"),
        ("Ana looks after orders.\nWe never delete orders.\n", 1, "Ana looks after orders.\n"),
        # it is gone, and the one below begins as it did
        ("orders are late.\norders of today.\n", 0, "orders of today.\n"),
        ("orders are late.\norders of today.\nEnd\n", 0, "orders of today.\nThe end\n"),
        # one of two that say the same is gone, or a third came
        ("- orders\n- orders\n", 0, "- orders\n"),
        ("- orders\n- orders\n", 1, "- orders\n- orders\n- orders\n"),
        ("- orders\nx\n- orders\n", 0, "x\n- orders\ny\n"),
        # it is gone, and a line that came at the other end leaves the text as many lines as before
        ("a\n- check orders\n- count orders\nb\n", 0, "a\n- count orders\nb\nc\n"),
        ("a\n- check orders\n- count orders\nb\n", 1, "c\na\n- check orders\nb\n"),
        # two of one line changed places, and one of them is gone from it
        ("check orders, count orders", 1, "count orders, check orders"),
        ("check orders, count orders", 1, "check orders"),
    ],
)
def test_no_other_line_or_words_get_the_link_of_the_one_that_was_pressed(was, nth, typed):
    _, after, at, length = linked(was, nth=nth)
    assert link_too(typed, after, at, length) == typed


@pytest.mark.parametrize(
    ("was", "now"),  # the link was made at the `%`
    [
        # the line it was made in is gone, and one with a link of its writer's ends as it did
        (f"- see {LINK}\n- count %\n", f"- see {LINK}\n"),
        (f"Ana has {LINK}.\nNever delete %.\n\nEnd\n", f"Ana has {LINK}.\n\nEnd\n"),
        # it is gone, and the same link was typed elsewhere
        ("a\n%\nb\n", f"a\nb\nMine: {LINK} stays.\n"),
        ("Never delete %.\nx\nEnd\n", f"x\nNew: ask Bo about {LINK}, he knows.\nEnd\n"),
        # its line was written anew, with such a link
        ("a\n- count %, all\nb\n", f"a\n- ask Bo about {LINK}.\nb\n"),
        # one of two went, or a second came
        (f"{LINK} %\n", f"{LINK}\n"),
        ("- %\nx\n", f"- {LINK}\n- {LINK}\nx\n"),
    ],
)
def test_the_undo_takes_no_link_apart_that_it_does_not_know_to_be_the_one(was, now):
    out = unlink(now, was.replace("%", LINK), was.index("%"), len(LINK))
    assert (out.text, out.gone, out.stay, out.is_sure) == (now, 0, 1, False)


def test_two_links_of_one_line_are_taken_out_in_either_order():
    first, both = f"{LINK} and orders.", f"{LINK} and {LINK}."
    assert unlink(both, first, 0, len(LINK)).text == f"orders and {LINK}."
    at = both.rindex(LINK)
    assert unlink(both, both, at, len(LINK)).text == first
    assert unlink(f"orders and {LINK}.", both, at, len(LINK)).text == "orders and orders."


@pytest.mark.parametrize("typed", [" and [[Lines]]", " [[task:Ask|task]]", "]]"])
def test_what_was_typed_behind_the_link_may_end_as_it_does(typed):
    """It stands there once, so nothing else can be it, whatever the two have in common."""
    after = f"- [ ] See {LINK}"
    out = unlink(f"{after}{typed}\n", f"{after}\n", after.index(LINK), len(LINK))
    assert (out.text, out.gone) == (f"- [ ] See orders{typed}\n", 1)


@pytest.mark.parametrize(
    ("was", "now"),
    [
        ("- count %, all", f"- lose m {LINK}. "),  # written anew, and it begins at the same letter
        ("- count %, all", f"- ask Bo of {LINK}, too"),
        ("%, late", f"late, {LINK}"),  # it moved in its line
    ],
)
def test_the_one_link_of_a_line_that_was_written_anew_stays(was, now):
    out = unlink(now, was.replace("%", LINK), was.index("%"), len(LINK))
    assert (out.text, out.gone, out.is_sure) == (now, 0, False)


def test_so_are_those_of_a_title_of_more_words():
    link = "[[Orders extract|orders extract]]"
    both = f"{link} and {link}."
    at = both.rindex(link)
    out = unlink(f"orders extract and {link}.", both, at, len(link))
    assert out.text == "orders extract and orders extract."


@pytest.mark.parametrize(
    ("was", "nth", "typed", "told"),
    [
        ("- check orders\n- count orders\n", 1, "- count orders\n- check orders\n", 0),  # it moved
        ("- orders\nx\n- orders\n", 2, "- orders\ny\nx\n- orders\n", 2),
        ("- orders\nx\n- orders\n", 2, "x\n- orders\n", 1),
        ("- orders\nx\n- orders\n", 0, "- orders\nx y\n- orders\n", 0),
        ("One orders, two orders.", 1, "One orders, two orders. And three.", 1),
    ],
)
def test_a_line_or_words_that_stand_there_twice_are_known_by_what_is_around_them(
    was, nth, typed, told
):
    nth = min(nth, was.count("orders") - 1)
    _, after, at, length = linked(was, nth=nth)
    here = [at for at in range(len(typed)) if typed.startswith("orders", at)]
    want = here[min(told, len(here) - 1)]
    assert link_too(typed, after, at, length) == f"{typed[:want]}{LINK}{typed[want + 6 :]}"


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
    # it is the only one there is, but its line is another, and its writer may have typed it there
    moved = f"X {after.replace('there', 'where')}Y"
    out = unlink(moved, after, at, length)
    assert (out.text, out.gone, out.is_sure) == (moved, 0, False)
    more = after.replace("there.", "there. And more.")  # that line alone was typed on
    assert unlink(more, after, at, length).text == more.replace(LINK, "orders")


def test_what_is_put_behind_a_line_is_no_link_in_the_place_of_words():
    for lead, title, words in (("", "Orders", "orders"), ("personal:", "[x] y", "[X] y")):
        link = link_of(lead, title, words, in_row=False)
        assert link is not None and is_link(link) and not link.startswith(" ")
    # a task made of a line has its link behind it, and a blank before that (ticket 139)
    assert not is_link(" [[task:Orders]]") and not is_link("- [[Orders]]")
    # words at the start of a line, behind a blank: the blank is not of the link
    assert put_link(" orders", 1, 7, "", "Orders") == Linked(f" {LINK}", LINK)
    assert put_link(" orders", 0, 7, "", "Orders") is None


def test_a_link_that_would_end_another_one_is_not_put_in(monkeypatch):
    """Whatever a link is made of, the text has every link that it had."""
    text = "See orders and [[Plan]] or a `."
    assert put_link(text, 4, 10, "", "Orders") is not None
    monkeypatch.setattr(plain_words, "link_of", lambda *_, **__: "[[Or`ders]]")
    assert put_link(text, 4, 10, "", "Orders") is None


def test_words_that_would_end_another_link_are_not_put_back(monkeypatch):
    text = "See [[Orders|orders]] and [[Plan]] or a `."
    assert unlink(text, text, 4, 17) == Taken("See orders and [[Plan]] or a `.", 1, 0)
    monkeypatch.setattr(plain_words, "words_of", lambda _: "or`ders")
    assert unlink(text, text, 4, 17) == Taken(text, 0, 1, is_sure=False)
