"""toft.tenants.scan: what promote looks for in the text it would take to personal. The hosts,
the addresses and the credentials here are made up."""

from __future__ import annotations

import base64
import json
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
        ("ORA7", "select * from t_ora7link", "ora7"),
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
        ("Nestlé", r"b = 'Nestl\xe9'", r"Nestl\xe9"),
        ("Nestlé", r"b'Nestl\xc3\xa9'", r"Nestl\xc3\xa9"),
        ("Nestlé", r'"Nestl\U000000e9"', r"Nestl\U000000e9"),
        ("Nestlé", r"'Nestl\u{e9}'", r"Nestl\u{e9}"),
        ("Nestlé", r'"{\"for\": \"Nestl\\u00e9\"}"', r"Nestl\\u00e9"),
        ("Nestlé", "Nestl&eacute; dw", "Nestl&eacute;"),
        ("Acme Retail", "Acme&nbsp;Retail", "Acme&nbsp;Retail"),
        ("Acme Retail", "&#65;cme&#x20;Retail", "&#65;cme&#x20;Retail"),
        ("Acme Retail", "| Acme<br>Retail |", "Acme<br>Retail"),
        ("Acme Retail", "?for=Acme%2520Retail", "Acme%2520Retail"),
        ("Acme Retail", "?for=Acme%252520Retail", "Acme%252520Retail"),
        ("Acme Retail", "of Ac-\nme Retail", "Ac-\nme Retail"),
        ("Acme Retail", "-- of Acme Re-\n-- tail", "Acme Re-\n-- tail"),
        ("Acme & Co", "by Acme &amp; Co now", "Acme &amp; Co"),
        ("Acme Retail", "Ac**me** Retail", "Ac**me** Retail"),
        ("Nestlé", r'"Nestl\303\251.sql"', r"Nestl\303\251"),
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
        *(
            (f"on {name} now", f"host:1:{name}")
            for name in (
                "db.corpmail.pl",
                "intra.corpmail.it",
                "corpmail.info",
                "corpmail.shop",
                "corpmail.app",
                "corpmail.at",
                "www.corpmail.bank",
                "db.corpmail.id",
                "corpmail.co.uk",
                "a.b.corpmail.city",
                "corpmail.gmbh",
                "xn--crpmail-q4a.de",
            )
        ),
        ("oradb:1521/x is up", "host:1:oradb"),
        ("ORADB7:1434", "host:1:ORADB7"),
        ("sftpsrv:22, mailsrv:587", "host:1:sftpsrv host:1:mailsrv"),
        ("ssh ann@oradb", "host:1:oradb"),
        ("SELECT * FROM orders@ORADB7", "host:1:ORADB7"),
        ("is fd12::7 up", "ip:1:fd12::7"),
        ("[fdab::beef]:80", "ip:1:fdab::beef"),
        ("at fe80::1ff:fe23", "ip:1:fe80::1ff:fe23"),
    ],
)
def test_an_address_is_found_with_its_line(text: str, expected: str) -> None:
    assert " ".join(found(text)) == expected


@pytest.mark.parametrize("before", ["\n", "\r\n", "\t"])
@pytest.mark.parametrize(
    ("text", "matched"),
    [
        ("ops@halde.internal", ["ops@halde.internal"]),
        ("10.20.30.9 is it", ["10.20.30.9"]),
        ("fd12::7 is it", ["fd12::7"]),
        ("db7.orders.internal", ["db7.orders.internal"]),
        ("reports.corp.internal:1521", ["reports.corp.internal"]),
        ("host=db7", ["db7"]),
        ("oradb:1521", ["oradb"]),
        (r"\\filer\reports", ["filer"]),
        (r"\\nas01.corp.internal\x", ["nas01.corp.internal"]),
        ("example.com, tim@example.com", []),
    ],
)
def test_an_address_is_found_behind_a_line_break_that_a_string_writes(
    text: str, matched: list[str], before: str
) -> None:
    """An SQL text in a pipeline's document, or in a preset's params: `\\n10.20.30.9`."""
    for given in (f"ask{before}{text}", json.dumps(f"ask{before}{text}")):
        assert [f.matched for f in scan(given).findings] == matched, given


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
        "main.py, readme.md, build.sh, lib.rs, query.pl, main.tf, a.zip and libx.so",
        "SELECT o.id, o.at, c.name, c.city, o.date, dw.orders.id, dw.customer.phone FROM o",
        "self.it, log.info, df.info, cls.app and self.app",
        "line:22, page:110, port:5432, row:143 and step:25",
        "actions/checkout@v4, node@latest, uses: x@main and @dataclass",
        "@types/node@18 and icon@2x and user@host",
        "a::b, dead::beef, std::move, x::date and 12::30",
        "raw.data, orders.total and toft.core.name",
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
        "x = a@b + left@right",
        "return row.info, page.link, response.app",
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


@pytest.mark.parametrize("host", ["files.corpmail.de", "10.20.30.40", "oradb", "[fd12::7]"])
@pytest.mark.parametrize("before", ["sftp ", "", "from `", "scp x.csv "])
def test_the_password_of_a_login_is_covered_and_its_host_is_a_finding(
    host: str, before: str
) -> None:
    got = scan(f"{before}etl:{PW}@{host}:/in")
    assert got.text == f"{before}etl:‹password, covered›@{host}:/in"
    assert [(f.kind.value, f.matched) for f in got.findings] == [
        ("credential", "password"),
        ("ip" if host[-1] in "0]" else "host", host.strip("[]")),
    ]


def test_the_password_of_a_login_may_hold_any_mark_and_is_covered_elsewhere() -> None:
    odd = f"{PW}@x:y/&{PW[::-1]}"
    got = scan(f"etl:{odd}@oradb\nthen {odd}")
    assert got.text == "etl:‹password, covered›@oradb\nthen ‹password, covered›"


@pytest.mark.parametrize(
    "text",
    [
        "mailto:ann.lee@example.com", "Contact:ann@example.com", "at 10:30@noon",
        "python:3.12@sha256:0a1b2c3d4e5f", "npm:@types/node@18",
        "jdbc:oracle:thin:@localhost:1521:x",
        "user:password@host", "etl:${PW}@localhost", "a:b@localhost",
    ],
)  # fmt: skip
def test_what_only_looks_like_a_login_is_none(text: str) -> None:
    assert found(text) == []


# a password's name and its value, whatever stands between them; all of it is covered
BETWEEN = [
    "**Password:** {}", "**Password**: {}", "__Password__ : {}", "`password`: {}",
    "`password`: `{}`",
    "| password | {} |", "| **Password** | `{}` | x |", "password | {}",
    "| user | password | host |\n|---|:---:|---|\n| ann | {} | x |", "pw: {}", "PW = {}", "* pw={}",
    "db_pw: {}", "Passwort: {}", "Kennwort = {}", "Das Passwort lautet {}", "Passphrase: {}",
    "password1 = '{}'", "DB_PASSWORD_PROD={}", "PASSWORD_OLD: {}", "dbpass={}", "userPassword: {}",
    'cfg["password"] = "{}"', 'os.environ["DB_PASSWORD"] = "{}"', "password => '{}'",
    "password := '{}'",
    "password -> {}", "Password \u2192 {}", "Password \u2013 {}", "Password - {}", "password is {}",
    "ALTER USER etl WITH PASSWORD '{}'", "CREATE ROLE x ENCRYPTED PASSWORD '{}'", "-- password {}",
    "# old password was {}", "--password {}", "machine x login r password {}",
    "<password>{}</password>", "<db:password type='x'> {} </db:password>",
    '<add key="Password" value="{}"/>',
    '{{"name": "DB_PASSWORD", "value": "{}"}}', "- name: DB_PASSWORD\n  value: {}",
    "password:\n\n    {}", "**Password:**\n{}", "Password:\n```\n{}\n```", "Password (reader): {}",
    "DB password for the reader: {}", "\u201cpassword\u201d: \u201c{}\u201d", "password%3D{}",
    "Password\uff1a{}",
    "password = (\n    '{}'\n)", 'password = """{}"""', 'password = os.getenv("X", "{}")',
    'setPassword("{}")', "sshpass -p {} ssh x", "mysql -ureader -p{} shop", "curl -u reader:{} x",
    "sqlplus reader/{}", "Password\u00a0: {}", "Pass\u00adword: {}", "password: |\n  {}",
    '\\"password\\": \\"{}\\"', 'ConvertTo-SecureString "{}" -AsPlainText',
]  # fmt: skip


@pytest.mark.parametrize(
    "password", [PW, f"{PW[:5]}&x;{PW[5:]}", f"{PW[:6]}-#!{PW[6:]}"], ids=["plain", "marks", "more"]
)
@pytest.mark.parametrize("between", BETWEEN)
def test_a_password_is_found_whatever_stands_between_it_and_its_name(
    between: str, password: str
) -> None:
    got = scan(between.format(password))
    assert [f.kind.value for f in got.findings] == ["credential"], got.text
    assert password[-5:] not in got.text and password[:5] not in got.text


@pytest.mark.parametrize(
    "line",
    [
        'os.environ["DB_PASSWORD"] = "{}"', 'cfg["password"] = "{}"', "password1 = '{}'",
        'pw = "{}"',
        "# old password was {}", 'cur.execute("ALTER USER x WITH PASSWORD \'{}\'")',
        'password = """{}"""',
        'password = os.getenv("X", "{}")', "password = (\n    '{}'\n)", 'def f(password="{}"):',
        "ALTER USER x WITH PASSWORD '{}'", 'pw = cfg.get("X") or "{}"', 'token = env.X || "{}"',
        'connect(user="a", password="{}")', 'keyring.set_password("svc", "ann", "{}")',
        "x = 'etl:{}@oradb'",
    ],
)  # fmt: skip
def test_a_password_in_code_is_found(line: str) -> None:
    got = scan(line.format(PW), code=True)
    assert FindingKind.CREDENTIAL in [f.kind for f in got.findings] and PW not in got.text


@pytest.mark.parametrize(
    "text",
    [
        "password: string", "| password | varchar(30) |", "| password | CHAR | yes |", "password:",
        "password: <your password>", "**Password:** `<your password>`", "password = ${{PW}}",
        "pw: ''",
        "| password | |", "| user | password |\n|---|---|\n| ann | `<from the vault>` |",
        "The password is kept in the vault.",
        "A password policy, a password manager, the password field.",
        "| password | The password of the login, never written here |", "Password - see the vault",
        "password_length: 12", "PASSWORD_FILE=/run/secrets/x", "passwords: never here",
        "secretary: Ann",
        "tokenizer: cl100k", "max_tokens = 4096", "token_type: bearer", "bypass: yes1234",
        "pass: 12, fail: 3",
        "<password></password>", "toft vault add <password> <host>", "GRANT x WITH PASSWORD :pw",
        "password sha256 and token utf8", '["user", "password", "name"]', "--password -",
        "--password $PW",
        "has_password: true", "SELECT password, host1 FROM users", "WHERE password = :pw",
    ],
)  # fmt: skip
def test_a_password_that_is_only_named_is_none(text: str) -> None:
    assert found(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "password: str",
        "def f(password: str | None = None):",
        'password = cfg["password"]',
        'password=getpass.getpass("Password: ")',
        'os.environ["DB_PASSWORD"]',
        "password1 = password2",
        'raise ValueError("the password is wrong")',
        "if password_old == password_new:",
        "self.pw = pw",
        'fields = ("user", "password", "host")',
        "pw = keyring.get_password(service, user)",
        '{"password": password, "token": token}',
        "token = next(tokens)",
    ],
)
def test_code_that_names_a_password_holds_none(text: str) -> None:
    assert found(text, code=True) == []


def test_a_password_in_a_statement_is_covered_elsewhere_whatever_goes_on_after_it() -> None:
    got = scan(f"ALTER USER etl IDENTIFIED BY {PW} ACCOUNT UNLOCK;\nthe new one is {PW}, says Ann")
    assert PW not in got.text and "ACCOUNT UNLOCK" in got.text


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


def test_a_password_that_is_a_word_of_every_page_is_covered_only_where_it_is_the_password() -> None:
    known = "db_password: 'summer'\n"
    for times, more in ((19, 19), (20, 0)):  # with the password itself, 20 or 21 times
        got = scan(known + "In summer it is warm.\n" * times)
        assert got.count == 1 + more
        assert got.text.startswith("db_password: '‹password, covered›'\n")


def test_a_password_that_is_a_word_for_one_is_covered_only_where_it_is_the_password() -> None:
    connection = "Server=db01;User Id=ann;Password=token;\n"
    assert found(f"{connection}Ask for a token.\n") == ["credential:1:connection string"]


def test_a_very_short_word_is_looked_for_as_it_is_written() -> None:
    assert found("r2, r 2 and R-2", "R-2") == ["word:1:R-2"]
    assert found("r21, r 21 and R-21", "R-21") == ["word:1:r21", "word:1:r 21", "word:1:R-21"]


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


# -- what it can't read ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "unread"),
    [
        ("![the flow](flow.png)", "a picture"),
        ('<img src="flow.png">', "a picture"),
        ("x = data:image/png;base64,iVBORw0KGgo=", "a picture"),
        (base64.b64encode(bytes(range(90))).decode(), "a long encoded text"),
        ("H\u0430lden Mills", "a letter that only looks like a Latin one"),
    ],
)
def test_what_it_can_not_read_is_told(text: str, unread: str) -> None:
    assert scan(f"a\n{text}\n").unread == (unread,)


def test_what_it_can_read_is_not_told_as_unread() -> None:
    text = "sha256:" + "0a1b" * 16 + " \u0394t, \u041c\u043e\u0441\u043a\u0432\u0430 and [x](y.md)"
    assert scan(text).unread == ()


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


JS = "function f(e,t){return e.x(1,{a:t.a,b:!0})};"


@pytest.mark.parametrize(
    "unit", [JS * 20 + "o={token:t.token,password:'x1y2z3a'};", "a log's line; "]
)
def test_five_million_characters_in_one_line_take_seconds(unit: str) -> None:
    """A page that was built has all its code in one line."""
    text = (unit * (5_000_000 // len(unit) + 1))[:5_000_000]
    start = time.process_time()
    scan(text, "Acme Retail", own=("acme",), code=True)
    assert time.process_time() - start < 5


@pytest.mark.parametrize(
    "unit",
    [
        "user=ab token: abc12def34 status ok; ", r'{\"id\":1,\"token\":\"abc12def34\"}, ',
        "password: a|", "host=host user=password ", "pass_", "password 'a", "a@", "etl:x@", "a.",
        "password,password\n", "password|x\n---|---\n", "password:\n", "http://a:", "\\x41&amp;%41",
    ],
)  # fmt: skip
def test_a_text_made_to_be_slow_takes_no_longer_than_its_length(unit: str) -> None:
    text = (unit * (500_000 // len(unit) + 1))[:500_000]
    start = time.process_time()
    scan(text, "Acme Retail", own=("acme",))
    assert time.process_time() - start < 15  # squared, it would be hours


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
