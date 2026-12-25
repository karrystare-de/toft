"""The steps for XML held in a text column: `xml_get` and `xml_explode`.

They run in Python, a few of the rows at a time, as DuckDB reads no XML. What a path may be is in
`toft_pipeline.xml_paths`, and how a document is read, and which one is not, in
`toft_pipeline.types.xml`, which is imported as a step begins.

Every value is a text, as it is in the document: with the white space it has, and with CDATA and
characters like `&amp;` read. An element or an attribute with nothing in it is null, as a missing
one is.

Light: no driver."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from toft.core.params import Params
from toft.core.sql import TEXTS
from toft_pipeline._common import bad_args, is_name, place_of
from toft_pipeline.ops import Columns, Input, Reshaped, Unread
from toft_pipeline.steps.shared import (
    python_op,
    refuse_clash,
    refuse_names,
    refuse_out,
    refuse_unknown,
)
from toft_pipeline.steps.types import ONLY_NULLS, said
from toft_pipeline.xml_paths import XmlPath, read_path

if TYPE_CHECKING:
    import pyarrow as pa

    from toft_pipeline.types.xml.reader import Found

_PATH_HELP = (
    "by the elements' names from the root down (/order/lines/line), or at any depth (//line)"
)
_SHOWN = 5  # the most fields a warning names


def _refuse_no_text(column: str, rows: Input) -> None:
    held = rows.columns[column]
    if held not in TEXTS and held != ONLY_NULLS:
        raise bad_args(
            f"`column` holds {said(held)}, and this step reads XML from text",
            "Name the text column with the documents. Bytes are made text in a `sql` step before "
            "this one: SELECT * REPLACE (decode(body) AS body) FROM input.",
        )


def _beside(known: frozenset[str], new: Mapping[str, str]) -> frozenset[str]:
    """The columns `known`, which stay, and the `new` ones, each after where it is said. None takes
    the place of another."""
    for name, where in new.items():
        held = next((one for one in known if one.casefold() == name.casefold()), None)
        which = f"`{held}`" if held is not None and is_name(held) else "one of that name"
        other = f' such as "xml_{name}",' if is_name(name) else ""
        refuse_clash(
            where,
            name,
            known,
            f"Its input has {which}, which stays. Give the new one another name,{other} or leave "
            "that column out with a `drop` step before this one.",
        )
    return known.union(new)


def _unreadable(found: Found, limits: str, null: str) -> tuple[Unread, ...]:
    """What is said of the rows whose document could not be read; `null` says what they have, and
    `limits` what is too much."""
    return (
        Unread(
            "valid_xml",
            found.broken,
            f"with text that is no XML: {null}",
            "Keep the text beside the value with `xml_get`: the rows that have a text and no value "
            "are among them. White space before <?xml breaks a document too, and a `trim` step "
            "takes it off.",
        ),
        Unread(
            "safe_xml",
            found.unsafe,
            f"with XML that needs entities, or attributes with a default, filled in: {null}",
            "They never are, as a few of them can stand for gigabytes. Have the XML made without "
            "<!ENTITY> and <!ATTLIST>, and with each character written as itself.",
        ),
        Unread(
            "xml_size",
            found.too_much,
            f"with XML that takes too much, {limits}: {null}",
            "Elements in one another that // finds each give the whole text in them: name them "
            "from the root down. A document that is large in itself is better read from a file, by "
            "a `file` step.",
        ),
    )


def _nothing(found: Found, null: str) -> Unread:
    """What is said when no document had anything at `path`."""
    return Unread(
        "xml_path",
        0 if found.matched else found.read,
        f"with XML, and none has anything at `path`: {null}",
        "Look at the path: it begins with the root element, /order/total, or is //total. A name is "
        "found in its own case, and without its namespace.",
        in_part=True,
    )


# -- xml_get ----------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class XmlGetArgs(Params):
    """Take one value out of the XML in a text column: an element's text, or an attribute. It is a
    text, and null in a row whose document has none, or is no XML."""

    column: str = field(metadata={"help": "The text column with the XML; it stays."})
    path: str = field(
        metadata={
            "help": f"Where the value is, {_PATH_HELP}. At its end @name is an attribute, and "
            "text() the element's own text without that of the elements in it. The first of "
            "several is taken, and the row counted, unless the path ends with [1]."
        }
    )
    out: str = field(
        metadata={"help": "What the new column is called: `column`'s own name, or a new one."}
    )

    def __post_init__(self) -> None:
        _ = self.where
        refuse_out(self.out)

    @property
    def where(self) -> XmlPath:
        """`path`, read."""
        return read_path("`path`", self.path)


def _got(args: XmlGetArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("column", args.column, inputs[0])
    if inputs[0] is None:
        return None
    # the value may take the place of the XML it is out of, and of no other column
    others = inputs[0] - {args.column} if args.out == args.column else inputs[0]
    return _beside(others, {args.out: "`out`"}) | {args.column}


def _get(args: XmlGetArgs, rows: Input, held: pa.RecordBatchReader) -> Reshaped:
    _refuse_no_text(args.column, rows)
    from toft_pipeline.types.xml import reader

    documents = reader.Documents(None, [args.where])
    columns: dict[str, int | None] = dict.fromkeys(rows.columns)
    schema, made = reader.rows(held, args.column, documents, columns | {args.out: 0})

    def unread() -> tuple[Unread, ...]:
        found, null = documents.found, "null for each"
        several = Unread(
            "xml_one_value",
            found.several,
            "with more than one at `path`: the first is taken",
            "A longer path may name the one you mean, and one that ends with [1] says that it is "
            "the first. `xml_explode` makes a row of each.",
            in_part=True,
        )
        return (*_unreadable(found, reader.LIMITS, null), _nothing(found, null), several)

    return Reshaped(schema, made, unread)


# -- xml_explode ------------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class XmlExplodeArgs(Params):
    """Make a row of each element that a path finds in a column's XML, in the document's order, with
    the values in it that `fields` name in place of the XML, and the other columns repeated. A row
    with no such element, or with no XML, stays, with nulls."""

    column: str = field(
        metadata={"help": "The text column with the XML; it is not in the rows that come out."}
    )
    path: str = field(metadata={"help": f"Which elements become rows, {_PATH_HELP}."})
    fields: Mapping[str, str] = field(
        metadata={
            "help": "Each new column and where its value is in the element: "
            '{"sku": "sku", "currency": "price/@currency", "note": "text()"}. .//sku is one at '
            "any depth in it."
        }
    )

    def __post_init__(self) -> None:
        if not self.each.is_element:
            raise bad_args(
                "`path` ends in an attribute or a text, and a row is made of an element",
                "End it with the element, and take the value in `fields`: path=//line, "
                'fields={"no": "@no"}.',
            )
        if not self.fields:
            raise bad_args("`fields` names no column", 'Name at least one: {"sku": "sku"}.')
        refuse_names("fields", self.fields)
        _ = self.values

    @property
    def each(self) -> XmlPath:
        """The path to the elements that become rows."""
        return read_path("`path`", self.path, one_value=False)

    @property
    def places(self) -> dict[str, str]:
        """Where each new column stands in `fields`, for a message."""
        return {name: place_of("fields", n, name) for n, name in enumerate(self.fields, 1)}

    @property
    def values(self) -> dict[str, XmlPath]:
        """The path of each new column, in the order of their names."""
        places = self.places
        return {
            name: read_path(places[name], self.fields[name], in_element=True)
            for name in sorted(self.fields)
        }


def _exploded(args: XmlExplodeArgs, inputs: tuple[Columns, ...]) -> Columns:
    refuse_unknown("column", args.column, inputs[0])
    return None if inputs[0] is None else _beside(inputs[0] - {args.column}, args.places)


def _explode(args: XmlExplodeArgs, rows: Input, held: pa.RecordBatchReader) -> Reshaped:
    _refuse_no_text(args.column, rows)
    from toft_pipeline.types.xml import reader

    values = args.values
    documents = reader.Documents(args.each, [*values.values()])
    columns: dict[str, int | None] = dict.fromkeys(n for n in rows.columns if n != args.column)
    columns |= {name: place for place, name in enumerate(values)}
    schema, made = reader.rows(held, args.column, documents, columns)

    def unread() -> tuple[Unread, ...]:
        found, null = documents.found, "each stays, with nulls"
        several = Unread(
            "xml_one_value",
            found.several,
            "with more than one for a field in one element: the first is taken",
            "A longer path in `fields` may name the one you mean, and one that ends with [1] says "
            "that it is the first. A longer `path` makes a row of each.",
            in_part=True,
        )
        never = [args.places[name] for n, name in enumerate(values) if n in found.never]
        return (
            *_unreadable(found, reader.LIMITS, null),
            _nothing(found, null),
            several,
            _never(never, found.matched),
        )

    return Reshaped(schema, made, unread)


def _never(places: list[str], rows: int) -> Unread:
    """What is said of the fields at `places`, which no element in any of the `rows` had."""
    more = [f"{len(places) - _SHOWN} more"] if len(places) > _SHOWN else []
    return Unread(
        "xml_fields",
        rows if places else 0,
        f"with elements at `path`, and none has anything for {', '.join(places[:_SHOWN] + more)}: "
        "null",
        "A field's path begins in the element: sku, price/@currency; .//sku is at any depth in it. "
        "A name is found in its own case, and without its namespace.",
        in_part=True,
    )


# -- the ops ----------------------------------------------------------------------------------

python_op("xml_get", XmlGetArgs, _got, _get)
python_op("xml_explode", XmlExplodeArgs, _exploded, _explode)
