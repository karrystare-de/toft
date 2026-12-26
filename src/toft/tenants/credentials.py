"""Where a text holds a credential, and of what kind, for whoever covers it and says so (promote's
scan). It looks for what `toft.core.redact` takes out of a log by its shape (`sights`), so a shape
that one learns the other knows too; for what stands after a secret's name, whatever is between
them (`toft.tenants.named`); and for what only a person writes: a login with its password before
a host (`etl:x@files01`), a token cut by a line break, one that is URL-encoded, a password after
`identified by` or a command's `-p`.

Hiding too much costs a log nothing. Here each credential is a thing the owner has to change, so
what only names one is none: a placeholder, a word where a random token would be (`a basic
understanding`), a path with an `@` (`actions/checkout@v4`); `toft.tenants.values` says which."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from urllib.parse import unquote

from toft.core.private_keys import PUTTY_KEY
from toft.core.redact import (
    Shape,
    Sight,
    is_no_word,
    is_placeholder,
    is_random,
    is_secret_name,
    pairs,
    sights,
)
from toft.tenants.addresses import is_tag
from toft.tenants.named import named_secrets
from toft.tenants.rewritten import Rewritten, unescaped
from toft.tenants.values import (
    LEAST,
    MOST,
    Credential,
    Kind,
    Told,
    said_in_code,
    stands_for_one,
    value_at,
    words,
)

# an address after the login of a URL, or after Oracle's: `git@github.com`, `checkout@v4`
_AUTHORITY = re.compile(r"[^:/]+://(?P<login>[^/?#]*)@")
_PATH_PASSWORD = re.compile(r"://[^/:@\[]*:(?!\d{0,5}/)[^@]+@")
_VERSION = re.compile(
    r"@(?:v?\d+(?:\.\d+)*(?:[-+.]\w+)*|sha256:.*|[0-9a-f]{7,64}|latest|main|master)\Z"
)
_HERE = re.compile(r"(?:localhost|127\.0\.0\.1|::1|\.)?", re.IGNORECASE)
# before a password that no name tells of: a word (in lower case) that each has, and what it is
_COMMANDS = tuple(
    (word, told, re.compile(before, re.IGNORECASE))
    for word, told, before in (
        ("identified", Told.ALL, r"\bidentified[ \t]+by[ \t]+(?:values[ \t]+)?(?=\S)"),
        ("sshpass", Told.ALL, r"\bsshpass[ \t]+-p[ \t]*(?=\S)"),
        (
            "mysql",
            Told.ALL,
            r"\b(?:mysql|mysqldump|mysqladmin)\b[^\n|;]{0,200}?[ \t]-p(?=\S)",
        ),
        (
            "curl",
            Told.ALL,
            r"\bcurl\b[^\n|;]{0,300}?[ \t](?:-u|--user|--proxy-user)[ \t=]?[\"']?"
            r"[^\s:\"']{1,64}:(?=\S)",
        ),
        (
            "securestring",
            Told.ALL,
            r"\bConvertTo-SecureString[ \t]+(?:-String[ \t]+)?(?=[\"'])",
        ),
        (
            "sqlplus",
            Told.LITTLE,
            r"\bsqlplus\b[^\n/]{0,80}?[ \t][\"']?[\w$#]{1,64}/(?=\S)",
        ),
    )
)
_HOST_KEYS = {"host", "hostaddr", "server", "data source", "dsn"}
# a line break, and what one long word that it cuts may be made of
_LINE_BREAK = re.compile(r"\r?\n[ \t]*")
_IN_A_TOKEN = re.compile(r"[\w/+=.~-]{4}")


def credentials(text: str, *, code: bool = False) -> list[Credential]:
    """Every credential in `text`, in order; no two overlap."""
    found = [*_plain(text, code), *_putty(text)]
    joined = Rewritten.of(text, _cuts(text))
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
        if not is_placeholder(password):
            yield password, Kind.PASSWORD


def _cuts(text: str) -> Iterator[tuple[int, int, str]]:
    for m in _LINE_BREAK.finditer(text):
        if _IN_A_TOKEN.match(text, max(0, m.start() - 4), m.start()) and _IN_A_TOKEN.match(
            text, m.end()
        ):
            yield *m.span(), ""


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
    yield from named_secrets(text, code=code)
    yield from _logins(text, code)
    low = text.lower()
    for word, told, before in _COMMANDS:
        for m in before.finditer(text) if word in low else ():
            one = value_at(text, m.end(), Kind.PASSWORD, told=told, one_word=True)
            if one is not None:
                yield one


def _of(text: str, sight: Sight, code: bool) -> Iterator[Credential]:
    """The credential in what the scrubber would replace, unless what is there is plainly none."""
    here = text[sight.first : sight.last]
    match sight.shape:
        case Shape.PRIVATE_KEY:
            yield Credential(sight.first, sight.last, Kind.PRIVATE_KEY)
        case Shape.TOKEN:
            if not here.startswith("sk-") or is_random(here):
                kind = Kind.PRIVATE_KEY if here.startswith("AGE-") else Kind.TOKEN
                yield Credential(sight.first, sight.last, kind)
        case Shape.BEARER:
            if is_random(here):
                yield Credential(sight.first, sight.last, Kind.TOKEN)
        case Shape.CODE:
            yield Credential(sight.first, sight.last, Kind.SECRET)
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
        case Shape.SQL:
            yield Credential(sight.first, sight.last, Kind.PASSWORD)
        case Shape.NAMED:
            pass  # `named_secrets` finds more of them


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
    return not (is_placeholder(password) or is_secret_name(password) or password == "pw")


def _connects(text: str, code: bool) -> bool:
    """Whether a run of key=value pairs is a connection string to somewhere, or with a password:
    not the arguments of a call, nor one to this machine alone."""
    found = pairs(text)
    if code and any(value.endswith((",", ")")) for _, value in found):
        return False
    values = [(key, _bare(value)) for key, value in found]
    if any(is_secret_name(key) and not is_placeholder(value) for key, value in values):
        return True
    away = [v for k, v in values if k in _HOST_KEYS and not stands_for_one(v, code=code)]
    if any(not _HERE.fullmatch(value) for value in away):
        return True
    return not away and not all(stands_for_one(v, code=code) or v.isdecimal() for _, v in values)


def _bare(value: str) -> str:
    return value[1:-1] if value[:1] in ("'", '"', "{") and len(value) > 1 else value


# -- a login before a host ------------------------------------------------------------------------

_WORD_MAX = 400  # characters of a login that are looked at
_ENDS_WORD = frozenset(" \t\r\n\"'`<>\\\u2039\u203a")
_LOGIN = re.compile(r"(?<![\w.$+-])(?P<user>[\w.$+-]{1,64}):(?P<password>.+)\Z", re.DOTALL)
_AT_HOST = re.compile(
    r"\[[0-9A-Fa-f:.]{2,45}\]|(?=\w*[^\W\d])[\w-]{1,63}(?:\.[\w-]{1,63}){0,8}"
    r"|\d{1,3}(?:\.\d{1,3}){3}"
)
# what stands before an address, or before another thing with an `@`, and is no user
_NO_USER = words(
    "mailto mail email e-mail to cc bcc from contact kontakt reply-to sip sips xmpp im acct author "
    "by jdbc npm docker git github gitlab uses image pkg file http https ssh sftp ftp"
)


def _logins(text: str, code: bool) -> Iterator[Credential]:
    """The password of each `user:password@host`: only it, so that the host is found by itself."""
    at, done = text.find("@"), 0
    while at >= 0:
        start = max(done, at - _WORD_MAX)
        word = at
        while word > start and text[word - 1] not in _ENDS_WORD:
            word -= 1
        done = at + 1
        last = at  # a password may hold an `@` itself: the last one is before the host
        while (more := text.find("@", last + 1, last + 1 + MOST)) >= 0 and (
            _ENDS_WORD.isdisjoint(text[last:more])
        ):
            last, done = more, more + 1
        login = _LOGIN.search(text, word, last) if ":" in text[word:last] else None
        host = _AT_HOST.match(text, last + 1) if login is not None else None
        if login is not None and host is not None and _is_login(text, login, host, code):
            yield Credential(*login.span("password"), Kind.PASSWORD)
        at = text.find("@", done)


def _is_login(text: str, login: re.Match[str], host: re.Match[str], code: bool) -> bool:
    user, password = login["user"], login["password"]
    if user.lower() in _NO_USER or password.startswith("//") or password[-1] == ":":
        return False  # `https://` has a rule of its own, `jdbc:oracle:thin:@` no password
    if len(password) < LEAST or not _written(password) or user.isdecimal():
        return False
    if is_tag(host[0]) and host[0].count(".") != 3:
        return False
    if is_no_word(password):
        return True
    if code and not said_in_code(text, login.start()):
        return False
    # `Ansprechpartner:ann@example.com`
    return not (user[:1].isupper() and user[1:].islower() and "." in host[0])


def _putty(text: str) -> Iterator[Credential]:
    for m in PUTTY_KEY.finditer(text):
        yield Credential(m.start(), m.end(), Kind.PRIVATE_KEY)
