"""What is the value of a secret in a text, and what only stands for one, for whoever looks for
credentials there (`toft.tenants.named`, `toft.tenants.credentials`).

A value is read where something says that it is one, and how surely that is said is `Told`: after
`password: ` any word is one, after `the password ` only what looks like one. What stands for a
value is none: a placeholder (`:pw`, `${PW}`, `{password}`, `<your password>`), a type (`password:
str`), a word that describes one (`required`). In `code` (a language where a bare word is a
variable) a name and a call are none either (`password=cfg.password`), as a password there stands
in quotes. After the name of a token, a key or a secret, words are none (`token: the unit of a
text`), as nobody is given a word for one; after a password's they are. What is in doubt is one."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum, StrEnum, auto

from toft.core.redact import is_secret_name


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


class Told(Enum):
    """What the text before a place says of what stands there."""

    ALL = auto()  # it is the value, whatever it is: `password: `
    QUOTED = auto()  # it is, if it is one word in quotes: `WITH PASSWORD 'x'`
    LITTLE = auto()  # it may be, so it has to look like one: `the password hunter2`


def words(text: str) -> frozenset[str]:
    """The words of a list, written as one text."""
    return frozenset(text.split())


MOST = 1024  # characters of one value
LEAST = 3  # nobody's credential is shorter

# what stands where a secret would, and is none: nothing, `:name`, `${NAME}`, `{name}`, `$NAME`,
# `%s`, `%(name)s`, `<your password>`, `***`, `...`, `?`, what covers one already
_PLACEHOLDER = re.compile(
    r"(?::[A-Za-z]\w*|\$?\{[^{}]*\}\}?|\$?\{\{[^{}]*\}\}|\$[A-Za-z_]\w*|\$\([^()]*\)|%s|%\(\w+\)s"
    r"|%\w+%|<[^<>]*>|&lt;[^<>\n]*&gt;|\*+|\.{2,}|…|\?|&\w+|-+|‹[^‹›]*›)?",
)
_TEMPLATED = re.compile(r"\$?\{\{[^{}\n]{0,200}\}\}")  # a placeholder with spaces in it
_SCHEME = re.compile(r"(?:bearer|basic|token|digest|negotiate|ntlm|apikey)\b[ \t]*", re.IGNORECASE)
# a name in code, or what is made of one: `cfg.password`, `os.environ[`, `getpass.getpass(`. A
# digit makes it a password somebody forgot the quotes of, unless it is a secret's name.
_REFERENCE = re.compile(r"[A-Za-z_]+(?:\.[A-Za-z_]+)*(?:[(\[].*)?", re.DOTALL)
_RUNS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")  # `get`, `HTTP`, `Token`
_JUMBLE = ((32, 4.0), (20, 3.4))  # from so many letters on, runs shorter than this are no words
_NOTHING = re.compile(r"!?[\d.]{1,4}|[+|]?|[(\[{].*", re.DOTALL)  # a short number, an expression
_CLOSING = ")]},:+|`.;*_"
# words, and nothing else: `the unit of a text`, `vault.secret`, `basic`
_WORDS = re.compile(
    r"[A-Za-z][a-z]{0,15}(?:(?:[ ,;:'’()]{1,3}|\.)[A-Za-z][a-z]{0,15}){0,40}[ .!?)`]{0,3}"
)
_QUOTED_NAME = re.compile(r"`[A-Za-z_.=()]{0,60}`")
# a type after a name, in a text about code too: `password: str`, `token: string | null = None`
_TYPE = re.compile(
    r"(?:optional\[)?(?:str|bytes|string|any|secretstr|none|null|undefined|true|false)\]?"
    r"(?:[ \t]*\|[ \t]*\w+)*(?=[ \t]*(?:[=,)}`]|\r?\n|\Z))",
    re.IGNORECASE,
)
# what says of a value what it is, or that there is one: a column's type, `required`
_DESCRIBED = words(
    "string str text bytes varchar varchar2 nvarchar nvarchar2 char nchar clob number int integer "
    "bool boolean uuid blob any object secretstr null none nil undefined unset empty true false "
    "yes no ja nein required optional mandatory hidden masked encrypted hashed redacted covered "
    "env vault keyring tbd todo n/a na"
)
_SIZE = re.compile(r"\([\d, ]*(?:char|byte)?\)\Z", re.IGNORECASE)
# a word with a digit in it that everybody knows
_KNOWN = re.compile(
    r"(?:sha|md|utf|base|hs|rs|es|ps|aes|rsa|argon|x?oauth|saml|http|ipv|pbkdf|pkcs|x|v|kb|part"
    r"|step|python|py|oracle|version|phase|chapter|q|fy)[-_]?\d[\d.v/-]*(?:[-_][a-z]{2,8})?"
    r"|\d[\d.,:/-]*[a-z]{0,8}",  # a date, a time, a size
    re.IGNORECASE,
)
_ODD = frozenset("!@#$%^&*+?~")  # marks that words don't have
# of a word that nothing but its look tells of, what makes it none: another setting (`Pass
# format='sql'`), a variable's name (`DB2_USER`, `AES-256`), an expression or a pattern
_OTHER = re.compile(
    r"[\w.-]{2,}=(?!=|\Z).*|[A-Z][A-Z0-9]*(?:[_-][A-Z0-9]+)+|.*(?:[|\\()\[\]{}]|://).*", re.DOTALL
)

_CONSTANT = re.compile(  # a variable's name that tells of a secret
    r"(?=.*(?:PASS|PWD|SECRET|TOKEN|AUTH|KEY))[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+"
)

_LITERAL = re.compile(
    rf"""[rbfuRBFU]{{0,2}}(?:\"\"\"(?P<a>[^"]{{0,{MOST}}})\"\"\"|'''(?P<b>[^']{{0,{MOST}}})'''"""
    rf"""|\\"(?P<c>(?:[^"\\\n]|\\(?!")){{0,{MOST}}})\\"|"(?P<d>[^"\n]{{0,{MOST}}})\""""
    rf"""|\\'(?P<f>(?:[^'\\\n]|\\(?!')){{0,{MOST}}})\\'"""
    rf"""|'(?P<e>[^'\n]{{0,{MOST}}})')"""
)
_TEXT_QUOTES = re.compile(
    rf"`(?P<a>[^`\n]{{0,{MOST}}})`|[“„](?P<b>[^”“\n]{{0,{MOST}}})[”“]|«(?P<c>[^»\n]{{0,{MOST}}})»"
)
# a value without quotes: a mark that ends one is in it when no space and no other name follows
_BARE = re.compile(
    r"""(?:[^\s,;&|"'<>`‹]|[,;&|](?!\s|\Z|[,;&|]|["']?[\w.-]{1,64}["']?[ \t]*[:=]))"""
    rf"{{1,{MOST}}}"
)
_BARE_IN_CODE = re.compile(rf"""[^\s,;&|"'<>`]{{1,{MOST}}}""")
_LINE_END = re.compile(r"[ \t]*(?:\||\r?\n|\Z)")
_PHRASE = re.compile(r"[^\W\d_]{1,30}(?:[ \t]+[^\W\d_]{1,30}){0,5}")
_TELLS = words(  # words of a sentence about a value, and of no passphrase
    "the a an of is in for to from with and or see ask not never only when which it be as at by "
    "der die das des den im ist von für mit und oder siehe nicht nie wie wird"
)
_COMMENT = re.compile(r"#|//|--|\A[ \t]*\*")
_LOOK_BACK = 300  # characters of a line


def value_at(
    text: str, at: int, kind: Kind, *, code: bool = False, told: Told = Told.ALL
) -> Credential | None:
    """The secret of `kind` that begins at `at`, or None when what stands there is none."""
    if (quoted := literal_at(text, at, code=code)) is not None:
        start, end = quoted
        if scheme := _SCHEME.match(text, start, end):
            start = scheme.end()
        said = text[start:end]
        if told is Told.QUOTED and (" " in said or kind is not Kind.PASSWORD or text[at] == "`"):
            told = Told.LITTLE
        if told is Told.LITTLE and not looks_secret(said):
            return None
        return None if says_nothing(said, kind) else Credential(start, end, kind)
    if told is Told.QUOTED or _TYPE.match(text, at) or _TEMPLATED.match(text, at):
        return None
    if (scheme := _SCHEME.match(text, at)) is not None and text[scheme.end() - 1] in " \t":
        return value_at(text, scheme.end(), kind, code=code, told=told)  # `Bearer x`
    variables = code and not in_comment(text, at)
    bare = (_BARE_IN_CODE if variables else _BARE).match(text, at)
    if bare is None:
        return None
    start, end = bare.start(), _trimmed(bare)
    if stands_for_one(text[start:end], code=variables):
        return None
    said = text[start:end]
    if placeholder(said) or (told is Told.LITTLE and not looks_secret(said)):
        return None
    if told is Told.ALL and kind is Kind.PASSWORD and text[at - 1 : at] in (" ", "\t"):
        end = _phrase_end(text, end)
    return None if says_nothing(text[start:end], kind) else Credential(start, end, kind)


def cell_value(text: str, start: int, end: int, kind: Kind) -> Credential | None:
    """The secret that a table's cell is, `text[start:end]`."""
    while start < end and text[start] in " \t*_`":
        start += 1
    while end > start and text[end - 1] in " \t\r*_`":
        end -= 1
    said = text[start:end]
    each = said.split()
    sentence = not _TELLS.isdisjoint(said.lower().split())
    if not placeholder(said) and any(map(looks_secret, each[:1] if sentence else each)):
        return Credential(start, end, kind)
    if kind is not Kind.PASSWORD or says_nothing(said, kind) or said.isdecimal():
        return None
    if is_secret_name(said.rstrip(".")):
        return None  # `| DB_PASSWORD | Password. |`
    if len(each) > 1 and (sentence or not _PHRASE.fullmatch(said)):
        return None  # about it
    return Credential(start, end, kind)


def literal_at(text: str, at: int, *, code: bool = False) -> tuple[int, int] | None:
    """What is between the quotes that open at `at`."""
    m = _LITERAL.match(text, at) or (None if code else _TEXT_QUOTES.match(text, at))
    return m.span(m.lastgroup) if m is not None and m.lastgroup else None


def literals_from(text: str, at: int, most: int = 6) -> Iterator[int]:
    """Where each quoted argument of a call opens, of the first `most`; `at` is after its `(`."""
    for _ in range(most):
        at = _past_blanks(text, at)
        if (m := _LITERAL.match(text, at)) is not None:
            yield at
        elif (m := _ARGUMENT.match(text, at)) is None:
            return
        at = _past_blanks(text, m.end())
        if text[at : at + 1] != ",":
            return
        at += 1


_ARGUMENT = re.compile(r"[\w.]{1,80}(?:=(?=[\"'])|)")


def _past_blanks(text: str, at: int) -> int:
    end = min(len(text), at + 200)
    while at < end and text[at].isspace():
        at += 1
    return at


def looks_secret(value: str) -> bool:
    """Whether `value`, wherever it stands, is no word: letters with a digit or an odd mark."""
    said = value.strip("`\"'(").rstrip(f"{_CLOSING}!?")
    if len(said) < 6 or " " in said or placeholder(said):
        return False
    if _KNOWN.fullmatch(said) or _OTHER.fullmatch(said):
        return False
    if _SIZE.sub("", value.strip()).lower() in _DESCRIBED:  # `varchar(30)`
        return False
    return any(map(str.isalpha, said)) and any(c.isdigit() or c in _ODD for c in said)


def placeholder(value: str) -> bool:
    """Whether `value` stands for any."""
    return _PLACEHOLDER.fullmatch(value) is not None


def stands_for_one(value: str, *, code: bool) -> bool:
    """Whether `value` is a placeholder, or in code no value itself: a name, a call, a type."""
    if placeholder(value):
        return True
    if not code:
        return False
    said = value.rstrip(_CLOSING)
    if _NOTHING.fullmatch(said) or (_REFERENCE.fullmatch(said) and not _jumbled(said)):
        return True
    return is_secret_name(said.rstrip("0123456789"))


def says_nothing(value: str, kind: Kind) -> bool:
    """Whether what stands after a secret's name is too short, or stands for a value; or, but
    for a password, is words or a name in code."""
    said = value.strip("`").rstrip(_CLOSING)
    if len(said) < LEAST or placeholder(said) or placeholder(value.strip("`")):
        return True
    if "(?:" in value or _CONSTANT.fullmatch(said):
        return True  # a pattern of one, or the variable that has it: `password = "DB_PASSWORD"`
    if _SIZE.sub("", value).lower() in _DESCRIBED or said.lower() in _DESCRIBED:
        return True
    if kind is Kind.PASSWORD:
        return False
    if " " in said:  # a sentence
        return not any(map(looks_secret, said.split()))
    if _jumbled(said):
        return False
    return bool(_WORDS.fullmatch(_QUOTED_NAME.sub("a", value)) or _REFERENCE.fullmatch(said))


def _jumbled(value: str) -> bool:
    """Whether letters are a random token's, though no digit is among them: one of 43 letters,
    digits and `_` has none about once in 1,500 times. The case of a name changes less often. What
    a name is called with (`f(a, b, c)`) is no part of it."""
    runs = _RUNS.findall(re.split(r"[(\[]", value, maxsplit=1)[0])
    letters = sum(map(len, runs))
    longest = next((most for least, most in _JUMBLE if letters >= least), 0)
    return letters < longest * len(runs)


def _trimmed(bare: re.Match[str]) -> int:
    """Where a value without quotes ends: what closes the brackets it stands in is not its."""
    said, end = bare[0], bare.end()
    for shut, open_ in ((")", "("), ("]", "["), ("}", "{")):
        while len(said) > 1 and said[-1] == shut and said.count(shut) > said.count(open_):
            said, end = said[:-1], end - 1
    return end


def _phrase_end(text: str, at: int) -> int:
    """Where the line ends for a value that begins after a space (`password: correct horse`): a
    passphrase has spaces too. At `at` when another thing follows it (`;`, a table's `|`)."""
    if text[at : at + 1] not in (" ", "\t"):
        return at
    most = min(len(text), at + MOST)
    end = _LINE_END.search(text, at, most)
    return end.start() if end else most


def in_comment(text: str, at: int) -> bool:
    """Whether a comment's mark is before `at` on its line, as far as one looks back."""
    return _COMMENT.search(text[_line(text, at) : at]) is not None


def said_in_code(text: str, at: int) -> bool:
    """Whether `at` is in quotes or in a comment, as its line up to there has it."""
    line = _line(text, at)
    if at - line >= _LOOK_BACK:
        return True  # so long a line is data
    return in_comment(text, at) or any(text.count(quote, line, at) % 2 for quote in "\"'`")


def opened_by(text: str, at: int, quote: str) -> bool:
    """Whether a `quote` before `at` on its line is open there; False where that is too far back
    to know."""
    line = _line(text, at)
    return at - line < _LOOK_BACK and text.count(quote, line, at) % 2 == 1


def _line(text: str, at: int) -> int:
    """Where the line of `at` begins, or where one stops looking back for it."""
    return max(text.rfind("\n", max(0, at - _LOOK_BACK), at) + 1, at - _LOOK_BACK, 0)
