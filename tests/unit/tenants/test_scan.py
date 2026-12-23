"""toft.tenants.scan: what promote looks for in the text it would take to personal. The hosts,
the addresses and the credentials here are made up."""

from __future__ import annotations

import base64
import random
import string
import time
import unicodedata

import pytest

from toft.tenants.scan import STAND_IN, FindingKind, Scanner, Text

# the same in every process of a run, which name a test by its values
CHANCE = random.Random(95)


def made_up(length: int = 12) -> str:
    return "zQ7" + "".join(CHANCE.choices(string.ascii_letters + string.digits, k=length - 3))


PW = made_up()


def scan(text: str, *words: str, own: tuple[str, ...] = (), code: bool = False):
    return Scanner(own=own, words=words).scan([Text(text, code=code)])[0]


def found(text: str, *words: str, own: tuple[str, ...] = (), code: bool = False) -> list[str]:
    """Each finding as `kind:line:what matched`."""
    got = scan(text, *words, own=own, code=code)
    return [f"{one.kind.value}:{one.line}:{one.matched}" for one in got.findings]


# -- the word list -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("word", "text", "matched"),
    [
        ("Kestrel", "ask KESTREL first", "KESTREL"),
        ("ORA7", "select * from t@ora7link", "ora7"),
        ("acme", "class AcmeOrders:", "Acme"),
        ("Acme Retail", "for Acme\nRetail only", "Acme\nRetail"),
        ("Acme Retail", "-- of Acme\n-- Retail", "Acme\n-- Retail"),
        ("Acme Retail", "acme_retail_dw and more", "acme_retail"),
        ("Acme Retail", "import AcmeRetail", "AcmeRetail"),
        ("Acme Retail", "?for=Acme%20Retail&x=1", "Acme%20Retail"),
        ("legacy-dw", "LEGACY_DW.ORDERS", "LEGACY_DW"),
        ("Nestlé", "from NESTLE_DW", "NESTLE"),
        ("Nestlé", unicodedata.normalize("NFD", "von Nestlé an"), "Nestlé"),
        ("Nestle", "von Nestlé an", "Nestlé"),
        ("Nestlé", "?q=Nestl%C3%A9", "Nestl%C3%A9"),
        ("Nestlé", r'{"for": "Nestl\u00e9"}', r"Nestl\u00e9"),
        ("Straße", "STRASSE 7", "STRASSE"),
        ("ORA7", "OR\u200bA7", "OR\u200bA7"),  # a zero-width space from a chat
        ("ORA7", "ＯＲＡ７", "ＯＲＡ７"),
        ("東京電力", "は東京電力の", "東京電力"),
        ("C&A", "at C&A now", "C&A"),
        ("ab", "a table", "ab"),
    ],
)
def test_a_word_is_found_however_it_is_written(word: str, text: str, matched: str) -> None:
    got = scan(text, word)
    assert [(one.kind, unicodedata.normalize("NFC", one.matched)) for one in got.findings] == [
        (FindingKind.WORD, unicodedata.normalize("NFC", matched))
    ]


def test_every_place_of_a_word_is_a_finding_of_its_own() -> None:
    assert found("ora7 ora7\n\nORA7x", "ORA7") == ["word:1:ora7", "word:1:ora7", "word:3:ORA7"]


@pytest.mark.parametrize(
    ("word", "text"),
    [
        ("Kestrel", "a kestre of birds"),
        ("C&A", "a cat in a can"),  # its letters alone are in every text
        ("Acme Retail", "Acme sells, and Retail too"),
        ("%41", "nothing"),
    ],
)
def test_a_word_that_is_not_there_is_not_found(word: str, text: str) -> None:
    assert found(text, word) == []


def test_the_longest_word_is_the_one_told() -> None:
    assert found("of Acme Retail", "Acme", "Acme Retail") == ["word:1:Acme Retail"]


def test_a_place_in_a_long_word_says_the_word_around_it() -> None:
    (one,) = scan("from CNDR_ERP.stock s", "CNDR").findings
    assert (one.matched, one.around) == ("CNDR", "CNDR_ERP.stock")
    (one,) = scan("the CNDR list", "CNDR").findings
    assert one.around is None


# -- the tenant's own name ----------------------------------------------------------------------


def test_the_tenants_names_are_found_as_its_words_are() -> None:
    own = ("acme", "Acme Retail")
    assert found("AcmeOrders of ACME-RETAIL", own=own) == ["tenant:1:Acme", "tenant:1:ACME-RETAIL"]


def test_a_name_of_two_letters_is_looked_for_as_a_word_alone_and_it_says_so() -> None:
    scanner = Scanner(own=("ab", "AB"), words=())
    assert scanner.short == ("ab",)
    (got,) = scanner.scan([Text("a table about ab, AB_ORDERS, ab7 and db-ab")])
    assert [one.matched for one in got.findings] == ["ab", "AB", "ab", "ab"]
    assert Scanner(own=("acme",), words=("ab",)).short == ()  # a word of the list warned already


# -- addresses ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("to ann.lee+dw@corp-mail.internal.", "email:1:ann.lee+dw@corp-mail.internal"),
        ("mailto:ann%40corpmail.io", "email:1:ann%40corpmail.io"),
        ("at 10.20.30.40:1521", "ip:1:10.20.30.40"),
        ("net 172.16.0.0/12", "ip:1:172.16.0.0"),
        ("x\nis fd12:3456:789a::1 now", "ip:2:fd12:3456:789a::1"),
        ("on db01.corp.internal", "host:1:db01.corp.internal"),
        ("see https://wiki.bigcorp.com/x", "host:1:wiki.bigcorp.com"),
        ("the bigcorp.com page", "host:1:bigcorp.com"),
        ("ask dwh.bigcorp.de", "host:1:dwh.bigcorp.de"),
        ("http://intranet/wiki", "host:1:intranet"),
        ("host=dbprod, on port 1521", "host:1:dbprod"),
        ("(ADDRESS=(PROTOCOL=TCP)(HOST = dbprod)(PORT=1521))", "host:1:dbprod"),
        ("Host: db-prod-01", "host:1:db-prod-01"),
        ("jdbc:oracle:thin:@dbprod:1521:DWH", "host:1:dbprod"),
        ("is dbprod01:1521 up", "host:1:dbprod01"),
        (r"copy \\files01\share\x.csv", "host:1:files01"),
        ("nas.local has it", "host:1:nas.local"),
    ],
)
def test_an_address_is_found_with_its_line(text: str, expected: str) -> None:
    assert found(text) == [expected]


@pytest.mark.parametrize(
    "text",
    [
        "see docs.python.org/3, https://github.com/x/y and duckdb.org",
        "localhost, http://localhost:8000, 127.0.0.1 and ::1",
        "ann@example.com at db.example.com, or db.example",
        "192.0.2.17 stands for any address",
        'version = "20.0.0.76" and "version": "1.2.3.4"',
        "Oracle version 19.3.0.0, pkg==1.2.3.4 and v2.10.0.1",
        "toft.core.sql, file.name, os.path, df.info() and README.md",
        "run.py:42 and conftest.py:7, at 12:30:45",
        "a::text and std::vector and x[1::2]",
        "@pytest.fixture and icon@2x.png",
        "host=localhost and server: the new one",
        "asp.net and java.io",
        "orders.csv.gz and dump.sql.xz",
        r"re.compile('\\d+\\w')",
        "git@github.com:x/y.git",
        "chapter 1.2.3, table 4.5",
        "sum(l.amt * x.eur_rate) as e.g. this, i.e. that",
    ],
)
def test_what_only_looks_like_an_address_is_left(text: str) -> None:
    assert found(text) == []


@pytest.mark.parametrize("instead", ["the server", "its source", "another word", "db.example"])
@pytest.mark.parametrize(
    "place",
    [
        'HOST = "{}"',
        "server={}",
        "(HOST = {})",
        '{{"host": "{}"}}',
        "pg://{}/x",
        "\\\\{}\\x",
        "{}:1521",
    ],
)
def test_the_words_put_in_an_address_s_place_are_not_found_again(place: str, instead: str) -> None:
    assert found(place.format(instead)) == found(place.format(instead), code=True) == []


@pytest.mark.parametrize(
    "text",
    [
        "host = config.host",
        "connect(host=host, server=self.server.name)",
        "Path.home() / threading.local()",
        "url = self.api.net",
        "self.assertEqual(a.b.de, 1)",
        "def f(host: str, server: Server) -> None: ...",
    ],
)
def test_code_that_names_an_address_holds_none(text: str) -> None:
    assert found(text, code=True) == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('HOST = "dbprod"', "host:1:dbprod"),
        ('URL = "https://api.bigcorp.io/v1"', "host:1:api.bigcorp.io"),
        ("x = 1  # on db01.corp.internal", "host:1:db01.corp.internal"),
        ('"""\nReads db01.dwh.bigcorp.com.\n"""', "host:2:db01.dwh.bigcorp.com"),
        ('IP = "10.1.2.3"', "ip:1:10.1.2.3"),
    ],
)
def test_code_that_holds_an_address_says_so(text: str, expected: str) -> None:
    assert found(text, code=True) == [expected]


def test_one_place_is_one_finding() -> None:
    """An address that holds the tenant's name is told once, as what it is."""
    assert found("ann@acme.bigcorp.com", "bigcorp", own=("acme",)) == [
        "email:1:ann@acme.bigcorp.com"
    ]


# -- credentials --------------------------------------------------------------------------------


def test_a_credential_says_its_kind_and_is_covered() -> None:
    got = scan(f"a\nIts password: {PW}\n")
    assert [(f.kind, f.line, f.matched) for f in got.findings] == [
        (FindingKind.CREDENTIAL, 2, "password")
    ]
    assert got.text == "a\nIts password: ‹password, covered›\n"
    assert PW not in repr(got)


def test_a_credential_that_stands_elsewhere_too_is_covered_there() -> None:
    """In another text as well, also URL-encoded, and out of a connection string."""
    texts = [
        Text(f"scott/{PW}@db01/DWH"),
        Text(f"then type {PW}, or ?p={PW}"),
        Text(f"password: hunter\nask the hunter about hunters, {base64.b64encode(b'x').decode()}"),
    ]
    first, second, third = Scanner(own=(), words=()).scan(texts)
    assert first.text == "‹connection string, covered›"
    assert second.text == "then type ‹password, covered›, or ?p=‹password, covered›"
    assert [f.kind for f in second.findings] == [FindingKind.CREDENTIAL] * 2
    assert third.text.startswith(
        "password: ‹password, covered›\nask the ‹password, covered› about hunters,"
    )


def test_a_key_of_many_lines_is_covered_and_the_lines_keep_their_numbers() -> None:
    lines = ["-----BEGIN " + "PRIVATE KEY-----", *(made_up(64) for _ in range(5))]
    key = "\n".join([*lines, "-----END " + "PRIVATE KEY-----"])
    got = scan(f"a\n{key}\nORA7", "ORA7")
    assert [(f.kind.value, f.line) for f in got.findings] == [("credential", 2), ("word", 9)]
    assert got.text.splitlines()[1] == "‹private key, covered›"
    assert got.text.count("\n") == 8
    assert not any(line in got.text for line in key.splitlines())


def test_nothing_of_a_credential_is_told_as_something_else() -> None:
    """A password that looks like an address, or holds a word of the list, is a password."""
    got = scan(f"password={PW}@corp.internal, token={PW}Kestrel", "Kestrel")
    assert [f.kind for f in got.findings] == [FindingKind.CREDENTIAL] * 2
    assert "corp" not in got.text + "".join(f.matched for f in got.findings)


def test_a_cover_left_in_a_copy_is_a_finding() -> None:
    assert found("Its password: ‹password, covered›") == ["credential:1:password"]
    assert found("‹access token, covered›") == ["credential:1:access token"]


# -- places, sizes ------------------------------------------------------------------------------


def test_each_finding_says_where_it_is_in_the_text_as_covered() -> None:
    text = f"é password={PW}\r\nto ORA7 at 10.1.2.3, Nestle\u0301"
    got = scan(text, "ORA7", "Nestlé")
    shown = [got.text[f.start : f.end] for f in got.findings]
    assert shown == ["‹password, covered›", "ORA7", "10.1.2.3", "Nestle\u0301"]
    assert [f.line for f in got.findings] == [1, 2, 2, 2]


def test_a_text_with_nothing_is_given_back_as_it_was() -> None:
    text = "\ufeffa\r\n\tb \x00 é\u2028\n\n"
    got = scan(text, "ORA7", own=("acme",))
    assert (got.text, got.findings) == (text, ())


def test_many_words_and_a_long_text_take_seconds() -> None:
    chance = random.Random(95)
    letters = string.ascii_lowercase
    words = ["".join(chance.choices(letters, k=9)) for _ in range(1000)]
    lines = [" ".join("".join(chance.choices(letters, k=6)) for _ in range(12)) for _ in range(900)]
    text = "\n".join([*lines * 12, words[500]])  # 1 MB
    start = time.perf_counter()
    assert len(found(text, *words, own=("acme",))) == 1
    assert time.perf_counter() - start < 20


@pytest.mark.parametrize(
    "unit", ["a.", "@", "a@b.", "1.", ":", "//a", "\\\\a", "ab ", "é", "host="]
)
def test_a_hostile_text_takes_no_longer_than_its_length(unit: str) -> None:
    start = time.perf_counter()
    scan(unit * (100_000 // len(unit)), "ab cd", own=("ab",))
    assert time.perf_counter() - start < 15  # squared, it would be minutes


def test_what_toft_wrote_is_passed_by_and_what_stands_beside_it_is_not() -> None:
    text = '"table": "table of table_1"'
    own = Text(text, own=lambda text: [(1, 6)])
    found = Scanner([], ["table"]).scan([own])[0].findings
    assert [(f.start, f.around) for f in found] == [(10, None), (19, "table_1")]


@pytest.mark.parametrize("code", [False, True])
@pytest.mark.parametrize(
    "where",
    ["{}", "password: {}", "db_password = '{}'", "PWD={};Server=x", "postgresql://u:{}@db/x",
     "Authorization: Basic {}", "scott/{}@orcl", 'IDENTIFIED BY "{}"', "--password {}",
     "curl -u me:{}", "x-api-key: {}"],
)  # fmt: skip
def test_what_stands_in_for_a_credential_is_never_one(where: str, code: bool) -> None:
    text = where.format(STAND_IN)
    assert Scanner(["acme"], []).scan([Text(text, code)])[0].findings == ()
