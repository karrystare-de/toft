"""Email addresses, IP addresses and hostnames in a text.

Many things look like a hostname: `file.name`, `toft.core.sql`, `df.info`. So a dotted name is
one by its ending (`.internal`, `.com`, a country's) or by its place (`https://NAME`, `NAME:1521`,
`host=NAME`), and one without a dot by its place alone. In `code` a dotted name outside quotes and
comments is a variable's, unless it has three parts and a sure ending.

None is found where there is nothing to give away: this machine (`localhost`, `127.0.0.1`), what
is kept for examples (`example.com`, `192.0.2.17`), and the well-known sites that documents and
projects name (`docs.python.org`, `github.com`)."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterator
from enum import StrEnum


class Address(StrEnum):
    EMAIL = "email"
    IP = "ip"
    HOST = "host"


def _names(text: str) -> frozenset[str]:
    return frozenset(text.split())


type Found = tuple[Address, int, int]

_LOCAL_PART = re.compile(r"[\w.+'-]{1,64}\Z")
_DOMAIN = re.compile(r"(?:[\w-]{1,63}\.){1,8}[^\W\d_]{2,63}(?![\w-])")

_IPV4 = re.compile(r"(?<![\w.-])\d{1,3}(?:\.\d{1,3}){3}(?!\.?\w|-\w)")
# what stands before a version that reads as an address: `pkg==1.2.3.4`, `version 19.3.0.0`
_VERSION_BEFORE = re.compile(
    r"(?:[=<>~!]=|[<>]|\bv|\b(?:version|release|ver)\b\.?[\"']?[ \t]*[=:]?[ \t]*[\"']?)\Z", re.I
)
_IPV6 = re.compile(r"(?<![\w:.])[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![\w:])")
_NOT_AWAY = tuple(
    ipaddress.ip_network(net)
    for net in (
        "127.0.0.0/8", "0.0.0.0/32", "255.255.255.255/32",
        "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24",  # for examples
        "::1/128", "::/128", "2001:db8::/32",
    )
)  # fmt: skip

_DOTTED = re.compile(r"(?<![\w.-])(?:[\w-]{1,63}\.){1,10}[^\W\d_]{2,63}(?![\w-])(?!\.\w)")
# endings that are a network's own: nobody else's names have them
_INSIDE = _names("local lan internal intra intranet corp localdomain")
# endings a name of two parts is known by
_SURE = _names(
    "com org net edu gov mil io eu dev cloud ai biz "
    "de fr nl ch uk cz dk se hu ro ru tr jp cn kr vn br mx au nz za sg hk tw ca pt gr sk bg lt "
    "lv ee ua"
)
# two letters that end a file, a word or an attribute more often than a host
_UNSURE = _names(
    "py md sh rs pl so cc ps mk tf ml in id is it to me my as no at be do js ts cs go vb kt pm rb "
    "hs ex db tx pk nr eq ne lt gt le ge or if by of on up us we am sc st nu ms gz xz"
)
_NOT_HOSTS = frozenset({"asp.net", "vb.net", "ado.net", "ml.net", "java.io", "sys.io", "socket.io"})
_KEPT_FOR_EXAMPLES = ("example", "test", "invalid", "localhost")

# Sites that a document or a project names whoever wrote it. Nobody but their owner has a name
# under the first ones; under the others anybody may (`acme.github.com`), so those are exact.
_KNOWN = _names(
    "python.org pypi.org pythonhosted.org jupyter.org numpy.org pydata.org scipy.org pytest.org "
    "apache.org postgresql.org sqlite.org duckdb.org delta.io mysql.com mariadb.org "
    "wikipedia.org wikimedia.org w3.org ietf.org rfc-editor.org iso.org unicode.org iana.org "
    "stackoverflow.com stackexchange.com mozilla.org gnu.org kernel.org debian.org ubuntu.com "
    "astral.sh nodejs.org npmjs.com npmjs.org vuejs.org json-schema.org schemastore.org "
    "openxmlformats.org xmlsoap.org spdx.org creativecommons.org opensource.org semver.org "
    "keepachangelog.com yaml.org toml.io editorconfig.org commonmark.org docker.com git-scm.com "
    "opencollective.com"
)
_EXACT = _names(
    "github.com www.github.com docs.github.com api.github.com raw.githubusercontent.com "
    "gitlab.com microsoft.com www.microsoft.com learn.microsoft.com docs.microsoft.com "
    "marketplace.visualstudio.com code.visualstudio.com oracle.com www.oracle.com "
    "graph.microsoft.com login.microsoftonline.com "
    "docs.oracle.com google.com www.google.com medium.com youtube.com www.youtube.com"
)

_NAME = r"[A-Za-z_][\w-]{1,62}"
# before a host: a URL's scheme and login; a setting's name; `jdbc:...:@`
_AFTER_SCHEME = re.compile(r"(?:\w://|jdbc:[\w:]{1,40}@(?://)?)(?:[^\s/@\"'<>]{0,200}@)?\Z")
_SETTING = re.compile(
    r"\b(?:host|hostname|hostaddr|server|data source|address|addr|endpoint|url)"
    r"(?P<shut>[\"']?)(?P<sep>[ \t]*[:=][ \t]*)(?P<open>[\"']?)\Z",
    re.IGNORECASE,
)
_PORT_AFTER = re.compile(r":(\d{2,5})(?![\w.])")
_PORTS = _names(
    "21 22 25 80 389 443 445 636 1433 1521 1522 1526 2181 2484 3306 3389 5432 5439 6379 8000 8080 "
    "8443 8888 9000 9042 9092 9200 10000 27017 50000"
)
# a name with no dot, by what is before it
_BARE = re.compile(
    rf"(?:\w://|jdbc:[\w:]{{1,40}}@(?://)?)(?:[^\s/@\"'<>]{{0,200}}@)?(?P<url>{_NAME})(?=[:/?#\s\"'>)]|\Z)"
    r"|\b(?P<key>host|hostname|hostaddr|server|data source)(?P<shut>[\"']?)"
    rf"(?P<sep>[ \t]*[:=][ \t]*)(?P<open>[\"']?)(?P<set>{_NAME})(?![\w.(\[-])"
    rf"|(?<![\w.:@/-])(?P<ported>{_NAME})(?=:\d{{2,5}}(?![\w.]))"
    rf"|(?<!\\)\\\\(?P<unc>{_NAME})\\(?!\\)|(?<!\\)\\\\\\\\(?P<escaped>{_NAME})\\\\(?!\\)",
    re.IGNORECASE,
)
# what stands for any host or for none, and words that begin a text: `HOST = "the server"`
_NO_NAME = _names(
    "localhost host hostname server name none null true false str string "
    "the a an this that another any some no my our your its their"
)
_SCHEMES_OF_NONE = re.compile(r"\b(?:file|sqlite|memory|data)://\Z", re.IGNORECASE)
_COMMENT = re.compile(r"#|//|--|^[ \t]*\*")
_LOOK_BACK = 300  # of a line, to tell a quoted name in code


def addresses(text: str, *, code: bool = False) -> Iterator[Found]:
    """Every address in `text`: the email addresses first, then IP addresses, then hosts. A host
    inside an email address is given again as a host."""
    yield from _emails(text)
    yield from _ips(text)
    yield from _hosts(text, code)


def _emails(text: str) -> Iterator[Found]:
    at, done = text.find("@"), 0
    while at >= 0:
        local = _LOCAL_PART.search(text, max(done, at - 64), at)
        domain = _DOMAIN.match(text, at + 1)
        if local is not None and domain is not None and not _harmless(domain[0]):
            start = local.start() + len(local[0]) - len(local[0].lstrip(".'-"))
            if start < at and _ending(domain[0]) not in ("png", "jpg", "svg", "gif", "webp"):
                yield Address.EMAIL, start, domain.end()
                done = domain.end()
        at = text.find("@", at + 1)


def _ips(text: str) -> Iterator[Found]:
    for m in _IPV4.finditer(text):
        if not _VERSION_BEFORE.search(text, max(0, m.start() - 16), m.start()) and _away(m[0]):
            yield Address.IP, *m.span()
    for m in _IPV6.finditer(text):
        # `a::decade` and `12:30:45` read as one too
        if any(map(str.isdigit, m[0])) and len(m[0]) > 6 and _away(m[0]):
            yield Address.IP, *m.span()


def _away(text: str) -> bool:
    """Whether `text` is an address of another machine."""
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    return not any(address in net for net in _NOT_AWAY)


def _hosts(text: str, code: bool) -> Iterator[Found]:
    for m in _DOTTED.finditer(text):
        name = m[0].lower()
        if _harmless(name) or text.startswith("(", m.end()):
            continue
        if _placed(text, m, code) or _named(name, code and not _said(text, m.start())):
            yield Address.HOST, *m.span()
    for m in _BARE.finditer(text):
        start, end = m.span(m.lastgroup or 0)
        if _bare_host(text, m, code):
            yield Address.HOST, start, end


def _placed(text: str, m: re.Match[str], code: bool) -> bool:
    """Whether a dotted name stands where a host does."""
    before = max(0, m.start() - 260)
    if _AFTER_SCHEME.search(text, before, m.start()):
        return True
    setting = _SETTING.search(text, before, m.start())
    if setting is not None and (setting["open"] or not code) and _ending(m[0]) not in _UNSURE:
        return bool(setting["open"]) or " " not in setting["sep"]
    port = _PORT_AFTER.match(text, m.end())
    return port is not None and port[1] in _PORTS and _ending(m[0]) not in _UNSURE


def _named(name: str, variable: bool) -> bool:
    """Whether a dotted name is a host's by its ending."""
    parts = name.split(".")
    ending = parts[-1]
    if variable:
        sure = ending in _INSIDE or ending in ("com", "org")
        return len(parts) > 2 and sure and parts[0] not in ("self", "cls", "this")
    if parts[0] == "www" or ending in _INSIDE or ending in _SURE:
        return True
    return len(parts) > 2 and len(ending) == 2 and ending not in _UNSURE


def _bare_host(text: str, m: re.Match[str], code: bool) -> bool:
    """Whether a name without a dot, in one of the places of `_BARE`, is a host's."""
    where, name = m.lastgroup, m[m.lastgroup or 0].lower()
    if name in _NO_NAME or name in _KEPT_FOR_EXAMPLES:
        return False
    telling = "-" in name or any(map(str.isdigit, name))
    if where == "url":
        return not _SCHEMES_OF_NONE.search(text, max(0, m.start("url") - 12), m.start("url"))
    if where == "ported":
        port = _PORT_AFTER.match(text, m.end())
        return telling and port is not None and port[1] in _PORTS
    if where != "set" or m["open"]:
        return True
    if code and not _said(text, m.start("set")):
        return False
    # `server: the new one` is a sentence, `(HOST = dbprod)` Oracle's
    bracketed = text[m.start() - 1 : m.start()] == "("
    return telling or bracketed or m["sep"] == "="


def _said(text: str, at: int) -> bool:
    """Whether `at` is in quotes or in a comment, as its line up to there has it."""
    line = text.rfind("\n", max(0, at - _LOOK_BACK), at) + 1
    if line == 0 and at > _LOOK_BACK:
        return True  # so long a line is data
    if _COMMENT.search(text, line, at):
        return True
    return any(text.count(quote, line, at) % 2 for quote in "\"'`")


def _ending(name: str) -> str:
    return name.rpartition(".")[2].lower()


def _harmless(name: str) -> bool:
    """Whether a host gives nobody away: kept for examples, a well-known site, or no host."""
    name = name.lower()
    parts = name.split(".")
    if parts[-1] in _KEPT_FOR_EXAMPLES or ".".join(parts[-2:]) in (
        "example.com", "example.org", "example.net"
    ):  # fmt: skip
        return True
    if name in _EXACT or name in _NOT_HOSTS:
        return True
    return any(".".join(parts[n:]) in _KNOWN for n in range(len(parts) - 1))
