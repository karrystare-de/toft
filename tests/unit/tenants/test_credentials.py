"""toft.tenants.credentials: where a text holds a credential and of what kind, for whoever covers
one and says so (promote). Every credential here is made up at run time or plainly false."""

from __future__ import annotations

import base64
import random
import string
import time

import pytest

from toft.core.redact import redact
from toft.tenants.credentials import Kind, credentials

# the same in every process of a run, which name a test by its values
CHANCE = random.Random(95)


def made_up(prefix: str, length: int, letters: str = string.ascii_letters + string.digits) -> str:
    return prefix + "".join(CHANCE.choices(letters, k=length))


PW = made_up("zQ7", 9)
GITHUB = made_up("ghp_", 36)
AWS = made_up("AKIA", 16, string.ascii_uppercase + string.digits)
SLACK = made_up("xoxb-", 40)
SK = made_up("sk-", 40)
JWT = ".".join(("eyJ" + made_up("", 20), made_up("", 40), made_up("", 40)))
BECH32 = "QPZRY9X8GF2TVDW0S3JN54KHCE6MUA7L"
AGE = made_up("AGE-SECRET-" + "KEY-1", 58, BECH32)
AZURE = made_up("", 3) + "8Q" + "~" + made_up("", 34)
CODE = made_up("0a", 40)
BASIC = base64.b64encode(f"scott:{PW}".encode()).decode()
KEY = "\n".join(
    [
        "-----BEGIN RSA " + "PRIVATE KEY-----",
        *(made_up("", 64) for _ in range(5)),
        "-----END RSA " + "PRIVATE KEY-----",
    ]
)


def covered(text: str, *, code: bool = False) -> str:
    """`text` with each credential as `[kind]`."""
    out, at = [], 0
    for one in credentials(text, code=code):
        out += [text[at : one.start], f"[{one.kind}]"]
        at = one.end
    return "".join([*out, text[at:]])


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (f"password={PW}", "password=[password]"),
        (f"Its password: {PW}", "Its password: [password]"),
        (f"PGPASSWORD = '{PW}'", "PGPASSWORD = '[password]'"),
        (f'"client_secret": "{PW}"', '"client_secret": "[secret]"'),
        (f"api_key: {PW}", "api_key: [key]"),
        (f"token={PW}&next=1", "token=[access token]&next=1"),
        (f"password: str = '{PW}'", "password: str = '[password]'"),
        (f'token: str | None = "{PW}"', 'token: str | None = "[access token]"'),
        (f"Authorization: Bearer {PW}", "Authorization: Bearer [access token]"),
        (f"Authorization: Basic {BASIC}", "Authorization: Basic [access token]"),
        (f"curl -H 'x: Basic {BASIC}'", "curl -H 'x: Basic [access token]'"),
        (f"use {GITHUB}, then", "use [access token], then"),
        (f"id {AWS}.", "id [access token]."),
        (f"{SLACK} and {SK}", "[access token] and [access token]"),
        (f"jwt {JWT}", "jwt [access token]"),
        (f"# {AGE}", "# [private key]"),
        (f"client {AZURE};", "client [access token];"),
        (f"https://x.example.com/f?code={CODE}==", "https://x.example.com/f?code=[secret]"),
        (f"/back?a=1&code={CODE}&state=2", "/back?a=1&code=[secret]&state=2"),
        (f"| password | {PW} |", "| password | [password] |"),
        (f"| **Password:** | {PW} |", "| **Password:** | [password] |"),
        ("| **Password**: | sunshine |", "| **Password**: | [password] |"),
        (f"| DB password | {PW} |", "| DB password | [password] |"),
        (f"| **Access token:** | {PW} |", "| **Access token:** | [access token] |"),
        (f"postgresql://scott:{PW}@db01/dwh", "[connection string]"),
        (f"see https://ann:{PW}@wiki.example.com/x now", "see [connection string] now"),
        (f"scott/{PW}@db01:1521/DWH", "[connection string]"),
        (f"host=db01 user=etl password={PW}", "[connection string]"),
        (f"Server=db01;Uid=etl;Pwd={PW};", "[connection string]"),
        ("Server=db01;Database=dwh;", "[connection string]"),
        (f"ALTER USER etl IDENTIFIED BY {PW}", "ALTER USER etl IDENTIFIED BY [password]"),
        (f'create user etl identified by "{PW}";', 'create user etl identified by "[password]";'),
        # what goes on after a command's password is no part of it
        (
            f"alter user etl identified by {PW} account unlock",
            "alter user etl identified by [password] account unlock",
        ),
        (f"sshpass -p {PW} ssh etl", "sshpass -p [password] ssh etl"),
        # each that a run's history hides: the shapes are core's (`toft.core.redact`)
        (f"ALTER ROLE etl PASSWORD '{PW}'", "ALTER ROLE etl PASSWORD '[password]'"),
        ("ALTER ROLE etl PASSWORD $$sunshine$$", "ALTER ROLE etl PASSWORD [password]"),
        ("ALTER USER etl\nIDENTIFIED BY\nsunshine", "ALTER USER etl\nIDENTIFIED BY\n[password]"),
        (f"CREATE LOGIN x WITH PASSWORD = N'{PW}'", "CREATE LOGIN x WITH PASSWORD = N'[password]'"),
        ("SET PASSWORD FOR etl = 'sunshine'", "SET PASSWORD FOR etl = '[password]'"),
        # a quote that is never closed, one behind a backslash, and one in the value
        (f"password='{PW}", "password='[password]"),
        (f"WHERE password='{PW} x\nAND a", "WHERE password='[password]\nAND a"),
        (f'{{"client_secret": "{PW}', '{"client_secret": "[secret]'),
        (rf"{{\"password\": \"{PW}\"}}", r"{\"password\": \"[password]\"}"),
        (f"password='{PW}''{PW}' AND a", "password='[password]' AND a"),
        (f"password=''{PW}'' AND a", "password=''[password]'' AND a"),
        (f"a\n{KEY}\nb", "a\n[private key]\nb"),
        # two in one line, each with its own place
        (f"password={PW}, token={PW}!", "password=[password], token=[access token]"),
    ],
)
def test_a_credential_is_found_with_its_kind_and_its_place(text: str, shown: str) -> None:
    assert covered(text) == shown


def test_words_after_a_password_in_a_sentence_may_be_the_rest_of_it() -> None:
    """A passphrase has spaces, and nobody can tell where it ends: the line's rest goes too."""
    said = covered("password: correct horse battery\nnext line")
    assert said == "password: [password]\nnext line"
    assert covered("password=hunter2x host is db01") == "password=[password] host is db01"


def test_one_that_a_line_break_cuts_is_found_whole() -> None:
    half = len(GITHUB) // 2
    assert covered(f"use {GITHUB[:half]}\n{GITHUB[half:]} then") == "use [access token] then"
    assert covered(f"password:\n    {PW}\nnext") == "password:\n    [password]\nnext"
    assert covered(f"Authorization: Bearer\n{PW}") == "Authorization: [access token]"


def test_one_that_is_url_encoded_is_found() -> None:
    assert PW not in covered(f"https://x.example.com/?q=password%3D{PW}%26a%3D1")


@pytest.mark.parametrize(
    "text",
    [
        "where o.token = :token and pass = :pass",
        "password: ${DB_PASSWORD}",
        "password=<your password>",
        "PASSWORD=***",
        "password=",
        'password: ""',
        "password: str | None = None",
        "Takes `password: str`, and `token: string | null` when it has one",
        "a basic understanding of the bearer instruments",
        "token: the unit of a text, and a secret: counts only",
        '{"secret": true, "positional": True}',
        'auth="basic", TOKEN = "an access token", SECRET_OPERATION = "vault.secret"',
        "as user/password@host or https://user:token@host/simple",
        "password='x'",
        "GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}",
        "Never the secret: only `has_secret`, and `password=...` or (`token=...`).",
        "Its secrets: `vault.secret` names none",
        "the sk-orders-by-region-of-one-day query",
        "https://medium.com/@someone/an-article",
        "git+ssh://git@github.com/x/y",
        "uses: actions/checkout@v4",
        "image: org/tool@sha256:" + "0a" * 32,
        "npm i types/node@20.1.0",
        "host=localhost port=5432 dbname=test",
        "https://example.com:8080/a@b",
        "token_url = 'https://x.example.com'",
        "https://x.example.com/?code=404&code=DE&code=ORDER_NOT_FOUND_IN_THE_LAKE",
        "| Forgot password | Settings |",
        "f'postgresql://{user}:{password}@{host}/{db}'",
        "token = f(a,b,c,d,e,g,h,i,j,k,l,m,n,o,p,q,r,s,t,u)",
        "https://x.internal/a?token=f(a,b,c,d,e,g,h,i,j,k,l,m,n,o,p,q,r,s,t,u)",
    ],
)
def test_what_holds_none_is_left(text: str) -> None:
    assert covered(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "connect(user=user, password=password, dsn=dsn)",
        "connect(host=self.host, port=5432, user=cfg.user, password=cfg.password)",
        "password = vault.secret('dwh')",
        "token = os.environ['TOKEN']",
        "password = getpass.getpass()",
        "secret = SecretStr(value)",
        "def login(user: str, password: str) -> None:",
        "def login(user: str, *, password: str | None = None) -> None:",
        "self.token = token",
        "auth = (user, password)",
        "    pass = 1",
        "if password == typed:",
        "{'password': password, 'token': None}",
        "headers = {'Authorization': f'Bearer {token}'}",
        "headers = {'Authorization': 'Bearer ' + token}",
        "if grant.secret:\n    found.update(_texts(answer.report))",
        "    if grant.secret:  # each of its texts is hidden",
        "(`password=cfg.password`), as",
        "o.pass = p.pass and o.sig = l.sig",
    ],
)
def test_code_that_names_a_secret_holds_none(text: str) -> None:
    assert covered(text, code=True) == text


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (f'password = "{PW}"', 'password = "[password]"'),
        ("password = 'summer'", "password = '[password]'"),
        (f"connect(user=user, password='{PW}')", "connect(user=user, password='[password]')"),
        (f"# password: {PW}", "# password: [password]"),
        ("password = Passw0rd(1)", "password = [password]"),
        (f"password={PW}", "password=[password]"),
    ],
)
def test_code_that_holds_one_does_not_get_away_with_it(text: str, shown: str) -> None:
    assert covered(text, code=True) == shown


def test_a_word_that_is_no_variable_is_a_password_outside_code() -> None:
    assert covered("password=password") == "password=[password]"
    assert covered("password: summer") == "password: [password]"


def test_it_knows_no_less_than_the_scrubber() -> None:
    """What the scrubber takes out of a log for its shape, this finds: the exceptions are the
    ones the tests above name."""
    texts = [
        *(f"x {one} y" for one in (GITHUB, AWS, SLACK, SK, JWT, KEY, AGE, AZURE)),
        *(f"{before}{PW}{PW} |" for before in ("| password | ", "/x?code=")),
        *(f"{name}={PW}" for name in ("password", "db_pwd", "sig", "x-auth", "accountkey")),
        f"Bearer {PW}{PW}",
        f"ftp://ann:{PW}@files01/x",
    ]
    for text in texts:
        assert redact(text) != text
        assert credentials(text), text.split("=")[0]


def test_the_places_are_in_order_and_never_overlap() -> None:
    text = f"password={GITHUB} postgresql://a:{GITHUB}@h/x?password={PW}\n" * 20
    ends = 0
    for one in credentials(text):
        assert ends <= one.start < one.end
        ends = one.end
    assert PW not in covered(text)
    assert GITHUB not in covered(text)


@pytest.mark.parametrize(
    "text",
    ["password=", "a@", "password:\n", "=;", "(", "abcd\n", "%41", "token : a, ", "://a:"],
)
def test_a_hostile_text_takes_no_longer_than_its_length(text: str) -> None:
    start = time.perf_counter()
    credentials(text * (60_000 // len(text)))
    assert time.perf_counter() - start < 15  # squared, it would be minutes


def test_a_random_token_that_happens_to_have_no_digit_is_found() -> None:
    """One of a link's 43 letters, digits and marks in 1,500 is of letters alone."""
    made = random.Random(8)
    tokens = ["".join(made.choices(string.ascii_letters + "_", k=43)) for _ in range(300)]
    texts = "https://x.internal/a?token={0}", "token: {0}", "api_key = '{0}'"
    missed = [t for t in tokens for text in texts if not credentials(text.format(t))]
    assert len(missed) <= 2 * len(texts)  # a very few look like names
    for name in (
        "getJWTTokenFromCacheOrLogin",
        "HTTPServerOAuthAPIKeyName",
        "AWSSecretAccessKeyID",
    ):
        assert not [one for text in texts for one in credentials(text.format(name))]


def test_a_key_in_puttys_own_format_is_found_whole() -> None:
    lines = ["PuTTY-User-Key-File-3: ssh-ed25519", "Encryption: none", "Private-Lines: 1", PW]
    text = "\n".join(["a", *lines, f"Private-MAC: {PW}", "b"])
    assert covered(text) == "a\n[private key]\nb"
    assert PW not in covered("\n".join(["a", *lines]))


def test_the_kinds_read_as_words() -> None:
    assert Kind.PASSWORD == "password"
    assert {kind.value for kind in Kind} == {
        "password",
        "access token",
        "key",
        "secret",
        "private key",
        "connection string",
    }
