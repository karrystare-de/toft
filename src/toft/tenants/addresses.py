"""Email addresses, IP addresses and hostnames in a text.

Many things look like a hostname: `file.name`, `toft.core.sql`, `df.info`. So a dotted name is
one by its ending (`.internal`, or a top-level domain there is) or by its place (`https://NAME`,
`NAME:1521`, `host=NAME`), and one without a dot by its place alone, `ann@NAME` too. An ending that
a file or an attribute has as well (`main.py`, `orders.date`) tells of a host only after a name
hosts have (`db.acme.id`), and no ending does after what code calls things (`self.it`). In `code` a
dotted name outside quotes and comments is a variable's, unless it has three parts and a sure
ending.

None is found where there is nothing to give away: this machine (`localhost`, `127.0.0.1`), what
is kept for examples (`example.com`, `192.0.2.17`), and the well-known sites that documents and
projects name (`docs.python.org`, `github.com`)."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterator
from enum import StrEnum

from toft.tenants.toplevel import TOP_LEVEL
from toft.tenants.values import said_in_code, words


class Address(StrEnum):
    EMAIL = "email"
    IP = "ip"
    HOST = "host"


type Found = tuple[Address, int, int]

_LOCAL_PART = re.compile(r"[\w.+'-]{1,64}\Z")
_DOMAIN = re.compile(r"(?:[\w-]{1,63}\.){1,8}[^\W\d_]{2,63}(?![\w-])")

_IPV4 = re.compile(r"(?<![\w.-])\d{1,3}(?:\.\d{1,3}){3}(?!\.?\w|-\w)")
# what stands before a version that reads as an address: `pkg==1.2.3.4`, `version 19.3.0.0`
_VERSION_BEFORE = re.compile(
    r"(?:[=<>~!]=|[<>]|\bv|\b(?:version|release|ver)\b\.?[\"']?[ \t]*[=:]?[ \t]*[\"']?)\Z", re.I
)
_IPV6 = re.compile(r"(?<![\w:.])[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![\w:])")
_TWO_COLONS = re.compile(r":[0-9A-Fa-f]{0,4}:")  # each has, and few texts
_NOT_AWAY = tuple(
    ipaddress.ip_network(net)
    for net in (
        "127.0.0.0/8", "0.0.0.0/32", "255.255.255.255/32",
        "192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24",  # for examples
        "2001:db8::/32",
    )
)  # fmt: skip
# the networks that IPv6 addresses are in: `a::decade` and `12::30` read as one too, of none
_IPV6_NETWORKS = tuple(
    ipaddress.ip_network(net) for net in ("2000::/3", "fc00::/7", "fe80::/10", "ff00::/8")
)

_DOTTED = re.compile(
    r"(?<![\w.-])(?:[\w-]{1,63}\.){1,10}(?:xn--[A-Za-z0-9-]{2,59}|[^\W\d_]{2,63})(?![\w-])(?!\.\w)"
)
# endings that are a network's own: nobody else's names have them
_INSIDE = words("local lan internal intra intranet corp localdomain")
# top-level domains that end a file as well, or are an attribute's or an operation's name
_ALSO_FILES = words("py md sh rs pl tf zip so ps mk cc ml mm pm mov java properties map in cab gz")
_ALSO_NAMES = words(
    "abc auto bar build call case center channel claims click codes compare contact data date day "
    "directory docs doctor download email events exchange fail family final foo help host id int "
    "link menu name new next now one open page parts phone pid pin ping place play plus post prod "
    "read report rest review room run safe sale save search seek select shell show store stream "
    "style tab target text today tools top total video watch web win windows zone ms storage jobs "
    "direct repair work is to"
)
# what code and SQL call things, and hosts are not called: `df.info`, `self.it`, `o.at`
_RECEIVERS = words(
    "self cls this that log logger logging row col page node event item user req res request "
    "response app ctx args cfg conf config settings options opts np pd plt str obj val value "
    "window document element target data table frame index parser session client result np math "
    "the see and not"
)
# how the first part of a host's name is often called
_LABELS = words(
    "www db api app apps auth cdn chat ci confluence data dev dns docs ftp git gitlab help host "
    "imap intra intranet jenkins jira ldap login mail mx ns ora oracle pg portal prod proxy qa "
    "registry remote repo server sftp share smtp sql srv ssh sso stage staging support test uat "
    "vault vpn web webmail wiki"
)
_COMMON = words("com org net edu gov mil io eu de fr nl ch uk cloud")  # after `x.` too
_NOT_HOSTS = frozenset({"asp.net", "vb.net", "ado.net", "ml.net", "java.io", "sys.io", "socket.io"})
_KEPT_FOR_EXAMPLES = ("example", "test", "invalid", "localhost")

# Sites that a document or a project names whoever wrote it. Nobody but their owner has a name
# under the first ones; under the others anybody may (`acme.github.com`), so those are exact.
_KNOWN = words(
    "python.org pypi.org pythonhosted.org jupyter.org numpy.org pydata.org scipy.org pytest.org "
    "apache.org postgresql.org sqlite.org duckdb.org delta.io mysql.com mariadb.org "
    "wikipedia.org wikimedia.org w3.org ietf.org rfc-editor.org iso.org unicode.org iana.org "
    "stackoverflow.com stackexchange.com mozilla.org gnu.org kernel.org debian.org ubuntu.com "
    "astral.sh nodejs.org npmjs.com npmjs.org vuejs.org json-schema.org schemastore.org "
    "openxmlformats.org xmlsoap.org spdx.org creativecommons.org opensource.org semver.org "
    "keepachangelog.com yaml.org toml.io editorconfig.org commonmark.org docker.com git-scm.com "
    "opencollective.com"
)
_EXACT = words(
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
_AT_AUTHORITY, _SETS = ("/", "@"), (":", "=")  # the last character of the two
_PORT_AFTER = re.compile(r":(\d{2,5})(?![\w.])")
_PORTS = words(
    "21 22 25 80 389 443 445 636 1433 1521 1522 1526 2181 2484 3306 3389 5432 5439 6379 8000 8080 "
    "8443 8888 9000 9042 9092 9200 10000 27017 50000"
)
# ports of a database, of files and of mail, which tell of a host whatever it is called; the
# small ones are numbers of anything too (`line:22`), so the name has to say something as well
_TELLING_PORTS = words(
    "990 993 995 1433 1434 1521 1522 1526 1527 1575 2049 2222 2483 2484 3050 3306 3307 5000 5432 "
    "5433 5439 6379 6432 7687 9030 9042 9200 11211 27017 27018 33060 50000 50001"
)
_SMALL_PORTS = words("21 22 25 110 143 389 445 465 587 636")
_SERVES = re.compile(
    r"srv|serv|host|db|sql|ora|ftp|mail|smtp|imap|pop|ldap|ssh|file|nas|node|vm|dwh"
)
# A name with no dot, by what is beside it. Each begins with a character that is rare in a text,
# so that it is tried only there; the name before a port is looked for backwards from it.
_BESIDE = (
    re.compile(
        r"(?::(?<=\w:)//|jdbc:[\w:]{1,40}@(?://)?)(?:[^\s/@\"'<>]{0,200}@)?"
        rf"(?P<url>{_NAME})(?=[:/?#\s\"'>)]|\Z)"
    ),
    re.compile(
        r"[hHsSdD](?:(?<!\w.)(?i:(?<=h)ost(?:name|addr)?|(?<=s)erver|(?<=d)ata source))"
        r"(?P<shut>[\"']?)(?P<sep>[ \t]{0,40}[:=][ \t]{0,40})(?P<open>[\"']?)"
        rf"(?P<set>{_NAME})(?![\w.(\[-])"
    ),
    re.compile(rf"@(?<=[\w›.+-]@)(?P<at>{_NAME})(?![\w.@(\[=-])"),
    re.compile(rf"\\\\\\\\(?<![\\\w]\\\\\\\\)(?P<escaped>{_NAME})\\\\(?!\\)"),
)
# the host of a share; its backslash and the letter behind it are no line break: `\\files01\new`
_SHARE = re.compile(rf"\\\\(?<![\\\w]\\\\)(?P<unc>{_NAME})\\(?!\\)")
_PORT = re.compile(r":(?P<port>\d{2,5})(?![\w.])")
_PORTED = re.compile(rf"(?<![\w.:@/-]){_NAME}\Z")
# what stands for any host or for none, and words that begin a text: `HOST = "the server"`
_NO_NAME = words(
    "localhost host hostname server name none null true false str string "
    "the a an this that another any some no my our your its their "
    "port line page row col column item step count timeout user domain source word database machine"
)
# after the `@` of a package, a workflow or an image: `checkout@v4`, `node@latest`, `x@0a1b2c3`
_TAG = re.compile(
    r"v?\d[\w.+-]*|sha\d+|latest|main|master|next|beta|alpha|canary|stable|dev(?:elop)?|rc\d*"
    r"|head|trunk|edge|lts|nightly|[0-9a-f]{7,64}",
    re.IGNORECASE,
)
_SCHEMES_OF_NONE = re.compile(r"\b(?:file|sqlite|memory|data)://\Z", re.IGNORECASE)


# a line break or a tab as a string writes it. `\\nas01` is none: its backslashes are a pair
_BREAK = re.compile(r"(?<!\\)((?:\\\\)*)\\[nrt]")


def addresses(text: str, *, code: bool = False) -> Iterator[Found]:
    """Every address in `text`: the email addresses first, then IP addresses, then hosts. A host
    inside an email address is given again as a host."""
    # `\n10.20.30.9` in a string: its `n` is no letter of what stands behind it
    plain = _BREAK.sub(r"\1  ", text) if "\\" in text else text
    yield from _emails(plain)
    yield from _ips(plain)
    yield from _hosts(plain, code)
    for m in _SHARE.finditer(text):
        if not _stands_for_any(m["unc"]):
            yield Address.HOST, *m.span("unc")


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
    for m in _IPV6.finditer(text) if _TWO_COLONS.search(text) else ():
        if _away(m[0]):
            yield Address.IP, *m.span()


def _away(text: str) -> bool:
    """Whether `text` is an address of another machine."""
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    if address.version == 6 and not any(address in net for net in _IPV6_NETWORKS):
        return False
    return not any(address in net for net in _NOT_AWAY)


def _hosts(text: str, code: bool) -> Iterator[Found]:
    for m in _DOTTED.finditer(text):
        name = m[0].lower()
        if _harmless(name) or text.startswith(("(", "["), m.end()):
            continue
        if _placed(text, m, code) or _named(m[0], code and not said_in_code(text, m.start())):
            yield Address.HOST, *m.span()
    for beside in _BESIDE:
        for m in beside.finditer(text):
            if _bare_host(text, m, code):
                yield Address.HOST, *m.span(m.lastgroup or 0)
    for m in _PORT.finditer(text):
        name = _PORTED.search(text, max(0, m.start() - 64), m.start())
        if name is not None and _on_a_port(text, name, m["port"], code):
            yield Address.HOST, *name.span()


def _placed(text: str, m: re.Match[str], code: bool) -> bool:
    """Whether a dotted name stands where a host does."""
    before = max(0, m.start() - 260)
    last = text[m.start() - 1 : m.start()]
    if last in _AT_AUTHORITY and _AFTER_SCHEME.search(text, before, m.start()):
        return True
    beside = text[max(0, m.start() - 60) : m.start()]
    sets = beside.rstrip(" \t\"'")[-1:] in _SETS
    setting = _SETTING.search(beside) if sets else None
    if setting is not None and (setting["open"] or not code) and _ending(m[0]) not in _ALSO_FILES:
        return bool(setting["open"]) or " " not in setting["sep"]
    port = _PORT_AFTER.match(text, m.end())
    return port is not None and port[1] in _PORTS and _ending(m[0]) not in _ALSO_FILES


def _named(written: str, variable: bool) -> bool:
    """Whether a dotted name is a host's by its ending."""
    name = written.lower()
    first, *middle, ending = name.split(".")
    if variable:
        sure = ending in _INSIDE or ending in ("com", "org")
        return bool(middle) and sure and first not in _RECEIVERS
    if first == "www" or ending in _INSIDE:
        return True
    if (ending if ending.isascii() else _in_ascii(ending)) not in TOP_LEVEL or (
        written[-1].islower() and not written.endswith(ending)
    ):
        return False  # none there is, or a sentence's end and the next one's start: `there.It`
    if ending in _ALSO_FILES or ending in _ALSO_NAMES:
        return bool(middle) and first in _LABELS
    if first in _LABELS and middle:
        return True
    return first not in _RECEIVERS and (len(first) > 2 or len(middle) > 1 or ending in _COMMON)


def _bare_host(text: str, m: re.Match[str], code: bool) -> bool:
    """Whether a name without a dot, in one of the places of `_BESIDE`, is a host's."""
    where, name = m.lastgroup, m[m.lastgroup or 0]
    if _stands_for_any(name):
        return False
    if where == "url":
        return not _SCHEMES_OF_NONE.search(text, max(0, m.start("url") - 12), m.start("url"))
    if where == "at":
        return _logged_in(text, m, code)
    if where != "set" or m["open"]:
        return True
    if code and not said_in_code(text, m.start("set")):
        return False
    # `server: the new one` is a sentence, `(HOST = dbprod)` Oracle's
    bracketed = text[m.start() - 1 : m.start()] == "("
    return _telling(name) or bracketed or m["sep"] == "="


def _on_a_port(text: str, name: re.Match[str], port: str, code: bool) -> bool:
    """Whether a name before a `:` and a number (`oradb:1521`) is a host's."""
    if _stands_for_any(name[0]):
        return False
    if _telling(name[0]):
        return port in _PORTS or port in _TELLING_PORTS or port in _SMALL_PORTS
    if code and not said_in_code(text, name.start()):
        return False
    if port in _SMALL_PORTS:
        return _SERVES.search(name[0].lower()) is not None
    return port in _TELLING_PORTS


def _telling(name: str) -> bool:
    return "-" in name or any(map(str.isdigit, name))


def _stands_for_any(name: str) -> bool:
    return name.lower() in _NO_NAME or name.lower() in _KEPT_FOR_EXAMPLES


def _logged_in(text: str, m: re.Match[str], code: bool) -> bool:
    """Whether what stands after an `@` is a host (`ann@oradb`, or a link to a database), and no
    version or branch (`checkout@v4`)."""
    at = m.start("at") - 1
    before = _USER.search(text, max(0, at - 64), at)
    if is_tag(m["at"]) or before is None or before[0].isdecimal():
        return False
    if text[before.start() - 1 : before.start()] in ("/", "@"):
        return False
    if not code or said_in_code(text, at):
        return True
    return m["at"].isupper() and len(m["at"]) > 3


_USER = re.compile(r"[\w.+-]{1,64}\Z|›\Z")


def is_tag(name: str) -> bool:
    """Whether `name`, after an `@`, is a version, a branch or a digest."""
    return _TAG.fullmatch(name) is not None


def _ending(name: str) -> str:
    return name.rpartition(".")[2].lower()


def _in_ascii(label: str) -> str:
    return f"xn--{label.encode('punycode').decode('ascii')}"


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
