"""A param as a form has it: how it is typed, what was typed, and what is wrong with it in a
form's words.

The rules are the command line's (`toft.core.params`), and nothing here reads a value. Only the
words are a form's own: `parse` says "Pass `scope` (str)" and "e.g. --limit 100", which is for
who types a command. They come from what is wrong (`Problem.kind`, an error's code) and what the
field takes, never from the text of a message."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from toft.api import cell
from toft.cli.flags import PASS_ON, flag, is_bool
from toft.console.levels import problem_shown
from toft.contracts import Issue
from toft.core.config import union_members
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.packages import TOFT
from toft.core.params import (
    MAX_NESTING,
    FieldInfo,
    Problem,
    Wrong,
    is_option_block,
    item_type,
    list_type,
    pairs_type,
)
from toft.core.scoped_paths import OutsidePath
from toft.dispatch import OPERATION_NAMES, ModuleSpec, OperationInfo

Report = dict[str, Any]
_DRY_RUN = "dry_run"  # a form has a button for it, and it tries what is typed


def fields_of(fields: Sequence[FieldInfo], specs: Sequence[ModuleSpec]) -> list[Report]:
    """The fields as a form shows them, the names that one takes listed by a module of `specs`.
    `stood_in_by`: the flags that a form puts the field away for, as a terminal does not ask for
    it when one is given (`ask_unless`)."""
    flags = {f.name for f in fields if kind_of(f) == "flag" and f.name != _DRY_RUN}
    return [
        {**field_of(f, specs), "stood_in_by": [n for n in f.ask_unless if n in flags]}
        for f in fields
    ]


def field_of(f: FieldInfo, specs: Sequence[ModuleSpec]) -> Report:
    """A field as a form shows it. `kind` is how it is typed: `text`, a `choice`, a `flag`
    (off until it is set), a `list` (one text for each value) or `pairs` (a KEY=VALUE for
    each)."""
    source = next((m.names[f.listed] for m in specs if f.listed in m.names), None)
    return {
        "name": f.name,
        "flag": flag(f),
        "kind": kind_of(f),
        "required": f.required,
        "default": default_text(f),
        "help": f.help,
        "choices": choices_of(f),
        "secret": f.secret,
        "confirm": f.confirm,
        # what a terminal asks for: the form shows it with the required ones
        "asked": f.required or f.ask or f.positional,
        "names": source is not None or f.complete == OPERATION_NAMES,
        "names_need": [] if source is None else [*source.given, *source.maybe],
        "names_typed": source is not None and source.typed is not None,
    }


def usage(info: OperationInfo, fields: Sequence[FieldInfo]) -> str:
    """The operation as a command with its positional words: `toft artifacts tag ID TAGS ...`, and
    `toft storage trash SCOPE [PATH]` where one may be left out."""
    words = [TOFT, *info.name.split(".")]
    for f in (f for f in fields if f.positional):
        several = [flag(f), "..."] if list_type(f.type) is not None else [flag(f)]
        word = " ".join([PASS_ON, *several] if f.rest else several)
        words.append(word if f.required else f"[{word}]")
    return " ".join(words)


def choices_of(f: FieldInfo) -> list[str]:
    if f.choices:
        return [str(c) for c in f.choices]
    return ["yes", "no"] if is_bool(f) and f.default is not False else []


def kind_of(f: FieldInfo) -> str:
    if choices_of(f):
        return "choice"
    if is_bool(f):
        return "flag"
    if list_type(f.type) is not None:
        return "list"
    return "text" if pairs_type(f.type) is None else "pairs"


def hidden_text(f: FieldInfo) -> bool:
    return f.secret and kind_of(f) == "text"


def takes_json(f: FieldInfo) -> bool:
    """Whether one text of it may be JSON: a list, a mapping, an option block."""
    return is_option_block(f.type) or bool(list_type(f.type) or pairs_type(f.type))


def default_text(f: FieldInfo) -> str | None:
    """The default as a person types it; None when leaving the field out gives nothing."""
    if f.required or f.default is None or f.default in ("", [], (), {}):
        return None
    if isinstance(f.default, bool):
        return "yes" if f.default else "no"
    return cell(f.default)


# -- what was typed --------------------------------------------------------------------------------

_EMPTY = ("''", '""')
_EMPTY_PAIR = re.compile(r"([^=]+=)''")


def read(f: FieldInfo, given: Any) -> Any:
    """What a form has for `f` as the words a command would get: a text, or several. What a
    shell takes away is taken away here: two quote marks alone are an empty text, and quotes
    around JSON are not part of it (help and READMEs show it so, and it is pasted). A secret is
    what was typed. INVALID_REQUEST for what no field of a form holds."""
    if given is True:
        return given
    if isinstance(given, str):
        return given if hidden_text(f) else _unquoted(f, given)
    if isinstance(given, list) and all(isinstance(one, str) for one in given):
        return [_unquoted(f, one) for one in given]
    raise invalid(f"`{f.name}` is no text and no list of texts", "Reload the page.")


def _unquoted(f: FieldInfo, text: str) -> str:
    bare = text.strip()
    if bare in _EMPTY:
        return ""
    if kind_of(f) == "pairs" and (pair := _EMPTY_PAIR.fullmatch(bare)):
        return pair[1]
    return _unquoted_json(bare) or text if takes_json(f) else text


def _unquoted_json(text: str) -> str | None:
    """The JSON list or mapping in a shell's quotes: `'{"a": 1}'`, or `"{\\"a\\": 1}"`; else
    None."""
    inside: Any = None
    if len(text) > 1 and text[0] == text[-1] == "'":
        inside = text[1:-1]
    elif len(text) > 1 and text[0] == text[-1] == '"':
        try:
            inside = json.loads(text)
        except ValueError:
            return None
    return inside if inside and inside.lstrip()[:1] in ("{", "[") else None


def invalid(message: str, hint: str) -> HandlerError:
    """A request no page of this console sends."""
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_REQUEST", message, hint)


# -- what is wrong, in a form's words --------------------------------------------------------------


def problem_said(problem: Problem, f: FieldInfo, value: Any) -> Report:
    """`problem` on its field `f`. `value` is only compared with the field's choices."""
    what, how = _takes(f)
    if problem.kind is Wrong.MISSING:
        return _said(f, "This is required", how)
    if problem.kind is Wrong.TOO_DEEP:
        return _said(
            f,
            "Its lists and mappings are nested too deep",
            f"At most {MAX_NESTING} may be one inside another: put deeper data in a file.",
        )
    near = did_you_mean(value, choices_of(f)) if isinstance(value, str) else ""
    return _said(f, f"This is not {what}", f"{how} {near.replace('`', '')}".rstrip())


def _said(f: FieldInfo, message: str, hint: str) -> Report:
    return {"field": f.name, "message": message, "hint": hint}


def error_said(error: Issue, fields: Sequence[FieldInfo]) -> Report:
    """An error of the call as the form shows it: on the field that answers it or puts it right,
    which its code says (`ask_after`, `mends`) or the error itself (`param`), and as it is for any
    other."""
    f = next((f for f in fields if error.code in (*f.ask_after, *f.mends)), None)
    known = next((each.name for each in fields if each.name == error.param), None)
    said = problem_shown(error) | {"field": known}
    return said if f is None else said | {"field": f.name, "hint": _takes(f)[1]}


def _takes(f: FieldInfo) -> tuple[str, str]:
    """What the field takes, and what to do to give it."""
    if hidden_text(f):
        return "a text", "Type it here: it is not shown."
    if choices := [c for c in choices_of(f) if c]:
        return "one of its choices", f"Pick one: {', '.join(choices)}."
    if is_bool(f):
        return "yes or no", "Switch it on, or leave it off."
    if pairs_type(f.type) is not None:
        pair = (
            'Give each as KEY=VALUE, such as host=db1; or all as one JSON object: {"host": "db1"}.'
        )
        return "KEY=VALUE", pair
    if (many := list_type(f.type)) is not None:
        item = item_type(many)
        what = "" if item is None else _ONE.get(item, "a JSON object" if _maps(item) else "")
        return "a list of values", f"Give each value a field of its own{what and ', each ' + what}."
    members = union_members(f.type)
    if is_option_block(f.type) or any(_maps(a) for a in members):
        return "a JSON object", 'Type it as JSON, such as {"k": 1}.'
    if int in members:
        example = f.default if isinstance(f.default, int) else 1
        return "a whole number", f"Type a whole number, such as {example}."
    if float in members:
        return "a number", "Type a number, such as 0.5."
    if OutsidePath in members:
        return "a path", "Type a path of this machine."
    return "a text", "Type it here."


_ONE = {int: "a whole number", float: "a number"}


def _maps(annotation: Any) -> bool:
    origin = getattr(annotation, "__origin__", None) or annotation
    return isinstance(origin, type) and issubclass(origin, Mapping)
