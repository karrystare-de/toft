"""Text with every secret taken out: what run history, a run's log and an error may keep
(AGENTS.md: no credentials, connection strings or bound values in results, messages, run
history or logs).

`Scrubber(secrets).scrub(text)` (or `redact(text, secrets)`) replaces, in one pass:

- **Values the call was given** (`secrets`: its secret fields' and bind values, and what a
  handler marked secret), as typed and in their URL forms (`%40`, `+`) and decoded forms. A
  value of `REDACT_MIN` characters or more goes wherever it is; a shorter one (an id bound as
  `7`) only as a whole token, so `7` in `777` stays. Each line of a secret
  that has several is one too, and so is each password in one that is a JSON object (`parts`). The
  piece of a value goes too that a text shows beside what it left out (`Qz7Kp2mV9xRb...`), as
  pytest's one line for a failure does.
- **The value after a secret's name** (`is_secret_name`): `password=x`, `DB_PASSWORD: x`,
  `"client_secret": "x"`, `**Password:** x`, `?sig=x`, `Authorization: Bearer x`, and a bearer
  or basic credential anywhere; to the end of the line when its quote is never closed
  (`password='x`). Also the cell beside it in a row of a table, when it looks made up
  (`| password | hunter2 |`; `_is_set`), and a random `?code=` in an address, which opens what it
  leads to.
- **The password that SQL sets** (`_sql_passwords`), quoted or not, wherever the statement stands (a
  comment, a string, a log's line): `ALTER USER a IDENTIFIED BY x`, `ALTER ROLE a PASSWORD 'x'`, the
  login of a database link. The rest of the statement stays.
- **Tokens known by their shape** (`TOKENS`), wherever they stand: GitHub's (`ghp_...`), Slack's
  (`xoxb-...`), an AWS access key id (`AKIA...`), a JWT (`eyJ....`), an API key in the `sk-...`
  shape, those of GitLab, npm, PyPI, Stripe, Google, Databricks and SendGrid, and the secret of
  a client of Azure (`...8Q~...`).
- **A private key**, its whole `-----BEGIN ... PRIVATE KEY-----` block, or age's one line
  (`AGE-SECRET-KEY-...`).
- **Connection strings, whole**, as `<connection string>`: a URL with user info (split at the
  last `@` before the host, so a password holding `@`, `/` or `:` goes too, and so does a
  token given as the user), Oracle's `user/password@host`, and a key=value connection string
  naming two or more of its keys (`host=... user=... dbname=...`, `Server=...;Uid=...;`).

Every pattern replaces at most `MAX_SPAN` characters, so text cut anywhere loses no more than
`Scrubber.reach` characters around the cut to a secret it could not recognise there.

What it can't tell stays, unless the call was given it: a password that nothing beside it says
is one, also under a `password` in a table's head, which may stand in a part of the text long
gone; a cell in a table's row that may as well be a word, a kind of token or code; a word behind
`identified by` or `password` with no statement of SQL before it; and a token known by its shape
once a text shows only a piece of it.

`StreamScrubber(secrets)` scrubs text that comes in pieces (a job's log, read from its process
as it is written): it gives text back only where no secret can still run across the cut, and
keeps `reach` characters before it to see the next piece in context.

`BytesScrubber(secrets, pages)` takes the values alone out of bytes that nobody has read as text
yet, in whatever page they were written (what a program prints: `toft.core.programs.Printed`)."""

from __future__ import annotations

import codecs
import contextlib
import functools
import itertools
import json
import locale
import re
import sys
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from enum import Enum, auto
from typing import NamedTuple
from urllib.parse import quote, quote_plus, unquote, unquote_plus

REDACTED = "<redacted>"
CONNECTION_STRING = "<connection string>"
# A value shorter than this is redacted only as a whole token: inside longer text it is in
# every line (an id bound as 7 is in 777).
REDACT_MIN = 4
PART_MIN = 8  # a line of a secret that is shorter is any text's (`parts`)
PARTS_MAX = 65_536  # a longer text is a bound value, and no secret with parts
# Bytes that the looks of all values in other pages than UTF-8 may take: some 40 for each with a
# letter beyond ASCII. The shortest come first: a secret is short, a document that was bound is not.
ELSEWHERE_MAX = 200_000_000
MAX_SPAN = 8192  # the most text one pattern takes: what a cut must keep away from

# A secret's name, in any case: these words with anything before them (PGPASSWORD,
# client_secret, x-api-key), and the short ones alone or after a separator (pwd, db_pwd,
# x-auth; never bypass) or a system's name (dbpass). A password's may say which one it is too
# (password1, DB_PASSWORD_PROD, PASSWORD_OLD). `secret` counts wherever it is. Each word is
# looked for by itself, so a long name takes no longer than its length.
_NAME = re.compile(r"[\w.-]+")
_SECRET_NAME = re.compile(
    r"secret|(?:token|signature|credentials?|(?:api|access|account|private|sas)[_-]?key)\Z"
    r"|pass(?:word|wd|phrase)(?:[_.-]?(?:\d{1,4}|old|new|prod|production|dev|test|uat|qa|int"
    r"|stage|staging|live|prev|previous|current|default|backup)){0,3}\Z"
    r"|(?<![^_.-])(?:pwd|pass|sig|sas|auth|authorization)\Z"
    r"|(?:db|user|admin|root|ftp|smtp|mail|ldap)pass\Z",
    re.IGNORECASE,
)
# What every such name holds: a text without them needs no look at its names.
_IN_NAMES = (
    "secret",
    "pass",
    "token",
    "signature",
    "credential",
    "key",
    "pwd",
    "sig",
    "sas",
    "auth",
)

# A URL with user info, from its scheme: up to the last @ before ? or # is the user's. Each
# pattern `_around` looks for has the pattern of its own first character beside it.
_URL_START = re.compile(r"(?<![\w+.-])[A-Za-z]")
_URL = re.compile(
    _URL_START.pattern + r"""[A-Za-z0-9+.-]{0,31}://[^\s"'<>?#]{0,2048}@[^\s"'<>]{0,2048}"""
)
# Oracle's user/password@host[:port][/service], the password up to the last @.
_ORACLE_START = re.compile(r"(?<![\w$#./@:-])[A-Za-z]")
_ORACLE = re.compile(
    _ORACLE_START.pattern + r"[\w$#.]{0,127}/"
    r"""[^\s"'<>]{1,1024}@[A-Za-z0-9][\w.-]{0,253}(?::\d{1,5})?(?:/[\w.$-]{1,128})?"""
)
# A name and its separator: the name is a secret's (`is_secret_name`) or the value is kept.
_NAME_MAX = 64
# What stands between a name and its value: also in Markdown, as `**password:** x` and
# `**password**: x`. A name in backticks has a value in backticks too: text that describes a param
# (`password`: what the user types) sets none.
SEPARATOR = (
    r"""(?:(?:\\{0,8}["'])?(?:\*\*)?[ \t]*[:=](?:\*\*|__)?[ \t]*"""
    r"""|`(?:\*\*)?[ \t]*[:=][ \t]*(?=`[^`\n]{1,1024}`))"""
)
_NAME_SEP = re.compile(rf"(?<![\w.-])(?P<name>[\w.-]{{1,{_NAME_MAX}}}){SEPARATOR}")
# What stands between a name and its value in a row of a table, `| password | x |`, also in bold, in
# backticks or with a colon of its own.
BAR = (
    r"(?:[*`]{0,4}(?P<colon>[ \t]{0,8}:)?[*_`]{0,4})(?P<bar>[ \t]{0,1000}\|[ \t]{0,1000})[*_`]{0,4}"
)
_ROW = re.compile(  # `\|` is a bar in a cell
    rf"(?P<name>[\w.-]{{1,{_NAME_MAX}}}){BAR}"
    r"(?P<value>(?:[^\s|]|(?<=\\)\|){1,4000}?)(?=[*_`]{0,4}(?:\s|(?<!\\)\||\Z))"
)
# Words before the name may say whose it is: `| DB password | x |`.
_CELL_BEGINS = re.compile(
    r"(?:^|\|)[ \t]{0,40}[*_`]{0,4}(?P<whose>(?:[\w-]{1,20}[ \t]){0,3})\Z", re.MULTILINE
)
_REST_OF_CELL = re.compile(r"[^|\n]{0,4000}")
_PASSWORD = re.compile(r"pass(?:word|wd|phrase)|pwd|.pass\Z", re.IGNORECASE)
# The code in an address that opens something: what a login hands back (`/back?code=...`), the
# key of an Azure function. `?code=404` and `?code=NOT_FOUND` open nothing (`_opens`).
_CODE = re.compile(r"(?:[?&#]|&amp;|\\u0026)code=(?P<code>[\w.~%/+=!*$-]{20,8000})", re.IGNORECASE)
_SCHEMES = r"bearer|basic|token|digest|negotiate|ntlm"
_VALUE = re.compile(
    rf"(?P<scheme>(?:{_SCHEMES})[ \t]+)?"
    r"""(?P<letter>(?:[nebuf]|r?b|b?r|u&)(?=["']))?"""  # `N'x'`, `b'x'`
    r"""(?P<value>(?P<quote>\\{0,8}["'])|(?<=[ \t*_])`[^`\n]{0,1024}`"""  # `in_quotes` has the rest
    r"""|(?:<redacted>|[^\s,;&"'<>]){1,1024})""",
    re.IGNORECASE,
)
_QUOTED_MAX = 4096  # characters of a value in quotes
# what opens it, behind a `\` in a text in a text: three quotes in Python, two in a string of SQL
_OPENS_VALUE = re.compile(
    r"(?P<one>\\{0,8}[\"'])"
    r"(?:(?P<three>(?P=one){2}(?!(?P=one)))|(?P<two>(?P=one)"
    r"(?=<redacted>|[^\s\"'\\;,)\]}&|+.:<>/?])))?"
)
# behind a quote that is never closed: nothing, or what goes on after a string that it ended
_OPENS_NONE = re.compile(r"\s|\Z|\\{0,8}[\"']{1,3}\s{0,40}(?:[,);\]}:]|\Z)")
_AUTH = re.compile(r"(?:[\w.-]*[_.-])?auth(?:orization)?", re.IGNORECASE)


class Token(NamedTuple):
    """How a token known by its shape alone is made: one of `marks`, then `rest`, a pattern, which
    is long enough that a word with the mark is no token. `before`: what stands ahead of the mark,
    in a token that has its own in the middle."""

    marks: tuple[str, ...]
    rest: str
    before: str = ""


TOKENS: Mapping[str, Token] = {
    "GitHub": Token(("ghp_", "gho_", "ghu_", "ghs_", "ghr_"), r"[A-Za-z0-9]{30,255}"),
    "GitHub, fine-grained": Token(("github_pat_",), r"[A-Za-z0-9_]{40,255}"),
    "Slack": Token(("xoxa-", "xoxb-", "xoxp-", "xoxs-"), r"[A-Za-z0-9-]{10,255}"),
    "AWS, an access key id": Token(("AKIA",), r"[0-9A-Z]{16}"),
    "a JWT": Token(("eyJ",), r"[A-Za-z0-9_-]{5,2048}(?:\.[A-Za-z0-9_-]{5,2048}){2}"),
    "an API key": Token(("sk-",), r"[A-Za-z0-9_-]{20,255}"),
    "GitLab": Token(("glpat-",), r"[A-Za-z0-9_-]{20,255}(?:\.[A-Za-z0-9_-]{2,40}){0,2}"),
    "npm": Token(("npm_",), r"[A-Za-z0-9]{36}"),
    "PyPI": Token(("pypi-",), r"[A-Za-z0-9_-]{50,1024}"),
    "Stripe": Token(("sk_live_", "sk_test_", "rk_live_", "rk_test_"), r"[A-Za-z0-9]{16,255}"),
    "Google": Token(("AIza",), r"[A-Za-z0-9_-]{35}"),
    "Databricks": Token(("dapi",), r"[0-9a-f]{32}(?:-\d{1,2})?"),
    "Slack, a hook": Token(
        ("hooks.slack.com/services/",),
        r"[A-Z0-9]{8,14}/[A-Z0-9]{8,14}/[A-Za-z0-9]{16,40}",
    ),
    "Hugging Face": Token(("hf_",), r"[A-Za-z0-9]{30,64}"),
    "SendGrid": Token(("SG.",), r"[A-Za-z0-9_-]{16,32}\.[A-Za-z0-9_-]{32,64}"),
    "age, a private key": Token(
        ("AGE-SECRET-KEY-",), r"(?:[A-Z0-9]{1,16}-)?1[02-9AC-HJ-NP-Z]{40,1024}"
    ),
    "Azure, a client's secret": Token(
        ("Q~",), r"[A-Za-z0-9_~.-]{31,34}", before=r"[A-Za-z0-9_~.-]{3}\d"
    ),
}
_TOKENS = tuple(
    (mark, re.compile(rf"(?<![\w-]){token.before}{re.escape(mark)}{token.rest}(?![\w-])"))
    for token in TOKENS.values()
    for mark in token.marks
)
_IN_BEARERS = ("bearer", "basic")
_BEARER = re.compile(
    r"\b(?P<scheme>(?:bearer|basic)[ \t]+)(?P<token>[A-Za-z0-9._~+/=-]{8,1024})", re.I
)
# A private key's block, to its end; to the end of its base64 when that was cut off.
_PRIVATE_KEY = re.compile(
    r"-----BEGIN (?:[A-Z0-9]{1,16} ){0,4}PRIVATE KEY(?: BLOCK)?-----"
    r"(?:(?:[^-]|-(?!----)){0,8000}+-----END [A-Z0-9 ]{0,40}-----|[A-Za-z0-9+/=\s\\]{0,8000})"
)
_KEY_ENDS = re.compile(r"-----END [A-Z0-9 ]{0,40}-----")

# A password that SQL sets (`_sql_passwords`): after `IDENTIFIED BY`, and after `PASSWORD`. A word
# begins here, also behind a line end as Python's repr and JSON write one (`\nIDENTIFIED BY`).
_SQL_WORD = r"(?:(?<![\w.$#])|(?<=\\[nrt]))"
# What stands between two words: blanks, a line end written so, a comment.
_BLANK = r"(?:\s|\\{1,8}+[nrt]|/\*(?:[^*]|\*(?!/)){0,400}+\*/|--[^\n]{0,400}+\n)"
_BLANKS, _ANY_BLANKS = rf"{_BLANK}{{1,400}}+", rf"{_BLANK}{{0,400}}+"
_IDENTIFIED = re.compile(
    rf"identified(?:{_BLANKS}with{_BLANKS}\S{{1,64}})?{_BLANKS}by(?!\w)(?P<blanks>{_ANY_BLANKS})"
    rf"(?:(?:values|password){_ANY_BLANKS}(?=[\"'\\]))?",
    re.IGNORECASE,
)
_REPLACES = re.compile(rf"[\\\"']{{0,9}}{_BLANKS}replace(?!\w){_BLANKS}", re.IGNORECASE)
# `PASSWORD 'x'`, `PASSWORD = N'x'`, and MySQL's `PASSWORD FOR u = 'x'` and `PASSWORD('x')`
_SETS_ONE = re.compile(
    rf"{_SQL_WORD}password(?!\w)(?P<blanks>{_ANY_BLANKS})"
    rf"(?P<more>(?:for{_BLANKS}\S{{1,200}}?{_ANY_BLANKS}(?==))?(?:={_ANY_BLANKS})?"
    rf"(?:(?:old_)?password{_ANY_BLANKS}(?=\())?(?:\({_ANY_BLANKS})?)",
    re.IGNORECASE,
)
# The statements that do so. `connect to` and `grant` are English too, unless in capitals or before
# a privilege.
_SETS_LOGIN = re.compile(
    rf"{_SQL_WORD}(?:(?:create|alter)(?:{_BLANKS}(?:or{_BLANKS}replace|temporary|persistent|public"
    rf"|shared|pluggable)){{0,3}}{_BLANKS}"
    rf"(?:user|role|group|login|secret|server|database|subscription|system)"
    rf"|set{_BLANKS}role"
    rf"|grant{_BLANKS}(?:connect|resource|dba|create|all|select|insert|update|delete|usage)"
    rf"|administer{_BLANKS}key|(?-i:CONNECT{_BLANKS}TO))(?!\w)"
    # MySQL's own
    rf"|{_SQL_WORD}set{_BLANKS}(?=password(?:{_BLANKS}for(?!\w)|\s{{0,9}}=\s{{0,9}}\w{{8,12}}\())",
    re.IGNORECASE,
)
_IN_STATEMENTS = ("create", "alter", "set", "grant", "administer", "connect")  # their first words
_STATEMENT_MAX = 1000  # characters from its beginning to the word, and from the word to the value
_CONNECTS_TO = re.compile(rf"connect{_BLANKS}to{_BLANKS}\S{{1,130}}{_BLANKS}\Z", re.IGNORECASE)
_BEFORE_PASSWORD = re.compile(rf"(?:with|login|(?:un)?encrypted){_BLANKS}\Z", re.IGNORECASE)
_IN_QUOTES = re.compile(r"'[^']*'|\"[^\"]*\"")
# What opens the value: a quote with its letter before it (`N'`, `E'`), behind a `\` in a text that
# was written as code, and two of them in a string of SQL (`'ALTER ROLE a PASSWORD ''x'''`).
_QUOTE = re.compile(
    r"(?P<letter>u&|[ne])?(?P<quote>(?P<one>\\{0,8}[\"'])(?:(?P=one)(?=[^\s\"'\\;,)]))?)",
    re.IGNORECASE,
)
_DOLLARS = re.compile(r"\$(?:[A-Za-z_]\w{0,62})?\$")
_SET_MAX = 1024  # characters of such a value
_REST_OF_LINE = re.compile(rf"\s{{0,200}}[^\n]{{0,{_SET_MAX}}}")  # the next one's, when blank
_NO_QUOTES = re.compile(  # and no comment, which is where the blanks before it were cut
    rf"(?!/\*|--)[^\s;\"'`<|+,=()](?:[^\s;\"'`<]|[\"'`](?=\w)|<(?!/|br\b)){{0,{_SET_MAX}}}"
)
# The quote ended a string and opened none: it is put together with another, or a list goes on.
_JOINED_TO = re.compile(r"[\"']{0,3}\s{0,40}(?:\|\||[+&.%]\s)|[\"']{1,3}\s{0,40}[+&.]")
_STRING_ENDED = re.compile(r"[ \t]{0,40}(?:[,);\]}:]|\r?\n|\Z)")
# What stands for a password there: `:pw`, `&pw`, `?`, `{pw}`, `<your password>`, `***`.
_STANDS_IN_SQL = re.compile(
    r"(?:[:&]\w+|&&\w+|[$@](?:[A-Za-z_]+|\d+)|\?|\$?\{{1,2}[^{}\n]{0,200}\}{1,2}|%s|%\(\w+\)s"
    r"|<[^<>\n]{0,200}>|‹[^‹›\n]{0,200}›|\[[^\[\]\n]{0,200}\]|[*.%…-]+)\.?(?=[\s;,)\]}\"'`]|\Z)"
)
_NO_PASSWORD = re.compile(  # Oracle's and MySQL's words there, and those of a sentence
    r"external\s+store|random\s+password"
    r"|(?-i:(?:an?|the|its|their|his|her|our|your)\s+[a-z])",
    re.IGNORECASE,
)

# A key=value connection string: libpq's (spaces between pairs) or ODBC's (semicolons).
_CONN_KEYS = frozenset(
    {
        "host",
        "hostaddr",
        "port",
        "user",
        "username",
        "dbname",
        "database",
        "password",
        "server",
        "uid",
        "pwd",
        "driver",
        "dsn",
        "data source",
        "initial catalog",
        "user id",
        "sslmode",
        "service_name",
        "sid",
    }
)
_KEY = r"data[ \t]+source|initial[ \t]+catalog|user[ \t]+id|[A-Za-z][\w.-]{0,63}"
_PAIR_VALUE = r"""(?:'[^'\n]{0,1024}'|"[^"\n]{0,1024}"|\{[^}\n]{0,1024}\}|[^\s;'"]{0,1024})"""
_PAIR = rf"(?:{_KEY})[ \t]*=[ \t]*{_PAIR_VALUE}"
_PAIRS = re.compile(
    rf"(?<![\w.-]){_PAIR}(?:(?:[ \t]*;[ \t]*|[ \t]+){_PAIR}){{1,31}}(?:[ \t]*;)?", re.IGNORECASE
)
_ONE_PAIR = re.compile(rf"(?P<key>{_KEY})[ \t]*=[ \t]*(?P<value>{_PAIR_VALUE})", re.IGNORECASE)
# one of its keys: a line without two of them holds no such string
_ONE_KEY = re.compile(
    rf"(?<![\w.-])(?:{'|'.join(sorted(key.replace(' ', r'[ \t]+') for key in _CONN_KEYS))})[ \t]*="
)

# What `holds_unmistakable_credential` asks of what the patterns above find. A password in a
# URL's login: after the first `:` of its host part, unless that is a port or a placeholder.
_URL_PASSWORD = re.compile(r"://[^/:@\[]*:(?!\d{0,5}/|\$?\{)[^@]+@")
_PASSWORD_KEY = re.compile(r"pass(?:word|wd)\Z|(?<![^_.-])pwd\Z", re.IGNORECASE)
# where a password would be, none: nothing, `:name`, `${NAME}`, `<redacted>`, `***`
_PLACEHOLDER = re.compile(r"(?::[A-Za-z]\w*|\$\{[^{}]*\}|<[^<>]*>|\*+)?")
# A word as people write one, a number after it or alone: `Subscription2026`, `plan`, `B`.
_WORDS = re.compile(r"[a-z]{0,19}(?:[A-Z][a-z]{1,19})*\d{0,14}|[A-Z]{1,19}\d{0,14}")
_BETWEEN_WORDS = re.compile(r"[-._~+/=]")
_RANDOM_MIN = 10  # so many characters of a token in no word make it a real one
# the same, for a text of any kind (`_is_jumble`): what joins its words, and those in a longer one
_JOINED = re.compile(r"[-._~+/=:,]")
_IN_WORDS = re.compile(r"[A-Z]?[a-z]{3,12}(?![a-z])")
_DIGITS = re.compile(r"\d+")
# an address, a path, a mail's address, a piece of code (`os.environ["X"]`) and a pattern (`[a-z]+`)
_NO_JUMBLE = re.compile(
    r"[A-Za-z][\w+.-]*://.*|[A-Za-z]:[\\/].*|[\w.+-]+@[\w-]+\.[\w.-]+"
    r"|[A-Za-z_]\w*(?:\.\w+)*[(\[].*[)\]]|.*(?:\\[dwsDWSbB]|\(\?|\[\^?\w-\w|[\])]\{\d).*",
    re.DOTALL,
)

# what stands where a secret would, and is none: nothing, `:name`, `${NAME}`, `{name}`, `$NAME`,
# `%s`, `%(name)s`, `<your password>`, `***`, `...`, `?`, what covers one already
_STANDS_FOR_ONE = re.compile(
    r"(?::[A-Za-z]\w*|\$?\{[^{}]*\}\}?|\$?\{\{[^{}]*\}\}|\$[A-Za-z_]\w*|\$\([^()]*\)|%s|%\(\w+\)s"
    r"|%\w+%|<[^<>]*>|&lt;[^<>\n]*&gt;|\*+|\.{2,}|…|\?|&\w+|-+|‹[^‹›]*›)?",
)
# what may stand behind a value, and is none of it
CLOSING = ")]},:+|`.;*_"
# what says of a value what it is, or that there is one: a column's type, `required`
_DESCRIBED = frozenset(
    word
    for line in (
        "string str text bytes varchar varchar2 nvarchar nvarchar2 char nchar clob number int",
        "integer bool boolean uuid blob any object secretstr null none nil undefined unset empty",
        "true false yes no ja nein required optional mandatory hidden masked encrypted hashed",
        "redacted covered env vault keyring tbd todo n/a na",
    )
    for word in line.split()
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

# a value that all its forms are, as most values (`forms`), and one that Python and JSON write as is
_ONE_FORM = re.compile(r"[A-Za-z0-9_.~-]+")
_SAME_IN_CODE = re.compile(r"[ !#-&(-\[\]-~]+")
_WORD = re.compile(r"\w+")
# Letters alone, of a value or of what is left of one: a `?` and a mark were letters, and so may
# any byte beyond ASCII be.
_LETTERS = re.compile(r"(?:[^\W\d_]|[?\ufffd\x80-\xff])+")
# Pages that programs write in the West, whatever the computer's own: Windows' and its consoles'.
WESTERN = ("cp1252", "cp437", "cp850")
UTF_8 = ("utf-8", "cp65001")
_TWO_IN_UTF_16 = re.compile(r"[\U00010000-\U0010ffff]")
# What a text has where it leaves out the middle or the end of something long: `...`, `…`, and what
# Python's own unittest writes there. Each holds one of these.
_MARKS = ("...", "…", " chars]")
# A quote or a bracket beside it is of the text: `'abc'...`, `abc[...]xyz`.
_LEFT_OUT = re.compile(r"\.\.\.+[\"'\])]{0,2}|…[\"'\])]{0,2}|\[\d{1,9} chars\]")
_OPENS = "\"'[("
# With no more long values than this, each is looked for itself (a scan of the text each);
# with more, first only those whose first characters the text holds, up to `_SOME`.
_FEW = 32
_SOME = 512
_INSIDE_MAX = 200_000  # characters of all values, to look for a piece from the middle of one
# What gives the characters at each position of a text (`_grams`), listed once for all who ask.
_TextGrams = Callable[[], frozenset[str]]


class Shape(Enum):
    """What gives a secret away, whatever its value."""

    URL = auto()  # with user info
    ORACLE = auto()  # user/password@host
    NAMED = auto()  # after a secret's name
    BEARER = auto()  # after `bearer` or `basic`
    CODE = auto()  # an address's `?code=`
    TOKEN = auto()  # known by its shape alone
    PRIVATE_KEY = auto()
    PAIRS = auto()  # a key=value connection string
    SQL = auto()  # where a statement sets a password: `IDENTIFIED BY x`


class Sight(NamedTuple):
    """A place in a text that looks like a secret: what `Scrubber` replaces (`start` to `end`,
    by `replacement`), and the secret itself in it (`first` to `last`), after what name."""

    shape: Shape
    start: int
    end: int
    replacement: str
    first: int
    last: int
    name: str = ""


def sights(text: str) -> Iterator[Sight]:
    """Each place of `text` that looks like a secret. They may overlap."""
    for start, end in _around(text, "://", _URL, _URL_START, 40):
        yield Sight(Shape.URL, start, end, CONNECTION_STRING, start, end)
    for start, end in _around(text, "@", _ORACLE, _ORACLE_START, 1200):
        yield Sight(Shape.ORACLE, start, end, CONNECTION_STRING, start, end)
    low = _lowered(text)
    yield from _named(text, low)
    for m in _codes(text, low):
        start, end = m.span("code")
        shown = f"{text[m.start() : start]}{REDACTED}"
        yield Sight(Shape.CODE, m.start(), end, shown, start, end)
    for m in _bearers(text, low):
        start, end = m.span("token")
        shown = f"{m['scheme']}{REDACTED}"
        yield Sight(Shape.BEARER, m.start(), m.end(), shown, start, end)
    for m in _tokens(text):
        yield Sight(Shape.TOKEN, m.start(), m.end(), REDACTED, m.start(), m.end())
    for m in _PRIVATE_KEY.finditer(text):
        yield Sight(Shape.PRIVATE_KEY, m.start(), m.end(), REDACTED, m.start(), m.end())
    for m in _runs_of_pairs(text, low):
        if len(_CONN_KEYS & {key for key, _ in pairs(m[0])}) >= 2:
            start, end = m.span()
            yield Sight(Shape.PAIRS, start, end, CONNECTION_STRING, start, end)
    for start, end in _sql_passwords(text, low):
        yield Sight(Shape.SQL, start, end, REDACTED, start, end)


# -- where a pattern is worth trying -------------------------------------------------------------
#
# Every line of a log is read, and hardly one holds a secret. A pattern that begins with a name of
# any length is tried at every character, so each is tried only where a word stands that no match
# of it is without; finding a word is a hundred times faster than a pattern.


def _lowered(text: str) -> str:
    """`text` in lower case, each character where it was: what a pattern that takes any case is
    looked for in."""
    low = text.lower()
    if text.isascii() or (len(low) == len(text) and "\u017f" not in low):
        return low
    # `İ` in lower case is two characters, and a long `ſ` is an `s` to a pattern
    return "".join(c if len(c.lower()) > 1 else c.lower() for c in text).replace("\u017f", "s")


def _finds(text: str, word: str) -> Iterator[int]:
    """Where `word` is in `text`, in order."""
    at = text.find(word)
    while at >= 0:
        yield at
        at = text.find(word, at + len(word))


def _named(text: str, low: str) -> Iterator[Sight]:
    """The value of each secret that stands after its name: after a `:` or a `=`, or in the next
    cell of a table's row."""
    rows = "|" in text
    for start in _words_with_names(text, low):
        if rows and (row := _row(text, start)) is not None:
            if _is_set(row, text):
                first, last = row.span("value")
                shown = f"{text[start:first]}{REDACTED}"
                yield Sight(Shape.NAMED, start, last, shown, first, last, row["name"])
        elif (m := _NAME_SEP.match(text, start)) is not None and is_secret_name(m["name"]):
            yield from _set(text, m)


def _words_with_names(text: str, low: str) -> list[int]:
    """Where each word begins that holds what the names of secrets hold (`_IN_NAMES`)."""
    starts = set()
    for word in _IN_NAMES:
        until = 0  # where the last name with it ended
        for at in _finds(low, word):
            if at < until:
                continue
            start = at
            while start > 0 and at - start <= _NAME_MAX and _in_name(text[start - 1]):
                start -= 1
            starts.add(start)
            rest = _NAME.match(text, at)
            until = rest.end() if rest else at
    return sorted(starts)


def _in_name(char: str) -> bool:
    return char.isalnum() or char in "_.-"


def _bearers(text: str, low: str) -> Iterator[re.Match[str]]:
    done = 0
    for at in sorted(at for word in _IN_BEARERS for at in _finds(low, word)):
        if at >= done and (m := _BEARER.match(text, at)) is not None:
            yield m
            done = m.end()


def _tokens(text: str) -> Iterator[re.Match[str]]:
    """Each token of `TOKENS`."""
    for mark, pattern in _TOKENS:
        if mark in text:
            yield from pattern.finditer(text)


class _Set(NamedTuple):
    """A password that SQL sets: `first` to `last` without its quotes, `quote` (none: ``)."""

    first: int
    last: int
    quote: str

    def looks(self, text: str) -> bool:
        """Whether it looks like a password, whatever stands before it."""
        return is_no_word(text[self.first : self.last])


type _Statements = Callable[[], list[tuple[int, int]]]


def _sql_passwords(text: str, low: str) -> Iterator[tuple[int, int]]:
    """Each password that a statement of SQL in `text` sets, wherever the statement stands: in a
    string, in a comment, in a log's line. `IDENTIFIED BY region` and `password 'x'` may be English
    or a column, so something has to say that they are none: a statement that sets a login before
    them, capitals, or a value that is no word. In a statement every value is one but a placeholder,
    also with no quote or a wrong one: what a server refuses is kept in run history too."""
    begins = functools.cache(lambda: _statements(text, low))
    yield from _identified(text, low, begins)
    yield from _after_password(text, low, begins)


def _statements(text: str, low: str) -> list[tuple[int, int]]:
    """Where each statement that sets a login begins, and where its first words end."""
    places = (at for word in _IN_STATEMENTS for at in _finds(low, word))
    return sorted(m.span() for at in places if (m := _SETS_LOGIN.match(text, at)) is not None)


def _identified(text: str, low: str, begins: _Statements) -> Iterator[tuple[int, int]]:
    """What stands behind `IDENTIFIED BY`, and behind the `REPLACE` that follows it."""
    done = 0
    for at in _finds(low, "identified"):
        m = _IDENTIFIED.match(text, at, at + _STATEMENT_MAX) if at >= done else None
        found = _password_at(text, m.end()) if m is not None else None
        if m is None or found is None or not (found.quote or m["blanks"]):
            continue
        if not (_in_statement(text, at, begins) or _needs_none(text, low, at, found)):
            continue
        while found is not None:
            yield found.first, found.last
            done = found.last
            more = _REPLACES.match(text, done, done + _STATEMENT_MAX)
            found = _password_at(text, more.end()) if more is not None else None


def _needs_none(text: str, low: str, at: int, found: _Set) -> bool:
    """Whether `found`, behind the `IDENTIFIED BY` at `at`, is one with no statement before it: the
    words are in capitals, or `connect to u` stands before them, and it is in quotes or no word."""
    if text.startswith("IDENTIFIED", at):
        return bool(found.quote) or found.looks(text)
    far = max(0, at - 200)
    if "connect" not in low[far:at] or _CONNECTS_TO.search(text, far, at) is None:
        return False
    return found.looks(text)


def _after_password(text: str, low: str, begins: _Statements) -> Iterator[tuple[int, int]]:
    """What stands behind `PASSWORD`, in quotes or as something that is no word."""
    done = 0
    for at in _finds(low, "password"):
        m = _SETS_ONE.match(text, at, at + _STATEMENT_MAX) if at >= done else None
        if m is None or (m.end() == at + len("password") and text[at - 1 : at] in ("'", '"')):
            continue  # `status = 'PASSWORD'`
        found = _password_at(text, m.end())
        if found is None or not (found.quote or found.looks(text)):
            continue
        if (
            _in_statement(text, at, begins)
            # `password "x"` alone is a column by another name, and `password = 'x'` is compared
            or (found.quote[-1:] in ("'", "$") and not m["more"] and found.looks(text))
            or (found.quote and _BEFORE_PASSWORD.search(text, max(0, at - 60), at))
        ):
            yield found.first, found.last
            done = found.last


def _in_statement(text: str, at: int, begins: _Statements) -> bool:
    """Whether a statement that sets a login began before `at`, and did not end yet."""
    last = bisect_right(begins(), (at, at)) - 1
    if last < 0:
        return False
    start, end = begins()[last]
    if at - start > _STATEMENT_MAX:
        return False
    return ";" not in text[end:at] or ";" not in _IN_QUOTES.sub("", text[end:at])


def _password_at(text: str, at: int) -> _Set | None:
    """The password that begins at `at`, or None when what stands there is none."""
    if (m := _QUOTE.match(text, at)) is not None:
        first, quote = m.end(), m["quote"]
        if _JOINED_TO.match(text, first) or _ends_a_string(text, m.start("quote"), first):
            return None
        escapes = (m["letter"] or "") in ("E", "e")
        last = _closing(text, first, quote, first + _SET_MAX, escapes=escapes)
    elif (m := _DOLLARS.match(text, at)) is not None:
        first, quote = m.end(), "$"
        last = text.find(m[0], first, first + _SET_MAX)
    elif _STANDS_IN_SQL.match(text, at) or _NO_PASSWORD.match(text, at):
        return None
    elif (m := _NO_QUOTES.match(text, at)) is not None:
        return _Set(at, at + len(m[0].rstrip("\\,")), "")
    else:
        return None
    if last < 0:  # the quote is missing
        rest = _REST_OF_LINE.match(text, first)
        last = rest.end() if rest is not None else first
    said = text[first:last]
    return None if said.startswith(REDACTED) or _says_none(said) else _Set(first, last, quote)


def _says_none(said: str) -> bool:
    """Whether what is in the quotes stands for a password. `$ecret99` and `:tiger9` are none that
    a database would fill there."""
    if not said.strip():
        return True
    if said[0] in ":&$@[" and any(map(str.isdigit, said)) and said[1:2] != "{":
        return False
    return _STANDS_IN_SQL.fullmatch(said) is not None


def _closing(text: str, first: int, quote: str, until: int, *, escapes: bool = False) -> int:
    """Where the `quote` is that ends the value begun at `first`, or -1 when none does before
    `until`. Two of them are one that is in the value, and so is one behind a `\\` that the value
    goes on after."""
    at = text.find(quote, first, until)
    while at >= 0:
        after = at + len(quote)
        if text.startswith(quote, after):
            after += len(quote)
        elif not (
            quote == quote[-1]
            and text[at - 1 : at] == "\\"
            and at > first
            and (escapes or text[after : after + 1].isalnum())
        ):
            return at
        at = text.find(quote, after, until)
    return -1


def _ends_a_string(text: str, quote: int, after: int) -> bool:
    """Whether the quote ends a string that began on its line: `IN ('a PASSWORD ', 'b')`."""
    if _STRING_ENDED.match(text, after) is None:
        return False
    far = max(0, quote - _STATEMENT_MAX)
    line = max(far, text.rfind("\n", far, quote) + 1)
    return text.count(text[quote:after], line, quote) % 2 == 1


def in_quotes(text: str, at: int) -> tuple[int, int] | None:
    """Where the value is whose quote stands at `at`: up to the quote that closes it, on its line
    unless there are three, or to the end of the line when none does (a statement that was refused,
    a text that was cut). None: no quote is there, or it ends a string and opens no value."""
    m = _OPENS_VALUE.match(text, at)
    if m is None:
        return None
    most = m.end() + _QUOTED_MAX
    line = text.find("\n", m.end(), most)
    until = line if line >= 0 else most
    if m["three"]:  # else it is one, and the value begins with two
        last = _closing(text, m.end(), m[0], most)
        if last >= 0:
            return m.end(), last
    first, quote = (m.end(), m[0]) if m["two"] else (m.end("one"), m["one"])
    last = _closing(text, first, quote, until)
    if last >= 0:
        return first, last
    if (
        _OPENS_NONE.match(text, first)
        or _JOINED_TO.match(text, first)
        or _ends_a_string(text, at, first)
    ):
        return None
    return first, first + len(text[first:until].rstrip())


def _runs_of_pairs(text: str, low: str) -> Iterator[re.Match[str]]:
    """Each run of key=value pairs on a line with two keys of a connection string: the pairs of
    a run are on one line."""
    if "=" not in text:
        return
    until, keys = -1, 0  # the end of the line, and how many keys it had so far
    for m in _ONE_KEY.finditer(low):
        if m.start() > until:
            end, keys = text.find("\n", m.end()), 0
            until = len(text) if end < 0 else end
        keys += 1
        if keys == 2:
            yield from _PAIRS.finditer(text, text.rfind("\n", 0, m.start()) + 1, until)


def _row(text: str, start: int) -> re.Match[str] | None:
    """The secret's name that begins at `start` and the cell beside it, in a row of a table."""
    m = _ROW.match(text, start)
    if m is None or not is_secret_name(m["name"].strip("_")):
        return None
    if _CELL_BEGINS.search(text, max(0, start - 120), start) is None:
        return None
    # `|password|x|` or `| password: | x |`, and no words of a pattern: `Expired|InvalidToken|x`
    sure = m["colon"] is None and m["bar"] != "|"
    return m if sure or _begins_with_a_bar(text, start) else None


def _begins_with_a_bar(text: str, at: int) -> bool:
    """Whether the line that `text[at]` is in begins with a `|`."""
    line = text.rfind("\n", max(0, at - MAX_SPAN), at) + 1
    return text[line:at].lstrip(" \t")[:1] == "|"


def _is_set(row: re.Match[str], text: str) -> bool:
    """Whether the cell beside a secret's name holds one. A table that describes params has a word
    there, and one about tokens a kind of them, so but for a password only what is random counts;
    `pass` alone says that a test did. A name with a colon says that its value follows."""
    value = row["value"]
    cell = _REST_OF_CELL.match(text, row.start("value"))
    if any(is_placeholder(v) or describes(v) for v in (value, cell[0].strip() if cell else "")):
        return False
    if row["colon"]:
        return True
    begins = _CELL_BEGINS.search(text, max(0, row.start() - 120), row.start())
    whose = begins is not None and begins["whose"]
    if whose or not _PASSWORD.search(row["name"]):
        return row["name"].lower() != "pass" and _is_jumble(value)
    return is_no_word(value) or _is_jumble(value) or (value.isdecimal() and len(value) >= 6)


def _codes(text: str, low: str) -> Iterator[re.Match[str]]:
    """Each code in an address that opens something."""
    if "code=" in low:
        yield from (m for m in _CODE.finditer(text) if _opens(m["code"]))


def _opens(code: str) -> bool:
    """Whether an address's code is a random one: no number, no words (`Order%20not%20found`)."""
    said = unquote_plus(code).replace(" ", "-")
    return _is_jumble(said) and any(c.isalpha() for c in said)


def _set(text: str, m: re.Match[str]) -> Iterator[Sight]:
    """The value after the secret's name and the `:` or `=` that `m` found, if there is one."""
    value = _VALUE.match(text, m.end())
    if value is None:
        return
    # a scheme stays after an authorization header's name; anywhere else it may be the secret
    # itself (password=basic)
    scheme = value["scheme"] or ""
    keep = scheme if scheme and _AUTH.fullmatch(m["name"]) else ""
    first, last = value.span("value")
    opens = ""
    if value["quote"]:
        if (found := in_quotes(text, first)) is None:
            return
        opens, (first, last) = text[first : found[0]], found
    elif text[first] == text[last - 1] == "`" and last - first > 1:
        opens, first, last = "`", first + 1, last - 1
    shown = f"{m[0]}{keep}{value['letter'] or ''}{opens}{REDACTED}"
    first = value.start() if scheme and not keep else first
    yield Sight(Shape.NAMED, m.start(), last, shown, first, last, m["name"])


def is_secret_name(name: str) -> bool:
    """Whether `name` (a mapping's key, a setting) names a secret: `password`, `PGPASSWORD`,
    `client_secret`, `api_key`, `sig`; never `token_url` or `keyspace`."""
    return _NAME.fullmatch(name) is not None and _SECRET_NAME.search(name) is not None


def forms(value: str) -> set[str]:
    """`value` as typed, as a URL carries it (`%40`, `+` for a space), decoded, and as Python's
    repr and JSON write it between quotes (`a\\b`), which is how a printed config shows it. A
    value that is not text (a lone surrogate) is encoded as it is, never refused: redacting
    must not fail on what it hides."""
    if _ONE_FORM.fullmatch(value):
        return {value}
    found = {
        value,
        quote(value, safe="", errors="surrogatepass"),
        quote_plus(value, errors="surrogatepass"),
    }
    if "%" in value or "+" in value:
        found |= {unquote(value), unquote_plus(value)}
    if not _SAME_IN_CODE.fullmatch(value):
        found |= {repr(value)[1:-1], json.dumps(value)[1:-1]}
        found.add(json.dumps(value, ensure_ascii=False)[1:-1])
        found.add(_escaped(value))
    return {f for f in found if f}


def _escaped(value: str | bytes) -> str:
    """As Python shows it where both quotes stand in the text: each `'` is `\\'` then."""
    return repr('"' + value)[2:-1] if isinstance(value, str) else repr(b'"' + value)[3:-1]


def parts(secret: str) -> set[str]:
    """What tells `secret` in a text that shows it a part at a time: each line of one that has
    several (a private key, in a program's output or behind a log's time), and of a JSON object
    each password, token and key in it, which a program takes out before it prints one. A line
    shorter than `PART_MIN` (`{`, `yes`, a key's last few letters) may be any text's. None of a
    text longer than `PARTS_MAX`: that is a bound value, looked for whole."""
    if len(secret) > PARTS_MAX or _ONE_FORM.fullmatch(secret):
        return set()
    lines = [line.strip() for line in secret.splitlines()]
    found = {line for line in lines if len(line) >= PART_MIN} if len(lines) > 1 else set()
    for value in _json_secrets(secret):
        found |= {value, *parts(value)}
    return found


def _json_secrets(text: str) -> Iterator[str]:
    """The texts in a JSON object or list that their name, or their look, says are secrets."""
    if text.lstrip()[:1] not in ("{", "["):
        return
    try:
        left = [("", json.loads(text))]
    except (ValueError, RecursionError):  # it only begins like JSON
        return
    while left:
        name, value = left.pop()
        if isinstance(value, dict):
            left += value.items()
        elif isinstance(value, list):
            left += [("", one) for one in value]
        elif not isinstance(value, str) or is_placeholder(value):
            continue
        elif is_secret_name(name) or _is_jumble(value):
            yield value


def _all_forms(secrets: Iterable[str]) -> frozenset[str]:
    """Every text that tells one of `secrets`: its forms, and those of its parts."""
    return _forms_of(frozenset(secrets))


@functools.lru_cache(maxsize=8)  # a stream is looked through for the same ones twice
def _forms_of(secrets: frozenset[str]) -> frozenset[str]:
    told = (part for s in secrets if s for part in (s, *parts(s)))
    return frozenset(_trimmed(form) for one in told for form in forms(_trimmed(one)))


def _shortest(values: Collection[str]) -> Collection[str]:
    """Of `values` the shortest, those whose looks elsewhere `ELSEWHERE_MAX` has room for: all of
    them, but where a document was bound."""
    if sum(map(_size_elsewhere, values)) <= ELSEWHERE_MAX:
        return values
    ordered = sorted(values, key=_size_elsewhere)
    sizes = itertools.accumulate(map(_size_elsewhere, ordered))
    return ordered[: bisect_right(list(sizes), ELSEWHERE_MAX)]


def _size_elsewhere(value: str) -> int:
    return len(value) * (5 if value.isascii() else 60)  # UTF-16 alone has another look for ASCII


def _trimmed(value: str) -> str:
    """`value` without the blanks and line ends about it, unless few characters are left. They tell
    nothing, a program takes them away, and any line would be the beginning of a key in triple
    quotes, which begins with a line end."""
    left = value.strip()
    return left if len(left) >= REDACT_MIN else value


class Scrubber:
    """Takes `secrets` (and what looks like one) out of text; built once for a set of values.
    `reach` is how far a replacement can run: text cut anywhere keeps no part of a secret
    once that much on each side of the cut is dropped."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        values = _all_forms(secrets)
        self._long = _Values(v for v in values if len(v) >= REDACT_MIN)
        self._misread, self._shown = (_Values(looks, of=values) for looks in _astray(values))
        short = [v for v in values if len(v) < REDACT_MIN]
        self._short_words = frozenset(v for v in short if _WORD.fullmatch(v))
        others = sorted((v for v in short if not _WORD.fullmatch(v)), key=len, reverse=True)
        self._short_others = (
            re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, others)) + r")(?!\w)")
            if others
            else None
        )
        self.reach = _reach(values)

    @staticmethod
    def reach_of(secrets: Iterable[str]) -> int:
        """The `reach` of a scrubber for `secrets`, without building one."""
        return _reach(_all_forms(secrets))

    def scrub(self, text: str, own: tuple[int, int] | None = None) -> str:
        """`text` with every secret replaced. `own`: where a number of toft's own stands in it (the
        line of an error). A value found there and no further is that number, and stays; one that
        runs beyond it is replaced whole, the number with it."""
        return self.scrub_parts(text, (0, len(text)), own)[0]

    def scrub_after(self, text: str, drop: int) -> str:
        """`text` without its first `drop` characters (and the rest of a replacement they
        fall in), with every secret replaced: the end of a text whose front was cut off."""
        return self.scrub_parts(text, (drop, len(text)))[0]

    def scrub_parts(
        self, text: str, cuts: Sequence[int], own: tuple[int, int] | None = None
    ) -> list[str]:
        """`text` from each of `cuts`, which are in order, to the next one, with every secret
        replaced (but for `own`, as in `scrub`): a replacement is whole in the part that it begins
        in, and no part has the rest of one that began before it."""
        regions, i, pos = self._regions(text, own), 0, 0  # pos: up to where the text is told
        while i < len(regions) and regions[i][0] < cuts[0]:
            pos, i = max(pos, regions[i][1]), i + 1
        parts = []
        for start, stop in itertools.pairwise(cuts):
            out, pos = [], max(pos, start)
            while i < len(regions) and regions[i][0] < stop:
                begins, ends, replacement = regions[i]
                out += [text[pos:begins], replacement]
                pos, i = ends, i + 1
            parts.append("".join((*out, text[pos:stop])))
            pos = max(pos, stop)
        return parts

    def holds(self, text: str) -> bool:
        """Whether one of the values is in `text`, whatever else in it looks like a secret."""
        return any(True for _ in self._values(text, _listed(text)))

    def values_in(self, text: str) -> list[tuple[int, int]]:
        """Where the values themselves are in `text`, in order, whatever else in it looks like a
        secret. They may overlap."""
        return sorted((start, end) for start, end, _ in self._values(text, _listed(text)))

    def spans(self, text: str) -> list[tuple[int, int]]:
        """Where `scrub` replaces text, in order: no two overlap."""
        return [(start, end) for start, end, _ in self._regions(text)]

    def _regions(self, text: str, own: tuple[int, int] | None = None) -> list[tuple[int, int, str]]:
        """Every replacement: (start, end, the text that goes there). Overlapping finds are
        joined, so a secret is never kept in part. A value within `own` is none (`scrub`)."""
        found = [(s.start, s.end, s.replacement) for s in sights(text)]
        grams = _listed(text)
        values = self._values(text, grams)
        if own is not None:
            values = (value for value in values if value[0] < own[0] or value[1] > own[1])
        found += values
        if self._long.all and any(mark in text for mark in _MARKS):
            found += self._pieces.of(text, grams)
        return _joined(found)

    @functools.cached_property
    def _pieces(self) -> _Pieces:
        return _Pieces(self._long.all | self._misread.all | self._shown.all)

    def _looked_for(self, text: str) -> Iterator[_Values]:
        """The values that `text` may hold: hardly any text shows bytes (`\\x94`)."""
        if self._long.all:
            yield self._long
        if self._misread.all:
            yield self._misread
        if self._shown.all and "\\x" in text:
            yield self._shown

    def _values(self, text: str, grams: _TextGrams) -> Iterable[tuple[int, int, str]]:
        for some in self._looked_for(text):
            yield from some.of(text, grams, _FEW if some is self._long else _SOME)
        if self._short_words:
            for m in _WORD.finditer(text):
                if m[0] in self._short_words:
                    yield m.start(), m.end(), REDACTED
        if self._short_others is not None:
            for m in self._short_others.finditer(text):
                yield m.start(), m.end(), REDACTED


def _joined(found: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """The replacements in order, those that overlap as one."""
    found.sort(key=lambda r: (r[0], -r[1]))
    merged: list[tuple[int, int, str]] = []
    for start, end, replacement in found:
        if merged and start < merged[-1][1]:
            last_start, last_end, last = merged[-1]
            if end <= last_end:
                continue  # inside what is replaced already
            kind = CONNECTION_STRING if CONNECTION_STRING in (last, replacement) else REDACTED
            merged[-1] = (last_start, end, kind)
        else:
            merged.append((start, end, replacement))
    return merged


class _Values:
    """Finds each of `values`, `REDACT_MIN` characters or more each, wherever a text has it. They
    may be the looks of others (`of`), some 40 for each."""

    def __init__(self, values: Iterable[str], of: Collection[str] = ()) -> None:
        self.all = frozenset(values)
        self._of = of

    @functools.cached_property
    def _by_mark(self) -> dict[str, list[str]]:
        """The values by what each has in any look, the longest run of plain letters: a text without
        `enwahn-K` has no look of `Größenwahn-Käfer`, which is one thing to look for and not 40."""
        runs = (_SAME_IN_CODE.findall(v) for v in self._of if not v.isascii())
        marks = sorted({max(some, key=len) for some in runs if some}, key=len, reverse=True)
        found: dict[str, list[str]] = {}
        for v in self.all:
            found.setdefault(next((mark for mark in marks if mark in v), ""), []).append(v)
        return found

    @functools.cached_property
    def _by_head(self) -> dict[str, list[str]]:
        found: dict[str, list[str]] = {}
        for v in self.all:
            found.setdefault(v[:REDACT_MIN], []).append(v)
        return found

    def of(self, text: str, grams: _TextGrams, few: int = _FEW) -> Iterable[tuple[int, int, str]]:
        """Each value wherever it is. Up to `few` values are each looked for. Of more, only
        those whose first `REDACT_MIN` characters the text holds are; when many of those
        are left, each position's first characters say how long a value there may be."""
        if len(self.all) <= few:
            values = [v for mark, some in self._by_mark.items() if mark in text for v in some]
        else:
            held = self._by_head.keys() & grams()
            if sum(len(self._by_head[head]) for head in held) > _SOME:
                yield from self._at_each_position(text)
                return
            values = [v for head in held for v in self._by_head[head]]
        plain = text.isascii()
        for value in values:
            at = -1 if plain and not value.isascii() else text.find(value)
            while at >= 0:
                yield at, at + len(value), REDACTED
                at = text.find(value, at + 1)  # overlapping ones too: joined, never cut

    def _at_each_position(self, text: str) -> Iterable[tuple[int, int, str]]:
        lengths = self._lengths
        for at, gram in enumerate(_grams(text)):
            for length in lengths.get(gram, ()):
                if at + length <= len(text) and text[at : at + length] in self.all:
                    yield at, at + length, REDACTED
                    break

    @functools.cached_property
    def _lengths(self) -> dict[str, list[int]]:
        """How long the values are that begin with each head, longest first, so that a longer value
        goes whole. 100,000 ids that begin alike have a few lengths: one look for each, where it
        was one for each id."""
        return {
            head: sorted({len(v) for v in values}, reverse=True)
            for head, values in self._by_head.items()
        }


class _Pieces:
    """Finds the pieces of `values` that a text shows shortened, as pytest's one line for a failure
    does (`'Qz7Kp2mV9xRb...aE1uQo0iXzWq3' == 'x'`): a value's beginning right before a `...`, and
    its end right behind one. That line may be cut once more, in the end it shows, so what stands
    between two marks is looked for too, unless the values are many. A piece shorter than
    `REDACT_MIN` tells too little, and may be any word's."""

    def __init__(self, values: frozenset[str]) -> None:
        self._values = values
        self._longest = max(map(len, values))
        self._ordered = sorted(values)
        self._heads = frozenset(v[:REDACT_MIN] for v in values)

    @functools.cached_property
    def _backwards(self) -> list[str]:
        return sorted(v[::-1] for v in self._values)

    @functools.cached_property
    def _tails(self) -> frozenset[str]:
        return frozenset(v[-REDACT_MIN:] for v in self._values)

    @functools.cached_property
    def _inside(self) -> frozenset[str]:
        """What stands anywhere in the values, `REDACT_MIN` characters each; nothing when they are
        too many or too long to look through."""
        if len(self._values) > 8 * _SOME or sum(map(len, self._values)) > _INSIDE_MAX:
            return frozenset()
        return frozenset(gram for v in self._values for gram in _grams(v))

    def of(self, text: str, grams: _TextGrams) -> Iterator[tuple[int, int, str]]:
        marks = [m.span() for m in _LEFT_OUT.finditer(text)]
        heads, tails = (_places(text, some, grams) for some in (self._heads, self._tails))
        effort = _Effort(len(text))
        if heads:
            before = 0  # where the mark before ends
            for start, end in marks:
                for _ in range(2):
                    if start > before and text[start - 1] in _OPENS:
                        start -= 1
                places = _between(heads, max(before, start - self._longest), start - REDACT_MIN)
                if places and (at := self._beginning(text, places, start, effort)) is not None:
                    yield at, start, REDACTED
                before = end
        ends = [*(start for start, _ in marks[1:]), len(text)]
        if tails:
            for (_, start), end in zip(marks, ends, strict=True):
                last = min(end, start + self._longest)
                places = _between(tails, start, last - REDACT_MIN)
                if places and (stop := self._end(text, start, places, effort)) is not None:
                    yield start, stop, REDACTED
        if inside := self._inside:
            for (_, start), end in zip(marks[:-1], ends[:-1], strict=True):
                head = text[start : start + REDACT_MIN]
                if head in inside and self._in_one(text, start, end, effort):
                    yield start, end, REDACTED

    def begun(self, text: str) -> int:
        """Where the longest beginning of a value begins that ends with the text, or the whole of
        one; the text's length when it ends with none. What comes next may go on with it."""
        size = len(text)
        first = max(0, size - self._longest)
        near = text[first:]
        begins = [at for at in _places(near, self._heads, _listed(near)) if at + REDACT_MIN <= size]
        at = self._beginning(near, begins, len(near), _Effort(len(near)))
        if at is not None:
            return first + at
        few = range(max(0, size - REDACT_MIN + 1), size)
        return next((at for at in few if _begins_one(text[at:], self._ordered)), size)

    def _beginning(self, text: str, begins: list[int], mark: int, effort: _Effort) -> int | None:
        """Where the longest beginning of a value begins that ends at `mark`."""
        for at in begins:
            if effort.spent(mark - at):
                return begins[0]
            if _begins_one(text[at:mark], self._ordered):
                return at
        return None

    def _end(self, text: str, mark: int, ends: list[int], effort: _Effort) -> int | None:
        """Where the longest end of a value stops that begins at `mark`."""
        for at in reversed(ends):
            stop = at + REDACT_MIN
            if effort.spent(stop - mark):
                return ends[-1] + REDACT_MIN
            if _begins_one(text[mark:stop][::-1], self._backwards):
                return stop
        return None

    def _in_one(self, text: str, start: int, end: int, effort: _Effort) -> bool:
        """Whether `text[start:end]` is in one of the values."""
        if not REDACT_MIN <= end - start <= self._longest:
            return False
        if text[end - REDACT_MIN : end] not in self._inside:
            return False
        piece = text[start:end]
        return effort.spent(len(self._values)) or any(piece in value for value in self._values)


class _Effort:
    """How much was compared, of what a text of `size` characters may cost: a value that repeats
    itself, or a text made to, must not take time that grows faster than the text. What there is no
    time to compare is hidden: it had a value's first characters."""

    def __init__(self, size: int) -> None:
        self._left = 1_000_000 + 64 * size

    def spent(self, more: int) -> bool:
        self._left -= more
        return self._left < 0


def _places(text: str, some: frozenset[str], grams: _TextGrams) -> list[int]:
    """Where `text` holds one of `some`, `REDACT_MIN` characters each, in order."""
    if len(some) > _FEW:
        some = some & grams()
    if len(some) > _FEW:
        return [at for at, gram in enumerate(_grams(text)) if gram in some]
    found = []
    for one in some:
        at = text.find(one)
        while at >= 0:
            found.append(at)
            at = text.find(one, at + 1)
    return sorted(found)


def _between(places: list[int], first: int, last: int) -> list[int]:
    """Those of `places`, which are in order, from `first` to `last`."""
    return places[bisect_left(places, first) : bisect_right(places, last)]


def _begins_one(piece: str, ordered: Sequence[str]) -> bool:
    """Whether one of `ordered`, which are in order, begins with `piece`."""
    at = bisect_left(ordered, piece)
    return at < len(ordered) and ordered[at].startswith(piece)


def _grams(text: str) -> Iterable[str]:
    """The `REDACT_MIN` characters at each position of `text`, in order."""
    return map("".join, zip(*(text[i:] for i in range(REDACT_MIN)), strict=False))


def _listed(text: str) -> _TextGrams:
    """`_grams` of `text`, listed when they are first asked for."""
    return functools.cache(lambda: frozenset(_grams(text)))


def _around(
    text: str,
    mark: str,
    pattern: re.Pattern[str],
    start: re.Pattern[str],
    before: int,
) -> Iterator[tuple[int, int]]:
    """Each match of `pattern` that holds `mark`, looked for only near each `mark`: a pattern
    tried at every position of a long log costs more than one that is rare in it. `start`
    matches the first character of any match, which is at most `before` characters ahead of
    its mark. A match is shorter than `MAX_SPAN`, so a start that failed once always fails:
    each is tried once, however many marks follow it."""
    at, done = text.find(mark), 0  # done: every start before it was tried, or is replaced
    while at >= 0:
        if at >= done:
            for first in start.finditer(text, max(at - before, done), at + 1):
                if first.start() < done:
                    continue  # inside a match found from this mark
                m = pattern.match(text, first.start(), first.start() + MAX_SPAN)
                if m is not None:
                    yield m.span()
                    done = m.end()
            done = max(done, at + 1)
        at = text.find(mark, at + 1)


class StreamScrubber:
    """Scrubs text that comes in pieces, the secrets read again for each (`secrets()`: what a
    call marks secret while it runs counts from then on). What it gives back is final: given
    back once, text is never given again. `feed` gives back all but the last `reach`
    characters; `idle` (nothing came for a while) the whole lines held; `finish` the rest.
    A cut never falls inside a replacement, and a replacement found later to start in text
    given back already has its rest dropped, never given."""

    def __init__(self, secrets: Callable[[], Iterable[str]]) -> None:
        self._secrets = secrets
        self._held = ""  # some text given back already (context), then what is still held
        self._given = 0  # how much of _held was given back

    def feed(self, text: str) -> str:
        """Take `text`; give back what no later text can change."""
        self._held += text
        scrubber = self._scrubber()
        return self._give(scrubber, len(self._held) - scrubber.reach)

    def idle(self) -> str:
        """Give back the whole lines held (nothing more came for a while)."""
        return self._give(self._scrubber(), self._held.rfind("\n") + 1)

    def finish(self) -> str:
        """Give back everything held; what comes next starts afresh."""
        given = self._give(self._scrubber(), len(self._held))
        self._held, self._given = "", 0
        return given

    def _scrubber(self) -> Scrubber:
        return _scrubber(frozenset(self._secrets()))

    def _give(self, scrubber: Scrubber, at: int) -> str:
        regions = scrubber._regions(self._held)
        for start, end, _ in regions:  # begun in what was given: drop its rest
            if start < self._given < end:
                self._given = end
        for start, end, _ in regions:  # never cut inside a replacement
            if self._given <= start < at < end:
                at = start
        if at <= self._given:
            return ""
        out, pos = [], self._given
        for start, end, replacement in regions:
            if pos <= start and end <= at:
                out += [self._held[pos:start], replacement]
                pos = end
        out.append(self._held[pos:at])
        keep = max(0, at - scrubber.reach)
        self._held, self._given = self._held[keep:], at - keep
        return "".join(out)


class BytesScrubber:
    """Takes `secrets` out of bytes that are text in a page nobody names: UTF-16, or one of `pages`
    (`cp437`), which are those that a program here may write. For what is UTF-8 there is `Scrubber`,
    once the bytes are read. Only the values are looked for, and none that is shorter than
    `REDACT_MIN`.

    In bytes, and not in the text that they are read as: there a secret's first or last letter
    may be read as one with what stands beside it (in cp1252 `ß` and a closing quote are the two
    bytes of one UTF-8 letter), and what is known of it is no longer there.

    The bytes come and go as text of one letter for each (`latin-1`), which is looked through as
    any text is."""

    def __init__(self, secrets: Iterable[str], pages: Iterable[str]) -> None:
        # a few letters after a line end are none: with every line a value would begin
        told = [v for v in _shortest(_all_forms(secrets)) if len(v.strip()) >= REDACT_MIN]
        found = _written([*told, *_taken_for_own(told)], pages)
        # what was read in the page that it is written in again is UTF-8 once more
        found -= {v.encode("utf-8", "surrogatepass").decode("latin-1") for v in _beyond_ascii(told)}
        # with a zero in it a value is UTF-16: no other text has one, so few are looked through
        self._wide = _Values(v for v in found if "\0" in v)
        self._others = _Values((v for v in found if "\0" not in v), of=told)
        self._ends = _Pieces(found) if found else None

    def scrub(self, data: str) -> tuple[str, str]:
        """What `data` is without the values, and its end that is to be given again with what comes
        next, as a value may go on there."""
        if self._ends is None:
            return data, ""
        regions, cut = self._regions(data), self._ends.begun(data)
        for start, end, _ in regions:
            if start < cut < end:
                cut = start
        return _replaced(data[:cut], (r for r in regions if r[1] <= cut)), data[cut:]

    def scrub_all(self, data: str) -> str:
        """`data` without the values: nothing comes after it."""
        return _replaced(data, self._regions(data))

    def _regions(self, data: str) -> list[tuple[int, int, str]]:
        grams, found = _listed(data), []
        if self._others.all:
            found += self._others.of(data, grams, _SOME)
        if self._wide.all and "\0" in data:
            found += self._wide.of(data, grams, _SOME)
        return _joined(found)


def _replaced(text: str, regions: Iterable[tuple[int, int, str]]) -> str:
    out, pos = [], 0
    for start, end, replacement in regions:
        out += [text[pos:start], replacement]
        pos = end
    return "".join((*out, text[pos:]))


def _written(values: Iterable[str], pages: Iterable[str]) -> frozenset[str]:
    """What a program may write for each of `values` where it writes no UTF-8, a letter for each
    byte. All are encoded at once where they can be: a call may be given 100,000 ids."""
    values = list(values)
    plain = "\n".join(v for v in values if v.isascii() and "\n" not in v)
    found = set(plain.encode("utf-16-le").decode("latin-1").split("\n\0"))
    found.update(plain.encode("utf-16-be").decode("latin-1").split("\0\n"))
    for value in values:
        if not value.isascii() or "\n" in value:
            found.add(value.encode("utf-16-le", "surrogatepass").decode("latin-1"))
            found.add(value.encode("utf-16-be", "surrogatepass").decode("latin-1"))
    odd = _beyond_ascii(values)  # any other is the same in every page
    for page in pages if odd else ():
        found.update(data.decode("latin-1") for _, data in _in_page(odd, page))
    return frozenset(found - {""})


def _reach(values: frozenset[str]) -> int:
    return max([MAX_SPAN, *(len(v) for some in (values, *_astray(values)) for v in some)])


def _astray(values: Collection[str]) -> tuple[frozenset[str], frozenset[str]]:
    """What a text has of `values` (`_misread`) where toft did not read it itself: a task or a kit
    read a file, or what a program says, and got its page wrong or no text at all. What toft reads
    of a program comes through `BytesScrubber`."""
    odd = frozenset(_beyond_ascii(v for v in _shortest(values) if len(v) >= REDACT_MIN))
    return _misread(odd, pages()) if odd else (frozenset(), frozenset())


@functools.lru_cache(maxsize=8)
def _misread(
    values: frozenset[str], pages: tuple[str, ...]
) -> tuple[frozenset[str], frozenset[str]]:
    """Each of `values` as it is once it was written in any page and read in any other: another
    letter or two for each beyond ASCII (`GrÃ¶ÃŸe`), a mark, a `?`. And its bytes as Python shows
    them (`Gr\\xc3\\xb6\\xc3\\x9fe`), also in a text that is shown once more, or in JSON."""
    every, read, shown = ("utf-8", "latin-1", *pages), set[str](), set[str]()
    listed = [*values, *_taken_for_own(values)]
    for page in every:
        told, written = list[str](), list[bytes]()
        for value, data in _in_page(listed, page):
            told.append(value)
            written.append(data)
            if "\\x" in (bytes_ := _escaped(data)):
                shown |= {bytes_, bytes_.replace("\\'", "'"), bytes_.replace("\\", "\\\\")}
        for read_as in every:
            read.update(_as_read(told, written, read_as))
    read -= values
    return frozenset(v for v in read if len(v) >= REDACT_MIN), frozenset(shown)


def _taken_for_own(values: Collection[str]) -> list[str]:
    """Each of `values` with a letter beyond ASCII as it is when its UTF-8 is read in Windows' own
    page. Windows PowerShell reads any file so, and a Python that names no encoding, and what they
    read they write in one page more. A file holds secrets, and no 10,000 ids that were bound."""
    odd, own = _beyond_ascii(values), locale.getencoding()
    if own.lower() in UTF_8 or len(odd) > 10_000:
        return []
    return list(set(_as_read(odd, [v.encode("utf-8", "surrogatepass") for v in odd], own)))


def _as_read(values: Sequence[str], written: Sequence[bytes], page: str) -> Iterator[str]:
    """What each of `values`, which is `written`, is in `page`, where that still tells it: as Python
    reads it, and as Windows does, which has a letter for a byte that the page lacks, and Python a
    mark. All at once: they may be 100,000."""
    ways = [lambda data: data.decode(page, "replace")]
    if sys.platform == "win32" and page.startswith("cp"):
        ways.append(lambda data: codecs.code_page_decode(int(page[2:]), data, "replace", True)[0])
    for way in ways:
        try:
            texts = way(b"\0".join(written)).split("\0")
        except (LookupError, OSError):  # a page that this one has not
            continue
        if len(texts) != len(written):
            texts = [way(data) for data in written]
        for value, text in zip(values, texts, strict=True):
            if "\ufffd" not in text or _still_tells(value, text):
                yield text


def pages() -> tuple[str, ...]:
    """The pages that a program here may write besides UTF-8 and UTF-16: Windows' own (ANSI), the
    one of its consoles (OEM), that of this process's console now, which the programs it starts
    share, and `WESTERN`, which a `chcp` in a script picks, or a program of another system writes.
    In `ascii` each letter beyond it is a `?` (a program with no locale)."""
    own = [locale.getencoding()]
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32")
        asked = (kernel32.GetACP(), kernel32.GetOEMCP(), kernel32.GetConsoleOutputCP())
        own = [f"cp{page}" for page in asked if page]
    return tuple(p for p in dict.fromkeys((*own, *WESTERN, "ascii")) if p.lower() not in UTF_8)


def _beyond_ascii(values: Iterable[str]) -> list[str]:
    return [v for v in values if not v.isascii() and "\0" not in v]


def _in_page(values: Sequence[str], page: str) -> Iterator[tuple[str, bytes]]:
    """Each of `values` with what it is in `page`. A letter that the page lacks is a `?` there, the
    letter that is nearest to it where Windows itself writes it (`l` for `ł`), and its number where
    Python writes to stderr. An emoji is `??` where Windows or .NET writes it: they count in UTF-16,
    where it is two."""
    joined = "\0".join(values)
    try:
        exact = _encoded(joined, page, "strict").split(b"\0")
    except UnicodeError:
        numbered = _encoded(joined, page, "backslashreplace").split(b"\0")
    except OSError:  # Windows writes nothing in such a page (UTF-7, one that shifts)
        return
    else:
        yield from zip(values, exact, strict=True)
        return
    marked = []
    for text in dict.fromkeys((joined, _TWO_IN_UTF_16.sub("??", joined))):
        marked.append(_encoded(text, page, "replace").split(b"\0"))
        with contextlib.suppress(LookupError):  # a page that Windows has and Python has not
            marked.append(text.encode(page, "replace").split(b"\0"))
    for value, whole, *lacking in zip(values, numbered, *marked, strict=True):
        yield value, whole
        for left in set(lacking) - {whole}:
            if _still_tells(value, left.decode("latin-1")):
                yield value, left


def _still_tells(value: str, left: str) -> bool:
    """Whether what is `left` of `value`, which lost letters, tells it. Not when few are left, nor
    when it may be another word: `đường` is `du?ng`, and so are others."""
    lost = left.count("?") + left.count("\ufffd") - value.count("?")
    if len(value) < PART_MIN and _LETTERS.fullmatch(left):
        return False
    return len(left) - lost >= REDACT_MIN


def _encoded(value: str, page: str, errors: str) -> bytes:
    """As Windows itself does it, where that is here: its programs write what it gives them."""
    if sys.platform == "win32" and page.startswith("cp"):
        return codecs.code_page_encode(int(page[2:]), value, errors)[0]
    return value.encode(page, errors)


@functools.lru_cache(maxsize=64)
def _scrubber(secrets: frozenset[str]) -> Scrubber:
    return Scrubber(secrets)


def redact(text: str, secrets: Iterable[str] = ()) -> str:
    """`text` with `secrets`, and whatever looks like a secret, replaced (see the module)."""
    return _scrubber(frozenset(secrets)).scrub(text)


def holds_credential(text: str) -> bool:
    """Whether `text` holds what `redact` hides from any output: a URL with a login, an Oracle
    user/password@host, a connection string, `password=...`, a password that SQL sets, a bearer
    token, a private key, or a token known by its shape (`TOKENS`). What keeps text it was given
    (a profile's settings, a lookup) refuses such text instead. Hiding too much does no harm, so
    it takes `pass = 1` for a password: text that may be SQL, an expression or a sentence goes
    through `holds_unmistakable_credential`."""
    return redact(text) != text


def holds_unmistakable_credential(text: str) -> bool:
    """Whether `text` holds a credential beyond doubt: a URL with a password in its login, a
    connection string with a password written in it, the password that a statement of SQL sets, a
    token known by its shape, a bearer or basic token that is no word, or a private key.
    `token = :t`, `pass = 1`, `IDENTIFIED BY :pw`, `Basic plan` and a path with an `@` are none.
    `redact` hides everything this finds."""
    return next(unmistakable_credentials(text), None) is not None


def unmistakable_credentials(text: str) -> Iterator[tuple[int, int]]:
    """Where in `text` each such credential begins and ends, in no order, for what keeps the rest.
    A private key goes to its end, whatever stands between its lines (a comment's marks), or to
    the text's when it has none."""
    until = 0
    for m in _PRIVATE_KEY.finditer(text):
        if m.start() >= until:  # else it is in the one before
            ends = _KEY_ENDS.search(text, m.start())
            until = ends.end() if ends else len(text)
            yield m.start(), until
    for m in _tokens(text):
        if not m[0].startswith("sk-") or is_random(m[0]):
            yield m.span()
    for m in _BEARER.finditer(text):
        if is_random(m["token"]):
            yield m.span()
    for start, end in _around(text, "://", _URL, _URL_START, 40):
        if _URL_PASSWORD.search(text, start, end):
            yield start, end
    for m in _PAIRS.finditer(text):
        if _sets_password(m[0]):
            yield m.span()
    yield from _sql_passwords(text, _lowered(text))


def is_random(token: str) -> bool:
    """Whether `token` is no words joined by `-`, `_` or the like: `sk-orders-by-region` is."""
    odd = (part for part in _BETWEEN_WORDS.split(token) if not _WORDS.fullmatch(part))
    return sum(map(len, odd)) >= _RANDOM_MIN


def _is_jumble(value: str) -> bool:
    """Whether `value` is random, and no words however they are joined (`openid,profile`,
    `OAuth2Client`), no address, no path and no code."""
    if _NO_JUMBLE.fullmatch(value):
        return False
    odd = 0
    for part in _JOINED.split(value):
        if not _WORDS.fullmatch(part):
            few = len(_DIGITS.findall(part)) <= 2  # `k3abcd9xyz7` has letters between, no words
            odd += len(_IN_WORDS.sub("", part) if few else part)
    return odd >= _RANDOM_MIN


def is_no_word(value: str) -> bool:
    """Whether `value`, wherever it stands, is no word: letters with a digit or an odd mark."""
    said = value.strip("`\"'(").rstrip(f"{CLOSING}!?")
    if len(said) < 6 or " " in said or is_placeholder(said):
        return False
    if _KNOWN.fullmatch(said) or _OTHER.fullmatch(said):
        return False
    if describes(value.strip()):  # `varchar(30)`
        return False
    return any(map(str.isalpha, said)) and any(c.isdigit() or c in _ODD for c in said)


def is_placeholder(value: str) -> bool:
    """Whether `value` stands for any: `:name`, `${NAME}`, `<your password>`, `***`, nothing."""
    return _STANDS_FOR_ONE.fullmatch(value) is not None


def describes(value: str) -> bool:
    """Whether `value` says what a value is, or that there is one: `varchar(30)`, `required`."""
    return _SIZE.sub("", value).lower() in _DESCRIBED


def pairs(text: str) -> list[tuple[str, str]]:
    """The keys and values of a run of key=value pairs; a value as it is written, quotes too."""
    return [(" ".join(p["key"].lower().split()), p["value"]) for p in _ONE_PAIR.finditer(text)]


def _sets_password(text: str) -> bool:
    """Whether a run of key=value pairs is a connection string (its pairs end in `;`, or two
    of its keys are one's) with a password written in it."""
    found = pairs(text)
    if ";" not in text and len(_CONN_KEYS & {key for key, _ in found}) < 2:
        return False
    return any(_PASSWORD_KEY.search(key) and _is_written(value) for key, value in found)


def _is_written(value: str) -> bool:
    """Whether a pair's value is there, no placeholder, and one `redact` hides."""
    if _VALUE.match(value) is None:
        return False
    if value[:1] in ("'", '"', "{") and len(value) > 1:
        value = value[1:-1]
    return not _PLACEHOLDER.fullmatch(value)
