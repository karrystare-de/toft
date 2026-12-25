"""The XML steps, `xml_get` and `xml_explode`: which paths they read and what each finds, what a
value is, and what they say of a document they can't read. Each case is run as a direct function and
in a pipeline, which must give the same."""

from __future__ import annotations

import gc
import time
import warnings
from collections.abc import Mapping
from typing import Any

import pyarrow as pa
import pytest

from toft_pipeline.types.xml import reader
from toft_pipeline.xml_paths import read_path

from .stepping import SECRET, all_refuse, both_refuse, same, shown
from .test_direct import of_every_type

pytestmark = pytest.mark.filterwarnings("ignore:TEXT_NOT_READ", "ignore:TEXT_READ_IN_PART")

ORDER = """<?xml version="1.0" encoding="UTF-8"?>
<order no="A-1" xml:lang="vi">
  <customer id="7"><name>An &amp; Bình</name></customer>
  <lines>
    <line n="1"><sku>tea</sku><price currency="VND">19.90</price></line>
    <line n="2"><sku>cup</sku><price currency="USD">4.05</price><note/></line>
  </lines>
  <total>43.85</total>
</order>"""


def docs(*texts: str | None) -> pa.Table:
    return pa.table({"day": range(1, len(texts) + 1), "body": pa.array(texts, pa.string())})


def got(s: Any, path: str, *texts: str | None) -> list[str | None]:
    """What `xml_get` finds in each of `texts`, as a function and in a run alike."""
    made = same(s, docs(*texts), "xml_get", column="body", path=path, out="x")
    assert made.column_names == ["day", "body", "x"] and made["body"].to_pylist() == [*texts]
    return made["x"].to_pylist()


def rows_of(s: Any, path: str, fields: Mapping[str, str], *texts: str | None) -> list[tuple]:
    """The rows `xml_explode` makes of `texts`: the day, and the fields in the order of their
    names."""
    made = same(s, docs(*texts), "xml_explode", column="body", path=path, fields=fields)
    assert made.column_names == ["day", *sorted(fields)]
    return [tuple(row.values()) for row in made.to_pylist()]


def told(s: Any, op: str, table: pa.Table, **args: Any) -> list[str]:
    """What the function warns of, without its name and the hint."""
    with warnings.catch_warnings(record=True) as kept:
        warnings.simplefilter("always")
        getattr(s.pipeline, op)(table, **args)
    words = []
    for one in kept:
        code, said = str(one.message).split(f": pipeline.{op}: ")
        read = "more than one" in said or "none has anything" in said
        assert code == ("TEXT_READ_IN_PART" if read else "TEXT_NOT_READ") and "(hint: " in said
        words.append(said.split(" (hint: ")[0])
    return words


# -- the paths ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "found"),
    [
        ("/order/total", "43.85"),
        ("/order/customer/name", "An & Bình"),
        ("/order/@no", "A-1"),
        ("/order/@lang", "vi"),
        ("/order/@xml:lang", "vi"),
        ("/order/customer/@id", "7"),
        ("//name", "An & Bình"),
        ("//customer/name", "An & Bình"),
        ("/order//name", "An & Bình"),
        ("//customer//name", "An & Bình"),
        ("//order/total", "43.85"),
        ("//total/text()", "43.85"),
        ("/order/total/text()", "43.85"),
        ("//sku", "tea"),  # the first of two
        ("//price/@currency", "VND"),
        ("//@currency", "VND"),
        ("//@no", "A-1"),  # the root's too
        ("/order/lines//@n", "1"),
        ("/order/lines//@currency", "VND"),
        ("/total", None),  # the root is `order`
        ("/order/name", None),  # it is a level deeper
        ("/lines/line", None),
        ("/order/Total", None),  # another name in XML
        ("/order/total/@no", None),
        ("/order/lines/line/note", None),  # there, and empty
        ("//missing", None),
        ("//sku[1]", "tea"),
        ("//missing[1]", None),
        ("/order/@no[1]", "A-1"),
        ("//total/text()[1]", "43.85"),
    ],
)
def test_xml_get_finds_what_the_path_says(lakes, path, found):
    assert got(lakes, path, ORDER) == [found]


@pytest.mark.parametrize(
    ("path", "why", "way"),
    [
        ("", "it is empty", "/order/lines/line"),
        ("  ", "it is empty", "//line"),
        ("total", "it does not start with /", "//line"),
        ("@no", "it does not start with /", "@name"),
        ("./total", "it does not start with /", "/order"),
        ("/", "a name is missing", "/order"),
        ("//", "a name is missing", "/order"),
        ("/order/", "a name is missing", "/order"),
        ("/order///total", "a name is missing", "/order"),
        ("/@no", "it names no element", "/order"),
        ("/text()", "it names no element", "/order"),
        ("/order/@no/x", "something follows its @name or text()", "end with @name"),
        ("/order/text()/x", "something follows its @name or text()", "text()"),
        ("/order/@", "its part 2 is no name", "@name"),
        ("/order/1a", "its part 2 is no name", "/order"),
        ("/order/ total", "its part 2 is no name", "/order"),
        ("/order/a:b:c", "its part 2 is no name", "/order"),
        ("/order/&amp;", "its part 2 is no name", "/order"),
        ("/order/line[1]/sku", "it has a condition in brackets", "Only a [1] at the end"),
        ("/order/line[2]", "it has a condition in brackets", "Only a [1] at the end"),
        ("/order/line[1][1]", "it has a condition in brackets", "`xml_explode`"),
        ("[1]", "it is empty", "/order"),
        ("//line[@n='2']/sku", "it has a condition in brackets", "`xml_explode`"),
        ("/order/customer/..", "it has a step up, `..`", "`xml_get` in a step before"),
        ("/order/./total", "it has the element itself, `.`", "Leave it out"),
        ("/order/*", "it has a wildcard", "Name the element"),
        ("/order/@*", "it has a wildcard", "Name the element"),
        ("/order/child::total", "it has an axis", "child::a as a"),
        ("//a|//b", "it has two paths", "of its own"),
        ("count(//line)", "it has a function", "`group_by`"),
        ("/order/string()", "it has a function", "steps after this one"),
        ("/order/node()", "it has a function", "steps after this one"),
        ("/a" * 257, "it has over 256 elements", "nested deeper than 256"),
    ],
)
def test_another_path_is_refused_as_the_pipeline_is_saved(lakes, path, why, way):
    message = all_refuse(lakes, docs(ORDER), "xml_get", column="body", path=path, out="x")
    assert message.startswith("`path` is no path that this step reads: ") and why in message
    direct, _ = both_refuse(lakes, docs(ORDER), "xml_get", column="body", path=path, out="x")
    assert way in direct.hint
    if path.strip():
        assert path not in message  # a value may have been typed there


@pytest.mark.parametrize(
    ("path", "why", "way"),
    [
        ("/sku", "it starts from the document", ".//sku"),
        ("//sku", "it starts from the document", ".//sku"),
        ("", "it is empty", "/order"),
        (".", "it has the element itself, `.`", "text()"),
        ("./sku", "it has the element itself, `.`", "Leave it out"),
        ("..", "it has a step up, `..`", "`xml_get` in a step before"),
        ("../@no", "it has a step up, `..`", "from the top down"),
        ("price/", "a name is missing", "price/amount"),
        (".//", "a name is missing", "price/amount"),
        ("sku[2]", "it has a condition in brackets", "`xml_explode`"),
    ],
)
def test_another_path_of_a_field_is_refused_with_where_it_stands(lakes, path, why, way):
    args = {"column": "body", "path": "//line", "fields": {"a": "sku", "sku": path}}
    message = all_refuse(lakes, docs(ORDER), "xml_explode", **args)
    assert message.startswith("`fields`, `sku` is no path that this step reads: ")
    assert why in message
    assert way in both_refuse(lakes, docs(ORDER), "xml_explode", **args)[0].hint


def test_a_path_is_read_as_what_it_finds():
    assert read_path("x", "/a//b/@c").steps == ((False, "a"), (True, "b"))
    assert read_path("x", "/a//b/@c").attribute == "c"
    assert read_path("x", ".//b", in_element=True).steps == ((True, "b"),)
    assert read_path("x", "//@c") == read_path("x", ".//@c", in_element=True)
    assert read_path("x", "@c", in_element=True).steps == ()


# -- namespaces ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        '<s:order xmlns:s="urn:x"><s:total s:cur="VND">5</s:total></s:order>',
        '<order xmlns="urn:x"><total cur="VND">5</total></order>',
        '<order xmlns:s="urn:x" xmlns:t="urn:y"><s:total t:cur="VND">5</s:total></order>',
    ],
)
@pytest.mark.parametrize("prefix", ["", "s:", "other:"])
def test_a_name_is_found_without_its_namespace(lakes, text, prefix):
    """As `file` finds an XML file's elements."""
    assert got(lakes, f"/{prefix}order/{prefix}total", text) == ["5"]
    assert got(lakes, f"//{prefix}total/@{prefix}cur", text) == ["VND"]


def test_an_attribute_without_a_namespace_comes_before_one_in_one(lakes):
    text = '<a xmlns:p="u" xmlns:q="v" p:b="1" q:b="2" b="3" ab="4"/>'
    assert got(lakes, "/a/@b", text, text.replace(' b="3"', ""), '<a xmlns="u" xb="9"/>') == [
        "3",
        "1",
        None,
    ]


def test_two_attributes_of_one_name_are_several(lakes):
    """As two elements are: the prefix in the path does not choose, so it is said."""
    plain_too = "<a xmlns:p='u' p:type='typed' type='plain'/>"
    in_two = "<a xmlns:p='u' xmlns:q='v' p:x='1' q:x='2' type='one'/>"
    assert got(lakes, "/a/@p:type", plain_too, in_two) == ["plain", "one"]
    assert got(lakes, "/a/@q:x", in_two) == ["1"]
    several = ["1 row with more than one at `path`: the first is taken"]
    args = {"column": "body", "out": "x"}
    assert told(lakes, "xml_get", docs(plain_too, in_two), path="/a/@p:type", **args) == several
    assert told(lakes, "xml_get", docs(in_two), path="/a/@q:x[1]", **args) == []


def test_a_prefix_nobody_declared_is_no_xml(lakes):
    assert got(lakes, "/a", "<p:a>1</p:a>") == [None]


# -- values -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "whole", "own"),
    [
        ("<a>x</a>", "x", "x"),
        ("<a> x\n </a>", " x\n ", " x\n "),  # as it is written
        ("<a>x<b>y</b>z</a>", "xyz", "xz"),
        ("<a><b>y</b></a>", "y", None),
        ("<a>x<!-- not this --><?nor this?>y</a>", "xy", "xy"),
        ("<a><![CDATA[<b> & ]]>c</a>", "<b> & c", "<b> & c"),
        ("<a>&lt;b&gt; &amp; &#273;&#x1F600;</a>", "<b> & đ😀", "<b> & đ😀"),
        ("<a>  </a>", "  ", "  "),
        ("<a></a>", None, None),
        ("<a/>", None, None),
        ("<a><b/></a>", None, None),
        ("<a>x\r\ny</a>", "x\ny", "x\ny"),  # as XML has every line end
        ("<b>x</b>", None, None),
    ],
)
def test_a_value_is_the_text_in_an_element_or_its_own(lakes, text, whole, own):
    assert got(lakes, "/a", text) == [whole]
    assert got(lakes, "/a/text()", text) == [own]


def test_an_attribute_s_value(lakes):
    texts = ['<a b=" x&amp;y "/>', '<a b=""/>', "<a/>", '<a b="x\ny"/>']
    assert got(lakes, "/a/@b", *texts) == [" x&y ", None, None, "x y"]


def test_the_first_in_the_document_is_taken(lakes):
    text = "<r><a><b>1</b></a><b>2</b><a>3</a><c>4<b>5</b></c></r>"
    assert got(lakes, "//b", text) == ["1"]
    assert got(lakes, "/r/b", text) == ["2"]
    assert got(lakes, "/r/a", text) == ["1"]
    assert got(lakes, "/r/a/text()", text) == ["3"]  # the first `a` has no text of its own
    assert got(lakes, "//text()", text) == ["1"]
    assert got(lakes, "//c//text()", text) == ["4"]
    assert got(lakes, "//a", "<r><a/><a>x</a></r>") == [None]  # the first is there, and empty
    assert got(lakes, "//@n", '<r><a n=""/><a n="2"/></r>') == [None]


def test_an_element_in_one_of_its_own_name(lakes):
    text = "<a>1<a>2<a>3</a></a>4</a>"
    assert got(lakes, "//a", text) == ["1234"]
    assert got(lakes, "/a/a", text) == ["23"]
    assert got(lakes, "//a/a/a", text) == ["3"]
    assert got(lakes, "//a/text()", text) == ["14"]
    fields = {"all": "text()", "in": "a", "deep": ".//a", "n": "a/a"}
    assert rows_of(lakes, "//a", fields, text) == [
        (1, "14", "23", "23", "3"),
        (1, "2", "3", "3", None),
        (1, "3", None, None, None),
    ]


# -- what the text is ---------------------------------------------------------------------------


@pytest.mark.parametrize("encoding", ["windows-1258", "utf-16", "Shift_JIS", "made-up", "utf-8"])
def test_a_text_is_read_as_it_is_whatever_encoding_it_declares(lakes, encoding):
    text = f'<?xml version="1.0" encoding="{encoding}"?><đơn_hàng mã="Đ-1">Đường 😀</đơn_hàng>'
    assert got(lakes, "/đơn_hàng", text, "\ufeff" + text) == ["Đường 😀"] * 2
    assert got(lakes, "//@mã", text) == ["Đ-1"]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "  ",
        "no XML",
        "<a>",
        "<a></b>",
        "<a/><a/>",
        "<a b=1/>",
        "<a>&nbsp;</a>",
        "<a>\x01</a>",
        "<a>&#1;</a>",
        ' <?xml version="1.0"?><a/>',
        '{"a": 1}',
        "<html><br></html>",
        f"<a>{SECRET}",
    ],
)
def test_broken_xml_is_null_and_counted(lakes, text):
    table = docs("<a>1</a>", text, None, "<a>2</a>", text)
    args = {"column": "body", "path": "/a"}
    assert got(lakes, "/a", *table["body"].to_pylist()) == ["1", None, None, "2", None]
    assert told(lakes, "xml_get", table, **args, out="x") == [
        "2 rows with text that is no XML: null for each"
    ]
    fields = {"x": "text()"}
    assert rows_of(lakes, "/a", fields, *table["body"].to_pylist()) == [
        (1, "1"),
        (2, None),
        (3, None),
        (4, "2"),
        (5, None),
    ]
    assert told(lakes, "xml_explode", table, **args, fields=fields) == [
        "2 rows with text that is no XML: each stays, with nulls"
    ]


def test_a_doctype_that_declares_nothing_is_read(lakes):
    """A cXML order begins with one; what it names outside is never fetched."""
    text = '<!DOCTYPE cXML SYSTEM "http://127.0.0.1:9/cXML.dtd"><cXML b="&lt;">1&#38;&amp;</cXML>'
    began = time.perf_counter()
    assert got(lakes, "/cXML", text, "<!DOCTYPE cXML><cXML>2</cXML>") == ["1&&", "2"]
    assert time.perf_counter() - began < 30
    # no entity in any of these
    text = "<!DOCTYPE a SYSTEM 'x&b;y'><a><!-- &b; --><?c &b;?><![CDATA[&b;]]></a>"
    assert got(lakes, "/a", text) == ["&b;"]


@pytest.mark.parametrize("sign", ["<!--", "<?", "<![CDATA["])
def test_a_doctype_of_a_million_signs_takes_no_minutes(sign):
    documents = reader.Documents(None, [read_path("x", "/a")])
    text = f"<!DOCTYPE a SYSTEM '{sign * 250_000}'><a>x</a>"
    began = time.perf_counter()
    assert documents.read(pa.py_buffer(text.encode())) == (1, [{0: "x"}])
    assert time.perf_counter() - began < 10


# -- documents made to do harm ------------------------------------------------------------------

LAUGHS = (
    '<!DOCTYPE a [<!ENTITY l0 "lol">'
    + "".join(f'<!ENTITY l{n} "{f"&l{n - 1};" * 10}">' for n in range(1, 10))
    + "]><a>&l9;</a>"
)
UNSAFE = {
    "a billion laughs": LAUGHS,
    "an entity nobody uses": '<!DOCTYPE a [<!ENTITY b "c">]><a>1</a>',
    "a file outside": '<!DOCTYPE a [<!ENTITY b SYSTEM "file:///etc/passwd">]><a>&b;</a>',
    "a DTD's own": '<!DOCTYPE a [<!ENTITY % b SYSTEM "http://127.0.0.1:9/b"> %b;]><a>1</a>',
    "one a DTD outside may have": '<!DOCTYPE a SYSTEM "http://127.0.0.1:9/a.dtd"><a>1&nbsp;</a>',
    "one behind what looks like a comment": '<!DOCTYPE a SYSTEM "<!--"><a>1&e;<!-- --></a>',
    "one behind what looks like a PI": "<!DOCTYPE a SYSTEM '<?'><a>1&e;<?b ?></a>",
    "and in an attribute": '<!DOCTYPE a SYSTEM "http://127.0.0.1:9/a"><a b="&eacute;">1</a>',
    "a default for each element": '<!DOCTYPE a [<!ATTLIST b c CDATA "'
    + "y" * 100_000
    + '">]><a>'
    + "<b/>" * 20_000
    + "</a>",
}


@pytest.mark.parametrize("kind", UNSAFE)
def test_what_a_document_declares_is_never_filled_in(lakes, kind):
    texts = ("<a>1</a>", UNSAFE[kind], "<a>2</a>")
    began = time.perf_counter()
    made = lakes.pipeline.xml_get(docs(*texts), column="body", path="/a", out="x")
    assert time.perf_counter() - began < 10
    assert made["x"].to_pylist() == ["1", None, "2"]
    assert told(lakes, "xml_get", docs(*texts), column="body", path="//@c", out="x")[0] == (
        "1 row with XML that needs entities, or attributes with a default, filled in: null for each"
    )


def nested(depth: int) -> str:
    return "<a>" * depth + "x" + "</a>" * depth


def test_a_document_is_read_down_to_256_elements(lakes):
    assert got(lakes, "//a", nested(256), nested(257), nested(100_000)) == ["x", None, None]
    assert got(lakes, "/a" * 256, nested(256)) == ["x"]
    assert told(lakes, "xml_get", docs(nested(257)), column="body", path="/a", out="x") == [
        "1 row with XML that takes too much, over 256 elements in one another, a tag over 16 MiB, "
        "or values over 512 MiB or 64 times its size: null for each"
    ]


def in_one_another(levels: int, inside: str) -> pa.Buffer:
    return pa.py_buffer(f"{'<a>' * levels}{inside}{'</a>' * levels}".encode())


@pytest.mark.parametrize(
    ("inside", "field"),
    [
        (f"<b>{'x' * 1_000_000}</b>", ".//b"),
        (f"<b>{'đ' * 500_000}</b>", ".//b"),
        (f"<b>{'x' * 500_000}<c/>{'x' * 500_000}</b>", ".//b"),  # each has a copy of its own
        (f"<b c='{'x' * 1_000_000}'/>", ".//@c"),
    ],
)
def test_a_document_gives_64_times_its_size_and_no_more(inside, field):
    """Each of the elements in one another has a row, and the whole text in it."""
    documents = reader.Documents(read_path("x", "//a"), [read_path("x", field, in_element=True)])
    rows, (values,) = documents.read(in_one_another(60, inside))
    assert rows == len(values) == 60 and documents.found.too_much == 0
    assert documents.read(in_one_another(70, inside)) == documents.none
    assert documents.found.too_much == 1


def test_the_rows_of_a_document_are_counted_too(monkeypatch):
    """Empty elements are as many rows: a document of 50 MB has 12 million."""
    monkeypatch.setattr(reader, "_MOST", 2**20)
    documents = reader.Documents(read_path("x", "//b"), [read_path("x", "c", in_element=True)])
    lines = [pa.py_buffer(f"<a>{'<b/>' * n}</a>".encode()) for n in (10_000, 30_000)]
    assert documents.read(lines[0])[0] == 10_000 and documents.found.too_much == 0
    assert documents.read(lines[1]) == documents.none and documents.found.too_much == 1


def test_elements_that_many_others_wait_for_are_not_all_gone_through():
    documents = reader.Documents(read_path("x", "//a"), [read_path("x", ".//c", in_element=True)])
    assert documents.read(in_one_another(10, "<b/>" * 10_000)) == (10, [{}])
    assert documents.read(in_one_another(200, "<b/>" * 10_000)) == documents.none
    assert documents.found.too_much == 1


def test_a_document_gives_no_more_than_a_number_of_its_own(monkeypatch):
    """However large it is."""
    assert reader._MOST == 512 * 2**20
    monkeypatch.setattr(reader, "_MOST", 8 * 2**20)
    documents = reader.Documents(read_path("x", "//a"), [read_path("x", "text()", in_element=True)])
    lines = [pa.py_buffer(f"<r>{'<a>one</a>' * n}</r>".encode()) for n in (50_000, 80_000)]
    assert documents.read(lines[0])[0] == 50_000 and documents.found.too_much == 0
    assert documents.read(lines[1]) == documents.none and documents.found.too_much == 1


@pytest.mark.parametrize(
    ("opened", "closed"),
    [("<a b='", "'>1</a>"), ("<a>1<!--", "--></a>"), ("<!DOCTYPE a SYSTEM '", "'><a>1</a>")],
)
def test_a_tag_or_a_comment_has_16_mib_at_most(opened, closed):
    """The parser holds each as a whole, and what is in a tag as texts of Python's too."""
    documents = reader.Documents(None, [read_path("x", "/a")])
    for size, found in ((15 * 2**20, {0: "1"}), (18 * 2**20, {})):
        text = pa.py_buffer(f"{opened}{'x' * size}{closed}".encode())
        assert documents.read(text) == (1, [found])
    assert (documents.found.read, documents.found.too_much) == (1, 1)


def test_an_attribute_may_be_declared_without_a_default(lakes):
    texts = [
        f'<!DOCTYPE a [<!ATTLIST a b CDATA {n}>]><a b="1"/>' for n in ("#IMPLIED", "#REQUIRED")
    ]
    assert got(lakes, "/a/@b", *texts, texts[0].replace("#IMPLIED", "#FIXED '1'")) == [
        "1",
        "1",
        None,
    ]


def test_a_document_whose_rows_would_hold_far_more_than_it_does_is_refused(lakes):
    """Each of 200 elements in one another has the text of all those in it."""
    wide = nested(200).replace("x", "x" * 200_000)
    many = "<a>" * 200 + "<a>y</a>" * 200_000 + "</a>" * 200
    table = docs(wide, many, "<a>1<a>2</a></a>")
    began = time.perf_counter()
    args = {"column": "body", "path": "//a", "fields": {"in": ".//a", "own": "text()"}}
    made = lakes.pipeline.xml_explode(table, **args)
    assert time.perf_counter() - began < 60
    assert [tuple(row.values()) for row in made.to_pylist()] == [
        (1, None, None),
        (2, None, None),
        (3, "2", "1"),
        (3, None, "2"),
    ]
    assert told(lakes, "xml_explode", table, **args)[0].startswith(
        "2 rows with XML that takes too much"
    )


def test_a_text_that_many_elements_wait_for_in_vain_takes_no_minutes():
    """In each of 250 elements that wait for their own text a million pieces come to another."""
    documents = reader.Documents(read_path("x", "//a"), [read_path("x", "text()", in_element=True)])
    text = "<a>" * 250 + "<b>x</b>" * 1_000_000 + "</a>" * 250
    began = time.perf_counter()
    assert documents.read(pa.py_buffer(text.encode())) == documents.none
    assert time.perf_counter() - began < 20 and documents.found.too_much == 1


def test_a_document_is_let_go_of_as_soon_as_it_is_read():
    """What Python's collector finds later may be gigabytes by then."""
    documents = reader.Documents(None, [read_path("x", "//b")])
    gc.collect()
    gc.disable()
    try:
        for text in (ORDER, "<a><b>1</b></a>", "<a><b>", nested(300), LAUGHS):
            documents.read(pa.py_buffer(text.encode()))
        assert not [one for one in gc.get_objects() if isinstance(one, reader._Document)]
    finally:
        gc.enable()


def test_many_fields_that_a_document_does_not_have_cost_it_nothing(lakes):
    """Its rows are not refused for being short beside their columns."""
    fields = {f"f{n:02}": f"f{n}" for n in range(60)}
    text = f"<r>{'<i/>' * 50_000}<i><f7>x</f7></i></r>"
    made = lakes.pipeline.xml_explode(docs(text), column="body", path="/r/i", fields=fields)
    assert made.num_rows == 50_001 and made["f07"].null_count == 50_000
    assert made["f07"][-1].as_py() == "x"


def test_a_wide_document_that_is_only_wide_is_read(lakes):
    text = f"<a><b>{'x' * 5_000_000}</b>{'<c>1</c>' * 100_000}</a>"
    table = docs(text)
    assert lakes.pipeline.xml_get(table, column="body", path="//b", out="x")["x"][0].as_py() == (
        "x" * 5_000_000
    )
    made = lakes.pipeline.xml_explode(table, column="body", path="//c", fields={"c": "text()"})
    assert made.num_rows == 100_000 and set(made["c"].to_pylist()) == {"1"}


# -- what is said ---------------------------------------------------------------------------------


def test_a_path_that_finds_nothing_in_any_row_is_said(lakes):
    table = docs(ORDER, "<other/>", None, "broken")
    args = {"column": "body", "path": "/order/Total", "out": "x"}
    assert told(lakes, "xml_get", table, **args) == [
        "1 row with text that is no XML: null for each",
        "2 rows with XML, and none has anything at `path`: null for each",
    ]
    # one row that has something, though it is empty, says that the path is right
    assert told(lakes, "xml_get", docs("<a/>", "<b/>"), column="body", path="/a", out="x") == []


def test_several_values_for_one_are_said(lakes):
    two = "<r><a>1</a><a>2</a></r>"
    table = docs(two, "<r><a>1</a></r>", two, "<r><a/><a/></r>")
    assert told(lakes, "xml_get", table, column="body", path="//a", out="x") == [
        "3 rows with more than one at `path`: the first is taken"
    ]
    assert told(lakes, "xml_get", table, column="body", path="//a/text()", out="x") == [
        "2 rows with more than one at `path`: the first is taken"
    ]
    args = {"column": "body", "path": "/r"}
    assert told(lakes, "xml_explode", table, **args, fields={"a": "a"}) == [
        "3 rows with more than one for a field in one element: the first is taken"
    ]
    assert (
        told(lakes, "xml_explode", table, column="body", path="//a", fields={"a": "text()"}) == []
    )


def test_a_last_1_in_brackets_says_that_the_first_is_meant(lakes):
    """A header that stands twice in each document is told of in no run then."""
    table = docs("<r><a>1</a><a>2</a></r>", "<r><b><a>3</a></b><a>4</a></r>", "<r/>")
    for path in ("//a[1]", "//a/text()[1]"):
        assert told(lakes, "xml_get", table, column="body", path=path, out="x") == []
        assert got(lakes, path, *table["body"].to_pylist()) == ["1", "3", None]
    args = {"column": "body", "path": "/r"}
    assert told(lakes, "xml_explode", table, **args, fields={"a": ".//a[1]"}) == []
    assert told(lakes, "xml_explode", table, **args, fields={"a": ".//a[1]", "b": ".//a"}) == [
        "2 rows with more than one for a field in one element: the first is taken"
    ]
    message = all_refuse(
        lakes, table, "xml_explode", **args | {"path": "//a[1]"}, fields={"b": "b"}
    )
    assert "it has a condition in brackets" in message  # it makes a row of each


def test_a_field_that_finds_nothing_in_any_row_is_said(lakes):
    fields = {"sku": "sku", "SKU 2": "Sku", "note": "note", "gone": "gone", "cur": "price/@cur"}
    args = {"column": "body", "path": "//line", "fields": fields}
    assert told(lakes, "xml_explode", docs(ORDER, "<a/>", ORDER), **args) == [
        "2 rows with elements at `path`, and none has anything for `fields`, entry 2, `fields`, "
        "`cur`, `fields`, `gone`: null"
    ]
    many = {f"f{n}": f"f{n}" for n in range(9)}
    (message,) = told(lakes, "xml_explode", docs(ORDER), column="body", path="//line", fields=many)
    assert message.endswith("`fields`, `f4`, 4 more: null")


# -- xml_explode ----------------------------------------------------------------------------------


def test_xml_explode_makes_a_row_of_each_element(lakes):
    fields = {
        "sku": "sku",
        "n": "@n",
        "amount": "price",
        "currency": "price/@currency",
        "note": "note",
    }
    empty = "<order><lines/></order>"
    made = same(
        lakes,
        pa.table(
            {
                "id": [1, 2, 3, 4],
                "body": [ORDER, empty, None, "broken"],
                "tags": [["a", "b"], [], None, ["c"]],
            }
        ),
        "xml_explode",
        column="body",
        path="/order/lines/line",
        fields=fields,
    )
    assert made.to_pylist() == [
        {
            "id": 1,
            "tags": ["a", "b"],
            "amount": "19.90",
            "currency": "VND",
            "n": "1",
            "note": None,
            "sku": "tea",
        },
        {
            "id": 1,
            "tags": ["a", "b"],
            "amount": "4.05",
            "currency": "USD",
            "n": "2",
            "note": None,
            "sku": "cup",
        },
        *(
            {
                "id": n,
                "tags": tags,
                "amount": None,
                "currency": None,
                "n": None,
                "note": None,
                "sku": None,
            }
            for n, tags in ((2, []), (3, None), (4, ["c"]))
        ),
    ]


def test_a_column_of_any_type_is_repeated_as_explode_repeats_it(lakes):
    table = of_every_type()
    rows = table.num_rows
    twice = table.append_column("b", pa.array([["1", "2"]] * rows, pa.list_(pa.string())))
    texts = table.append_column("b", pa.array(["<a><b>1</b><b>2</b></a>"] * rows, pa.string()))
    args = {"column": "b", "path": "/a/b", "fields": {"b": "text()"}}
    made = same(lakes, texts, "xml_explode", **args)
    assert shown(made) == shown(lakes.pipeline.explode(twice, "b"))


def test_the_elements_come_in_the_document_s_order_and_each_once(lakes):
    text = "<r><b n='1'><a><b n='2'/></a></b><b n='3'/><c><b n='4'/></c></r>"
    assert rows_of(lakes, "//b", {"n": "@n"}, text, text) == [
        (day, str(n)) for day in (1, 2) for n in (1, 2, 3, 4)
    ]
    assert rows_of(lakes, "/r//b", {"n": "@n", "in": ".//@n"}, text) == [
        (1, "1", "1"),
        (1, "2", "2"),
        (1, "3", "3"),
        (1, "4", "4"),
    ]
    assert rows_of(lakes, "/r", {"n": "b/@n", "deep": "c/b/@n"}, text) == [(1, "4", "1")]
    same_twice = {"n": "@n", "again": "@n", "own": "text()", "text": "text()"}
    assert rows_of(lakes, "/r/b", same_twice, "<r><b n='1'>x</b></r>") == [(1, "1", "1", "x", "x")]


def test_a_new_column_takes_the_place_of_the_xml_and_of_no_other(lakes):
    table = docs("<a><b>1</b></a>")
    for name in ("body", "BODY"):
        made = same(lakes, table, "xml_explode", column="body", path="/a", fields={name: "b"})
        assert made.to_pylist() == [{"day": 1, name: "1"}]
    for name, said in (("day", "`day`"), ("Day", "entry 1")):  # as `place_of` says a key
        for op, args, where in (
            ("xml_explode", {"path": "/a", "fields": {name: "b"}}, f"`fields`, {said}"),
            ("xml_get", {"path": "/a/b", "out": name}, "`out`"),
        ):
            message = all_refuse(lakes, table, op, column="body", **args)
            assert message == f"{where}: another column has that name already"
            hint = both_refuse(lakes, table, op, column="body", **args)[0].hint
            assert "`day`, which stays" in hint and ('"xml_day"' in hint) == (name == "day")
    assert "`body`, which stays" in (
        both_refuse(lakes, table, "xml_get", column="body", path="/a", out="Body")[0].hint
    )
    made = same(lakes, table, "xml_get", column="body", path="/a/b", out="body")
    assert made.to_pylist() == [{"day": 1, "body": "1"}]
    only = pa.table({"body": ["<a><b>1</b><b>2</b></a>", None]})
    made = same(lakes, only, "xml_explode", column="body", path="//b", fields={"b": "text()"})
    assert made.to_pylist() == [{"b": "1"}, {"b": "2"}, {"b": None}]


@pytest.mark.parametrize(
    ("op", "args", "message"),
    [
        (
            "xml_get",
            {"column": "Body", "path": "//a", "out": "x"},
            "`column` is none of its input's",
        ),
        (
            "xml_get",
            {"column": "body", "path": "//a", "out": " "},
            "`out`: no column can be called so",
        ),
        (
            "xml_get",
            {"column": "body", "path": "//a", "out": "Day"},
            "`out`: another column has that name already",
        ),
        (
            "xml_explode",
            {"column": "Body", "path": "//a", "fields": {"x": "a"}},
            "`column` is none of its input's",
        ),
        (
            "xml_explode",
            {"column": "body", "path": "//a", "fields": {}},
            "`fields` names no column",
        ),
        (
            "xml_explode",
            {"column": "body", "path": "//a", "fields": {"DAY": "a"}},
            "`fields`, entry 1: another column has that name already",
        ),
        (
            "xml_explode",
            {"column": "body", "path": "//a", "fields": {"x": "a", "X": "b"}},
            "`fields`, entry 2: `fields`, `x` gives a column of the same name",
        ),
        (
            "xml_explode",
            {"column": "body", "path": "//a/@b", "fields": {"x": "a"}},
            "`path` ends in an attribute or a text, and a row is made of an element",
        ),
        (
            "xml_explode",
            {"column": "body", "path": "//a/text()", "fields": {"x": "a"}},
            "`path` ends in an attribute or a text, and a row is made of an element",
        ),
    ],
)
def test_what_else_is_refused(lakes, op, args, message):
    if "X" in args.get("fields", {}):
        # as JSON has it, whose keys are in the order of their characters
        args = {**args, "fields": dict(sorted(args["fields"].items()))}
        message = "`fields`, `x`: `fields`, entry 1 gives a column of the same name"
    assert all_refuse(lakes, docs(ORDER), op, **args) == message


@pytest.mark.parametrize(
    "column", [pa.array([1]), pa.array([b"<a/>"]), pa.array([["<a/>"]]), pa.array([True])]
)
def test_a_column_that_holds_no_text_is_refused(lakes, column):
    table = pa.table({"body": column})
    for op, args in (
        ("xml_get", {"path": "/a", "out": "x"}),
        ("xml_explode", {"path": "/a", "fields": {"x": "b"}}),
    ):
        for error in both_refuse(lakes, table, op, column="body", **args):
            assert "this step reads XML from text" in error.message and "decode(body)" in error.hint


@pytest.mark.parametrize(
    "column",
    [
        pa.array(["<a>1</a>", None], pa.large_string()),
        pa.array(["<a>1</a>", None], pa.string_view()),
        pa.array(["<a>1</a>", None]).dictionary_encode(),
        pa.array(["<a>1</a>", None], pa.json_()),
        pa.nulls(2),
        pa.nulls(2, pa.string()),
    ],
)
def test_a_text_column_of_any_kind_is_read(lakes, column):
    made = same(lakes, pa.table({"body": column}), "xml_get", column="body", path="/a", out="x")
    assert made["x"].to_pylist() == ["1" if column[0].is_valid else None, None]


def test_no_rows_keep_the_columns_and_their_types(lakes):
    empty = docs().slice(0, 0)
    made = same(lakes, empty, "xml_get", column="body", path="/a", out="x")
    assert made.schema.names == ["day", "body", "x"] and made.schema.field("x").type == pa.string()
    made = same(lakes, empty, "xml_explode", column="body", path="/a", fields={"b": "b", "a": "a"})
    assert made.schema == pa.schema(
        [("day", empty.schema.field("day").type), ("a", pa.string()), ("b", pa.string())]
    )
    assert told(lakes, "xml_get", empty, column="body", path="/a", out="x") == []
