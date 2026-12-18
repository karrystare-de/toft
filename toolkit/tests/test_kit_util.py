"""The utilities' shared block (template/kit_util.py)."""

from __future__ import annotations

import argparse
import json
import ssl
import sys
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal
from urllib.parse import quote, quote_plus

import pytest

from tool_harness import load_util_template

ku = load_util_template()


def _run(work, argv=(), environ=None, shape="oneshot", **kw):
    return ku.run("demo", work, argv=list(argv), environ=dict(environ or {}), shape=shape, **kw)


@pytest.mark.parametrize(
    "raw,ports",
    [("80", [80]), ("80, 8080-8082", [80, 8080, 8081, 8082]), ("22,22", [22])],
)
def test_parse_ports(raw, ports):
    assert ku.parse_ports(raw) == ports


@pytest.mark.parametrize("raw", ["0", "70000", "9-3", "http", "1-5000"])
def test_bad_ports_exit_2(raw):
    with pytest.raises(ku.UtilError) as e:
        ku.parse_ports(raw)
    assert e.value.exit_code == 2 and e.value.code == "BAD_SETTING"


def test_placeholder_setting_exits_2(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")

    def work(ctx):
        ctx.env.get("DEMO_HOST")

    assert _run(work, environ={"DEMO_HOST": "<host>"}) == 2
    assert "PLACEHOLDER_SETTING" in capsys.readouterr().err


def test_json_report_shape(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")

    def work(ctx):
        ctx.report.result["answer"] = 42
        ctx.report.warn("careful")

    assert _run(work, ["--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["schema"] == "kit-utility-report" and data["schema_version"] == 1
    assert {
        "tool",
        "build",
        "kind",
        "shape",
        "ok",
        "exit_code",
        "result",
        "warnings",
        "error",
        "duration_ms",
    } <= set(data)
    assert data["kind"] == "utility" and data["result"] == {"answer": 42}
    assert data["warnings"] == ["careful"]


def test_secrets_are_scrubbed_everywhere(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")

    def work(ctx):
        secret = ctx.env.secret("DEMO_PASSWORD")
        ctx.report.say(f"line {secret}")
        ctx.report.result["v"] = f"x{secret}x"
        ctx.report.warn(f"w {secret}")
        raise ku.UtilError("BAD", 1, f"m {secret}", f"h {secret}")

    assert _run(work, environ={"DEMO_PASSWORD": "hunter22"}) == 1
    out, err = capsys.readouterr()
    assert "hunter22" not in out + err and "***" in out
    assert _run(work, ["--json"], environ={"DEMO_PASSWORD": "hunter22"}) == 1
    out, err = capsys.readouterr()
    assert "hunter22" not in out + err


@pytest.mark.parametrize(
    ("value", "secret"),
    [
        ("md:shop?motherduck_token=eyJhbGci.TOKEN", "eyJhbGci.TOKEN"),
        ("mongodb://u:pa+ss%2Bword@h/", "pa ss+word"),
        ("postgresql://u:SUPER%25SECRET@h/db", "SUPER%SECRET"),
        ("https://h/x?api_key=abc123&page=2", "abc123"),
        ("host=h port=1 password=pw1234 dbname=x", "pw1234"),
        # User info with no password may be a token (NATS): hidden where the URL shows it.
        ("nats://Zqtoken99@h:4222", "//Zqtoken99@"),
        ("nats://h1:4222,nats://tok%2Fen99@h2:4222", "//tok%2Fen99@"),
        # A password may hold @, /, ? or #: user info runs to the last @ a host follows.
        ("http://hu:p@LK7+s/ x!%@127.0.0.1:5960/p", "p@LK7+s/ x!%"),
        ("http://hu:a#b?c@h/p?q=1", "a#b?c"),
        ("https://hu:pw/x@h:8443/p?email=a@b.example", "pw/x@h:8443/p?email=a"),
        ("mongodb://u:p,w0rd@h1,h2/db", "p,w0rd"),
        # A %-encoded key=value pair (an Azure SAS) is registered decoded too.
        ("sv=2022-11-02&sig=s1gn%2Fx%2By", "s1gn/x+y"),
        ("sv=2022-11-02&sig=s1gn%2Fx%2By", "s1gn%2Fx%2By"),
    ],
)
def test_secrets_inside_a_query_or_user_info_are_found(value, secret):
    assert secret in ku.embedded_secrets(value)


def test_embedded_secrets_leave_ordinary_values():
    assert ku.embedded_secrets("mongodb://h/db?authSource=admin&replicaSet=rs0") == []
    assert ku.embedded_secrets("https://example.com/path") == []
    assert ku.embedded_secrets("https://example.com:8443/u/@me?email=a@b.example") == []
    assert ku.embedded_secrets("http://[::1]:8080/x@y") == []
    assert "alice" not in ku.embedded_secrets("postgresql://alice:pw1234@h/db")
    assert len(ku.embedded_secrets("redis://:samepw1@h,redis://:samepw1@h2")) == 1


def test_a_url_token_setting_never_prints(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")

    def work(ctx):
        ctx.report.say(f"url {ctx.env.get('DEMO_URL')}")

    assert _run(work, environ={"DEMO_URL": "nats://Zqtoken99@h:4222"}) == 0
    out = capsys.readouterr().out
    assert "Zqtoken99" not in out and "nats://***@h:4222" in out


def test_a_user_alone_is_hidden_only_inside_its_url(capsys, monkeypatch, tmp_path):
    """A user name with no password may be a token (NATS): it is hidden inside the URL, never
    as a word everywhere (postgres is the user and the engine)."""
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")

    def work(ctx):
        ctx.report.result["engine"] = "postgres"
        ctx.report.say(f"engine postgres at {ctx.env.get('DEMO_URL')}")

    url = "postgresql://postgres@db:5432/sales"
    assert _run(work, ["--json"], environ={"DEMO_URL": url}) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["result"]["engine"] == "postgres"
    assert _run(work, environ={"DEMO_URL": url}) == 0
    assert capsys.readouterr().out.strip() == "engine postgres at postgresql://***@db:5432/sales"


@pytest.mark.parametrize(
    "url",
    ["http://hu:s3cretpw@h/p", "http://hu:p@s3cret/x!@h:1/p", "https://h/x?token=s3cretpw",
     "nats://s3cretpw@h:4222"],
)  # fmt: skip
def test_credentials_in_a_url_argument_are_secrets(capsys, monkeypatch, tmp_path, url):
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")

    def add(parser):
        parser.add_argument("target")

    def work(ctx):
        ctx.report.say(f"target {ctx.args.target}")
        raise ku.UtilError("BAD", 1, f"no answer from {ctx.args.target}")

    assert _run(work, [url], add_arguments=add) == 1
    out, err = capsys.readouterr()
    assert "s3cret" not in out + err and "***" in out


def test_a_utility_can_keep_its_arguments_as_given(capsys, monkeypatch, tmp_path):
    """encode and curlconvert print what they are given: that is their job."""
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")

    def add(parser):
        parser.add_argument("target")

    def work(ctx):
        ctx.report.say(ctx.args.target)

    url = "http://hu:s3cretpw@h/p"
    assert _run(work, [url], add_arguments=add, argument_secrets=False) == 0
    assert capsys.readouterr().out.strip() == url


@pytest.mark.parametrize(
    ("url", "login", "bare"),
    [
        ("http://hu:p@x/y@h:1/p?q", "hu:p@x/y", "http://h:1/p?q"),
        ("nats://tok@h:4222", "tok", "nats://h:4222"),
        ("https://h:8443/u/@me", "", "https://h:8443/u/@me"),
        ("h:8080", "", "h:8080"),
    ],
)
def test_url_login_splits_at_the_last_at_a_host_follows(url, login, bare):
    assert ku.url_login(url) == (login, bare)


@pytest.mark.parametrize(
    ("settings", "names"),
    [
        (("DEMO_URL",), "DEMO_URL"),
        (("DEMO_HOST", "DEMO_PORT"), "DEMO_HOST and DEMO_PORT"),
        (("A_HOST", "A_PORT", "A_PROXY"), "A_HOST, A_PORT and A_PROXY"),
    ],
)
def test_network_hint_names_the_settings(settings, names):
    assert ku.network_hint(*settings) == (
        f"Check {names}, and whether a firewall, proxy or VPN blocks the connection."
    )


LONG_SECRET = "Zq-secret-value-123"


def test_clip_scrubs_before_it_cuts():
    text = "x" * 190 + LONG_SECRET + "\nsecond line"
    assert ku.clip(text, [LONG_SECRET]) == "x" * 190 + "***"
    assert ku.clip(text, [LONG_SECRET], limit=192) == "x" * 190 + "**"
    assert ku.failure_reason(RuntimeError("y" * 180 + LONG_SECRET), [LONG_SECRET]) == (
        "RuntimeError: " + "y" * 180 + "***"
    )


def test_a_classified_error_is_scrubbed_before_it_is_cut():
    rules = (("boom", "BOOM", 1, "It went boom", "Check DEMO_URL."),)
    message = ku.classify_error(RuntimeError("boom " + "y" * 470 + LONG_SECRET + "z" * 40), rules,
                                [LONG_SECRET]).message  # fmt: skip
    assert LONG_SECRET[:6] not in message and message.endswith("***" + "z" * 8 + ")")
    long = ku.classify_error(RuntimeError("boom " + "z" * 900), rules, []).message
    assert len(long) == len("It went boom ()") + ku.MAX_DETAIL


def test_tls_context_verifies_unless_told_not_to():
    import ssl

    strict = ku.tls_context()
    assert strict.verify_mode == ssl.CERT_REQUIRED and strict.check_hostname
    loose = ku.tls_context(None, verify=False)
    assert loose.verify_mode == ssl.CERT_NONE and not loose.check_hostname


def test_tls_context_trusts_the_ca_and_presents_a_client_certificate(monkeypatch):
    import ssl

    made = []

    class Context:
        check_hostname = True
        verify_mode = ssl.CERT_REQUIRED

        def load_cert_chain(self, cert, key):
            made.append(("chain", cert, key))

    def create(cafile=None):
        made.append(("ca", cafile))
        return Context()

    monkeypatch.setattr(ku.ssl, "create_default_context", create)
    ku.tls_context("ca.pem", cert="c.pem", key="k.pem")
    ku.tls_context("ca.pem")
    assert made == [("ca", "ca.pem"), ("chain", "c.pem", "k.pem"), ("ca", "ca.pem")]


@pytest.mark.parametrize("secret", ["pa ss+word", "a/b?c=d&e"])
def test_scrub_covers_every_url_encoding_of_a_secret(secret):
    text = f"{secret} | {quote(secret, safe='')} | {quote_plus(secret)}"
    assert ku.scrub(text, [secret]) == "*** | *** | ***"


def test_unexpected_exception_reports_type_only(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")

    def work(ctx):
        raise ValueError("secret detail")

    assert _run(work) == 1
    err = capsys.readouterr().err
    assert "UNEXPECTED: ValueError" in err and "secret detail" not in err


def test_version_and_help(capsys):
    assert _run(lambda ctx: None, ["--version"]) == 0
    assert "not bundled with kit" in capsys.readouterr().out
    assert _run(lambda ctx: None, ["--help"]) == 0
    assert _run(lambda ctx: None, ["--nope"]) == 2


def test_server_has_duration_and_serve_stops():
    started = time.monotonic()
    assert ku.serve(ku.Report(), 0.2) == "duration"
    assert 0.15 < time.monotonic() - started < 2
    stop = threading.Event()
    threading.Timer(0.1, stop.set).start()
    assert ku.serve(ku.Report(), None, stop) == "stopped"


def test_server_events_are_json_lines(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")

    def work(ctx):
        ctx.report.event("connect", "from 1.2.3.4", peer="1.2.3.4")
        ctx.report.result["connections"] = 1

    assert _run(work, ["--json", "--duration", "1"], shape="server") == 0
    lines = capsys.readouterr().out.splitlines()
    assert json.loads(lines[0])["event"] == "connect"
    assert json.loads(lines[-1])["result"] == {"connections": 1}


def test_env_file_and_relative_paths(tmp_path, monkeypatch):
    env_file = tmp_path / "x.env"
    env_file.write_text('DEMO_DIR="out dir" # comment\nDEMO_N=5\n', encoding="utf-8")
    seen = {}

    def work(ctx):
        seen["dir"] = ctx.env.path("DEMO_DIR")
        seen["n"] = ctx.env.integer("DEMO_N", 1)

    assert _run(work, ["--env", str(env_file)]) == 0
    assert seen["dir"] == ku.SCRIPT_DIR / "out dir" and seen["n"] == 5
    assert _run(work, ["--env", str(tmp_path / "missing.env")]) == 2


def test_options_between_optional_positionals(capsys, monkeypatch, tmp_path):
    # Python 3.12.3's parse_args leaves the second "?" positional unmatched after an option.
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")
    seen = {}

    def add(parser):
        parser.add_argument("kind", nargs="?")
        parser.add_argument("text", nargs="?")
        parser.add_argument("-d", action="store_true")

    def work(ctx):
        seen.update(vars(ctx.args))

    code = _run(work, ["--json", "hex", "-d", "41"], add_arguments=add)
    assert code == 0 and (seen["kind"], seen["text"], seen["d"]) == ("hex", "41", True)


def test_remainder_still_parses(monkeypatch, tmp_path):
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")
    seen = {}

    def add(parser):
        parser.add_argument("command", nargs="...")

    def work(ctx):
        seen["command"] = ctx.args.command

    assert _run(work, ["--", "echo", "-n", "x"], add_arguments=add) == 0
    assert seen["command"][-3:] == ["echo", "-n", "x"]


def test_non_utf8_stdout_still_prints_vietnamese(monkeypatch, tmp_path):
    """A redirected stdout on Windows is cp1252; help and output in Vietnamese must not crash."""
    import io

    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr(ku.sys, "stdout", stream)

    def work(ctx):
        ctx.report.say("Một triệu đồng")

    def add(parser):
        parser.add_argument("--unit", help="đơn vị, mặc định đồng")

    assert ku.run("tiền", work, argv=["--help"], environ={}, shape="oneshot",
                  add_arguments=add) == 0  # fmt: skip
    assert _run(work) == 0
    ku.sys.stdout.flush()
    text = raw.getvalue().decode("utf-8")
    assert "mặc định đồng" in text and "Một triệu đồng" in text


def test_need_imports_a_module_but_never_the_scripts_own_file(monkeypatch, tmp_path):
    script_dir, lib = tmp_path / "script", tmp_path / "lib"
    for folder, value in ((script_dir, "the script"), (lib, "the library")):
        folder.mkdir()
        (folder / "kit_need_probe.py").write_text(f"WHO = {value!r}\n", encoding="utf-8")
    monkeypatch.setattr(ku, "SCRIPT_DIR", script_dir.resolve())
    monkeypatch.setattr(sys, "path", [str(script_dir), str(lib), *sys.path])
    monkeypatch.delitem(sys.modules, "kit_need_probe", raising=False)
    assert ku.need("kit_need_probe").WHO == "the library"


def test_need_returns_an_imported_module_without_walking_sys_path(monkeypatch):
    """Rebuilding sys.path costs about 0.5 ms an entry on Windows, and procwatch calls need()
    for every running process."""

    class Unresolvable(type(ku.SCRIPT_DIR)):
        def resolve(self, strict=False):
            raise AssertionError("need() walked sys.path for a module already imported")

    monkeypatch.setattr(ku, "Path", Unresolvable)
    assert ku.need("json") is json
    with pytest.raises(AssertionError):  # a new import still skips the script's folder
        ku.need("kit_need_probe_not_imported")


def test_need_waits_for_a_module_another_thread_is_still_importing(tmp_path, monkeypatch):
    """The module is in sys.modules while its code runs; need() must not hand it out then."""
    gate = type(sys)("kit_need_gate")
    gate.started, gate.release = threading.Event(), threading.Event()
    monkeypatch.setitem(sys.modules, "kit_need_gate", gate)
    (tmp_path / "kit_need_slow.py").write_text(
        "import kit_need_gate\nkit_need_gate.started.set()\nkit_need_gate.release.wait(5)\n"
        "READY = True\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "kit_need_slow", raising=False)
    importer = threading.Thread(target=ku.importlib.import_module, args=("kit_need_slow",))
    importer.start()
    assert gate.started.wait(5)
    seen = []
    caller = threading.Thread(target=lambda: seen.append(ku.need("kit_need_slow").__dict__.copy()))
    caller.start()
    caller.join(0.3)  # a need() that does not wait returns the half-imported module by now
    gate.release.set()
    importer.join(5)
    caller.join(5)
    assert seen and seen[0].get("READY") is True


# -- added in toft: every exit code, and --self-test -------------------------------------


def test_exit_codes(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")
    rules = ((r"HTTP 401", "REFUSED", ku.EXIT_REFUSED, "The login was refused.", "Check X_TOKEN."),)

    def failed(ctx):
        raise ku.UtilError("FAILED", ku.EXIT_FAILED, "It broke.")

    def bad_input(ctx):
        raise ku.bad_input("BAD_INPUT", "Nothing given.")

    def refused(ctx):
        raise RuntimeError("HTTP 401 Unauthorized")

    def missing(ctx):
        ku.need("no_such_module_xyz")

    def interrupted(ctx):
        raise KeyboardInterrupt

    codes = [_run(w, rules=rules) for w in (failed, bad_input, refused, missing, interrupted)]
    assert codes == [1, 2, 3, 4, 130]
    err = capsys.readouterr().err
    for code in ("FAILED", "BAD_INPUT", "REFUSED", "DRIVER_MISSING", "INTERRUPTED"):
        assert f"error: {code}:" in err


def test_self_test_runs_the_offline_check(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")

    def check(report):
        report.result["checked"] = True

    def work(ctx):
        raise AssertionError("--self-test must not run the work")

    assert _run(work, ["--json", "--self-test"], self_check=check) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["result"] == {"checked": True, "self_test": "ok"}


def test_a_missing_setting_names_the_keys_to_set():
    with pytest.raises(ku.UtilError) as caught:
        ku.Env({"KIT_URL": "x"}).require("KIT_URL", "KIT_USER", "KIT_OUT")
    assert caught.value.code == "MISSING_SETTING"
    assert caught.value.hint == "Set KIT_USER and KIT_OUT in .env."


def test_a_placeholder_names_the_key_to_edit():
    with pytest.raises(ku.UtilError) as caught:
        ku.Env({"KIT_URL": "<url>"}).get("KIT_URL")
    assert caught.value.hint == "Set KIT_URL in .env."


@pytest.mark.parametrize(
    ("name", "secret"),
    [("X-Auth-Token", True), ("access_token", True), ("Authorization", True), ("Cookie", True),
     ("X-Api-Key", True), ("db.password", True), ("sig", True), ("page", False),
     ("Content-Type", False), ("token_type", False), ("X-Request-Id", False)],
)  # fmt: skip
def test_secret_name_knows_the_names_that_carry_secrets(name, secret):
    assert ku.secret_name(name) is secret


def test_header_pairs_reads_name_value_and_scrubs_credentials():
    report = ku.Report()
    headers = ku.header_pairs(
        ["Authorization: Bearer tok-abcdefgh1", "X-Api-Key: key-12345678", "Accept: text/html"],
        report,
    )
    assert headers == {"Authorization": "Bearer tok-abcdefgh1", "X-Api-Key": "key-12345678",
                       "Accept": "text/html"}  # fmt: skip
    assert {"Bearer tok-abcdefgh1", "tok-abcdefgh1", "key-12345678"} <= set(report.secrets)
    assert "text/html" not in report.secrets


@pytest.mark.parametrize("item", ["no colon here", ": value only"])
def test_header_pairs_refuses_what_it_cannot_read(item):
    with pytest.raises(ku.UtilError) as caught:
        ku.header_pairs([item], ku.Report(), "BAD_SETTING")
    assert caught.value.code == "BAD_SETTING" and "Name: value" in caught.value.hint


def test_write_atomic_replaces_the_target_only_when_the_block_ends(tmp_path):
    target = tmp_path / "out" / "data.csv"
    with ku.write_atomic(target) as staging:
        assert staging.parent == target.parent and not staging.exists()
        staging.write_text("new\n", encoding="utf-8")
        assert not target.exists()
    assert target.read_text(encoding="utf-8") == "new\n"
    assert [p.name for p in target.parent.iterdir()] == ["data.csv"]


def test_write_atomic_keeps_the_target_and_cleans_up_when_the_block_fails(tmp_path):
    target = tmp_path / "data.csv"
    target.write_text("old\n", encoding="utf-8")
    with pytest.raises(ValueError), ku.write_atomic(target) as staging:
        staging.write_text("half", encoding="utf-8")
        raise ValueError("stop")
    assert target.read_text(encoding="utf-8") == "old\n"
    assert [p.name for p in tmp_path.iterdir()] == ["data.csv"]


def test_write_atomic_private_is_an_owner_only_file(tmp_path):
    with ku.write_atomic(tmp_path / "key.pem", private=True) as staging:
        assert staging.exists() and staging.stat().st_size == 0
        if sys.platform != "win32":
            assert staging.stat().st_mode & 0o077 == 0
        staging.write_bytes(b"key")
    assert (tmp_path / "key.pem").read_bytes() == b"key"


@pytest.mark.parametrize(
    ("text", "seconds"),
    [("90", 90), ("90s", 90), (" 1.5 m ", 90), ("2H", 7200), ("1d", 86400), ("0s", 0)],
)
def test_parse_duration_reads_seconds_minutes_hours_and_days(text, seconds):
    assert ku.parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["", "m", "-5s", "5w", "1h30m", "1e3s"])
def test_parse_duration_is_none_for_anything_else(text):
    assert ku.parse_duration(text) is None


@pytest.mark.parametrize(
    ("seconds", "text"),
    [(0, "0s"), (59.9, "59s"), (61, "1m01s"), (3600, "1h00m"), (90061, "1d01h")],
)
def test_short_duration(seconds, text):
    assert ku.short_duration(seconds) == text


@pytest.mark.parametrize(
    ("size", "text"),
    [(0, "0 B"), (1023, "1023 B"), (1536, "1.5 KB"), (5 * 1024**3, "5.0 GB"), (2048**4, "16.0 TB")],
)
def test_human_size(size, text):
    assert ku.human_size(size) == text


def test_open_url_passes_the_timeout_and_the_tls_context(monkeypatch):
    import urllib.request

    seen = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda r, **kw: seen.append((r, kw)) or "ok")
    context = ssl.create_default_context()
    assert ku.open_url("http://h/", 3.0) == "ok"
    assert ku.open_url("https://h/", 4.0, context) == "ok"
    assert seen == [
        ("http://h/", {"timeout": 3.0, "context": None}),
        ("https://h/", {"timeout": 4.0, "context": context}),
    ]


def test_open_url_takes_handlers_for_one_request(monkeypatch):
    import urllib.request

    seen = []

    class Opener:
        def open(self, request, timeout):
            seen.append((request, timeout))
            return "ok"

    def build_opener(*handlers):
        seen.append(handlers)
        return Opener()

    monkeypatch.setattr(urllib.request, "build_opener", build_opener)
    route = urllib.request.ProxyHandler({})
    context = ssl.create_default_context()
    assert ku.open_url("https://h/", 5.0, context, (route,)) == "ok"
    (handlers, call) = seen
    assert handlers[0] is route and handlers[1]._context is context
    assert call == ("https://h/", 5.0)


def test_failure_reason_reads_a_driver_message_given_in_bytes():
    exc = RuntimeError(208, b"Invalid object name 'x'.\nGeneral error\n")
    assert ku.failure_reason(exc) == "RuntimeError: 208 Invalid object name 'x'."


def test_read_url_returns_any_http_answer_and_lets_a_network_failure_through(monkeypatch):
    import io
    import urllib.error

    class Answer(io.BytesIO):
        status = 200

    answers = {
        "http://ok/": lambda: Answer(b"fine"),
        "http://busy/": lambda: (_ for _ in ()).throw(
            urllib.error.HTTPError("http://busy/", 503, "busy", {}, io.BytesIO(b"later"))  # type: ignore[arg-type]
        ),
        "http://down/": lambda: (_ for _ in ()).throw(ConnectionRefusedError("refused")),
    }
    monkeypatch.setattr(ku, "open_url", lambda request, timeout, *rest: answers[request]())
    assert ku.read_url("http://ok/", 2.0) == (200, b"fine")
    assert ku.read_url("http://busy/", 2.0) == (503, b"later")
    with pytest.raises(ConnectionRefusedError):
        ku.read_url("http://down/", 2.0)


def test_a_failure_without_a_hint_takes_the_hint_of_its_code_in_errors(
    capsys, monkeypatch, tmp_path
):
    """The hint comes from the script's own ERRORS table, the first row of the code that has
    one; a raise site that gives its own hint keeps it."""
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")
    rows = (("NO_WORDS", 2, "No word.", ""), ("NO_WORDS", 2, "Empty.", "Give a word."))
    monkeypatch.setattr(ku, "ERRORS", rows, raising=False)

    def bare(ctx):
        raise ku.bad_input("NO_WORDS", "No word was given.")

    def own(ctx):
        raise ku.bad_input("NO_WORDS", "No word was given.", "Pass --word.")

    assert _run(bare, ["--json"]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["hint"] == "Give a word."
    assert _run(own) == 2
    assert "hint: Pass --word." in capsys.readouterr().err
    assert _run(bare) == 2
    assert "hint: Give a word." in capsys.readouterr().err


def test_read_utf8_reads_as_read_text_does_and_refuses_another_encoding(tmp_path):
    path = tmp_path / "q.sql"
    path.write_bytes(b"\xef\xbb\xbfselect 1;\r\nselect 'c\xc3\xa0';\r")
    assert ku.read_utf8(path) == path.read_text(encoding="utf-8-sig") == "select 1;\nselect 'cà';\n"
    path.write_bytes("a\nselect 'café';\n".encode("cp1252"))
    with pytest.raises(ku.UtilError) as refused:
        ku.read_utf8(path, "DEMO_ENCODING")
    assert (refused.value.code, refused.value.exit_code) == ("NOT_UTF8", 2)
    assert refused.value.message.startswith("q.sql is not UTF-8: byte 0xe9 on line 2")
    assert "DEMO_ENCODING" in refused.value.hint


def test_a_settings_file_that_is_not_utf8_is_refused(capsys, tmp_path):
    settings = tmp_path / "demo.env"
    settings.write_bytes("DEMO_NAME=café\n".encode("cp1252"))
    assert _run(lambda ctx: None, ["--json", "--env", str(settings)]) == 2
    error = json.loads(capsys.readouterr().out)["error"]
    assert error["code"] == "NOT_UTF8" and error["message"].startswith("demo.env is not UTF-8")


RAW_LOGINS = [
    "postgresql://hu:p@ss/w0rd@db/x",
    "http://hu:p#w0rd?q/@z@h:8080/p",
    "https://hu:w0rd x@h/",
    "amqp://hu:50%w0rd@h/",
    "http://a.test/ok,http://hu:p@ss/w0rd@b.test/",
]


@pytest.mark.parametrize("value", RAW_LOGINS)
@pytest.mark.parametrize("read", ["text", "get", "secret"])
def test_a_url_setting_with_a_login_typed_raw_is_refused(value, read):
    """Typed raw, a password holding @, /, #, ? or a space ends the host early: the driver
    dials part of the password, and its error shows it. The value never shows."""
    env = ku.Env({"DEMO_URL": value})
    with pytest.raises(ku.UtilError) as refused:
        getattr(env, read)("DEMO_URL")
    error = refused.value
    assert (error.code, error.exit_code) == ("BAD_SETTING", 2)
    assert "DEMO_URL" in error.message and "DEMO_URL" in error.hint and "%40" in error.hint
    assert "w0rd" not in error.message + error.hint


@pytest.mark.parametrize(
    "value",
    [
        "postgresql://hu:p%40ss%2Fw0rd@db/x",
        "nats://tok-en.1~@h:4222",
        "smtp://user%40corp.test:pw!$&'()*+,;=@h:587",
        "https://h.test/a@b?q=c@d",
        "postgresql://hu@/db?host=/var/run/postgresql",
        "C:\\data\\file.csv",
    ],
)
def test_a_url_setting_with_an_encoded_login_is_read(value):
    assert ku.Env({"DEMO_URL": value}).text("DEMO_URL") == value


# The importable interface: a kit's Config, Params and process, and run_standalone, the thin
# shell that gives them a command line, .env and the report.


@dataclass(frozen=True, kw_only=True)
class DemoConfig:
    greeting: str = "hello"
    times: int = field(default=1, metadata={"range": (1, 9)})
    ratio: float = 0.5
    wait: float = field(default=2.0, metadata={"seconds": True})
    loud: bool = False
    token: str = field(default="", metadata={"secret": True})
    pin: str = field(default="", metadata={"secret": True, "placeholder_ok": True})


def next_to_source(given):
    """the folder <source> is in"""
    return given["source"].parent


@dataclass(frozen=True, kw_only=True)
class DemoParams:
    source: Path = field(
        metadata={"file": "input", "positional": True, "env": True, "help": "the file to read"}
    )
    out_dir: Path = field(
        metadata={"file": "output_dir", "by_hand": next_to_source, "help": "where copies go"}
    )
    mode: Literal["copy", "count"] = field(default="copy", metadata={"help": "what to do"})
    style: Literal["plain", "fancy"] | None = field(
        default=None, metadata={"choices": False, "help": "how it looks"}
    )
    tags: tuple[str, ...] = field(
        default=(), metadata={"flags": ("-t", "--tag"), "env": True, "help": "a tag; repeat it"}
    )
    level: int = field(default=3, metadata={"env": True, "range": (1, 9), "help": "how deep"})
    limit: int = field(default=10, metadata={"help": "most rows"})
    parts: Path | None = field(default=None, metadata={"file": "output_dir", "command_line": False})
    force: bool = field(default=False, metadata={"help": "replace what is there"})


def _standalone(process, argv=(), environ=None, **kw):
    return ku.run_standalone(DemoConfig, DemoParams, process, list(argv), dict(environ or {}), **kw)


@pytest.fixture
def demo(monkeypatch, tmp_path):
    """The template as a kit named demo, with no .env: its settings are DEMO_*."""
    monkeypatch.setattr(ku, "SCRIPT_NAME", "demo")
    monkeypatch.setattr(ku, "DEFAULT_ENV", tmp_path / "none")


def _record(seen):
    def process(config, params):
        seen.update(config=config, params=params)
        return {"source": str(params.source)}

    return process


def _error(capsys) -> dict:
    return json.loads(capsys.readouterr().out)["error"]


def test_run_standalone_reads_env_into_config_and_the_command_line_into_params(demo, capsys):
    seen = {}
    env = {"DEMO_GREETING": "xin chao", "DEMO_TIMES": "3", "DEMO_RATIO": "0.25", "DEMO_LOUD": "on",
           "DEMO_WAIT": "1.5"}  # fmt: skip
    argv = ["--json", "in.csv", "--out-dir", "o", "-t", "a", "--tag", "b", "--mode", "count",
            "--limit", "5", "--force", "--style", "fancy", "--level", "12"]  # fmt: skip
    assert _standalone(_record(seen), argv, env) == 0
    assert seen["config"] == DemoConfig(greeting="xin chao", times=3, ratio=0.25, loud=True,
                                        wait=1.5)  # fmt: skip
    assert seen["params"] == DemoParams(
        source=Path("in.csv"), out_dir=Path("o"), mode="count", tags=("a", "b"), limit=5,
        force=True, style="fancy", level=12,  # the command line has no range, as before
    )  # fmt: skip
    assert json.loads(capsys.readouterr().out)["result"] == {"source": "in.csv"}


def test_defaults_fill_what_neither_gives(demo, capsys):
    seen = {}
    assert _standalone(_record(seen), ["--json", str(Path("data", "in.csv"))]) == 0
    assert seen["config"] == DemoConfig()
    assert seen["params"] == DemoParams(source=Path("data", "in.csv"), out_dir=Path("data"))


def test_a_params_field_marked_env_falls_back_to_its_setting(demo, capsys):
    """A .env path is relative to the script's folder, as every .env path is; the command
    line wins over the setting."""
    seen = {}
    env = {"DEMO_SOURCE": "data.csv", "DEMO_TAGS": "x, y", "DEMO_LEVEL": "7", "DEMO_LIMIT": "7"}
    assert _standalone(_record(seen), ["--json"], env) == 0
    assert seen["params"].source == ku.SCRIPT_DIR / "data.csv"
    assert (seen["params"].tags, seen["params"].level) == (("x", "y"), 7)
    assert seen["params"].limit == 10  # not marked env: the setting is not read
    assert _standalone(_record(seen), ["--json", "given.csv", "-t", "z", "--level", "2"], env) == 0
    assert (seen["params"].source, seen["params"].tags) == (Path("given.csv"), ("z",))
    assert seen["params"].level == 2


def test_an_argument_given_as_zero_beats_its_setting(demo, capsys):
    """Given on the command line, an argument wins over its .env default, even as 0."""
    seen = {}
    argv = ["--json", "in.csv", "--level", "0", "--limit", "0"]
    assert _standalone(_record(seen), argv, {"DEMO_LEVEL": "5"}) == 0
    assert (seen["params"].level, seen["params"].limit) == (0, 0)


@dataclass(frozen=True, kw_only=True)
class NoConfig:
    pass


@dataclass(frozen=True, kw_only=True)
class GivenParams:
    level: int = field(default=3, metadata={"env": True})
    sep: str = field(default=".", metadata={"env": True})
    keep: bool = field(default=False, metadata={"env": True})


def test_only_an_argument_left_out_takes_its_setting(demo):
    """0, "" and a false flag are given; None (left out) is not."""
    env = ku.Env({"DEMO_LEVEL": "5", "DEMO_SEP": "_", "DEMO_KEEP": "1"})
    given = argparse.Namespace(level=0, sep="", keep=False)
    _, params = ku.read_interface(NoConfig, GivenParams, given, env)
    assert params == GivenParams(level=0, sep="", keep=False)
    left_out = argparse.Namespace(level=None, sep=None, keep=None)
    _, params = ku.read_interface(NoConfig, GivenParams, left_out, env)
    assert params == GivenParams(level=5, sep="_", keep=True)


def test_a_missing_required_field_is_missing_input(demo, capsys):
    called = []
    assert _standalone(lambda c, p: called.append(p) or {}, ["--json"]) == 2
    error = _error(capsys)
    assert error["code"] == "MISSING_INPUT" and "<source>" in error["message"]
    assert "DEMO_SOURCE" in error["hint"] and called == []


def test_missing_input_says_what_the_kit_says(demo, capsys):
    wording = ("Name a file to copy.", "uv run demo.py <file>")
    assert _standalone(_record({}), ["--json"], missing=wording) == 2
    assert _error(capsys) == {"code": "MISSING_INPUT", "message": wording[0], "hint": wording[1]}


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [("DEMO_TIMES", "many", "DEMO_TIMES must be a whole number from 1 to 9."),
     ("DEMO_TIMES", "12", "DEMO_TIMES must be a whole number from 1 to 9."),
     ("DEMO_LEVEL", "-1", "DEMO_LEVEL must be a whole number from 1 to 9."),
     ("DEMO_RATIO", "nan", "DEMO_RATIO must be a number."),
     ("DEMO_WAIT", "-1", "DEMO_WAIT must be a number of seconds above 0."),
     ("DEMO_LOUD", "maybe", "DEMO_LOUD must be 1 or 0 (or true/false, yes/no, on/off).")],
)  # fmt: skip
def test_a_setting_that_cannot_be_read_names_its_key_its_range_and_how_to_fix_it(
    demo, capsys, tmp_path, key, value, message
):
    there = tmp_path / "in.csv"
    there.write_text("x", encoding="utf-8")
    assert _standalone(_record({}), ["--json", str(there)], {key: value}) == 2
    error = _error(capsys)
    assert (error["code"], error["message"]) == ("BAD_SETTING", message)
    assert error["hint"] == f"Fix {key} in .env, or leave it empty for the default."


def test_a_placeholder_stops_the_run_unless_its_field_allows_it(demo, capsys):
    assert _standalone(_record({}), ["--json", "in.csv"], {"DEMO_TIMES": "<times>"}) == 2
    assert _error(capsys)["code"] == "PLACEHOLDER_SETTING"
    seen = {}
    assert _standalone(_record(seen), ["--json", "in.csv"], {"DEMO_PIN": "<pin>"}) == 0
    assert seen["config"].pin == ""  # a setting only some inputs need: unset


def test_a_missing_input_file_is_reported_before_a_bad_setting(demo, capsys, tmp_path):
    """The kits read some settings only once their input was open: that order stays."""
    env = {"DEMO_TIMES": "many"}
    missing = str(Path("sub", "nope.csv")).replace("\\", "/")
    assert _standalone(_record({}), ["--json", missing], env) == 2
    assert _error(capsys) == {"code": "FILE_NOT_FOUND", "message": f"{missing} does not exist.",
                              "hint": ""}  # fmt: skip
    there = tmp_path / "in.csv"
    there.write_text("x", encoding="utf-8")
    assert _standalone(_record({}), ["--json", str(there)], env) == 2
    assert _error(capsys)["code"] == "BAD_SETTING"


def test_a_path_shows_as_it_was_typed(demo, capsys):
    seen = {}

    def process(config, params):
        seen["as_typed"] = ku.as_typed(params.source)
        return {}

    assert _standalone(process, ["--json", "sub/in.csv"]) == 0
    assert seen["as_typed"] == "sub/in.csv"
    assert ku.as_typed(Path("elsewhere", "x.csv")) == str(Path("elsewhere", "x.csv"))


def test_a_value_the_command_line_cannot_take_exits_2(demo, capsys):
    assert _standalone(_record({}), ["in.csv", "--mode", "move"]) == 2
    assert _standalone(_record({}), ["in.csv", "--limit", "x"]) == 2


def test_a_field_marked_choices_false_takes_any_text_and_one_off_the_command_line_none(
    demo, capsys
):
    seen = {}
    assert _standalone(_record(seen), ["--json", "in.csv", "--style", "loud"]) == 0
    assert seen["params"].style == "loud"  # process refuses it, in its own words
    assert _standalone(_record(seen), ["in.csv", "--parts", "p"]) == 2  # not an argument


def test_a_secret_config_field_is_scrubbed_everywhere(demo, capsys):
    token = "t0ken-" + "s3cr3t"

    def process(config, params):
        raise ku.bad_input("BAD_TOKEN", f"Token {config.token} was refused.",
                           result={"tried": config.token, "warnings": [config.token]})  # fmt: skip

    assert _standalone(process, ["--json", "in.csv"], {"DEMO_TOKEN": token}) == 2
    out, err = capsys.readouterr()
    assert token not in out + err and "***" in out


def test_the_result_and_its_warnings_are_reported_as_before(demo, capsys):
    def process(config, params):
        return {"rows": 2, "warnings": ["careful"]}

    def render(params, result):
        return [f"{params.source}: {result['rows']} rows"]

    assert _standalone(process, ["--json", "in.csv"], render=render) == 0
    data = json.loads(capsys.readouterr().out)
    assert (data["result"], data["warnings"], data["error"]) == ({"rows": 2}, ["careful"], None)
    assert _standalone(process, ["in.csv"], render=render) == 0
    out, err = capsys.readouterr()
    assert out == "in.csv: 2 rows\n" and err == "warning: careful\n"
    assert _standalone(process, ["in.csv", "--quiet"], render=render) == 0
    assert capsys.readouterr().out == "ok: demo\n"
    assert _standalone(process, ["in.csv"]) == 0  # no render: its progress lines said it all
    assert capsys.readouterr().out == ""


def test_progress_lines_print_while_process_runs(demo, capsys):
    """A process that takes ``progress`` says what it measured as it goes; called from
    Python it gets none, or the caller's own."""
    printed = []

    def process(config, params, progress=None):
        say = progress or (lambda line: None)
        say("first")
        printed.append(capsys.readouterr().out)
        say("second")
        return {"done": True}

    assert _standalone(process, ["in.csv"]) == 0
    assert printed == ["first\n"] and capsys.readouterr().out == "second\n"
    assert _standalone(process, ["--json", "in.csv"]) == 0
    assert json.loads(capsys.readouterr().out)["result"] == {"done": True}
    lines = []
    process(DemoConfig(), DemoParams(source=Path("a"), out_dir=Path(".")), progress=lines.append)
    assert lines == ["first", "second"]


def test_a_failure_keeps_the_findings_it_carries(demo, capsys):
    def process(config, params):
        raise ku.UtilError("PROBLEMS_FOUND", ku.EXIT_FAILED, "2 broken rows.",
                           result={"broken": 2, "warnings": ["mixed line endings"]})  # fmt: skip

    def render(params, result):
        return [f"broken {result['broken']}"]

    assert _standalone(process, ["--json", "in.csv"], render=render) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["result"] == {"broken": 2} and data["warnings"] == ["mixed line endings"]
    assert data["error"]["code"] == "PROBLEMS_FOUND"
    assert _standalone(process, ["in.csv"], render=render) == 1
    out, err = capsys.readouterr()
    assert out == "broken 2\n" and "error: PROBLEMS_FOUND: 2 broken rows." in err


def test_carrying_hands_the_findings_so_far_to_a_failure_or_ctrl_c(demo, capsys):
    def failing(config, params):
        with ku.carrying({"read": 3, "warnings": []}) as found:
            found["read"] += 1
            raise ku.bad_input("EXISTS", "It is there.")

    assert _standalone(failing, ["--json", "in.csv"]) == 2
    assert json.loads(capsys.readouterr().out)["result"] == {"read": 4}

    def interrupted(config, params):
        with ku.carrying({"ping": {"sent": 1}}):
            raise KeyboardInterrupt

    assert _standalone(interrupted, ["--json", "in.csv"]) == 130
    data = json.loads(capsys.readouterr().out)
    assert data["result"] == {"ping": {"sent": 1}} and data["error"]["code"] == "INTERRUPTED"

    def own(config, params):
        with ku.carrying({"read": 1}):
            raise ku.bad_input("EXISTS", "It is there.", result={"mine": 1})

    assert _standalone(own, ["--json", "in.csv"]) == 2
    assert json.loads(capsys.readouterr().out)["result"] == {"mine": 1}


def test_an_error_takes_its_hint_from_the_error_table_when_it_is_raised(monkeypatch):
    """So process, called from Python, says how to fix it too."""
    monkeypatch.setattr(ku, "ERRORS", (("EXISTS", 2, "It is there.", "Add --force."),),
                        raising=False)  # fmt: skip
    assert ku.bad_input("EXISTS", "x.csv is there.").hint == "Add --force."
    assert ku.bad_input("EXISTS", "x.csv is there.", "Pick another name.").hint == (
        "Pick another name."
    )


def test_a_hint_names_a_params_field_and_its_argument(demo):
    assert ku.given_as(DemoParams, "out_dir") == "`out_dir` (--out-dir)"
    assert ku.given_as(DemoParams, "source") == "`source` (<source>)"
    assert ku.given_as(DemoParams, "tags") == "`tags` (--tag)"


def test_prepare_gives_what_a_person_at_a_terminal_would(demo, capsys):
    """A prompted secret: prepare, not process, asks, and what it adds as a secret is
    scrubbed."""
    seen = {}

    def prepare(config, params, report):
        report.add_secret("hunter22")
        return replace(config, token="typed-in"), params

    def process(config, params):
        seen.update(config=config, params=params)
        return {"said": "hunter22 typed-in"}

    assert _standalone(process, ["--json", "in.csv"], prepare=prepare) == 0
    assert seen["config"].token == "typed-in"
    assert json.loads(capsys.readouterr().out)["result"] == {"said": "*** ***"}


def test_help_lists_the_params_with_their_settings_and_self_test_needs_none(demo, capsys):
    assert _standalone(_record({}), ["--help"], description="Demo: copy files.") == 0
    out = " ".join(capsys.readouterr().out.split())
    for text in (
        "Demo: copy files.",
        "source the file to read (DEMO_SOURCE)",
        "--out-dir",
        "-t TAG",
        "--tag TAG",
        "a tag; repeat it (DEMO_TAGS)",
        "{copy,count}",
        "--limit LIMIT most rows",
        "--force",
        "--json",
        "--self-test",
    ):
        assert text in out, text  # fmt: skip
    assert "--parts" not in out and "most rows (" not in out
    checked = []
    code = _standalone(_record({}), ["--json", "--self-test"], self_check=checked.append)
    assert code == 0 and len(checked) == 1


def test_an_unexpected_failure_in_process_reports_its_type_only(demo, capsys):
    def process(config, params):
        raise ValueError("secret detail")

    assert _standalone(process, ["in.csv"]) == 1
    err = capsys.readouterr().err
    assert "UNEXPECTED: ValueError" in err and "secret detail" not in err


def test_a_failure_with_only_warnings_shows_no_findings(demo, capsys):
    def process(config, params):
        raise ku.bad_input("BAD_PATTERN", "It does not compile.", result={"warnings": ["odd"]})

    def render(params, result):
        return [result["pattern"]]  # a full result only

    assert _standalone(process, ["in.csv"], render=render) == 2
    out, err = capsys.readouterr()
    assert out == "" and "warning: odd" in err and "error: BAD_PATTERN" in err
