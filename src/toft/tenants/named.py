"""A secret by its name: a word such as `password` or `token`, and its value, whatever stands
between the two.

People and programs write that in many ways: `password: x`, `**Password:** x`, a table's row or
column, `cfg["password"] = "x"`, `<password>x</password>`, `name: DB_PASSWORD` with `value: x`
on the next line, `WITH PASSWORD 'x'`, `the password is x`. So a name is looked for first, alone
or as a part of a longer one (`DB_PASSWORD_PROD`, `userPassword`), and what follows it says how
sure it is that a value comes (`values.Told`). With a `:` or a `=` it is one. With no more than a
space, a dash or `is`, it is one when it looks like one.

A name that goes on to say what it is about has none: `password_length`, `token_url`."""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator

from toft.core.redact import is_no_word, is_secret_name
from toft.tenants.values import (
    MOST,
    Credential,
    Kind,
    Told,
    cell_value,
    in_comment,
    literal_at,
    literals_from,
    opened_by,
    said_in_code,
    says_nothing,
    value_at,
    words,
)

NAME_MAX = 64  # characters of a name

# what each name holds, in lower case: a text is read for these, and a name is looked at around each
_STEM = re.compile(r"pass|pwd|pw|kennwort|secret|token|api key|key|credential|auth|sig|sas")
_IN_NAME = re.compile(r"[\w.-]*")
_PARTS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^\W\d_]+")
_PASSWORD = re.compile(
    r"(?:password|passwd|passwort|kennwort|passphrase|passcode|pwd)\Z|(?:pass|pw)\Z"
)
_OTHER_PASS = re.compile(
    r"(?:com|by|tres|sur|encom|over|under|im|bi|tran|low|high|multi|single|one|two)pass\Z|impasse"
)
_TOKEN = re.compile(r"(?:token|secret|apikey)\Z")
# parts after a secret's that say the name is of something about it
_ABOUT = words(
    "url uri file files filename path dir folder column col field fields type kind name names "
    "count counts length len size min max limit expiry expires expiration ttl lifetime age timeout "
    "reset "
    "prompt label hint title text policy policies rule rules manager provider store storage rate "
    "protected based free less through wide by for index regex pattern placeholder error errors "
    "strength generator class input form page view env var variable required changed at date id "
    "ids source endpoint service issuer usage scope scopes format encoding algorithm shape shapes "
    "help pattern patterns re words word"
)

# what closes the place a name stands in, and what may open that of its value
_SHUT = re.compile(r"(?:\\?[\"']|[`*_\]”“»])*")
_OPEN = r"[*_]{0,3}"
# `:`, `=`, `=>`, `:=`, `==`, `->`, their wide forms, after a type or a remark if there is one
_SET = re.compile(
    r"\??[ \t\xa0]{0,20}(?:\([^()\n]{0,60}\)[*_]{0,3}[ \t\xa0]{0,20})?"
    r"(?::=|=>|->|[=~!]=+|=|:|→|⇒|➜|＝|：)[ \t\xa0]{0,80}" + _OPEN + r"[ \t\xa0]{0,20}"
)
# `Password for the reader: x`
_SET_LATER = re.compile(
    r"(?:[ \t\xa0]+(?!is\b|was\b)[^\W\d_][\w'’-]{0,30}){1,6}[*_]{0,3}[ \t\xa0]?:"
    + _OPEN
    + r"[ \t\xa0]+"
    + _OPEN
)
_TYPED = re.compile(  # after a `:`
    r"[\w.]{1,60}(?:\[[^\]\n]{0,60}\])?(?:[ \t]*\|[ \t]*[\w.]{1,60}(?:\[[^\]\n]{0,60}\])?){0,4}"
    r"[ \t]*=[ \t]*(?=[rbfuRBFU]{0,2}[\"'])"
)
# `"name": "PASSWORD", "value": "x"`, on the next line too
_VALUE_OF_IT = re.compile(
    r"[ \t]*,?[ \t]*(?:\r?\n[ \t]*)?\\?[\"']?(?:value|val|wert|default)\\?[\"']?[ \t]*[:=][ \t]*",
    re.IGNORECASE,
)
# the next line, after what sets a value, and what opens a block there
_NEXT = re.compile(
    r"(?:[|>][+-]?[ \t]*)?\\?\r?\n(?:[ \t]*\r?\n){0,2}"
    r"(?:[ \t>|#*-]{0,20}(?:```|~~~)\w*[ \t]*\r?\n)?[ \t>|#*-]{0,80}"
)
_NEXT_WORD = re.compile(rf"(?P<value>[^\s\"'`]{{4,{MOST}}})[ \t]*(?=\r?\n|\Z)")
_OPENED = re.compile(r"\([ \t]*(?:\r?\n[ \t]*)?(?=[rbfuRBFU]{0,2}[\"'])")
_CALL = re.compile(r"[\w.]{1,80}\(")
_LINKED = re.compile(  # `the password is x`, `Password - x`, `password x`
    r"[ \t\xa0]+(?:(?:[-–—]|is|was|ist|war|lautet|of|von)[ \t\xa0]+)?" + _OPEN, re.IGNORECASE
)
_COMMA = re.compile(r"[ \t]*,[ \t]*(?=[rbfuRBFU]{0,2}\\?[\"'])")
_FLAG_VALUE = re.compile(r"[ \t]+(?=[^\s-])")
_FLAG_END = re.compile(r"[ \t]*(?:\\?\r?\n|\Z|[|;&]|[ \t]-)")
_ELEMENT = re.compile(
    rf"(?:[ \t][^<>\n]{{0,200}})?>\s{{0,80}}(?:<!\[CDATA\[)?(?P<value>[^<>]{{1,{MOST}}}?)\s{{0,80}}"
    r"(?:\]\]>\s{0,80})?</"
)
_ELEMENT_BEFORE = re.compile(r"<(?:[\w-]{1,40}:)?\Z")


def named_secrets(text: str, *, code: bool = False) -> Iterator[Credential]:
    """Each secret that stands after its name in `text`."""
    for start, end, kind, sure in _names(text):
        found = _after(text, start, end, kind, code, sure)
        if found is None and sure and kind is Kind.PASSWORD:
            yield from _column(text, start, end, kind, code)
        elif found is not None:
            yield found


def kind_of(name: str) -> Kind:
    """What a secret's name is the name of."""
    parts = _parts(name)
    if any(_PASSWORD.search(part) and not _OTHER_PASS.search(part) for part in parts):
        return Kind.PASSWORD
    if any("secret" in part or "credential" in part for part in parts):
        return Kind.SECRET
    return Kind.KEY if parts and parts[-1].endswith("key") else Kind.TOKEN


def _names(text: str) -> Iterator[tuple[int, int, Kind, bool]]:
    """Where each secret's name is, and of what kind it is. `sure`: it is a word for a secret
    wherever it stands, and not only before a `:` or a `=`."""
    done = 0
    low = text.lower()  # far faster than a pattern for either case
    if len(low) != len(text):  # a letter that is two in lower case moves all that follows
        low = "".join(char if len(char.lower()) != 1 else char.lower() for char in text)
    for m in _STEM.finditer(low):
        if m.start() < done:
            continue
        start = m.start()
        while start > done and m.start() - start <= NAME_MAX and _of_a_name(text[start - 1]):
            start -= 1
        rest = _IN_NAME.match(text, m.end())
        end = done = rest.end() if rest else m.end()
        if end - start > 2 * NAME_MAX:
            continue
        while text[start] in "_.-" and start < m.start():  # `--password`, `__Password__`
            start += 1
        while text[end - 1] in "_.-":
            end -= 1
        name = text[start:end]
        sure = _names_secret(name)
        if sure or (sure is None and is_secret_name(name)):
            yield start, end, kind_of(name), sure is True


def _of_a_name(char: str) -> bool:
    return char.isalnum() or char in "_.-"


@functools.lru_cache(maxsize=4096)
def _parts(name: str) -> tuple[str, ...]:
    return tuple(part.lower() for part in _PARTS.findall(name))


@functools.lru_cache(maxsize=4096)
def _names_secret(name: str) -> bool | None:
    """Whether `name` is a word for a secret wherever it stands; False when it goes on to say
    that it is of something else, None when it only may be one."""
    parts = _parts(name)
    for n in range(len(parts) - 1, -1, -1):
        part = parts[n]
        if part in _ABOUT:
            return False
        if _TOKEN.search(part) or (part == "key" and n and parts[n - 1] == "api"):
            return True
        if _PASSWORD.search(part) and not _OTHER_PASS.search(part):
            return True
    return None


def _after(
    text: str, start: int, end: int, kind: Kind, code: bool, sure: bool
) -> Credential | None:
    """The value of the secret whose name is `text[start:end]`."""
    shut = _SHUT.match(text, end)
    assert shut is not None  # it matches nothing too
    at = shut.end()
    if (setting := _SET.match(text, at)) is not None:
        one = _cell(text, start, setting.end(), kind, code) if sure else None  # `| password: | x |`
        return one or _set(text, start, setting.end(), shut[0], kind, code, sure)
    if not sure or text[start - 2 : start] == "</":
        return None
    if (one := _VALUE_OF_IT.match(text, at)) is not None:
        return value_at(text, one.end(), kind, code=code)
    if _ELEMENT_BEFORE.search(text, max(0, start - 42), start):
        one = _ELEMENT.match(text, end)
        return cell_value(text, *one.span("value"), kind) if one is not None else None
    if text[at : at + 1] == "(":
        return _argument(text, at + 1, kind)
    if (comma := _COMMA.match(text, at)) is not None and shut[0].strip("\\") in ('"', "'"):
        return value_at(text, comma.end(), kind, code=code, told=Told.LITTLE)
    if (one := _cell(text, start, at, kind, code)) is not None:
        return one
    if text[start - 1 : start] == "-" and (flag := _FLAG_VALUE.match(text, end)) is not None:
        return _flag(text, flag.end(), kind)
    if (later := _SET_LATER.match(text, at)) is not None:
        told = Told.LITTLE
        return _in_text(text, start, later.end(), shut[0], kind, code, told)
    if (linked := _LINKED.match(text, at)) is not None:
        opens = text[linked.end() : linked.end() + 2].lstrip("\\")[:1]
        told = Told.QUOTED if opens in ("'", '"') else Told.LITTLE
        return _in_text(text, start, linked.end(), shut[0], kind, code, told)
    return None


def _set(
    text: str, start: int, at: int, shut: str, kind: Kind, code: bool, sure: bool
) -> Credential | None:
    """The value after a `:` or a `=` that ends at `at`."""
    if (typed := _TYPED.match(text, at)) is not None:  # `password: str | None = "x"`
        return value_at(text, typed.end(), kind, code=code)
    if (opened := _OPENED.match(text, at)) is not None:
        return value_at(text, opened.end(), kind, code=code)
    if _closes(text, start, at, shut):
        return None
    if code and text.startswith(("#", "//"), at):  # `if not cfg.password:  # it has none`
        return None
    if sure and (call := _CALL.match(text, at)) is not None:  # `os.getenv("X", "x")`
        found = _argument(text, call.end(), kind) or value_at(text, at, kind, code=code)
        return found or _or_else(text, at, kind, code)
    if (after := _NEXT.match(text, at)) is not None:
        return _on_the_next_line(text, after.end(), kind, code)
    if (scheme := _SCHEME_ENDS.match(text, at)) is not None:
        after = _on_the_next_line(text, scheme.end(), kind, code)
        return Credential(at, after.end, kind) if after is not None else None
    return value_at(text, at, kind, code=code) or _or_else(text, at, kind, code)


def _or_else(text: str, at: int, kind: Kind, code: bool) -> Credential | None:
    """In code, the value for when there is no other: `env.PASSWORD || "x"`."""
    other = _ELSE.match(text, at) if code else None
    return value_at(text, other.end(), kind, code=code) if other is not None else None


_ELSE = re.compile(
    r"[\w.\[\]()'\"?-]{1,120}[ \t]*(?:\bor\b|\|\||\?\?)[ \t]*(?=[rbfuRBFU]{0,2}[\"'])"
)


_SCHEME_ENDS = re.compile(r"(?:bearer|basic|token)[ \t]*" + _NEXT.pattern, re.IGNORECASE)


def _on_the_next_line(text: str, at: int, kind: Kind, code: bool) -> Credential | None:
    """A value alone on its line, when it looks like one: it may be the next setting."""
    if literal_at(text, at, code=code) is not None:
        return value_at(text, at, kind, code=code, told=Told.LITTLE)
    word = _NEXT_WORD.match(text, at)
    if word is None or not is_no_word(word["value"]) or _setting(word["value"]):
        return None
    return value_at(text, at, kind, code=code, told=Told.LITTLE)


def _setting(line: str) -> bool:
    name, mark, _ = line.partition("=")
    return bool(mark) and is_secret_name(name)


def _in_text(
    text: str, start: int, at: int, shut: str, kind: Kind, code: bool, told: Told
) -> Credential | None:
    if code and told is not Told.QUOTED and not said_in_code(text, start):
        return None  # `PASSWORD 'x'` is SQL, and code in no other language
    if _closes(text, start, at, shut):
        return None
    return value_at(text, at, kind, code=False, told=told)


def _closes(text: str, start: int, at: int, shut: str) -> bool:
    """Whether the quote at `at` closes the text that the name stands in: `ask("Password: ")`."""
    quote = text[at : at + 1]
    return quote in ("'", '"') and quote not in shut and opened_by(text, start, quote)


def _argument(text: str, at: int, kind: Kind) -> Credential | None:
    """The first argument of a call that looks like a secret; `at` is after its `(`."""
    for one in literals_from(text, at):
        found = value_at(text, one, kind, code=True, told=Told.LITTLE)
        if found is not None:
            return found
    return None


def _flag(text: str, at: int, kind: Kind) -> Credential | None:
    """What a command gets with `--password`: any word that ends the command or that another
    flag follows, or one that looks like a secret."""
    found = value_at(text, at, kind, told=Told.LITTLE)
    if found is not None or kind is not Kind.PASSWORD:
        return found
    word = _FLAG_WORD.match(text, at)
    if word is None or not _FLAG_END.match(text, word.end()) or word[0].isupper():
        return None
    return value_at(text, at, kind, told=Told.QUOTED) or _word(word, kind)


_FLAG_WORD = re.compile(rf"[^\s\"'`<>|;&]{{3,{MOST}}}")


def _word(word: re.Match[str], kind: Kind) -> Credential | None:
    return None if says_nothing(word[0], kind) else Credential(*word.span(), kind)


# -- tables --------------------------------------------------------------------------------------

_ROW_MAX = 2000  # characters of a row that are looked at
_ROWS = 100_000
_RULE = re.compile(r"[ \t]*\|?[ \t]*:?-{1,}:?[ \t]*(?:\|[ \t]*:?-{1,}:?[ \t]*)*\|?[ \t]*\Z")
_CELL_BEFORE = re.compile(  # words before the name may say whose it is: `| DB password | x |`
    r"(?:\A|\|)[ \t]*[*_`]{0,4}(?P<whose>(?:[\w-]{1,20}[ \t]){0,3})\Z"
)
_PLAIN_CELL = re.compile(r"[ \t]*[\"']?[^\W\d][\w .-]{0,40}[\"']?[ \t]*\Z")


def _cell(text: str, start: int, at: int, kind: Kind, code: bool) -> Credential | None:
    """The value in the cell beside the name's, in a row that is not a table's head."""
    line = max(text.rfind("\n", max(0, start - _ROW_MAX), start) + 1, start - _ROW_MAX, 0)
    bar = _BAR.match(text, at)
    before = _CELL_BEFORE.search(text[line:start]) if bar is not None else None
    if bar is None or before is None:
        return None
    if code and not in_comment(text, start) and text[line : line + 1] != "|":
        return None
    end = _end_of_line(text, bar.end())
    if _RULE.match(text[end + 1 : _end_of_line(text, end + 1)].rstrip("\r")):
        return None  # the head: its column has the values
    shut = text.find("|", bar.end(), end)
    one = cell_value(text, bar.end(), end if shut < 0 else shut, kind)
    if one is not None and before["whose"] and not is_no_word(text[one.start : one.end]):
        return None  # `| Forgot password | Settings |`
    return one


_BAR = re.compile(r"[ \t]*\|")


def _column(text: str, start: int, end: int, kind: Kind, code: bool) -> Iterator[Credential]:
    """The values under a name in the head of a table, or of a CSV file."""
    line = text.rfind("\n", max(0, start - _ROW_MAX), start) + 1
    if line == 0 and start > _ROW_MAX:
        return
    after = _end_of_line(text, end)
    head = text[line:after].rstrip("\r")
    if "|" in head:
        mark, rows = "|", _end_of_line(text, after + 1) + 1
        if not _RULE.match(text[after + 1 : rows - 1].rstrip("\r")):
            return
    else:
        mark, rows = next((mark for mark in ",;\t" if mark in head), ""), after + 1
        begins = line == 0 or text[line - 2 : line - 1] in ("\n", "\r", "")
        if code or not mark or not begins or not all(map(_PLAIN_CELL.match, head.split(mark))):
            return
    nth = text.count(mark, line, start)
    for _ in range(_ROWS):
        stop = _end_of_line(text, rows)
        row = text[rows:stop].rstrip("\r")
        if mark not in row or _RULE.match(row) or stop - rows >= _ROW_MAX:
            return
        at = rows + sum(len(cell) + 1 for cell in row.split(mark, nth)[:nth])
        shut = text.find(mark, at, stop)
        shut = stop if shut < 0 else shut
        if mark == "|":
            one = cell_value(text, at, shut, kind)
        else:
            if row.count(mark) != head.count(mark):
                return
            one = _csv_value(text, at, shut, kind)
        if one is not None:
            yield one
        rows = stop + 1


def _csv_value(text: str, start: int, end: int, kind: Kind) -> Credential | None:
    said = text[start:end].strip().strip("\"'")
    if not is_no_word(said):
        return None
    start = text.index(said, start)
    return Credential(start, start + len(said), kind)


def _end_of_line(text: str, at: int) -> int:
    """Where the line ends, or as much of it as is looked at."""
    most = min(len(text), at + _ROW_MAX)
    end = text.find("\n", at, most)
    return most if end < 0 else end
