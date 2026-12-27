"""`artifacts.search`: ranked matches over names, descriptions and tags, each with a
highlighted snippet, narrowed by filters (ticket 14, criteria 1-4, 6 and 7)."""

from __future__ import annotations

import random
import sqlite3
import string
import time
from datetime import UTC, datetime, timedelta

import pytest

from toft.session import Session, operations

from .conftest import as_, catalog_bytes, err, ok, reg


def hits(s, text: str, **kw) -> list[dict]:
    return list(ok(s.dispatch("artifacts.search", text=text, **kw))["artifacts"])


def names(s, text: str, **kw) -> list[str]:
    return [r["name"] for r in hits(s, text, **kw)]


# -- criterion 1: the index stays in step with every change ------------------------------------


def test_the_index_follows_every_change(s):
    a = reg(s, "walnut ledger", description="figures for the orchard", tags=["harvest"])
    assert names(s, "walnut") == names(s, "orchard") == names(s, "harvest") == ["walnut ledger"]

    ok(as_(s, "maker", "artifacts.rename", id=a, name="pecan ledger"))
    assert names(s, "walnut") == [] and names(s, "pecan") == ["pecan ledger"]

    ok(s.dispatch("artifacts.describe", id=a, text="figures for the vineyard"))
    assert names(s, "orchard") == [] and names(s, "vineyard") == ["pecan ledger"]

    ok(s.dispatch("artifacts.tag", id=a, tags=["pressing"]))
    assert names(s, "pressing") == ["pecan ledger"] and names(s, "harvest") == ["pecan ledger"]

    ok(s.dispatch("artifacts.untag", id=a, tags=["harvest"]))
    assert names(s, "harvest") == [] and names(s, "pressing") == ["pecan ledger"]

    ok(as_(s, "maker", "artifacts.remove", id=a))
    for word in ("pecan", "vineyard", "pressing", "ledger"):
        assert names(s, word) == []


def test_a_status_or_stage_change_keeps_the_artifact_found(s):
    a = reg(s, "walnut ledger")
    ok(s.dispatch("artifacts.set_stage", id=a, stage="designed"))
    ok(s.dispatch("artifacts.set_status", id=a, status="archived"))
    (row,) = hits(s, "walnut")
    assert (row["id"], row["status"]) == (a, "archived")  # search shows every status


@pytest.mark.parametrize("part", [False, True])
def test_what_went_to_the_trash_is_not_found_until_it_is_back(s, part):
    a, b = reg(s, "walnut ledger"), reg(s, "walnut diary")
    ok(as_(s, "maker", "artifacts.set_status", id=a, status="archived", because="gone"))
    assert [r["id"] for r in hits(s, "walnut", part=part)] == [b]
    assert [r["id"] for r in hits(s, "walnut", part=part, limit=1)] == [b]
    if part:  # by a part of its name, too
        assert [r["id"] for r in hits(s, "alnut", part=True)] == [b]
    ok(as_(s, "maker", "artifacts.set_status", id=a, status="active"))
    assert {r["id"] for r in hits(s, "walnut", part=part)} == {a, b}


# -- criterion 2: best first, each with its id, type, name, level and a snippet ---------------


def test_matches_come_best_first_each_with_a_highlighted_snippet(s):
    only_text = reg(s, "q3 notes", description="the plum figures, and the plum forecast")
    in_name = reg(s, "plum budget", "note")
    in_tag = reg(s, "orders", tags=["finance/plum"])
    found = hits(s, "plum")
    assert [r["id"] for r in found] == [in_name, in_tag, only_text]  # the name counts most
    first = found[0]
    assert {k: first[k] for k in ("id", "type", "name", "level")} == {
        "id": in_name,
        "type": "note",
        "name": "plum budget",
        "level": "tenant",
    }
    assert first["snippet"] == "**plum** budget"  # only the name holds it
    assert found[1]["snippet"] == "finance/**plum**"
    assert found[2]["snippet"] == "the **plum** figures, and the **plum** forecast"


def test_a_snippet_is_cut_around_the_match_from_the_text_as_stored(s):
    words = " ".join(f"word{n}" for n in range(60))
    reg(s, "long one", description=f"{words} Straße\n{words}")
    (row,) = hits(s, "straße")
    snippet = row["snippet"]
    assert "**Straße**" in snippet and snippet.startswith("…") and snippet.endswith("…")
    assert "\n" not in snippet and len(snippet) < 200


def test_every_word_must_match_in_any_case_and_form(s):
    reg(s, "Café Straße", description="Ghi chú về DOANH THU")
    reg(s, "cafe plans")
    assert sorted(names(s, "CAFE")) == ["Café Straße", "cafe plans"]  # diacritics aside
    assert names(s, "doanh thu") == ["Café Straße"]  # beyond ASCII, any case
    assert names(s, "café plans") == ["cafe plans"]  # NFD is the same word as NFC
    assert names(s, "STRASSE") == ["Café Straße"]  # a name compares casefolded, as find does
    assert names(s, "cafe nothing") == []  # every word must match


@pytest.mark.parametrize("typed", ["doi soat don hang", "DON hang soat Doi", "đối soát đơn hàng"])
def test_words_are_found_without_their_marks_in_any_order(s, typed):
    a = reg(s, "Đối soát đơn hàng")
    b = reg(s, "two", description="Bảng đối soát\nđơn hàng tuần này")
    c = reg(s, "three", tags=["đối-soát", "đơn hàng"])
    reg(s, "Đối soát kho")
    for part in (False, True):
        said = {row["id"]: row["snippet"] for row in hits(s, typed, part=part)}
        assert said == {
            a: "**Đối** **soát** **đơn** **hàng**",
            b: "Bảng **đối** **soát** **đơn** **hàng** tuần này",
            c: "**đối**-**soát**, **đơn** **hàng**",
        }


@pytest.mark.parametrize("part", [False, True])
def test_what_has_the_marks_as_they_were_typed_comes_first(s, part):
    for name in ("doi doi doi", "đồi", "đổi doi"):
        reg(s, name)
    new = reg(s, "khác", description="một bản " + "dài " * 40 + "đối chiếu")
    old = reg(s, "Đối tác")
    said = names(s, "đối", part=part)
    assert said[:2] == ["Đối tác", "khác"] and sorted(said[2:]) == ["doi doi doi", "đồi", "đổi doi"]
    assert [row["id"] for row in hits(s, "đối", part=part, limit=2)] == [old, new]
    assert names(s, "doi", part=part)[0] == "doi doi doi"  # no mark typed: the best first


def test_the_start_of_a_word_has_the_marks_too_and_what_is_inside_one_comes_last(s):
    for name in ("Phủ đồi", "doi doi", "Đối tác"):
        reg(s, name)
    assert names(s, "đố", part=True) == ["Đối tác", "doi doi", "Phủ đồi"]
    reg(s, "xđối")  # as it was typed, inside a word: after each word that starts so
    assert names(s, "đố", part=True) == ["Đối tác", "doi doi", "Phủ đồi", "xđối"]


def test_a_run_of_cjk_is_one_word_and_an_emoji_is_no_word_as_the_readme_says(s):
    """The limits of SQLite's unicode61 tokenizer: it splits words at spaces and punctuation
    only, so a run of CJK letters with no space is one word; an emoji is no letter, so it
    is never part of a word: beside a word it asks for nothing, and alone it finds nothing."""
    tower = reg(s, "東京タワー guide")
    reg(s, "launch 🚀 plan")

    def names(text: str) -> list[str]:
        return [a["name"] for a in ok(s.dispatch("artifacts.search", text=text))["artifacts"]]

    assert names("東京タワー") == ["東京タワー guide"]
    assert names("東京") == [] and names("タワー") == []  # part of the run: no match
    assert names("🚀") == []
    assert names("launch 🚀") == names("launch – plan") == ["launch 🚀 plan"]
    assert ok(s.dispatch("artifacts.get", id=tower))["name"] == "東京タワー guide"


def test_a_name_matches_casefolded_both_ways_as_find_compares_names(s):
    """`STRASSE` and `Straße` are one name to `find`, so each finds the other in a name, and so it
    is in a description or a tag."""
    reg(s, "Straße one", description="the Straße figures", tags=["Straße"])
    reg(s, "STRASSE two", description="the STRASSE figures", tags=["STRASSE"])
    for word in ("Straße", "STRASSE", "strasse", "STRAẞE"):
        assert sorted(names(s, f"{word} one")) == ["Straße one"], word
        assert sorted(names(s, f"{word} two")) == ["STRASSE two"], word
    assert sorted(names(s, "figures Straße")) == ["STRASSE two", "Straße one"]  # by the names
    assert sorted(names(s, "Ghi Straße")) == []
    reg(s, "ledger", description="Straße figures", tags=["Straße"])
    reg(s, "sheet", description="STRASSE figures", tags=["STRASSE"])
    assert names(s, "ledger Straße") == ["ledger"]
    for word in ("ledger", "sheet"):
        assert names(s, f"{word} STRASSE") == names(s, f"{word} Straße") == [word]


@pytest.mark.parametrize("text", ["", "   ", "\n\t", "\x00", "\u200b \u200b"])
def test_empty_text_is_invalid_params_with_an_example(s, text):
    """Text with nothing that shows (a control character, a zero-width space) is empty."""
    e = err(s.dispatch("artifacts.search", text=text), "INVALID_PARAMS")
    assert "toft artifacts search" in e.hint


def test_limit_cuts_the_list_and_must_be_one_or_more(s):
    for n in range(5):
        reg(s, f"plum {n}")
    assert len(hits(s, "plum", limit=2)) == 2
    assert len(hits(s, "plum")) == 5
    err(s.dispatch("artifacts.search", text="plum", limit=0), "INVALID_PARAMS")


# -- criterion 3: filters narrow and combine ---------------------------------------------------


def test_filters_on_type_kind_tag_and_stage_narrow_and_combine(s):
    a = reg(s, "plum design", kind="design", tags=["oracle/performance"], stage="designed")
    b = reg(s, "plum idea", kind="idea", tags=["oracle"], stage="captured")
    c = reg(s, "plum list", "note", tags=["oracleish"], unsorted=True)

    def ids(**kw) -> set[str]:
        return {r["id"] for r in hits(s, "plum", **kw)}

    assert ids() == {a, b, c}
    assert ids(type="note") == {c} and ids(type="report") == {a, b}
    assert ids(kind="design") == {a} and ids(kind="IDEA") == {b}  # a kind in any case
    assert ids(tags=["oracle"]) == {a, b}  # oracle/performance counts for oracle
    assert ids(tags=["Oracle/Performance"]) == {a}
    assert ids(stage="captured") == {b}
    assert ids(unsorted=True) == {c} and ids(unsorted=False) == {a, b}  # waits in the inbox
    assert ids(type="report", tags=["oracle"], stage="designed") == {a}  # they combine
    assert ids(type="note", stage="designed") == set()


def test_the_dates_narrow_on_created_or_updated(s):
    old = reg(s, "plum old")
    time.sleep(0.01)
    middle = datetime.now(UTC)
    time.sleep(0.01)
    new = reg(s, "plum new")
    time.sleep(0.01)
    ok(s.dispatch("artifacts.describe", id=old, text="touched again"))  # old: updated now

    def ids(**kw) -> set[str]:
        return {r["id"] for r in hits(s, "plum", **kw)}

    stamp = middle.isoformat()
    assert ids(since=stamp) == {old, new}  # updated since: the default date
    assert ids(since=stamp, date="created") == {new}
    assert ids(before=stamp, date="created") == {old}
    assert ids(before=stamp) == set()
    assert ids(since="1h") == {old, new} and ids(before="1h") == set()  # an age
    future = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert ids(since=stamp, before=future, date="created") == {new}


@pytest.mark.parametrize(
    ("args", "near"),
    [
        ({"type": "reprot"}, "Did you mean `report`?"),
        ({"stage": "desgined"}, "Did you mean `designed`?"),
        ({"level": "tenat"}, "Did you mean `tenant`?"),
        ({"date": "craeted"}, "Did you mean `created`?"),
    ],
)
def test_an_unknown_type_or_stage_is_invalid_params_with_the_close_name(s, args, near):
    e = err(s.dispatch("artifacts.search", text="plum", **args), "INVALID_PARAMS")
    assert near in e.hint


@pytest.mark.parametrize("date", ["yesterday", "0001-01-01T00:00+01:00", "9999-12-31T23:00-05:00"])
def test_a_date_that_is_neither_an_age_nor_a_time_is_invalid_params(s, date):
    """A time with no UTC time (off the calendar once in UTC) is refused, never a bug."""
    for key in ("since", "before"):
        e = err(s.dispatch("artifacts.search", text="plum", **{key: date}), "INVALID_PARAMS")
        assert "2d" in e.hint and "2026-12-01" in e.hint


# -- criterion 4: FTS5 syntax is searched as plain words ---------------------------------------

SYNTAX = [
    '"',
    '"plum',
    'plum"',
    '""plum""',
    "*",
    "plum*",
    "-",
    "-plum",
    "plum -pie",
    "NEAR",
    "NEAR(plum pie)",
    "plum NEAR pie",
    "plum NEAR/2 pie",
    "AND",
    "plum AND",
    "OR plum",
    "NOT plum",
    "plum:pie",
    "name:plum",
    "{name}: plum",
    "^plum",
    "(plum",
    "plum)",
    "plum + pie",
    "'plum'",
    "plum\\",
]


@pytest.mark.parametrize("text", SYNTAX)
def test_text_holding_fts5_syntax_is_searched_as_plain_words(s, text):
    reg(s, "plum pie", description="near the end, and or not")
    result = s.dispatch("artifacts.search", text=text)
    assert result.ok, result.errors  # never a syntax error


def test_syntax_words_are_found_as_words(s):
    reg(s, "near miss")
    reg(s, "plum pie", tags=["oracle/performance"])
    assert names(s, "NEAR") == ["near miss"]
    assert names(s, '"plum') == names(s, "plum*") == names(s, "-plum") == ["plum pie"]
    assert names(s, "oracle/performance") == ["plum pie"]  # the tag, as one phrase
    assert names(s, '"') == names(s, "* -") == []  # no word at all: nothing matches


def test_a_sweep_over_punctuation_never_fails(home):
    """Every punctuation character, alone, doubled and around words and FTS5's own words,
    and random mixes of them: each is searched, never refused as syntax."""
    marks = string.punctuation + "«»“”‘’–—…¿¡·"
    words = ["plum", "NEAR", "AND", "OR", "NOT", "pie", "name", "x"]
    texts = set(marks) | {c * 2 for c in marks}
    for c in marks:
        texts |= {f"plum{c}", f"{c}plum", f"plum {c} pie", f"NEAR{c}plum", f"{c}NEAR{c}"}
    texts |= {"plum\x00pie", "plum\ud800", "plum\u200bpie", "plum\x1b[31m"}  # unseen ones
    pick = random.Random(14)
    for _ in range(300):
        parts = [pick.choice(words + list(marks)) for _ in range(pick.randint(1, 6))]
        texts.add(pick.choice(["", " "]).join(parts))
    texts = {t for t in texts if t.strip()}
    with Session("acme") as s:
        reg(s, "plum pie", description="name NEAR and x")
        for text in sorted(texts):
            result = s.dispatch("artifacts.search", text=text)
            assert result.ok, (text, result.errors)


# -- criterion 6: personal, read-only, from a tenant; no tenant from personal ------------------


@pytest.fixture
def personal_plum(home) -> str:
    """A note `plum notes` in personal, made in personal's own session; its id."""
    with Session("personal") as p:
        made = p.dispatch(
            "maker.call",
            op="artifacts.register",
            args={"type": "note", "name": "plum notes", "description": "personal plum"},
        )
        return str(ok(made)["id"])


@pytest.fixture
def personal_partner(home) -> None:
    with Session("personal") as p:
        reg(p, "Đối tác")


def test_what_personal_has_as_typed_comes_before_the_tenants_other(personal_partner, s):
    reg(s, "Doi tac")
    assert names(s, "đối tác") == ["personal:Đối tác", "Doi tac"]
    assert names(s, "đối tác", limit=1) == ["personal:Đối tác"]


def test_from_a_tenant_search_includes_personal_read_only(personal_plum, s):
    mine = reg(s, "plum report")
    found = hits(s, "plum")
    assert {(r["id"], r["name"], r["level"]) for r in found} == {
        (mine, "plum report", "tenant"),
        (f"personal:{personal_plum}", "personal:plum notes", "personal"),
    }
    assert names(s, "plum", level="personal") == ["personal:plum notes"]
    assert names(s, "plum", level="tenant") == ["plum report"]
    theirs = next(r["id"] for r in found if r["level"] == "personal")
    err(s.dispatch("artifacts.tag", id=theirs, tags=["x"]), "PERSONAL_READ_ONLY")
    err(s.dispatch("artifacts.describe", id=theirs, text="x"), "PERSONAL_READ_ONLY")


def opened(monkeypatch) -> list[str]:
    """Every SQLite file opened from now on, as text."""
    seen: list[str] = []
    real = sqlite3.connect

    def spy(database, *args, **kwargs):
        seen.append(str(database))
        return real(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    return seen


def test_from_personal_search_opens_no_tenant_at_all(personal_plum, home, monkeypatch):
    with Session("acme") as s:
        reg(s, "plum report", description="plum in acme")
    with Session("beta") as s:
        reg(s, "plum list")
    seen = opened(monkeypatch)
    with Session("personal") as p:
        found = list(ok(p.dispatch("artifacts.search", text="plum"))["artifacts"])
        assert [(r["id"], r["level"]) for r in found] == [(personal_plum, "personal")]
        err(p.dispatch("artifacts.search", text="plum", level="tenant"), "INVALID_PARAMS")
    assert any("personal" in path for path in seen)  # the spy saw personal's own catalogs
    assert [path for path in seen if "acme" in path or "beta" in path] == []


# -- criterion 7 and the rules: S0, recorded without its text ----------------------------------


def test_search_is_s0_and_reads_an_archived_tenant(home):
    from toft.cli import main

    with Session("acme") as s:
        reg(s, "plum report")
    assert main(["tenant", "archive", "acme"]) == 0
    with Session("acme") as s:
        assert names(s, "plum") == ["plum report"]
    (op,) = [o for o in operations() if o.name == "artifacts.search"]
    assert op.safety_tier == "S0"


def test_on_the_command_line_a_word_with_a_leading_dash_follows_a_double_dash(home, capsys):
    """As the README shows: `--` ends the flags, so `-draft` is text, and finds `draft`."""
    from toft.cli import main

    with Session("acme") as s:
        reg(s, "draft plan")
    assert main(["--tenant", "acme", "artifacts", "search", "--json", "--", "-draft"]) == 0
    assert "draft plan" in capsys.readouterr().out
    assert main(["--tenant", "acme", "artifacts", "search", "-draft"]) == 2
    assert "toft artifacts search --help" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["artifacts", "search", "--help"])  # which says how to pass it
    assert "after --" in capsys.readouterr().out


def test_the_search_text_and_snippets_stay_out_of_run_history_and_logs(s, home):
    word = "quinceorchard"
    reg(s, "ledger", description=f"the {word} figures", tags=[f"{word}-tag"])
    result = s.dispatch("artifacts.search", text=f"{word} figures", tags=[f"{word}-tag"])
    assert ok(result)["artifacts"][0]["snippet"].count(word) == 1
    shown = ok(s.dispatch("runs.show", run_id=result.run_id))
    assert shown["params"]["text"] == f"<{len(word + ' figures')} not recorded>"
    assert word not in str(shown)
    assert word.encode() not in catalog_bytes(home, name="runs")  # its history and its log


def test_a_refusal_never_repeats_the_search_text(s):
    word = "quinceorchard"
    e = err(s.dispatch("artifacts.search", text=word, limit=0), "INVALID_PARAMS")
    assert word not in e.message and word not in e.hint


def test_the_facade_gives_rows_with_html_and_arrow(s):
    reg(s, "plum <b>report</b>", description="plum & more")
    rows = s.artifacts.search(text="plum")
    assert len(rows) == 1 and rows[0]["name"] == "plum <b>report</b>"
    assert "<b>report" not in rows._repr_html_() and "&lt;b&gt;" in rows._repr_html_()
    table = rows.to_arrow()
    assert table.num_rows == 1 and "snippet" in table.column_names
    none = s.artifacts.search(text="nothing").to_arrow()  # no match: the same typed columns
    assert none.num_rows == 0 and none.schema == table.schema


# -- ticket 47: search as you type ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        ("orch", ["walnut_ledger 2026", "fct_sales"]),  # the start of a word: the best first
        ("ORCHARD fig", ["walnut_ledger 2026"]),  # each word
        ("har", ["fct_sales"]),  # in a tag
        ("dger", ["walnut_ledger 2026"]),  # inside a word: in a name only
        ("chard", []),
        ("led 20", ["walnut_ledger 2026"]),
        ("alnut 026", ["walnut_ledger 2026"]),
        ("ct_sa", ["fct_sales"]),
        ("wz*", []),
        ('"', []),
        ("%", []),
    ],
)
def test_part_of_a_word_finds_it_while_it_is_typed(s, typed, found):
    reg(s, "walnut_ledger 2026", description="orchard figures")
    reg(s, "fct_sales", tags=["harvest"], description="what each orchard sold in the year")
    assert names(s, typed, part=True) == found
    if typed != "ORCHARD fig":
        assert typed == "orch" or names(s, typed) == []  # whole words only, unless asked


def test_a_name_that_holds_it_inside_comes_after_every_match_and_once(s):
    inside = reg(s, "prereport")
    whole = [reg(s, f"report {n}") for n in range(3)]
    found = [r["id"] for r in hits(s, "report", part=True)]
    assert sorted(found[:3]) == sorted(whole) and found[3:] == [inside]
    assert len(hits(s, "report", part=True, limit=2)) == 2
    assert names(s, "straS", part=True) == []
    reg(s, "Straße")
    assert names(s, "straS", part=True) == names(s, "STRASS", part=True) == ["Straße"]


def test_a_wide_search_says_what_a_result_is(s):
    aid = reg(s, "ledger", "note", tags=["ops"], kind="design", stage="building")
    (hit,) = hits(s, "ledger", wide=True)
    assert (hit["id"], hit["kind"], hit["stage"], hit["tags"]) == (aid, "design", "building", "ops")
    assert hit["updated_at"].endswith("+00:00") and hit["read_only"] is False
    assert "kind" not in hits(s, "ledger")[0]


def test_part_keeps_to_the_filters_and_the_levels(home):
    with Session("personal") as me:
        reg(me, "ledger mine")
    with Session("beta") as other:
        reg(other, "ledger theirs")
    with Session("acme") as s:
        reg(s, "ledger", "note")
        reg(s, "preledger", "note", tags=["ops/daily"])
        assert names(s, "led", part=True, level="tenant") == ["ledger", "preledger"]
        assert set(names(s, "led", part=True)) == {"ledger", "preledger", "personal:ledger mine"}
        assert names(s, "led", part=True, tags=["ops"]) == ["preledger"]
        assert names(s, "led", part=True, type="report") == ["personal:ledger mine"]
