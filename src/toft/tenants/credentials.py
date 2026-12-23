"""Where a text holds a credential, and of what kind, for whoever covers it and says so (promote's
scan). It looks for what `toft.core.redact` takes out of a log (`sights`), so a shape that one
learns the other knows too, and for more: a value on the line after its name, a token cut by a
line break, one that is URL-encoded, a password after a type (`password: str = "x"`) or after
Oracle's `identified by`.

Hiding too much costs a log nothing. Here each credential is a thing the owner has to change, so
what only names one is none: a placeholder (`:pw`, `${PW}`, `{password}`), a word where a random
token would be (`a basic understanding`), a path with an `@` (`actions/checkout@v4`). In `code`
(a language where a bare word is a variable) a name, a call and a type are none either
(`password=cfg.password`), as a password there stands in quotes. After the name of a token, a key
or a secret, words are none (`token: the unit of a text`), as nobody is given a word for one;
after a password's they are. What is in doubt is one."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import unquote

from toft.core.descriptions import secret_shaped
from toft.core.private_keys import PUTTY_KEY
from toft.core.redact import Shape, Sight, is_random, is_secret_name, pairs, sights
from toft.tenants.rewritten import Rewritten, rewritten, unescaped


class Kind(StrEnum):
    """What a credential is, in the words a person reads."""

    PASSWORD = "password"
    TOKEN = "access token"
    KEY = "key"
    SECRET = "secret"
    PRIVATE_KEY = "private key"
    CONNECTION = "connection string"


@dataclass(frozen=True, order=True)
class Credential:
    """A credential in a text: from `start` to `end`. It holds none of it."""

    start: int
    end: int
    kind: Kind


# what stands where a secret would, and is none: nothing, `:name`, `${NAME}`, `{name}`, `$NAME`,
# `%s`, `%(name)s`, `<your password>`, `***`, `...`, `?`
_PLACEHOLDER = re.compile(
    r"(?::[A-Za-z]\w*|\$?\{[^{}]*\}\}?|\$?\{\{[^{}]*\}\}|\$[A-Za-z_]\w*|\$\([^()]*\)|%s|%\(\w+\)s"
    r"|%\w+%|<[^<>]*>|\*+|\.{2,}|…|\?|&\w+)?",
)
_TEMPLATED = re.compile(r"\$?\{\{[^{}\n]{0,200}\}\}")  # a placeholder with spaces in it
_SCHEME = re.compile(r"(?:bearer|basic|token|digest|negotiate|ntlm)\b[ \t]*", re.IGNORECASE)
# a name in code, or what is made of one: `cfg.password`, `os.environ[`, `getpass.getpass(`. A
# digit makes it a password somebody forgot the quotes of, unless it is a secret's name.
_REFERENCE = re.compile(r"[A-Za-z_]+(?:\.[A-Za-z_]+)*(?:[(\[].*)?", re.DOTALL)
_NOTHING = re.compile(r"[\d.]{1,4}|[+|]?|[(\[{].*", re.DOTALL)  # a short number, an expression
_CLOSING = ")]},:+|`.;"
# words, and nothing else: `the unit of a text`, `vault.secret`, `basic`
_WORDS = re.compile(
    r"[A-Za-z][a-z]{0,15}(?:(?:[ ,;:'’()]{1,3}|\.)[A-Za-z][a-z]{0,15}){0,40}[ .!?)`]{0,3}"
)
_QUOTED_NAME = re.compile(r"`[A-Za-z_.=()]{0,60}`")
_LEAST = 3  # nobody's credential is shorter
_COMMENT = re.compile(r"#|//|--|^[ \t]*\*")
# a type after a name, in a text about code too: `password: str`, `token: string | null = None`
_TYPE = re.compile(
    r"(?:optional\[)?(?:str|bytes|string|any|secretstr|none|null|undefined|true|false)\]?"
    r"(?:[ \t]*\|[ \t]*\w+)*(?=[ \t]*(?:[=,)}`]|\r?\n|\Z))",
    re.IGNORECASE,
)
# after a name with a type in code, and before what it is set to: `password: str | None = "x"`
_TYPED = re.compile(
    r"""(?P<name>[\w.-]{1,64})[ \t]*:[ \t]*[\w.\[\]|, \t]{1,80}?[ \t]=[ \t]*(?=["'])"""
)
_IDENTIFIED = re.compile(r"\bidentified[ \t]+by[ \t]+(?:values[ \t]+)?(?=\S)", re.IGNORECASE)
_LITERAL = re.compile(r"""[rbfu]{0,2}(?:"([^"\n]{0,1024})"|'([^'\n]{0,1024})')""", re.IGNORECASE)
_BARE = re.compile(r"""[^\s,;"'<>]{1,1024}""")
# a secret's name (or its scheme) that ends a line, and the next line of one word
_NEXT_LINE = re.compile(
    r"""(?<![\w.-])(?P<name>[\w.-]{1,64})["']?[ \t]*[:=][ \t]*"""
    r"""(?P<scheme>(?:bearer|basic|token)[ \t]*)?\\?\r?\n(?:[ \t]*\r?\n)?[ \t>|#*-]*"""
    r"""(?P<value>[^\s"']{4,1024})[ \t]*(?=\r?\n|\Z)""",
    re.IGNORECASE,
)
_KEY_NAME = re.compile(r"key\Z", re.IGNORECASE)
_PASSWORD_NAME = re.compile(r"pass(?:word|wd|phrase)?\Z|pwd\Z", re.IGNORECASE)
_SECRET_WORD = re.compile(r"secret|credential", re.IGNORECASE)
# an address after the login of a URL, or after Oracle's: `git@github.com`, `checkout@v4`
_AUTHORITY = re.compile(r"[^:/]+://(?P<login>[^/?#]*)@")
_PATH_PASSWORD = re.compile(r"://[^/:@\[]*:(?!\d{0,5}/)[^@]+@")
_VERSION = re.compile(
    r"@(?:v?\d+(?:\.\d+)*(?:[-+.]\w+)*|sha256:.*|[0-9a-f]{7,64}|latest|main|master)\Z"
)
_HERE = re.compile(r"(?:localhost|127\.0\.0\.1|::1|\.)?", re.IGNORECASE)
_HOST_KEYS = {"host", "hostaddr", "server", "data source", "dsn"}
# a line break inside what may be one long word
_CUT = re.compile(r"(?<=[\w/+=.~-]{4})\r?\n[ \t]*(?=[\w/+=.~-]{4})")


def credentials(text: str, *, code: bool = False) -> list[Credential]:
    """Every credential in `text`, in order; no two overlap."""
    found = [*_plain(text, code), *_next_line(text, code), *_putty(text)]
    joined = rewritten(text, _CUT, lambda m: "")
    if joined.text != text:
        whole = (one for one in sights(joined.text) if one.shape in (Shape.TOKEN, Shape.BEARER))
        found += _there(joined, (c for s in whole for c in _of(joined.text, s, code)))
    decoded = unescaped(text)
    if decoded.text != text:
        found += _there(decoded, _plain(decoded.text, code))
    return apart(found)


def secrets_of(text: str, one: Credential) -> Iterator[tuple[str, Kind]]:
    """The secrets themselves that are in `one`, a credential of `text`, for whoever has to find
    them elsewhere: of a connection string its password too, which people write alone as well."""
    here = text[one.start : one.end]
    yield here, one.kind
    if one.kind is not Kind.CONNECTION:
        return
    if "://" in here:
        login = here.partition("://")[2].rpartition("@")[0]
        user, colon, password = login.partition(":")
        alone = password if colon else user
        found = [alone, unquote(alone)]
    elif settings := [value for key, value in pairs(here) if is_secret_name(key)]:
        found = [_bare(value) for value in settings]
    else:
        found = [here.partition("/")[2].rpartition("@")[0]]
    for password in found:
        if not _PLACEHOLDER.fullmatch(password):
            yield password, Kind.PASSWORD


def _there(seen: Rewritten, found: Iterable[Credential]) -> Iterator[Credential]:
    for one in found:
        start, end = seen.back(one.start, one.end)
        yield Credential(start, end, one.kind)


def apart(found: Iterable[Credential]) -> list[Credential]:
    """`found` in order, those that overlap made one, of the longest's kind."""
    kept: list[Credential] = []
    for one in sorted(found, key=lambda c: (c.start, -c.end)):
        if kept and one.start < kept[-1].end:
            last = kept.pop()
            kind = last.kind if last.end - last.start >= one.end - one.start else one.kind
            one = Credential(last.start, max(last.end, one.end), kind)
        kept.append(one)
    return kept


def _plain(text: str, code: bool) -> Iterator[Credential]:
    for sight in sights(text):
        yield from _of(text, sight, code)
    for m in _TYPED.finditer(text):
        if is_secret_name(m["name"]):
            yield from _literal(text, m.end(), _kind(m["name"]))
    for m in _IDENTIFIED.finditer(text):
        written = _LITERAL.match(text, m.end())
        if written is not None:
            yield from _literal(text, m.end(), Kind.PASSWORD)
        elif (bare := _BARE.match(text, m.end())) and _written(bare[0]):
            yield Credential(bare.start(), bare.end(), Kind.PASSWORD)


def _of(text: str, sight: Sight, code: bool) -> Iterator[Credential]:
    """The credential in what the scrubber would replace, unless what is there is plainly none."""
    here = text[sight.first : sight.last]
    match sight.shape:
        case Shape.PRIVATE_KEY:
            yield Credential(sight.first, sight.last, Kind.PRIVATE_KEY)
        case Shape.TOKEN:
            if not here.startswith("sk-") or is_random(here):
                yield Credential(sight.first, sight.last, Kind.TOKEN)
        case Shape.BEARER:
            if is_random(here):
                yield Credential(sight.first, sight.last, Kind.TOKEN)
        case Shape.URL:
            if _logs_in(here):
                yield Credential(sight.first, sight.last, Kind.CONNECTION)
        case Shape.ORACLE:
            password = here.partition("/")[2].rpartition("@")[0]
            if not _VERSION.search(here) and _written(password):
                yield Credential(sight.first, sight.last, Kind.CONNECTION)
        case Shape.PAIRS:
            if _connects(here, code):
                yield Credential(sight.first, sight.last, Kind.CONNECTION)
        case Shape.NAMED:
            yield from _value(text, sight, code)


def _logs_in(url: str) -> bool:
    """Whether a URL has a login that is more than a name for git, and no placeholder."""
    authority = _AUTHORITY.match(url)
    if authority is None:  # no `@` before the path: a password holding a `/`, or a path
        return _PATH_PASSWORD.search(url) is not None
    user, colon, password = authority["login"].partition(":")
    return _written(password) if colon else user != "git" and _written(user)


def _written(password: str) -> bool:
    """Whether a connection string's password is one, and not what stands for any
    (`user/password@host`)."""
    return not (_PLACEHOLDER.fullmatch(password) or is_secret_name(password) or password == "pw")


def _connects(text: str, code: bool) -> bool:
    """Whether a run of key=value pairs is a connection string to somewhere, or with a password:
    not the arguments of a call, nor one to this machine alone."""
    found = pairs(text)
    if code and any(value.endswith((",", ")")) for _, value in found):
        return False
    values = [(key, _bare(value)) for key, value in found]
    if any(is_secret_name(key) and not _PLACEHOLDER.fullmatch(value) for key, value in values):
        return True
    away = [v for k, v in values if k in _HOST_KEYS and not _none(v, code)]
    if any(not _HERE.fullmatch(value) for value in away):
        return True
    return not away and not all(_none(v, code) or v.isdecimal() for _, v in values)


def _bare(value: str) -> str:
    return value[1:-1] if value[:1] in ("'", '"', "{") and len(value) > 1 else value


def _none(value: str, code: bool) -> bool:
    """Whether `value` is a placeholder, or in code no value itself: a name, a call, a type."""
    if _PLACEHOLDER.fullmatch(value):
        return True
    if not code:
        return False
    said = value.rstrip(_CLOSING)
    return bool(_NOTHING.fullmatch(said) or _REFERENCE.fullmatch(said)) or is_secret_name(
        said.rstrip("0123456789")
    )


def _value(text: str, sight: Sight, code: bool) -> Iterator[Credential]:
    """What stands after a secret's name."""
    kind, first, last = _kind(sight.name), sight.first, sight.last
    quoted = first > 0 and text[first - 1] in "\"'" and text[last : last + 1] == text[first - 1]
    if not quoted:
        after = _LITERAL.match(text, first)
        if after is None and text[first] in "=>~":  # a comparison: `password == "x"`
            first = next((n for n in range(first, last) if text[n] not in "=>~"), last)
            first += len(text[first : first + 80]) - len(text[first : first + 80].lstrip(" \t"))
            after = _LITERAL.match(text, first)
            if after is None:
                bare = _BARE.match(text, first)
                if bare is None:
                    return
                last = bare.end()
        if after is not None:  # `f"..."`: the scrubber saw the `f` alone
            yield from _literal(text, first, kind)
            return
    if _TYPE.match(text, first) or _TEMPLATED.match(text, first):
        return
    line = text.rfind("\n", 0, sight.start) + 1
    if code and not quoted and not _COMMENT.search(text, line, sight.start):
        if _none(text[first:last], code=True):
            return
    else:
        shown = text[first:last]
        if scheme := _SCHEME.match(shown):
            shown, first = shown[scheme.end() :], first + scheme.end()
        if _PLACEHOLDER.fullmatch(shown):
            return
        if not quoted and text[first - 1] in " \t":
            last = _rest_of_line(text, last)
    if not _says_nothing(text[first:last], kind):
        yield Credential(first, last, kind)


def _says_nothing(value: str, kind: Kind) -> bool:
    """Whether what stands after a secret's name is too short, or stands for a value; or, but
    for a password, is words or a name in code."""
    said = value.strip("`").rstrip(_CLOSING)
    if len(said) < _LEAST or _PLACEHOLDER.fullmatch(said):
        return True
    if kind is Kind.PASSWORD:
        return False
    return bool(_WORDS.fullmatch(_QUOTED_NAME.sub("a", value)) or _REFERENCE.fullmatch(said))


def _rest_of_line(text: str, at: int) -> int:
    """Where the line ends for a value that begins after a space (`password: correct horse`): a
    passphrase has spaces too. At `at` when another thing follows it (`;`, a table's `|`)."""
    if text[at : at + 1] not in (" ", "\t"):
        return at
    end = re.compile(r"[ \t]*(?:\||\r?\n|\Z)").search(text, at)
    return end.start() if end else len(text)


def _literal(text: str, at: int, kind: Kind) -> Iterator[Credential]:
    """The text in the quotes at `at`, unless it is a placeholder."""
    m = _LITERAL.match(text, at)
    if m is None:
        return
    group = 1 if m[1] is not None else 2
    start, end = m.span(group)
    if scheme := _SCHEME.match(text, start, end):
        start = scheme.end()
    said = text[start:end]
    if not _PLACEHOLDER.fullmatch(said) and not _says_nothing(said, kind):
        yield Credential(start, end, kind)


def _next_line(text: str, code: bool) -> Iterator[Credential]:
    """A value alone on the line after its name, when it looks like a secret."""
    at = 0
    while (m := _NEXT_LINE.search(text, at)) is not None:
        at = m.start("value")  # it may be a name with a value of its own
        value = m["value"]
        mixed = len(value) > 5 and any(map(str.isdigit, value)) and any(map(str.isalpha, value))
        if not is_secret_name(m["name"]) or _none(value, code):
            continue
        if mixed or secret_shaped(value):
            start = m.start("scheme") if m["scheme"] else at
            yield Credential(start, m.end("value"), _kind(m["name"]))


def _putty(text: str) -> Iterator[Credential]:
    for m in PUTTY_KEY.finditer(text):
        yield Credential(m.start(), m.end(), Kind.PRIVATE_KEY)


def _kind(name: str) -> Kind:
    if _PASSWORD_NAME.search(name):
        return Kind.PASSWORD
    if _SECRET_WORD.search(name):
        return Kind.SECRET
    return Kind.KEY if _KEY_NAME.search(name) else Kind.TOKEN
