"""A call's request from its params: the path, the query and the body, with every `{{name}}`
filled (light: no request is sent). Main makes it while planning, so what it refuses is
refused before a runtime is chosen, and the job makes the same one.

`{{name}}` is one of the call's `binds`; `{{lookup:NAME}}` is the value of the lookup NAME,
which main reads while planning and the job gets from its ticket. Either may stand in the
path, in a value of `params` and in a value of `body`, alone or inside text.

**A value is filled as a value, never spliced into the request as text.** In the path it is
percent-encoded whole (`a/b?c` is `a%2Fb%3Fc`, one segment); in `params` it is form-encoded; in
`body` it goes in the document before that is written as JSON, and a body value that is just
`{{name}}` keeps the bind's own type. What a value holds is never read for `{{...}}` again.

**The path never says where the request goes.** It is added to the profile's `base_url`,
written plainly (toft encodes it, so a `%2e%2e` in it is that text and no `..`), and one that
looks like an address, leaves its folder (`..`), holds a query or a line break is INVALID_PATH.

Ported from debox dc3289409f21 (`modules/api/template.py`), where a template was a saved JSON
document; its `records` is the `json` option of the same name, its `pagination` is `paginate`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, quote_plus, unquote

from toft.core.errors import HandlerError, did_you_mean
from toft.core.redact import holds_unmistakable_credential, is_secret_name, redact
from toft.core.shell import word
from toft.dispatch.fetch import Ask
from toft_httpapi.errors import invalid
from toft_httpapi.params import RequestParams

LOOKUP_GET = "lookups.get"
_LOOKUP = "lookup:"
_HOLE = re.compile(r"\{\{([^{}]*)\}\}")
_BIND = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
_PLAIN_NAME = re.compile(r"[A-Za-z_$][A-Za-z0-9_.$\[\]-]{0,63}")
# where a page begins (`pageToken`, `next_token`): a token by name alone
_PAGE_TOKEN = re.compile(
    r"(?:page|next|continuation|sync|cursor|start|skip)[_.-]?token\Z", re.IGNORECASE
)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_SEGMENT_CHARS = "@:!$&'()*+,;="  # what a path's segment holds as it is, beside letters and -._~
_PATH = "INVALID_PATH"
_ADDRESS = "Give the path alone, e.g. path='v1/orders': it is added to the profile's base_url."
_DRIVE = re.compile(r"[A-Za-z]:/")  # what Git Bash makes of a first / (`C:/Program Files/Git/...`)

type Scalar = str | int | float | bool | None


@dataclass(frozen=True)
class Filled:
    """A request's changing parts: the path under the profile's `base_url` (encoded; starts
    with / or is empty), the query's pairs, the body, and the path's last segment as text (a
    downloaded file's name when the server gives none)."""

    path: str
    query: tuple[tuple[str, str], ...]
    body: bytes | None
    last_segment: str


def fill(p: RequestParams, ask: Ask) -> Filled:
    """The request the call's `path`, `params`, `body` and `binds` make; `ask` reads the
    lookups it refers to."""
    _refuse_bad_binds(p.binds)
    values = _Values(p.binds, ask)
    path, last = _path(p.path, values)
    query = tuple(_query(p.params, values))
    body = _body(p.body, values)
    unused = [n for n in p.binds if n not in values.used]
    if unused:
        place = list(p.binds).index(unused[0]) + 1
        raise invalid(
            f"{_label('bind', unused[0], place)} is given, and the request has no "
            "{{...}} of that name",
            "Remove the bind, or put {{name}} where its value goes: in path, or in a value of "
            "params or body.",
            "BIND_MISMATCH",
        )
    return Filled(path, query, body, last)


class _Values:
    """What the holes are filled from: the binds and the lookups, each lookup read once."""

    def __init__(self, binds: Mapping[str, Scalar], ask: Ask) -> None:
        self._binds, self._ask = binds, ask
        self._lookups: dict[str, Any] = {}
        self.used: set[str] = set()

    def of(self, hole: str, where: str) -> Any:
        name = hole.strip()
        if name.startswith(_LOOKUP):
            lookup = name.removeprefix(_LOOKUP).strip()
            if lookup not in self._lookups:
                self._lookups[lookup] = self._ask(LOOKUP_GET, name=lookup)["value"]
            return self._lookups[lookup]
        if not _BIND.fullmatch(name):
            raise _bad_template(where)
        if name not in self._binds:
            near = did_you_mean(name, filter(_tellable, self._binds))
            raise invalid(
                f"{where} has {{{{{name if _tellable(name) else '...'}}}}}, which no bind fills",
                f"{near} Give each {{{{name}}}} its value: binds={{'name': ...}}; a lookup's "
                "value is {{lookup:NAME}}.".lstrip(),
                "BIND_MISMATCH",
            )
        self.used.add(name)
        return self._binds[name]

    def fill(self, text: str, where: str) -> Any:
        """`text` filled: the value itself when the text is one hole and no more."""
        _refuse_open(text, where)
        whole = _HOLE.fullmatch(text)
        if whole is not None:
            return self.of(whole[1], where)
        return _HOLE.sub(lambda m: scalar_text(self.of(m[1], where), where), text)


# -- the path ---------------------------------------------------------------------------------


def _path(path: str, values: _Values) -> tuple[str, str]:
    where = "the path"
    if _CONTROL.search(path):
        raise invalid(f"{where} holds a line break or another control character", _ADDRESS, _PATH)
    if "://" in path or path.startswith("//"):
        raise invalid(
            f"{where} is a whole address, and a call goes to its profile's own host",
            _ADDRESS,
            _PATH,
        )
    if _DRIVE.match(path):
        raise invalid(
            f"{where} is a folder on this computer",
            "Write it without its first /, e.g. v1/orders: Git Bash on Windows turns one that "
            "starts with / into a Windows folder before toft reads it.",
            _PATH,
        )
    if "\\" in path:
        raise invalid(f"{where} holds a backslash", "Write folders with /. " + _ADDRESS, _PATH)
    if "?" in path or "#" in path:
        raise invalid(
            f"{where} holds a query or a fragment",
            "Give the parameters in params: params={'since': '2026-01-01'}.",
            _PATH,
        )
    _refuse_open(path, where)
    parts = path.removeprefix("/").split("/")
    if parts == [""]:
        return "", ""
    encoded, text = [], ""
    for place, part in enumerate(parts, 1):
        if part == "" and place < len(parts):
            raise invalid(f"part {place} of the path is empty (//)", _ADDRESS, _PATH)
        segment, text = _segment(part, values)
        if part and not text:
            raise invalid(
                f"part {place} of the path is empty once its bind is filled",
                "Give the bind or the lookup a value.",
                _PATH,
            )
        if text in (".", ".."):
            raise invalid(
                f"part {place} of the path is `.` or `..`, which leaves its folder",
                "Write the path from the profile's base_url down.",
                _PATH,
            )
        if _CONTROL.search(text):
            raise invalid(
                f"part {place} of the path holds a line break or another control character once "
                "its bind is filled",
                "Give the bind or the lookup a value on one line.",
                _PATH,
            )
        encoded.append(segment)
    return "/" + "/".join(encoded), text


def _segment(part: str, values: _Values) -> tuple[str, str]:
    """One segment, encoded and as text: what is written there with its reserved characters
    kept, a value with none."""
    encoded, text, at = [], [], 0
    for hole in _HOLE.finditer(part):
        literal = part[at : hole.start()]
        value = scalar_text(values.of(hole[1], "the path"), "the path")
        encoded += [_quoted(literal, _SEGMENT_CHARS), _quoted(value, "")]
        text += [literal, value]
        at = hole.end()
    encoded.append(_quoted(part[at:], _SEGMENT_CHARS))
    text.append(part[at:])
    return "".join(encoded), "".join(text)


def _quoted(text: str, safe: str) -> str:
    try:
        return quote(text, safe=safe)
    except UnicodeEncodeError:
        raise _not_text("the path") from None


# -- the query and the body --------------------------------------------------------------------


def _query(params: Mapping[str, Any], values: _Values) -> Iterator[tuple[str, str]]:
    for place, (name, value) in enumerate(params.items(), 1):
        where = _label("param", name, place)
        if "{{" in name or not name:
            raise _bad_name(f"param {place}")
        if isinstance(value, list | tuple):  # the parameter given once for each
            many = [values.fill(v, where) if isinstance(v, str) else v for v in value]
        else:
            filled = values.fill(value, where) if isinstance(value, str) else value
            many = filled if isinstance(filled, list) else [filled]  # a lookup may be a list
        for one in many:
            text = scalar_text(one, where)
            try:
                (name + text).encode("utf-8")
            except UnicodeEncodeError:
                raise _not_text(where) from None
            yield name, text


def refuse_secret(profile: str, params: Mapping[str, Any], filled: Filled) -> None:
    """SECRET_IN_ADDRESS for a param named like a secret, and for one or a path that holds what
    can only be one: a secret goes in a header only *(owner)*, for servers and proxies keep the
    addresses they are asked for."""
    for place, name in enumerate(params, 1):
        if is_secret_name(name) and not _PAGE_TOKEN.search(name):
            what = f"{_label('param', name, place)} is named like a secret"
            break
    else:
        if holds_unmistakable_credential(unquote(filled.path)):
            what = "the path holds what looks like a secret"
        elif any(holds_unmistakable_credential(value) for _, value in filled.query):
            what = "a value of params looks like a secret"
        else:
            return
    raise invalid(
        f"{what}, and toft sends none as a part of an address",
        "Keep it as the profile's secret, and if the API takes it in a header, send it there: "
        f"toft vault edit {word(profile)} --settings login=api_key_header --secret - "
        "(login_header names the header; X-API-Key if none is given). An API that takes its key "
        "in the address alone is not supported.",
        "SECRET_IN_ADDRESS",
    )


def encoded_query(pairs: Sequence[tuple[str, str]]) -> str:
    return "&".join(f"{quote_plus(name)}={quote_plus(value)}" for name, value in pairs)


def _body(body: Any, values: _Values) -> bytes | None:
    if body is None:
        return None

    def filled(value: Any) -> Any:
        if isinstance(value, str):
            return values.fill(value, "the body")
        if isinstance(value, list | tuple):
            return [filled(v) for v in value]
        if isinstance(value, Mapping):
            for name in value:
                if not isinstance(name, str) or "{{" in name:
                    raise _bad_name("a name in the body")
            return {k: filled(v) for k, v in value.items()}
        return value

    try:
        return json.dumps(filled(body), ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        if isinstance(exc, HandlerError):
            raise
        raise invalid(
            f"the body holds what JSON can't carry ({type(exc).__name__})",
            "Use text, numbers, true/false, null, lists and mappings; give a date or a decimal "
            "as text.",
        ) from None


# -- words ------------------------------------------------------------------------------------


def scalar_text(value: Any, where: str) -> str:
    """A value as text in a path, a query or inside other text: true/false as JSON writes
    them, null as no text. A list or a mapping has no text of its own."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str | int | float):
        return str(value)
    raise invalid(
        f"{where} takes text, a number, true/false or null, and got a {type(value).__name__}",
        "A list goes in a param of its own (params={'id': [1, 2]} is id=1&id=2), and a list or "
        "a mapping in a body value that is just {{name}}.",
    )


def _refuse_bad_binds(binds: Mapping[str, Any]) -> None:
    for place, (name, value) in enumerate(binds.items(), 1):
        where = _label("bind", name, place)
        if not isinstance(name, str) or not _BIND.fullmatch(name):
            raise invalid(
                f"bind {place} is not named with letters, digits and _",
                "Name each bind as the request does: {{region}} is binds={'region': 'EU'}.",
            )
        if value is not None and not isinstance(value, str | int | float | bool):
            raise invalid(
                f"{where} is a {type(value).__name__}: a bind is text, a number, true/false or "
                "null",
                "Give a date or a decimal as text; put a list in params or body itself.",
            )


def _refuse_open(text: str, where: str) -> None:
    """INVALID_TEMPLATE for a `{{` that opens no hole: a misspelt one would be sent as text."""
    if text.count("{{") != len(_HOLE.findall(text)):
        raise _bad_template(where)


def _label(kind: str, name: object, place: int) -> str:
    """param `since` for a name run history would keep; param 2 for any other, which may be a
    value in the wrong place."""
    return f"{kind} `{name}`" if _tellable(name) else f"{kind} {place}"


def _tellable(name: object) -> bool:
    return bool(isinstance(name, str) and _PLAIN_NAME.fullmatch(name) and redact(name) == name)


def _bad_template(where: str) -> HandlerError:
    return invalid(
        f"{where} has a {{{{...}}}} that names no bind and no lookup",
        "Write {{name}} for a bind (letters, digits and _) or {{lookup:NAME}} for a lookup's "
        "value. Text that holds two braces itself goes in a bind.",
        "INVALID_TEMPLATE",
    )


def _bad_name(where: str) -> HandlerError:
    return invalid(
        f"{where} is empty, no text or has a {{{{...}}}}, which fills a value, never a name",
        "Write each name out, and fill its value: params={'since': '{{day}}'}.",
        "INVALID_TEMPLATE",
    )


def _not_text(where: str) -> HandlerError:
    return invalid(
        f"{where} holds half a character (a lone surrogate), which no address can carry",
        "Give the text as it was meant; it was cut or read with the wrong encoding.",
    )
