"""toft.core.redact: text with every secret taken out, for what run history, a run's log and
an error keep (AGENTS.md: no credentials, connection strings or bound values)."""

from __future__ import annotations

import codecs
import json
import locale
import random
import re
import string
import sys
import time
from typing import Any
from urllib.parse import quote, quote_plus, unquote, unquote_plus

import pytest

from toft.core import redact as redact_module
from toft.core.redact import (
    CONNECTION_STRING,
    MAX_SPAN,
    REDACT_MIN,
    REDACTED,
    Scrubber,
    StreamScrubber,
    forms,
    holds_credential,
    holds_unmistakable_credential,
    is_secret_name,
    redact,
)

from ..conftest import is_done_in, is_quicker

# -- a secret's name ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "password",
        "PGPASSWORD",
        "DB_PASSWORD",
        "passwd",
        "pwd",
        "db_pwd",
        "pass",
        "passphrase",
        "secret",
        "client_secret",
        "secret_key",
        "secrets",
        "token",
        "access_token",
        "REFRESH_TOKEN",
        "apikey",
        "api_key",
        "x-api-key",
        "access_key",
        "AccountKey",
        "private_key",
        "sig",
        "x-amz-signature",
        "credential",
        "credentials",
        "auth",
        "x-auth",
        "authorization",
        "password1",
        "PASSWORD_2",
        "DB_PASSWORD_PROD",
        "PASSWORD_OLD",
        "passwd.test.1",
        "dbpass",
        "SMTPPASS",
    ],
)
def test_a_secrets_name_is_known_at_any_case_or_prefix(name):
    assert is_secret_name(name)


@pytest.mark.parametrize(
    "name",
    ["token_url", "tokens", "keyspace", "monkey", "api", "credit", "my_password_hint", "bypass"]
    + ["compass", "trespass", "password_rules", "password_old_column", "passwords", "passport1"],
)
def test_a_name_that_only_looks_like_a_secrets_is_not_one(name):
    assert not is_secret_name(name)


@pytest.mark.parametrize("name", ["", "password!", "a password", "token\n", "x/secret", "é token"])
def test_a_text_with_a_character_no_name_has_is_no_secrets_name(name):
    assert not is_secret_name(name)


@pytest.mark.parametrize("piece", ["secret", "pass_", "api_"])
def test_a_long_name_is_read_in_time_that_grows_with_its_length(piece):
    """`secret` 40,000 times and a `!` took two minutes: each `secret` was tried, and each
    read the rest of the name. The bound is far above what a slow machine needs."""
    started = time.perf_counter()
    assert not is_secret_name(piece * 40_000 + "!")
    assert time.perf_counter() - started < 1


# -- a value after a secret's name -------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("PGPASSWORD=hunter2 psql", "PGPASSWORD=<redacted> psql"),
        ("DB_PASSWORD: hunter2", "DB_PASSWORD: <redacted>"),
        (
            '{"client_secret": "hunter2", "host": "db"}',
            '{"client_secret": "<redacted>", "host": "db"}',
        ),
        ("{'secret': 'hunter2'}", "{'secret': '<redacted>'}"),
        ("url?sv=1&sig=hunter2&x=1", "url?sv=1&sig=<redacted>&x=1"),
        ("--pwd=hunter2", "--pwd=<redacted>"),
        ("apikey=hunter2 api_key=hunter3", "apikey=<redacted> api_key=<redacted>"),
        ("access_key = hunter2", "access_key = <redacted>"),
        ("passwd:hunter2", "passwd:<redacted>"),
        ("auth=hunter2", "auth=<redacted>"),
        ("token=a%40b+c", "token=<redacted>"),
        ("user=scott/password=hunter2", "user=scott/password=<redacted>"),
        ("opt=password=hunter2", "opt=password=<redacted>"),
        ("**Password:** hunter2 x", "**Password:** <redacted> x"),  # as Markdown writes them
        ("- **password**: hunter2", "- **password**: <redacted>"),
        ("__Password:__ hunter2", "__Password:__ <redacted>"),
        ("`password`: `hunter2 x` y", "`password`: `<redacted>` y"),
        ("**`password`**: `hunter2`", "**`password`**: `<redacted>`"),
        ("| password | hunter2 |", "| password | <redacted> |"),  # a row of a table
        ("| 1 | **Password** | `hunter2 x` | y |", "| 1 | **Password** | `<redacted> x` | y |"),
        ("|`DB_PASSWORD`|hunter2|", "|`DB_PASSWORD`|<redacted>|"),
        ("password | hunter2\nuser | scott", "password | <redacted>\nuser | scott"),
        ("Authorization: Bearer abcdefgh12345", "Authorization: Bearer <redacted>"),
        ("authorization: Basic dXNlcjpwdw==", "authorization: Basic <redacted>"),
        ("sent Bearer abcdefgh12345 to it", "sent Bearer <redacted> to it"),
        # a letter before the quote says how the string is read, in SQL and in Python
        ("WHERE password = N'hunter2' AND a", "WHERE password = N'<redacted>' AND a"),
        ("Config(password=b'hunter2')", "Config(password=b'<redacted>')"),
        ("password = U&'hunter2'", "password = U&'<redacted>'"),
        ("password=n", "password=<redacted>"),
    ],
)
def test_the_value_after_a_secrets_name_is_redacted(text, said):
    assert redact(text) == said


@pytest.mark.parametrize(
    ("text", "said"),
    [
        # never closed, as in a statement that a server refused: to the end of the line
        ("password='hunter2", "password='<redacted>"),
        ("SELECT 1 WHERE password='hun ter2", "SELECT 1 WHERE password='<redacted>"),
        ('a\nPGPASSWORD="hunter2 \r\nb', 'a\nPGPASSWORD="<redacted> \r\nb'),
        ('{"client_secret": "hunter2', '{"client_secret": "<redacted>'),
        ("don't say password='hunter2", "don't say password='<redacted>"),
        ("password=N'hunter2", "password=N'<redacted>"),
        ("password='" + "k9" * 2500, "password='<redacted>" + "k9" * 452),
        ("x 'a password=''hunter2 b", "x 'a password=''<redacted>"),
        # behind a backslash, as JSON and Python write a text in a text
        (r"WHERE password=\"hunter2\" AND a", r"WHERE password=\"<redacted>\" AND a"),
        (r"password=\\\"hunter2\\\" x", r"password=\\\"<redacted>\\\" x"),
        (r"password=\"hunter2", r"password=\"<redacted>"),
        (
            json.dumps({"body": json.dumps({"password": "hunter2", "n": 1}), "m": 2}),
            json.dumps({"body": json.dumps({"password": "<redacted>", "n": 1}), "m": 2}),
        ),
        # a quote in the value: two of them in SQL, one behind a backslash elsewhere
        ("password='hun''ter2' AND a", "password='<redacted>' AND a"),
        ('{"password": "hun\\"ter2", "n": 1}', '{"password": "<redacted>", "n": 1}'),
        # two quotes, in a string of SQL, and three in Python
        (
            "EXECUTE 'UPDATE t SET password=''hunter2'' WHERE a'",
            "EXECUTE 'UPDATE t SET password=''<redacted>'' WHERE a'",
        ),
        ("password='''hunter2'''", "password='''<redacted>'''"),
        ('password = """hun\nter2"""\nx = 1', 'password = """<redacted>"""\nx = 1'),
        # a long one
        (f'password="{"k9" * 2000}" next', 'password="<redacted>" next'),
    ],
)
def test_a_value_in_quotes_after_a_secrets_name_is_redacted_whole(text, said):
    assert redact(text) == said
    if "k9" not in said:
        assert redact(said) == said


@pytest.mark.parametrize(
    "text",
    [
        "print('password: ')",
        'log("token:", value)',
        "'token: ' + value",
        "SELECT 'password=' || pw",
        "SELECT 'password='||pw",
        json.dumps({"msg": 'log("token:", value)', "n": 1}),
        'f("password=\'", pw)',
        'say "token:" and go',
        "assert 'password=' in text",
        "the 'password:' of it",
        "x = 'password='",
        "password='",
        '{"sql": "x = \'password=\'", "n": 1}',
        json.dumps({"msg": 'it said "password="', "n": 1}),
        '{"password": "\n',
    ],
)
def test_a_quote_that_opens_no_value_after_a_secrets_name_takes_nothing(text):
    assert redact(text) == text


def test_the_empty_values_of_a_mapping_take_nothing_that_stands_between_them():
    assert redact("[{'password': ''}, {'password': ''}]") == (
        "[{'password': '<redacted>'}, {'password': '<redacted>'}]"
    )


@pytest.mark.parametrize("piece", ["password='", "password=' x ", 'password=\\"a ', "password=',"])
def test_a_text_full_of_opened_quotes_is_read_in_time_that_grows_with_its_length(piece):
    text = piece * (1_000_000 // len(piece))
    assert is_done_in(lambda: redact(text), 5)


def test_backticks_after_a_name_in_code_take_no_more_than_before():
    said = "the `password=` key of `profiles.toml`"
    assert redact(said) == "the `password=<redacted> key of `profiles.toml`"


@pytest.mark.parametrize(
    ("row", "said"),
    [
        ("| password | kP9(x2Lm#qz7Tw |", "| password | <redacted> |"),  # marks of code in it
        ("| password | aB3=x9{Lq}2!Zt |", "| password | <redacted> |"),
        ("| password | q7`x9Lm2`Tz4 |", "| password | <redacted> |"),
        (r"| password | q7x\|9Lm2Tz4 |", "| password | <redacted> |"),  # a bar in a cell
        ("| password | A92NV-LM1RK-8YPFF-UBSB5 |", "| password | <redacted> |"),
        ("| password | 12345678 |", "| password | <redacted> |"),
        ("| DB password | q7x9Lm2Tz4Kp |", "| DB password | <redacted> |"),
        ("| **Access token** | q7x9Lm2Tz4Kp |", "| **Access token** | <redacted> |"),
        ("| token | 3f2a9c1e-4a57-8d0f-b1c2 |", "| token | <redacted> |"),
        ("| **Password:** | hunter2x9 |", "| **Password:** | <redacted> |"),  # a colon in the cell
        ("| **Password**: | sunshine |", "| **Password**: | <redacted> |"),
        ("| Password : | hunter2x9 |", "| Password : | <redacted> |"),
        ("  |password|hunter2x9|", "  |password|<redacted>|"),  # set in, as in a list
    ],
)
def test_the_cell_beside_a_secrets_name_is_redacted(row, said):
    assert redact(row) == said


@pytest.mark.parametrize(
    "row",
    [  # a report of tests, and tables about tokens, about code and about what is allowed
        "| PASS | test_orders_v2 |",
        "| PASS | 3f2a9c1e4a578d0f |",  # the commit that passed
        "| pass | tests/unit/test_x1.py |",
        "pass | sha256sum",
        "| auth | service-v2 |",
        "| auth | OAuth2Client |",
        "| token | base64url |",
        "| token | openid,profile,email |",
        "| token | ann.smith@example.com |",
        "| Token | gpt-4o-mini-2024 |",
        "| token | https://x.example.com/v2/reset?for=ann |",
        "| signature | ed25519 |",
        "| signature | hmac-sha256 |",
        "| password | [A-Za-z0-9]{8,64} |",
        r"| password | ^[A-Za-z\d@$!%*?&]{12,}$ |",
        "| password | secrets['A1b2C3d4E5'] |",
        "| token | https://x.example.com/t3st?x9=A1b2C3d4 |",
        r"| token | C:\Keys\9a8b7c\x1y2z3.txt |",
        "| token | a1b2c3.d4e5f6@x9y8z7.example.com |",
        "| password | os.environ['PG_PASSWORD_1'] |",
        "| password | vault://team/reader-2 |",
        "| password | 128 |",
        "| reset the password | step-2 |",
        "| Password: | <your password> |",
    ],
)
def test_the_cell_beside_a_secrets_name_that_is_none_is_kept(row):
    assert redact(row) == row


@pytest.mark.parametrize(
    ("letters", "k"),
    [
        (string.ascii_letters + string.digits + "-_", 32),
        (string.ascii_lowercase + string.digits, 24),  # its runs of letters are no words
        ("0123456789abcdef", 32),
    ],
)
def test_few_random_tokens_beside_a_name_are_missed(letters, k):
    rng = random.Random(2)
    made = ["".join(rng.choices(letters, k=k)) for _ in range(1_000)]
    for before in ("| token | ", "/back?code="):
        assert sum(REDACTED not in redact(f"{before}{one} |") for one in made) < 60


def test_few_random_passwords_in_a_row_of_a_table_are_missed():
    """The scrubber leans to keeping there, but not much: of 2,000 made with a password maker's
    marks it kept 700."""
    rng = random.Random(5)
    letters = string.ascii_letters + string.digits + "!@#$%^&*()-_=+"
    made = ["".join(rng.choices(letters, k=16)) for _ in range(2_000)]
    assert sum(p[-8:] in redact(f"| password | {p} |") for p in made) < 100


# -- connection strings ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "postgres://scott:hunter2@db:5432/prod",
        "postgres://u:p@ss/w:rd@db/prod",  # the last @ before the host: @, / and : in it
        "nats://S3CR3TTOKEN@nats.example:4222",  # a token alone as the user
        "oracle://scott:hunter2@db:1521/svc?mode=x",
        "scott/hunter2@db:1521/svc",  # Oracle's user/password@host
        "scott/p@ss@db",
        "host=db port=5432 user=scott dbname=prod password=hunter2",
        "Server=db;Database=prod;Uid=sa;Pwd=hunter2;",
        "Data Source=db;Initial Catalog=prod;User ID=sa;Password=hunter2",
        "host=db.internal dbname=prod",
    ],
)
def test_a_connection_string_is_replaced_whole(text):
    assert redact(f"cannot reach {text} now") == f"cannot reach {CONNECTION_STRING} now"


@pytest.mark.parametrize(
    "text",
    [
        "token_url=https://x/y",
        "keyspace: main",
        "host=db1",  # one key of a connection string alone is no connection string
        "https://x.org/a?b=c@d",  # an @ after the path's ? is not user info
        "rows=3 took=1.2s",
        "see https://example.com/docs",
        "**Password**\n\nIt is in the vault.",
        "**Password:**\n- in the vault",
        "a `password` and a `token`: both",
        "- `password`: what the user types, `*` for none",
        "| password | text |\n|---|---|\n",
        "| `password` | varchar2(30) | the password of the profile |",
        "| token | sha-256 | 2026-12-25 |",
        "| password | `:pw` |",
        "| password | ${DB_PASSWORD_2} |",
        "| secret | DB2_PASSWORD |",
        "| password | |",
        "| password |\nhunter2 |",  # another row
        "echo my password | sha512sum",
        "| password_hint | hunter2 |",
        "match='Expired|InvalidToken|TransportError.*401'",  # a pattern, and no row
        "2 ** 3: **bold** `code`",
    ],
)
def test_what_only_looks_like_a_secret_is_kept(text):
    assert redact(text) == text


def test_a_run_of_pairs_with_one_known_key_keeps_its_pairs_and_redacts_its_secrets():
    assert redact("rows=3 password=hunter2 took=1s") == "rows=3 password=<redacted> took=1s"


# -- a token known by its shape alone --------------------------------------------------------

# Each token is put together from parts, so no secret scanner takes this file for a leak.
JWT = "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJzdWIiOiIxIn0." + "c2lnbmF0dXJlLXNpZ25hdHVyZQ"


@pytest.mark.parametrize(
    "token",
    [
        "gh" + "p_" + "a1B2" * 9,  # GitHub: a personal token; gho_ ghu_ ghs_ ghr_ the same way
        "gh" + "o_" + "Z9y8" * 9,
        "github" + "_pat_" + "11ABCDEFG0" + "q1W2e3R4t5" * 7,
        "xo" + "xb-" + "1234567890-" + "AbCdEfGhIjKl",  # Slack: xoxa- xoxp- xoxs- too
        "xo" + "xp-" + "1234567890-" + "abcdefghij",
        "AK" + "IA" + "IOSFODNN7" + "EXAMPLE",  # an AWS access key id
        JWT,
        "s" + "k-" + "Ab1" * 12,  # an API key in the sk- shape
        "s" + "k-ant-api03-" + "x9Y" * 10,
        "gl" + "pat-" + "x9Y_" * 5,  # GitLab
        "np" + "m_" + "a1B2" * 9,
        "py" + "pi-" + "AgEIcHlwaS5vcmcC" + "x9Y-" * 10,
        "s" + "k_live_" + "a1B2" * 6,  # Stripe
        "r" + "k_test_" + "a1B2" * 6,
        "AI" + "za" + "SyA1-" + "b2C3_" * 6,  # Google
        "da" + "pi" + "0a1b2c3d" * 4,  # Databricks
        "da" + "pi" + "0a1b2c3d" * 4 + "-2",
        "hooks.slack.com" + "/services/T0A1B2C3D/B0A1B2C3D4/" + "a1B2" * 6,
        "h" + "f_" + "a1B2" * 8,
        "S" + "G." + "a1B2c3D4e5F6g7H8i9J0kL" + "." + "m1N2" * 10 + "o3P",  # SendGrid
        "AGE-SECRET" + "-KEY-1" + "QPZRY9X8GF2TVDW0S3JN54KHCE6MUA7L" + "QPZRY9X8GF2TVDW0S3JN54KHCE",
        "AGE-SECRET" + "-KEY-PQ-1" + "QPZRY9X8GF2TVDW0S3JN54KHCE6MUA7L" * 2,
        "a1B8" + "Q~" + "x9Y_~.-" * 4 + "z8W7v6",  # Azure, a client's secret
        ".~c7" + "Q~" + "x9Yw" * 8 + "z8",
    ],
)
def test_a_token_known_by_its_shape_is_redacted_anywhere(token):
    assert redact(f"use {token} here") == f"use {REDACTED} here"
    assert redact(token) == REDACTED


@pytest.mark.parametrize(
    "text",
    [
        "ghp_short",  # too short to be a token
        "task-1234 and sk-1",
        "AKIA is a prefix",
        "eyJ alone, or eyJa.b",
        "xox-not-slack",
        "the desk-lamp",
        "glpat-short, npm_config_registry, npm_package_version_major_minor_patch_x",
        "pypi-server and pypi-publish-action",
        "sk_live_ and sk_test_key",
        "AIza alone",
        "dapi" + "0a1b" * 9,  # longer than a token of Databricks is
        "SG.a.b and e.g. SG.X",
        "AGE-SECRET-KEY-1... and AGE-SECRET-KEY-1QPZRY",
        "age1" + "qpzry9x8gf2tvdw0s3jn54khce6mua7l" * 2,  # a public key
        "8Q~ marks one of Azure's, as in abc8Q~def",
    ],
)
def test_what_only_starts_like_a_token_is_kept(text):
    assert redact(text) == text


CODE = "SplxlOBe" + "ZQQYbYS6" + "WxSbIA"  # a code for a token, as an address brings it


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (f"GET /back?code={CODE}&state=1", f"GET /back?code={REDACTED}&state=1"),
        (
            f"https://app.example/back?a=1&code={CODE}",
            f"https://app.example/back?a=1&code={REDACTED}",
        ),
        (f"href='/back?a=1&amp;code={CODE}'", f"href='/back?a=1&amp;code={REDACTED}'"),
        (f"'/back?a=1\\u0026code={CODE}'", f"'/back?a=1\\u0026code={REDACTED}'"),  # in JSON
        (f"https://app.example/#code={CODE} now", f"https://app.example/#code={REDACTED} now"),
        (
            f"https://f.example/api/load?Code={CODE * 2}==",
            f"https://f.example/api/load?Code={REDACTED}",
        ),
        (f"/back?code=4%2F0{CODE}&scope=x", f"/back?code={REDACTED}&scope=x"),
    ],
)
def test_a_code_in_an_address_that_opens_something_is_redacted(text, said):
    assert redact(text) == said


@pytest.mark.parametrize(
    "text",
    [
        "/x?code=200",
        "/x?code=DE&country=1",
        "/x?code=INVALID_PARAMS_OF_THE_CALL",
        "/x?code=12345678901234567890",
        "/x?code=orders-by-region-and-by-day-2026",
        "/x?code=CS1061ArgumentException",
        "/x?code=Order%20not%20found%20in%20the%20table",
        "/x?code={code}&zip_code=" + CODE,
        f"code={CODE}",  # in no address
        f"/x?barcode={CODE}",
    ],
)
def test_a_code_in_an_address_that_opens_nothing_is_kept(text):
    assert redact(text) == text


def test_a_text_with_no_secret_is_read_faster_than_one_pattern_reads_it():
    """Every line of every log goes through it. It took six times as long as this one pattern,
    which has to look at each character: what no secret is without is looked for first."""
    lines = [
        f"2026-12-24 03:48:{n % 60:02d} INFO toft.run loaded {n} rows of orders in {n * 3} ms, "
        f"scope=raw path=/x/orders_{n}.csv"
        for n in range(20_000)
    ]
    text = "\n".join(lines)
    each = re.compile(r"(?<![\w.-])[\w.-]{1,64}[ \t]*[:=]")

    assert redact(text) == text
    assert is_quicker(lambda: redact(text), 2, lambda: each.findall(text))  # it takes as long


# -- a private key's block --------------------------------------------------------------------

KEY_BODY = "\n".join(["MIIEvQIBADANBgkqhkiG9w0BAQEFAASC" * 2] * 3 + ["Zm9vYmFy=="])


def key_block(kind: str = "", newline: str = "\n") -> str:
    text = f"-----BEGIN {kind}PRIVATE KEY-----\n{KEY_BODY}\n-----END {kind}PRIVATE KEY-----"
    return text.replace("\n", newline)


@pytest.mark.parametrize("kind", ["", "RSA ", "OPENSSH ", "ENCRYPTED "])
@pytest.mark.parametrize("newline", ["\n", "\r\n", "\\n", " "])
def test_a_private_keys_block_is_redacted_whole(kind, newline):
    assert redact(f"key {key_block(kind, newline)} used") == f"key {REDACTED} used"


def test_a_private_keys_block_goes_with_its_headers_and_without_its_end():
    encrypted = key_block("RSA ").replace(
        "MII", "Proc-Type: 4,ENCRYPTED\nDEK-Info: AES,AB\n\nMII", 1
    )
    assert redact(f"key {encrypted} used") == f"key {REDACTED} used"
    cut = key_block().split("-----END")[0][:120]
    assert redact(f"key {cut}") == f"key {REDACTED}"


def test_a_public_key_and_a_certificate_are_kept():
    for kind in ("PUBLIC KEY", "CERTIFICATE"):
        text = f"-----BEGIN {kind}-----\n{KEY_BODY}\n-----END {kind}-----"
        assert redact(text) == text


def test_many_begun_blocks_are_read_in_time_that_grows_with_their_length():
    text = "-----BEGIN PRIVATE KEY-----\n" * 30_000
    started = time.perf_counter()
    assert "BEGIN" not in redact(text)
    assert time.perf_counter() - started < 5


# -- what is a credential beyond doubt ----------------------------------------------------------

RANDOM_40 = "q7Zt" + "K2mV9xRb4LwP8sNc6HfJ3dGy5TaE1uQo0iXz"


@pytest.mark.parametrize(
    "text",
    [
        "https://user:hunter2@host/x",
        "see https://a.example/b,postgresql://scott:hunter2@db1/erp",
        "redis://:hunter2@cache:6379/0",
        "postgres://u:p@ss/w:rd@db/prod",
        "postgres://scott:hun/ter2@db/prod",
        "Server=db;User Id=sa;Password=hunter2",
        "server = db ; pwd = {hunter;2}",
        "Endpoint=db;PASSWORD='hunter 2';",
        "host=db1 user=scott password=hunter2",
        key_block(),
        "gh" + "p_" + "a1B2" * 9,
        "xo" + "xb-" + "1234567890-" + "AbCdEfGhIjKl",
        "AK" + "IA" + "IOSFODNN7" + "EXAMPLE",
        JWT,
        "s" + "k-" + "Ab1" * 12,
        "s" + "k-ant-api03-" + "x9Y" * 10,
        "s" + "k-" + "abcdefghijklmnopqrstuvwxyz" + "123456",
        f"Authorization: Bearer {RANDOM_40}",
        f"bearer {RANDOM_40.lower()}",
        "Bearer 550e8400-e29b-41d4-a716-446655440000",
        "Basic " + "dXNlcjpwYXNz" + "d29yZA==",
        f"Bearer {JWT}",
    ],
)
def test_what_is_a_credential_beyond_doubt(text):
    for around in (text, f"note: {text} (old)", f"a == '{text}'" if "'" not in text else text):
        assert holds_unmistakable_credential(around)
        assert holds_credential(around)  # so run history never keeps what was refused


@pytest.mark.parametrize(
    "text",
    [
        "",
        # SQL and expressions that name a column after a secret
        "join d b on a.account_key = b.account_key",
        "where account_key = :k",
        "where token = :t",
        "where pass = 1",
        "where user = 'x' and password = 'y'",
        "/* second pass: dedupe */",
        "token != ''",
        "account_key == '1001'",
        "secretary == 'Anna'",
        "plan == 'Basic Subscription'",
        # plain words
        "Basic cleaning of orders",
        "First pass: trims the names",
        "Basic Subscription",
        "Basic Subscription2026",
        "basic InternationalSubscription-2026-B2B",
        "Bearer responsibilities",
        "password: ask the owner",
        "sk-orders-daily-by-region-2026",
        # paths and URLs with an @ or a colon
        "raw/orders@2026-03.csv",
        "scott/orders@db1:1521/erp",
        "https://api.example.com/users/@me/orders",
        "https://api.example.com:8080/users/@me/orders",
        "https://{host}:{port}/users/@me",
        "https://scott@db1/erp",
        "https://scott:@db1/erp",
        "http://[::1]:8080/@me",
        "https://x.org/a:b@c",
        # a connection string with no password written in it
        "Server=db;User Id=sa",
        "Server=db;User Id=sa;Password=",
        "Server=db;User Id=sa;Password=:pw",
        "Server=db;User Id=sa;Password=${DB_PASSWORD}",
        "Server=db;User Id=sa;Password=<redacted>",
        "a=1;b=2",
        "-----BEGIN PUBLIC KEY-----",
    ],
)
def test_what_may_be_no_credential_is_not_one_beyond_doubt(text):
    assert not holds_unmistakable_credential(text)


@pytest.mark.parametrize("text", ["a=1;userPwd=x", "a=1;password=<x>y", "a=1;password=&y"])
def test_what_redact_would_keep_is_never_one_beyond_doubt(text):
    """What is refused is in the call's params, so run history must hide it."""
    assert redact(text) == text and not holds_unmistakable_credential(text)


@pytest.mark.parametrize(
    "piece", ["://a:", "://a:b", "a=1;", "Bearer aB1", "sk-aB1", "-----BEGIN PRIVATE KEY"]
)
def test_a_credential_is_looked_for_in_time_that_grows_with_the_text(piece):
    text = piece * (100_000 // len(piece))
    started = time.perf_counter()
    holds_unmistakable_credential(text)
    assert time.perf_counter() - started < 5


# -- a password that SQL sets -------------------------------------------------------------------

PW = "tiger99x"  # made up, as every value here


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (f"ALTER USER scott IDENTIFIED BY {PW}", "ALTER USER scott IDENTIFIED BY <redacted>"),
        ("alter user scott identified by tiger;", "alter user scott identified by <redacted>;"),
        (
            f"SELECT 1 FROM dual -- ALTER USER scott IDENTIFIED BY {PW}",
            "SELECT 1 FROM dual -- ALTER USER scott IDENTIFIED BY <redacted>",
        ),
        (
            'CREATE USER bob IDENTIFIED BY "Tig er9" ACCOUNT UNLOCK',
            'CREATE USER bob IDENTIFIED BY "<redacted>" ACCOUNT UNLOCK',
        ),
        ('CREATE USER bob IDENTIFIED BY"tiger"', 'CREATE USER bob IDENTIFIED BY"<redacted>"'),
        (
            f"ALTER USER scott\n  ACCOUNT UNLOCK\n  IDENTIFIED BY\n  {PW}\n  PASSWORD EXPIRE",
            "ALTER USER scott\n  ACCOUNT UNLOCK\n  IDENTIFIED BY\n  <redacted>\n  PASSWORD EXPIRE",
        ),
        (
            f"ALTER USER scott IDENTIFIED BY {PW} REPLACE lion",
            "ALTER USER scott IDENTIFIED BY <redacted> REPLACE <redacted>",
        ),
        (
            f"""ALTER USER scott IDENTIFIED BY "{PW}" REPLACE "li on";""",
            'ALTER USER scott IDENTIFIED BY "<redacted>" REPLACE "<redacted>";',
        ),
        (
            "ALTER USER scott IDENTIFIED BY VALUES 'S:0F3A;T:9B2C'",
            "ALTER USER scott IDENTIFIED BY VALUES '<redacted>'",
        ),
        (
            f"CREATE DATABASE LINK l CONNECT TO u IDENTIFIED BY {PW} USING 'x'",
            "CREATE DATABASE LINK l CONNECT TO u IDENTIFIED BY <redacted> USING 'x'",
        ),
        ("-- CONNECT TO u IDENTIFIED BY tiger", "-- CONNECT TO u IDENTIFIED BY <redacted>"),
        ("-- connect to u identified by tiger99", "-- connect to u identified by <redacted>"),
        ("grant connect to u identified by tiger", "grant connect to u identified by <redacted>"),
        ("SET ROLE dba IDENTIFIED BY tiger", "SET ROLE dba IDENTIFIED BY <redacted>"),
        (
            "ADMINISTER KEY MANAGEMENT SET KEYSTORE OPEN IDENTIFIED BY tiger",
            "ADMINISTER KEY MANAGEMENT SET KEYSTORE OPEN IDENTIFIED BY <redacted>",
        ),
        # as MySQL has it, two in one statement; and what it says of a statement it can't read
        (
            "CREATE USER 'a'@'%' IDENTIFIED BY 'one;two', 'b'@'%' IDENTIFIED WITH x BY 'three'",
            "CREATE USER 'a'@'%' IDENTIFIED BY '<redacted>', 'b'@'%' IDENTIFIED WITH x BY "
            "'<redacted>'",
        ),
        ("near 'IDENTIFIED BY 'tiger'' at line 1", "near 'IDENTIFIED BY '<redacted>"),
        (f"SET PASSWORD FOR 'a'@'%' = '{PW}'", "SET PASSWORD FOR 'a'@'%' = '<redacted>'"),
        # PostgreSQL
        (f"ALTER ROLE bob PASSWORD '{PW}'", "ALTER ROLE bob PASSWORD '<redacted>'"),
        ("ALTER ROLE bob PASSWORD'tiger'", "ALTER ROLE bob PASSWORD'<redacted>'"),
        (
            "ALTER USER bob WITH PASSWORD 'Tig''er 9' VALID UNTIL '2027-01-01'",
            "ALTER USER bob WITH PASSWORD '<redacted>' VALID UNTIL '2027-01-01'",
        ),
        (
            r"CREATE ROLE bob LOGIN ENCRYPTED PASSWORD E'ti\' ger' NOINHERIT",
            "CREATE ROLE bob LOGIN ENCRYPTED PASSWORD E'<redacted>' NOINHERIT",
        ),
        ("ALTER ROLE bob PASSWORD $x$ti'ger$x$;", "ALTER ROLE bob PASSWORD $x$<redacted>$x$;"),
        (
            "CREATE USER MAPPING FOR u SERVER s OPTIONS (user 'bob', password 'tiger')",
            "CREATE USER MAPPING FOR u SERVER s OPTIONS (user 'bob', password '<redacted>')",
        ),
        (
            "LINE 1: ...ob WITH PASSWORD 'tiger' VALD",
            "LINE 1: ...ob WITH PASSWORD '<redacted>' VALD",
        ),
        (f"(user 'bob', password '{PW}')", "(user 'bob', password '<redacted>')"),
        # SQL Server
        (f"CREATE LOGIN x WITH PASSWORD = N'{PW}'", "CREATE LOGIN x WITH PASSWORD = N'<redacted>'"),
        # in a string of SQL, and as Python and JSON write one
        (
            f"EXECUTE IMMEDIATE 'ALTER USER a IDENTIFIED BY {PW}'; END;",
            "EXECUTE IMMEDIATE 'ALTER USER a IDENTIFIED BY <redacted>'; END;",
        ),
        (
            f"EXECUTE 'ALTER ROLE a PASSWORD ''{PW}''' ; SELECT 'x'",
            "EXECUTE 'ALTER ROLE a PASSWORD ''<redacted>''' ; SELECT 'x'",
        ),
        (
            json.dumps({"sql": f'SELECT 1;\nALTER USER a\nIDENTIFIED BY "{PW}"', "rows": 1}),
            json.dumps({"sql": 'SELECT 1;\nALTER USER a\nIDENTIFIED BY "<redacted>"', "rows": 1}),
        ),
        (
            repr(f"ALTER ROLE \"a\"\nPASSWORD '{PW}'"),
            repr("ALTER ROLE \"a\"\nPASSWORD '<redacted>'"),
        ),
        # a statement that a server refuses is in run history as well: a quote is missing, or
        # another stands there
        ("ALTER USER a IDENTIFIED BY tig-er@9!", "ALTER USER a IDENTIFIED BY <redacted>"),
        ("ALTER USER a IDENTIFIED BY ti'ger", "ALTER USER a IDENTIFIED BY <redacted>"),
        (
            'ALTER USER a IDENTIFIED BY "ti ger\nSELECT 1',
            'ALTER USER a IDENTIFIED BY "<redacted>\nSELECT 1',
        ),
        ("ALTER ROLE a PASSWORD 'ti ger", "ALTER ROLE a PASSWORD '<redacted>"),
        ('ALTER ROLE a PASSWORD "tiger"', 'ALTER ROLE a PASSWORD "<redacted>"'),
        (f"ALTER ROLE a PASSWORD {PW};", "ALTER ROLE a PASSWORD <redacted>;"),
        # it looks like a placeholder, and in quotes it is none
        ("ALTER ROLE a PASSWORD '$ecret99'", "ALTER ROLE a PASSWORD '<redacted>'"),
        ('ALTER USER a IDENTIFIED BY "&ecret99"', 'ALTER USER a IDENTIFIED BY "<redacted>"'),
        ("alter user a identified by the;", "alter user a identified by <redacted>;"),
        # no `x'...'`, as SQL writes bytes: the quote ends the string
        (
            "SELECT 'ALTER USER a IDENTIFIED BY x' FROM t",
            "SELECT 'ALTER USER a IDENTIFIED BY <redacted>' FROM t",
        ),
        (
            "ALTER USER a IDENTIFIED BY HER ACCOUNT UNLOCK",
            "ALTER USER a IDENTIFIED BY <redacted> ACCOUNT UNLOCK",
        ),
        # a comment between the words
        (
            f"ALTER USER a IDENTIFIED /* new */ BY -- for Ann\n {PW}",
            "ALTER USER a IDENTIFIED /* new */ BY -- for Ann\n <redacted>",
        ),
    ],
)
def test_a_password_that_sql_sets_is_redacted(text, said):
    assert redact(text) == said
    assert redact(said) == said
    assert holds_unmistakable_credential(text) and not holds_unmistakable_credential(said)


@pytest.mark.parametrize(
    "text",
    [
        "SELECT password, 'x' AS pwd FROM users WHERE password IS NULL",
        "SELECT * FROM t WHERE status = 'PASSWORD' AND kind = 'new'",
        "SELECT * FROM t WHERE status = 'old PASSWORD' AND kind = 'new'",
        "SELECT * FROM t WHERE status IN ('a PASSWORD ', 'b')",
        "SELECT 'CREATE USER a IDENTIFIED BY ', 'b' FROM t",
        '{"sql": "ALTER USER a IDENTIFIED BY ", "rows": 1}',
        "ALTER USER scott IDENTIFIED BY :pw",
        "ALTER USER scott IDENTIFIED BY :pw1 ACCOUNT UNLOCK",
        "ALTER USER scott IDENTIFIED BY &pw",
        "ALTER USER scott IDENTIFIED BY &&pw1.;",
        "ALTER USER scott IDENTIFIED BY &1",
        'ALTER USER scott IDENTIFIED BY "&pw"',
        "ALTER USER scott IDENTIFIED BY ?",
        "ALTER USER scott IDENTIFIED BY <password>",
        "ALTER USER scott IDENTIFIED BY <your new password> ACCOUNT UNLOCK",
        'ALTER USER scott IDENTIFIED BY "${SCOTT_PW}"',
        "ALTER USER scott IDENTIFIED BY ***",
        "ALTER USER scott IDENTIFIED BY ...",
        "ALTER USER scott IDENTIFIED BY",
        'ALTER USER scott IDENTIFIED BY "',
        'ALTER USER scott IDENTIFIED BY ""',
        "ALTER USER scott IDENTIFIED EXTERNALLY",
        "CREATE USER scott IDENTIFIED GLOBALLY AS 'cn=scott'",
        "CREATE USER scott IDENTIFIED BY RANDOM PASSWORD",
        "ADMINISTER KEY MANAGEMENT SET KEY IDENTIFIED BY EXTERNAL STORE",
        "ALTER ROLE bob PASSWORD NULL VALID UNTIL '2027-01-01'",
        "ALTER USER bob PASSWORD EXPIRE",
        "ALTER ROLE bob PASSWORD ''",
        "ALTER ROLE bob PASSWORD '...'",
        "ALTER ROLE bob PASSWORD '%s'",
        "ALTER ROLE bob PASSWORD '{pw}'",
        "ALTER ROLE bob PASSWORD $1",
        # a statement put together: the quote ends a string and opens none
        "SELECT 'ALTER USER ' || u || ' IDENTIFIED BY ' || :pw FROM dual",
        "SELECT 'ALTER USER ' || u || ' IDENTIFIED BY \"' || pw || '\"' FROM dual",
        "SELECT 'ALTER ROLE a PASSWORD ' || quote_literal(pw) || ' LOGIN'",
        "EXECUTE 'ALTER ROLE a PASSWORD ''' || pw || ''' LOGIN'",
        'run("ALTER ROLE a PASSWORD \'" + pw + "\' LOGIN")',
        "run(f'ALTER USER {user} IDENTIFIED BY {pw}')",
        "run('ALTER USER a IDENTIFIED BY %s' % quoted)",
        "SELECT sql_text FROM v$sql WHERE sql_text LIKE '%IDENTIFIED BY %'",
        "SELECT sql_text FROM v$sql WHERE sql_text LIKE 'ALTER USER % IDENTIFIED BY %'",
        # English
        "each row is identified by its number",
        "Create user accounts identified by their mail address",
        "rows identified by customer, and by region",
        "The order identified by ORD-1001 and the row identified by 'a1b2c3d4' are gone",
        "connect to hosts identified by region",
        "we grant access to users identified by email",
        "ALTER USER scott ACCOUNT LOCK; rows identified by region",
        "what follows `IDENTIFIED BY` or PostgreSQL's `PASSWORD`",
        "IDENTIFIED BY and PASSWORD are words of SQL",
        "the password 'as typed' is kept nowhere",
        "a column password 'x'",
    ],
)
def test_what_is_no_password_beside_the_words_of_sql_is_kept(text):
    assert redact(text) == text
    assert not holds_unmistakable_credential(text)


@pytest.mark.parametrize(
    "text",
    [
        f"ALTER USER scott ACCOUNT UNLOCK IDENTIFIED BY {PW} REPLACE lion;",
        'CREATE USER bob IDENTIFIED BY "Tig er9"',
        "ALTER ROLE bob PASSWORD 'Tig''er 9'",
    ],
)
@pytest.mark.parametrize("before", [0, MAX_SPAN - 40, MAX_SPAN * 2])
def test_a_password_that_sql_sets_is_redacted_wherever_the_text_is_cut(text, before):
    """What says that it is one may stand before the cut, and its own half behind it."""
    front = "x" * before + "\n"
    whole = redact(front + text + " end\n" + front)
    assert whole == front + redact(text) + " end\n" + front
    text = front + text + " end\n" + front
    scrubber = Scrubber()
    for cut in range(len(front), len(text) - len(front)):
        assert _streamed([text[:cut], text[cut:]]) == whole
        parts = scrubber.scrub_parts(text, [0, cut, len(text)])
        assert "".join(parts) == whole
        # a part is read with so much of the text on both sides of it, and no more
        ahead, behind = text[: cut + MAX_SPAN], text[max(0, cut - MAX_SPAN) :]
        assert scrubber.scrub_parts(ahead, [0, cut]) == parts[:1]
        assert scrubber.scrub_after(behind, min(cut, MAX_SPAN)) == parts[1]


def test_no_password_that_sql_sets_is_told_by_more_than_a_cut_keeps():
    """What reads a text in parts keeps `MAX_SPAN` characters of it on both sides of a cut."""
    near = f"ALTER USER a{' ' * 900}IDENTIFIED{' ' * 400}BY{' ' * 400}{PW}"
    assert PW not in redact(near)
    far = f"ALTER USER a{' ' * MAX_SPAN}IDENTIFIED BY tiger"
    assert redact(far) == far
    far = f"ALTER USER a IDENTIFIED BY {('/*' + 'x' * 390 + '*/ ') * 30}tiger"
    assert redact(far) == far
    long = redact(f"ALTER ROLE a PASSWORD '{'ab c' * 3000}")
    assert len(f"ALTER ROLE a PASSWORD '{'ab c' * 3000}") - len(long) < MAX_SPAN


@pytest.mark.parametrize(
    "piece",
    [
        "alter user a identified by ",
        "identified by tiger99x ",
        "identified ",
        "IDENTIFIED BY '",
        "password 'a",
        "password '",
        "password ''",
        "alter role a password '",
        "alter user ",
        "/* ",
        "identified /*",
        "identified by --",
        "password $a$",
        "password ',",
        "identified by x replace ",
    ],
)
def test_a_text_full_of_the_words_of_sql_is_read_in_time_that_grows_with_its_length(piece):
    text = piece * (1_000_000 // len(piece))
    assert is_done_in(lambda: redact(text), 5)


# -- values the call was given ----------------------------------------------------------------


def test_each_value_is_redacted_longest_first():
    text = "login hunter2-long ok; again hunter2-long and hunter2 alone"
    out = redact(text, {"hunter2-long", "hunter2"})
    assert out == "login <redacted> ok; again <redacted> and <redacted> alone"


def test_a_short_value_is_redacted_as_a_whole_token_only():
    """A bound value is never kept, however short: as a token of its own. Inside longer text
    only a value of REDACT_MIN characters or more is: 7 in 777 is no value."""
    assert redact("row 7 of 777, id=7; a7b x-7", {"7"}) == (
        "row <redacted> of 777, id=<redacted>; a7b x-<redacted>"
    )
    assert redact("in 2026-12-17", {"2026"}) == "in <redacted>-12-17"
    assert redact("xhunter2y", {"hunter2"}) == "x<redacted>y"


@pytest.mark.parametrize(
    ("values", "said"),
    [
        ({"12"}, "line 12: id <redacted>, 120 rows"),
        ({"1"}, "line 12: id 12, 120 rows"),
        ({"line"}, "<redacted> 12: id 12, 120 rows"),
        # a value that is more than the number goes whole, and the number with it
        ({"line 12"}, "<redacted>: id 12, 120 rows"),
        ({"12: id"}, "line <redacted> 12, 120 rows"),
        ({"12", "12: id"}, "line <redacted> <redacted>, 120 rows"),
    ],
)
def test_a_number_of_toft_s_own_is_no_value_that_is_the_same(values, said):
    """`own` is where it stands: that place alone, and no more than the number."""
    assert Scrubber(values).scrub("line 12: id 12, 120 rows", (5, 7)) == said


def test_a_part_of_a_long_number_of_toft_s_own_is_no_value_either():
    scrubber = Scrubber({"1234"})
    assert scrubber.scrub("line 12345: id 12345", (5, 10)) == "line 12345: id <redacted>5"


def test_a_value_is_redacted_as_typed_percent_encoded_plus_encoded_and_decoded():
    secrets = {"p@ss word/1"}
    for form in ("p@ss word/1", "p%40ss%20word%2F1", "p%40ss+word%2F1"):
        assert redact(f"x {form} y", secrets) == "x <redacted> y", form
    assert redact("x p@ss y", {"p%40ss"}) == "x <redacted> y"  # given encoded, printed decoded


@pytest.mark.parametrize(
    "secret", ["PLANT\\oth\\77", "PLANT'9\"x\\y", "PLANT\nline", "PLANT-é-7", "a\\b"]
)
def test_a_value_is_redacted_as_python_and_json_write_it(secret):
    """A config that is printed shows `password='...'` with each backslash doubled."""
    said = [repr({"other": secret}), repr(secret), json.dumps(secret)]
    said.append(json.dumps({"other": secret}, ensure_ascii=False))
    scrubbed = [redact(text, secrets=[secret]) for text in said]
    assert scrubbed == [
        said[0].replace(repr(secret)[1:-1], "<redacted>"),
        said[1].replace(repr(secret)[1:-1], "<redacted>"),
        '"<redacted>"',
        '{"other": "<redacted>"}',
    ]


def test_a_value_that_is_not_text_is_redacted_and_never_raises():
    """A lone surrogate (a broken paste, bytes that are no UTF-8) can't be percent-encoded as
    UTF-8: the value is still redacted as typed, and redacting never fails on it."""
    odd = "pw\udcff-hunter"
    assert redact(f"x {odd} y", {odd}) == "x <redacted> y"
    assert Scrubber([odd]).scrub(f"a {odd}") == "a <redacted>"


def test_a_known_secret_inside_a_named_value_goes_whole():
    assert redact("password=hunter22x next", {"hunter22"}) == "password=<redacted> next"


def test_the_spans_are_where_text_would_be_replaced():
    scrubber = Scrubber({"hunter22"})
    text = "a hunter22 b password=x c"
    assert [text[s:e] for s, e in scrubber.spans(text)] == ["hunter22", "password=x"]
    assert scrubber.reach >= len("hunter22")


class _Counted(str):
    """Text that counts the scans made of it, each `find` and `startswith`: the work done,
    which a busy machine cannot change, as it changes the time taken."""

    finds = 0
    starts = 0

    def find(self, *args: Any) -> int:
        self.finds += 1
        return super().find(*args)

    def startswith(self, *args: Any) -> bool:
        self.starts += 1
        return super().startswith(*args)


def test_ten_thousand_values_over_a_mebibyte_are_found_without_a_scan_per_value():
    """A scrubber of 10,000 values never looks for each one through the whole text (10,000
    scans of 1 MiB): it finds them with a few scans, and tries values at one position in 50
    at most. Work is counted, not time, which a busy machine changes. Measured: 2 finds and
    13,244 startswith calls; 10 of the values take 36 finds."""
    rng = random.Random(9)
    alpha = string.ascii_letters + string.digits
    values = {"".join(rng.choices(alpha, k=rng.randint(4, 30))) for _ in range(10_000)}
    values |= {str(n) for n in range(1000)}  # short ids, whole tokens only
    words = [
        "copied",
        "rows",
        "to",
        "table",
        "in",
        "seconds",
        "reading",
        "file",
        "writing",
        "batch",
        "of",
        "the",
    ]
    printed = sorted(values)
    lines, ends, size = [], [], 0
    while size < 1 << 20:
        line = f"09:{rng.randint(0, 59):02d} " + " ".join(rng.choices(words, k=8))
        number, value = rng.randint(0, 99999), rng.choice(printed)  # most values, once or more
        lines.append(f"{line} {number} {value}")
        ends.append(value)
        size += len(lines[-1]) + 1
    text = _Counted("\n".join(lines))
    out = Scrubber(values).scrub(text)
    # each line ends with a value: one long enough that no word or number holds it is gone
    said = zip(out.split("\n"), ends, strict=True)
    long = [(line, value) for line, value in said if len(value) >= 8]
    assert len(long) > 1000
    assert all(line.endswith(f" {REDACTED}") and value not in line for line, value in long)
    assert text.finds < 10  # a scan per value would be 10,000
    assert text.finds + text.starts < len(text) // 50
    few = _Counted(text)
    Scrubber([value for _, value in long[:10]]).scrub(few)
    assert few.finds > 0  # the count sees the scrubber's scans: each of a few values is one


def test_of_many_values_that_begin_alike_the_longer_one_goes_whole():
    """No end of it is left behind when another value is its beginning."""
    values = {f"ORD-{n}" for n in range(1000, 2000)} | {"ORD-1500-north"}
    text = "ORD-1500-north, ORD-1500 and ORD-7"
    assert redact(text, values) == f"{REDACTED}, {REDACTED} and ORD-7"


def test_a_value_at_the_end_of_a_text_ends_there():
    """One look for each length finds a shorter value where a longer one would go on."""
    scrubber = Scrubber({f"ORD-{n}" for n in range(1000, 2000)} | {"ORD-1500-north"})
    assert scrubber.values_in("see ORD-1500") == [(4, 12)]
    stream = StreamScrubber(lambda: {f"ORD-{n}" for n in range(1000, 2000)} | {"ORD-1500-north"})
    assert stream.feed("rows 5\npassword=ORD-1500") + stream.finish() == (
        f"rows 5\npassword={REDACTED}"
    )


def test_many_values_that_begin_alike_are_found_as_fast_as_others():
    """100,000 ids such as `ORD-1000001` took 56 seconds over 60,000 characters: each was tried
    wherever one could begin. The bound is far above what a slow machine needs."""
    values = [f"ORD-{n}" for n in range(1_000_000, 1_050_000)]
    text = "\n".join(f"line {n} of ORD-{1_000_000 + n} and ORD-7" for n in range(2_000))
    started = time.perf_counter()
    scrubber = Scrubber(values)
    out = scrubber.scrub(text)
    assert time.perf_counter() - started < 5
    assert out == "\n".join(f"line {n} of {REDACTED} and ORD-7" for n in range(2_000))
    assert scrubber.scrub("xORD-10000019") == f"x{REDACTED}9"  # the longest there, in a word too


def test_many_values_and_many_short_texts_take_little_time_for_each():
    """Each text of a result is scrubbed by itself: each took 5 ms with 100,000 values."""
    scrubber = Scrubber([str(n) for n in range(1_000_000, 1_100_000)])
    texts = [f"loaded {n} rows of 1000{n:03d}" for n in range(1_000)]
    started = time.perf_counter()
    assert [scrubber.scrub(text) for text in texts][7] == f"loaded 7 rows of {REDACTED}"
    assert time.perf_counter() - started < 2


@pytest.mark.parametrize(
    "value", ["1000001", "a-b_c.d~e", "a b", "a+b", "50%", "a%20b", "é", "it's", 'say "x"', "\x7f"]
)
def test_the_forms_of_a_value_are_all_there_whatever_is_in_it(value):
    """Most values are written one way, and only those that are not are worked out."""
    wanted = {value, repr(value)[1:-1], json.dumps(value)[1:-1], quote(value, safe="")}
    wanted |= {json.dumps(value, ensure_ascii=False)[1:-1], quote_plus(value)}
    wanted.add(repr(f'"{value}')[2:-1])  # where the text about it has the other quotes
    assert forms(value) == wanted | {unquote(value), unquote_plus(value)}


# -- a secret that a text shows a part at a time ----------------------------------------------

BODY = [f"{letter}b3BlbnNzaC1r/ZXktdjEAAAAA+Bm5v{letter * 30}" for letter in "ABCDE"]
KEY = "\n".join(
    ["-----BEGIN OPENSSH PRIVATE KEY-----", *BODY, "-----END OPENSSH PRIVATE KEY-----", ""]
)
WALLET = "first-Quibblefen 6\r\nsecond-Quibblefen 7\r\n"


@pytest.mark.parametrize("secret", [KEY, WALLET, KEY.replace("\n", "\r\n")])
@pytest.mark.parametrize("before", ["", "2026-12-29 INFO ", "E   | "])
def test_each_line_of_a_secret_is_one_where_it_is_shown_alone(secret, before):
    """Output is shown as it comes, a line at a time, and a log writes a time before each. (The line
    end behind a key's first line goes with it.)"""
    scrubber = Scrubber([secret])
    for line in secret.splitlines():
        assert scrubber.scrub(f"{before}{line}\n").rstrip() == f"{before}{REDACTED}"
    stream, said = StreamScrubber(lambda: [secret]), ""
    for line in secret.splitlines():
        said += stream.feed(f"{before}{line}\n") + stream.idle()
    said += stream.finish()
    assert REDACTED in said and [line for line in secret.splitlines() if line in said] == []


def test_a_short_line_of_a_secret_stays_where_it_is_alone():
    """It may be any text's: `{`, `yes`, the end of a key."""
    scrubber = Scrubber(["name: x\nyes\n{\nsecond-Quibblefen 7"])
    assert scrubber.scrub("yes, it is {x}: second-Quibblefen 7") == f"yes, it is {{x}}: {REDACTED}"


def test_the_passwords_in_a_json_secret_are_secrets_too():
    """A program prints what it took out of it. A name, a kind and an address stay readable."""
    service = {
        "type": "service_account",
        "user": "report_reader",
        "url": "https://api.example.com/v2/token",
        "password": "Hollerbusch",
        "private_key": KEY,
        "key_id": "9f8e7d6c5b4a39281706f5e4d3c2b1a0",
        "logins": [{"token": "Größe-4411"}, {"port": 1521, "none": None}],
    }
    for secret in (json.dumps(service), json.dumps(service, indent=2, ensure_ascii=False)):
        scrubber = Scrubber([secret])
        for word in ("Hollerbusch", "Größe-4411", service["key_id"], *BODY):
            assert scrubber.scrub(f"it is {word}!") == f"it is {REDACTED}!"
        plain = "report_reader asks https://api.example.com/v2/token on 1521 as service_account"
        assert scrubber.scrub(plain) == plain


@pytest.mark.parametrize("text", ["{not json", "[1, 2", "[" * 50_000, '"alone"', "{}", "[]"])
def test_a_secret_that_only_looks_like_json_is_one_all_the_same(text):
    assert Scrubber([text]).scrub(f"a {text} b") == f"a {REDACTED} b" or len(text) < REDACT_MIN


def test_a_long_text_is_a_secret_only_whole():
    """A bound text of a megabyte is no secret of several lines: its lines are not looked for."""
    text = "".join(f"line number {n} of a long text\n" for n in range(40_000))
    assert Scrubber([text]).scrub("line number 7 of a long text") == "line number 7 of a long text"
    assert Scrubber([text]).scrub(f"a {text}b") == f"a {REDACTED}\nb"  # its end tells nothing


# -- a value that a text shows in part ---------------------------------------------------------

LONG = "Qz7Kp2mV9xRb" + "4LwP8sNc6HfJ3dG" + "aE1uQo0iXzWq3"


@pytest.mark.parametrize(
    ("text", "said"),
    [  # how pytest shortens a failure: in its middle, then the line at the terminal's width
        (
            f"assert '{LONG[:12]}...{LONG[-13:]}' == 'x'",
            f"assert '{REDACTED}...{REDACTED}' == 'x'",
        ),
        (f"cannot log in with {LONG[:20]}...", f"cannot log in with {REDACTED}..."),
        (f"assert '{LONG[:12]}...{LONG[-13:-6]}...", f"assert '{REDACTED}...{REDACTED}..."),
        (f"{{'a': 1, 'pas...{LONG[-9:]}'}}", f"{{'a': 1, 'pas...{REDACTED}'}}"),
        (f"| {LONG[:9]}… |", f"| {REDACTED}… |"),  # a table's cell
        (f"'{LONG[:5]}[33 chars]{LONG[-5:]}' != 'x'", f"'{REDACTED}[33 chars]{REDACTED}' != 'x'"),
        (f"a value{LONG[:4]}... b", f"a value{REDACTED}... b"),
        (f"'{LONG[:12]}'... is long", f"'{REDACTED}'... is long"),
        (f"{LONG[:12]}[...]{LONG[-9:]} x", f"{REDACTED}[...]{REDACTED} x"),
    ],
)
def test_a_piece_of_a_value_beside_what_shortens_it_is_redacted(text, said):
    assert redact(text, {LONG}) == said
    many = {LONG, *(f"other-{n}" for n in range(100))}
    assert redact(text, many) == said


@pytest.mark.parametrize(
    "text",
    [
        f"assert '{LONG[:3]}...{LONG[-3:]}' == 'x'",  # too short to tell anything
        "loading... done ... and so on",
        f"{LONG[:12]} ... {LONG[-13:]}",  # nothing is cut there
        f"{LONG[2:12]}...",  # no text is cut before the value begins
    ],
)
def test_what_stands_beside_dots_and_is_no_piece_of_a_value_is_kept(text):
    assert redact(text, {LONG}) == text


def test_a_piece_of_a_value_that_repeats_itself_goes_whole():
    value = "7Qz9" * 3 + "kW" + "4Lp2" * 3
    text = f"'{value[:8]}...{value[-8:]}'"
    assert redact(text, {value}) == f"'{REDACTED}...{REDACTED}'"


def test_a_piece_of_a_value_is_no_whole_one():
    """Who asks where a value is (promote's scan, a preset) asks for the whole one."""
    scrubber = Scrubber({LONG})
    assert not scrubber.holds(f"{LONG[:12]}...") and scrubber.values_in(f"{LONG[:12]}...") == []
    assert scrubber.spans(f"{LONG[:12]}...") == [(0, 12)]


@pytest.mark.parametrize("unit", ["abcd...", "...", "abcd" * 50 + "...", "…abcd"])
def test_a_text_full_of_dots_is_scrubbed_in_time_that_grows_with_its_length(unit):
    values = {"abcd" * 100 + str(n) for n in range(300)}
    text = unit * (200_000 // len(unit))
    started = time.perf_counter()
    Scrubber(values).scrub(text)
    assert time.perf_counter() - started < 5


def test_a_long_value_that_repeats_itself_is_looked_for_in_time():
    """Each place where a piece may begin was compared whole: 7 seconds for 160,000 letters."""
    value = "a" * 160_000
    started = time.perf_counter()
    for text in (f"...b{value[1:]}", f"{value[1:]}b..."):
        assert "aaaa" not in redact(text, {value})
    assert time.perf_counter() - started < 2


def test_a_log_full_of_dots_is_scrubbed_in_little_more_time_as_it_is_written():
    """Each piece that comes has what came before looked at again: 1,000 lines took 22 seconds."""
    rng = random.Random(3)
    values = {rng.randbytes(16).hex() for _ in range(500)}
    stream = StreamScrubber(lambda: values)
    started = time.perf_counter()
    said = "".join(stream.feed(f"Loading table_{n:04d}... done\n") for n in range(500))
    assert time.perf_counter() - started < 6
    assert (said + stream.finish()).count("... done\n") == 500


# -- a text by its parts ---------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(20))
def test_the_parts_of_a_text_are_the_whole_of_it_scrubbed(seed):
    rnd = random.Random(seed)
    secrets = ["MRKsecret-7Q4Z", "secret-7Q4Z MRKother"]  # one goes on in the other
    words = [*secrets, "a", "PGPASSWORD=MRKthird1", "row\n", "postgres://u:MRKfourth@h/db"]
    text = " ".join(rnd.choices(words, k=60))
    scrubber = Scrubber(secrets)
    cuts = [0, *sorted(rnd.randrange(len(text)) for _ in range(9)), len(text)]
    parts = scrubber.scrub_parts(text, cuts)
    assert len(parts) == 10 and "".join(parts) == scrubber.scrub(text)
    assert "MRK" not in "".join(parts)
    after = scrubber.scrub_parts(text, cuts[3:])
    assert "".join(after) == scrubber.scrub_after(text, cuts[3])


def test_a_replacement_is_in_the_part_that_it_begins_in_and_no_rest_of_it_in_another():
    text = "a MRKsecret-7Q4Z b"
    parts = Scrubber(["MRKsecret-7Q4Z"]).scrub_parts(text, [0, 5, 9, 17, len(text)])
    assert parts == ["a <redacted>", "", " ", "b"]


# -- text that comes in pieces: StreamScrubber -------------------------------------------------


def _streamed(pieces: list[str], secrets: tuple[str, ...] = (), idle_after: int = -1) -> str:
    stream = StreamScrubber(lambda: secrets)
    out = []
    for i, piece in enumerate(pieces):
        out.append(stream.feed(piece))
        if i == idle_after:
            out.append(stream.idle())
    out.append(stream.finish())
    return "".join(out)


def test_a_secret_written_in_pieces_is_scrubbed_whole():
    """Cut anywhere, and given back whole lines in a pause after the first piece: the secret
    and the value after a secret's name go, as they would from the whole text."""
    marker = "MRKsecret-7Q4Z"
    text = f"first line\nconnecting with {marker} now\n"
    named = "first line\nPGPASSWORD=MRKsecret-7Q4Z here\n"
    for cut in range(1, len(text)):
        said = _streamed([text[:cut], text[cut:]], (marker,), idle_after=0)
        assert marker[:6] not in said and said == redact(text, (marker,))
    for cut in range(1, len(named)):
        said = _streamed([named[:cut], named[cut:]], idle_after=0)
        assert marker[:6] not in said and said == redact(named)


@pytest.mark.parametrize(
    "text",
    [
        "| password | hunter2 |",  # a row of a table
        f"GET /back?code={LONG} 200",
        f"assert '{LONG[:12]}...{LONG[-13:-6]}... 1 failed",
        "WHERE password='hunter2 x\nnext",  # a quote that is never closed
        r"{\"password\": \"hunter2\"}",
    ],
)
def test_what_is_told_by_what_stands_beside_it_is_scrubbed_wherever_the_text_is_cut(text):
    whole = redact(text, (LONG,))
    assert whole != text
    for cut in range(1, len(text)):
        assert _streamed([text[:cut], text[cut:]], (LONG,)) == whole


def test_no_row_of_a_table_is_replaced_by_more_than_one_pattern_may():
    """What reads a text in parts keeps `MAX_SPAN` characters of it before a cut."""
    assert redact(f"| password{' ' * 900}|{' ' * 900}hunter2 |").endswith(f"{REDACTED} |")
    far = f"| password{' ' * MAX_SPAN}| hunter2 |"
    assert redact(far) == far


def test_what_is_given_back_is_final_and_the_end_is_held_until_more_comes():
    stream = StreamScrubber(lambda: ("MRKsecret-7Q4Z",))
    assert stream.feed("one line\nhalf a line") == ""  # within reach of the end: held
    assert stream.idle() == "one line\n"  # idle: its whole lines, scrubbed
    assert stream.feed(" MRKsec") == ""
    assert stream.idle() == ""
    assert stream.feed("ret-7Q4Z done\n") == ""
    assert stream.finish() == "half a line <redacted> done\n"


def test_a_long_stream_is_given_back_as_it_comes_but_its_last_reach():
    stream = StreamScrubber(lambda: ())
    filler = "x" * (MAX_SPAN * 3)
    given = stream.feed(filler)
    assert given == filler[: len(filler) - MAX_SPAN]
    assert stream.finish() == filler[-MAX_SPAN:]


def test_a_secret_marked_meanwhile_is_scrubbed_from_what_is_still_held():
    found: list[str] = []
    stream = StreamScrubber(lambda: found)
    assert stream.feed("token MRKlater-9X ") == ""
    found.append("MRKlater-9X")
    assert "MRKlater" not in stream.finish()


@pytest.mark.parametrize("piece", ["a://", "a/,@,"])
def test_a_text_full_of_marks_is_scrubbed_in_time_that_grows_with_its_length(piece):
    """Each place a login could start is tried once, not once for every mark near it: 5,000
    characters of `a://` took 16 seconds. The bound is far above what a slow machine needs."""
    text = piece * (6_000 // len(piece))
    started = time.perf_counter()
    redact(text)
    assert time.perf_counter() - started < 2


# -- blanks and line ends at the ends of a secret --------------------------------------------------

ENDS = ["\n{}\n", " {}", "{} ", "\t{}", "\r\n{}", "\n\n  {}\r\n", "{}\n"]


@pytest.mark.parametrize("about", ENDS)
@pytest.mark.parametrize("secret", ["hunter2-4711", "Größenwahn-Käfer-77", KEY.strip()])
def test_a_secret_is_known_without_the_blanks_and_line_ends_about_it(about: str, secret: str):
    """A key in triple quotes begins with a line end, a pasted one ends with it, and a program
    takes them away. They tell nothing, and stay."""
    assert redact(f"login {secret}, more", [about.format(secret)]) == "login <redacted>, more"
    shown = redact(about.format(secret), [about.format(secret)])
    assert shown == about.format("<redacted>")
    assert redact(repr(about.format(secret)), [about.format(secret)]) == repr(shown)


def test_a_value_that_is_all_blanks_but_a_few_letters_is_looked_for_as_it_is():
    assert redact("a ab b", ["  ab  "]) == "a ab b"
    assert redact("a[  ab  ]b", ["  ab  "]) == "a[<redacted>]b"


@pytest.mark.parametrize("about", ENDS)
def test_a_line_is_given_by_a_stream_whatever_a_secret_begins_with(about: str):
    stream = StreamScrubber(lambda: [about.format("hunter2-4711")])
    stream.feed("Serving on http://127.0.0.1:8000\n")
    assert stream.idle() == "Serving on http://127.0.0.1:8000\n"


# -- a secret that somebody else has read ----------------------------------------------------------


ODD = ["Größenwahn-Käfer-77", "Pfennigfuchs€991", "Mật-khẩu-của-tôi-77", "Ágnes-Íris-Ýr-77"]
ODD += ["Fuchs-🦊-Größe-77"]
PAGES = ("utf-8", "latin-1", "cp1252", "cp437", "cp850", "ascii")


@pytest.mark.parametrize("secret", ODD)
@pytest.mark.parametrize("read_as", PAGES)
@pytest.mark.parametrize("page", PAGES)
def test_a_secret_is_hidden_in_whatever_page_it_was_written_and_in_whatever_it_was_read(
    secret: str, page: str, read_as: str
):
    """A task or a kit reads a file, or what a program says, by itself (`text=True`, `open(path)`):
    toft has a text of it then, with a mark or other letters for each that is beyond ASCII. The
    most common one is UTF-8 that was read in Windows' own page: `GrÃ¶ÃŸe`."""
    text = f"it said {secret} twice".encode(page, "replace").decode(read_as, "replace")
    assert redact(text, [secret]) == "it said <redacted> twice"


@pytest.mark.parametrize("read_as", ["latin-1", "cp437", "cp850"])
def test_so_is_one_where_the_systems_own_page_is_utf_8(monkeypatch, read_as: str):
    """Linux, a Mac, and a Windows that is set to it."""
    monkeypatch.setattr(locale, "getencoding", lambda: "utf-8")
    secret = f"Über-Größe-{read_as}"
    assert redact(f"it is {secret}!".encode().decode(read_as), [secret]) == "it is <redacted>!"


@pytest.mark.parametrize("page", ["cp850", "cp437", "utf-8"])
@pytest.mark.parametrize("read_as", ["utf-8", "cp1252", "cp850"])
def test_a_secret_that_windows_powershell_read_and_wrote_is_hidden(monkeypatch, page, read_as):
    """`Get-Content dot.env` takes a file of UTF-8 for Windows' own page, and is written in the
    console's: the one secret was misread twice."""
    monkeypatch.setattr(locale, "getencoding", lambda: "cp1252")
    secret = f"Größenwahn-{page}-{read_as}-Käfer"
    got = secret.encode().decode("cp1252").encode(page, "replace").decode(read_as, "replace")
    assert redact(f"it is {got}!", [secret]) == "it is <redacted>!"


@pytest.mark.skipif(sys.platform != "win32", reason="it is Windows that reads so")
def test_a_secret_that_windows_itself_read_is_hidden():
    """A byte that a page lacks is a letter to Windows (and to .NET), and a mark to Python."""
    for secret in ("Ágnes-Öl-Ýr-77", "Íris-Straße-4711"):
        for page in (1252, 437, 850):
            got, _ = codecs.code_page_decode(page, secret.encode(), "replace", True)
            assert redact(f"it is {got}!", [secret]) == "it is <redacted>!"


@pytest.mark.parametrize("secret", ODD)
@pytest.mark.parametrize("page", PAGES)
def test_a_secret_is_hidden_in_the_bytes_that_python_shows(secret: str, page: str):
    """`print(done.stdout)` with no `text=True`, in a list, a traceback, and in JSON."""
    for before in ("it said ", "it's ", 'it\'s "so" '):  # each has other quotes about it
        data = f"{before}{secret} twice\n".encode(page, "replace")
        for shown in (repr(data), repr([data]), json.dumps({"out": repr(data)}), repr(repr(data))):
            scrubbed = redact(shown, [secret])
            assert "<redacted> twice" in scrubbed, shown
            assert secret[-3:] not in scrubbed


@pytest.mark.parametrize("many", [1, 60])
def test_a_piece_of_one_that_was_misread_goes_beside_what_shortens_it(many: int):
    """pytest's one line for a test that compared what a program said, cut once more."""
    secrets = [f"Größenwahn-Käfer-{n}-Straßenfuß" for n in range(many)]
    read = secrets[0].encode().decode("latin-1")
    shown = repr(secrets[0].encode())[2:-1]
    for look in (read, shown):
        assert redact(f"'{look[:20]}...{look[-20:]}' == 'x'", secrets) == (
            "'<redacted>...<redacted>' == 'x'"
        )
        assert redact(f"'...{look[12:30]}...'", secrets) == "'...<redacted>...'"


def test_a_secret_with_quotes_is_hidden_whichever_stand_about_it():
    for secret in ("it's-4711-über", "it's-4711-plain", "both'-and\"-über", "a\\b'c-über"):
        for beside in ("", "'", '"', "'\""):
            text = f"login {secret} {beside}"
            written = (repr(text.encode(page, "replace")) for page in PAGES)
            for shown in (repr(text), *written):
                assert redact(shown, [secret]).count("<redacted>") == 1, shown
                assert "4711" not in redact(shown, [secret])


@pytest.mark.parametrize("own", ["cp852", "cp1250", "cp866", "cp1258", "cp932"])
def test_the_pages_of_this_computer_are_among_those(monkeypatch, own: str):
    """Windows' own and its console's, whichever they are."""
    monkeypatch.setattr(redact_module, "pages", lambda: (own, "cp1252", "ascii"))
    for secret in ODD:
        for page, read_as in ((own, "cp1252"), (own, "utf-8"), ("utf-8", own), ("cp1252", own)):
            text = f"it said {secret} twice".encode(page, "replace").decode(read_as, "replace")
            assert Scrubber([secret]).scrub(text) == "it said <redacted> twice", (page, read_as)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own way to read a page")
def test_what_windows_reads_of_a_byte_that_the_page_lacks_is_known():
    """`Á` is C3 81 in UTF-8, and cp1252 has no 81: a mark to Python, U+0081 to .NET."""
    read = codecs.code_page_decode(1252, "it said Ágnes-Íris-77".encode(), "replace", True)[0]
    assert "\x81" in read
    assert redact(read, ["Ágnes-Íris-77"]) == "it said <redacted>"


def test_a_short_secret_that_lost_letters_hides_no_word_like_it():
    text = "Gr\ufffd\ufffde Gr??e du?ng d\ufffd\ufffdng K\ufffdfer K?fer Grosse dang"
    assert redact(text, ["Größe", "đường", "Käfer", "đăng"]) == text
    assert redact("K\ufffdfer-7 K?fer-7", ["Käfer-7"]) == "<redacted> <redacted>"
