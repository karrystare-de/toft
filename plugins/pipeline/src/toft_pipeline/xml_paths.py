"""The paths of the XML steps: the part of XPath they read, and why the rest is refused.

    /order/total       an element, by the names from the root down
    //total            one at any depth, inside a path too: /order//total
    /order/@no         an attribute, at the end of a path
    /order/text()      the element's own text, without that of the elements in it
    //total[1]         the first there is, where one value is taken, and there may be more

A name is found without its namespace, as `file` finds the elements of an XML file: `/s:order` and
`/order` are the same path, for `<order>`, `<s:order>` and `<order xmlns="...">` alike. It is
found in its own case, which XML has too.

A path is refused as the step's args are read, so a pipeline with it is not saved. No refusal
repeats a part of it, as a value may have been typed there.

Light: no driver."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from itertools import batched

from toft.core.errors import HandlerError
from toft.dispatch.files import xml_name
from toft.dispatch.readers import MAX_DEPTH
from toft_pipeline._common import bad_args

_OWN_TEXT = "text()"
_FIRST = "[1]"
_NAMES = (
    "Name each element from the root down, /order/lines/line, or one at any depth, //line; end "
    "with @name for an attribute, or with text()."
)
_FROM_ELEMENT = (
    "Name what is in the element: sku, price/amount, @no, text(); .//sku is one at any depth in it."
)
# What marks a part of XPath that is not read, what it is, and what to do instead
_NOT_READ = (
    (
        "[",
        "a condition in brackets",
        "Only a [1] at the end of a path that takes one value is read: the first is meant, and "
        "there may be more. For others make a row of each with `xml_explode`, and keep those you "
        "want with `filter`.",
    ),
    ("::", "an axis", "Write child::a as a, attribute::a as @a and descendant::a as //a."),
    ("|", "two paths", "Take each of them with a step, or a field, of its own."),
    ("*", "a wildcard", "Name the element, or use // for whatever is above it: //line."),
)
_STEPS = {
    ".": ("the element itself, `.`", "Leave it out. An element's own text is text()."),
    "..": (
        "a step up, `..`",
        "Name what you need from the top down. For a value above the elements that `xml_explode` "
        "makes rows of, take it with `xml_get` in a step before.",
    ),
}


@dataclass(frozen=True)
class XmlPath:
    """A path, read. `steps` are its elements from where it starts, each with whether any others may
    be between it and the one before. What it takes is the last one's `attribute`, its `own_text`,
    or all the text in it; `below`: also those of the elements in the last one (`//@no`). `first`:
    that there are more is known."""

    steps: tuple[tuple[bool, str], ...]
    attribute: str | None = None
    own_text: bool = False
    below: bool = False
    first: bool = False

    @property
    def is_element(self) -> bool:
        return self.attribute is None and not self.own_text


def read_path(
    where: str, text: str, *, in_element: bool = False, one_value: bool = True
) -> XmlPath:
    """The path `text`, which stands at `where`, from the document; `in_element`: from an element,
    as a field of `xml_explode` is. Only one that takes `one_value` may end with [1]. INVALID_PARAMS
    for what is none."""
    first = one_value and text.endswith(_FIRST)
    text = text.removesuffix(_FIRST) if first else text
    _refuse_more_of_xpath(where, text)
    if in_element:
        if text.startswith("/"):
            raise _no_path(where, "it starts from the document", _FROM_ELEMENT)
        text = text[1:] if text.startswith(".//") else f"/{text}"
    elif not text.startswith("/"):
        raise _no_path(where, "it does not start with /", _NAMES)
    steps: list[tuple[bool, str]] = []
    path = None
    _, *parts = re.split("(//?)", text)
    for n, (sign, name) in enumerate(batched(parts, 2), 1):
        below = sign == "//"
        if path is not None:
            raise _no_path(where, "something follows its @name or text(), which end a path", _NAMES)
        if name in _STEPS:
            what, hint = _STEPS[name]
            raise _no_path(where, f"it has {what}", hint)
        if name == _OWN_TEXT:
            path = XmlPath(tuple(steps), own_text=True, below=below)
        elif (found := xml_name(name.removeprefix("@"))) is None:
            why = f"its part {n} is no name of an element" if name else "a name is missing in it"
            raise _no_path(where, why, _FROM_ELEMENT if in_element else _NAMES)
        elif name.startswith("@"):
            path = XmlPath(tuple(steps), attribute=found, below=below)
        else:
            steps.append((below, found))
    if len(steps) > MAX_DEPTH:
        hint = f"No document nested deeper than {MAX_DEPTH} elements is read."
        raise _no_path(where, f"it has over {MAX_DEPTH} elements", hint)
    path = path or XmlPath(tuple(steps))
    if not in_element and not steps and not path.below:
        raise _no_path(where, "it names no element", _NAMES)
    return replace(path, first=first)


def _refuse_more_of_xpath(where: str, text: str) -> None:
    if not text.strip():
        raise _no_path(where, "it is empty", _NAMES)
    for sign, what, hint in _NOT_READ:
        if sign in text:
            raise _no_path(where, f"it has {what}", hint)
    if "(" in text.replace(_OWN_TEXT, ""):
        hint = "Work on the value in the steps after this one: `add`, `cast`, `group_by`."
        raise _no_path(where, "it has a function", hint)


def _no_path(where: str, why: str, hint: str) -> HandlerError:
    return bad_args(f"{where} is no path that this step reads: {why}", hint)
