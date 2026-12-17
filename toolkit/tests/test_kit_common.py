from __future__ import annotations

import json
import socket
import ssl
import types
from urllib.parse import quote, quote_plus

import pytest

from tool_harness import load_template, no_network

kc = load_template()

JSON_KEYS = {
    "schema_version",
    "tool",
    "build",
    "ok",
    "exit_code",
    "duration_ms",
    "steps",
    "failed_after",
    "info",
    "permissions",
    "warnings",
    "error",
}


def _empty_env(tmp_path):
    path = tmp_path / "empty.env"
    path.write_text("", encoding="utf-8")
    return path


def test_load_env_quoted_value_then_comment(tmp_path):
    p = tmp_path / ".env"
    p.write_text(
        'A="a #b" # note\nB=\'x y\'#c\nC=plain # note\nD="unterminated\nE=v#notcomment\n',
        encoding="utf-8",
    )
    env: dict[str, str] = {}
    kc.load_env(p, env)
    assert env == {"A": "a #b", "B": "x y", "C": "plain", "D": '"unterminated', "E": "v#notcomment"}


def test_load_env_real_environment_wins_and_later_lines_override(tmp_path):
    p = tmp_path / ".env"
    p.write_text("A=1\nB=2\nB=3\nexport C=4\n", encoding="utf-8")
    env = {"A": "x"}
    kc.load_env(p, env)
    assert env == {"A": "x", "B": "3", "C": "4"}


def test_env_placeholder_exit_2():
    with pytest.raises(kc.CheckError) as err:
        kc.Env({"X_HOST": "<host>"}).get("X_HOST")
    assert err.value.exit_code == 2 and "X_HOST" in err.value.message


def test_env_secret_placeholder_and_scrub_list():
    env = kc.Env({"P": " s3cret "})
    assert env.secret("P") == " s3cret " and env.secrets == [" s3cret "]
    with pytest.raises(kc.CheckError):
        kc.Env({"P": "<password>"}).secret("P")


def test_env_require_lists_all_missing():
    with pytest.raises(kc.CheckError) as err:
        kc.Env({"A": "1"}).require("A", "B", "C")
    assert err.value.message == "Missing settings: B, C."


@pytest.mark.parametrize(
    ("method", "args", "raw"),
    [
        ("port", (5432,), "70000"),
        ("port", (5432,), "abc"),
        ("seconds", (10.0,), "-1"),
        ("seconds", (10.0,), "x"),
        ("choice", (("a", "b"), "a"), "c"),
    ],
)
def test_env_typed_errors(method, args, raw):
    with pytest.raises(kc.CheckError) as err:
        getattr(kc.Env({"K": raw}), method)("K", *args)
    assert err.value.exit_code == 2


def test_env_typed_defaults_and_flag():
    env = kc.Env({"F": "yes", "C": "B"})
    assert env.port("P", 1) == 1 and env.seconds("S", 2.0) == 2.0
    assert env.flag("F") and not env.flag("G") and env.choice("C", ("a", "b"), "a") == "b"


def test_env_path_relative_to_script_and_must_exist(tmp_path):
    with pytest.raises(kc.CheckError) as err:
        kc.Env({"F": "missing.pem"}).path("F")
    assert err.value.code == "FILE_NOT_FOUND"
    (tmp_path / "ca.pem").write_text("x", encoding="utf-8")
    assert kc.Env({"F": str(tmp_path / "ca.pem")}).path("F") == str(tmp_path / "ca.pem")
    assert kc.Env({"F": "x.pem"}).path("F", must_exist=False) == str(kc.SCRIPT_DIR / "x.pem")


def test_parse_endpoints():
    assert kc.parse_endpoints("a:1, b ,[::1]:3,[fe80::1]", 5432) == [
        ("a", 1),
        ("b", 5432),
        ("::1", 3),
        ("fe80::1", 5432),
    ]
    with pytest.raises(kc.CheckError):
        kc.parse_endpoints("a:99999", 1)
    with pytest.raises(kc.CheckError):
        kc.parse_endpoints(" , ", 1)


def test_check_tcp_any_endpoint(monkeypatch):
    class Sock:
        def close(self):
            pass

    def connect(address, timeout):
        if address[0] == "dead":
            raise ConnectionRefusedError
        return Sock()

    monkeypatch.setattr(socket, "create_connection", connect)
    report = kc.Report()
    kc.check_tcp([("dead", 1), ("live", 2)], 1.0, report)
    assert report.steps[0]["detail"] == "live:2 reachable"
    assert report.warnings == ["dead:1 is not reachable (ConnectionRefusedError)."]


def test_check_tcp_none_exit_1(monkeypatch):
    def connect(address, timeout):
        raise TimeoutError

    monkeypatch.setattr(socket, "create_connection", connect)
    with pytest.raises(kc.CheckError) as err:
        kc.check_tcp([("a", 1), ("b", 2)], 1.0, kc.Report())
    assert err.value.exit_code == 1 and err.value.code == "TCP_TIMEOUT"
    assert "a:1: no answer; b:2: no answer" in err.value.message


def test_classify_scrubs_secrets():
    exc = RuntimeError("failed for postgres://u:p%40ss@h/db and p@ss")
    err = kc.classify_error(exc, (), ["p@ss"])
    assert "p@ss" not in err.message and "p%40ss" not in err.message and "***" in err.message


def test_classify_short_secret_not_scrubbed():
    assert "ab" in kc.classify_error(RuntimeError("ab"), (), ["ab"]).message


def test_classify_tool_rules_before_common():
    rules = (("28P01", "AUTH", 3, "Wrong password.", "Check X_PASSWORD."),)
    err = kc.classify_error(RuntimeError("FATAL 28P01 timed out"), rules, [])
    assert (err.code, err.exit_code, err.hint) == ("AUTH", 3, "Check X_PASSWORD.")


@pytest.mark.parametrize(
    ("exc", "code", "exit_code"),
    [
        (ConnectionRefusedError("[Errno 111] Connection refused"), "TCP_REFUSED", 1),
        (socket.gaierror("Name or service not known"), "DNS_FAILED", 1),
        (OSError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"), "TLS_CERT", 2),
        (TimeoutError("timed out"), "TIMEOUT", 1),
    ],
)
def test_classify_common_network_rules(exc, code, exit_code):
    err = kc.classify_error(exc, (), [])
    assert (err.code, err.exit_code) == (code, exit_code)


def test_classify_unknown_keeps_type_and_first_line():
    err = kc.classify_error(ValueError("first\nsecond"), (), [])
    assert (err.code, err.message) == ("UNEXPECTED", "ValueError: first")


def test_probe_denied_is_not_visible_and_errors_are_kept():
    items: list = []
    kc.probe(items, "a", lambda: 1)
    kc.probe(
        items,
        "b",
        lambda: (_ for _ in ()).throw(RuntimeError("permission denied")),
        denied=(r"permission denied",),
    )
    kc.probe(
        items, "c", lambda: (_ for _ in ()).throw(RuntimeError("boom s3cret")), secrets=["s3cret"]
    )
    assert [(i.name, i.status) for i in items] == [
        ("a", "ok"),
        ("b", "not visible"),
        ("c", "error"),
    ]
    assert "s3cret" not in items[2].value


def _check_ok(ctx):
    ctx.env.require("DEMO_HOST")
    ctx.report.step("login", "fine")
    closed = []
    ctx.stack.callback(lambda: closed.append(True))
    ctx.stack.callback(lambda: 1 / 0)  # a failing close must not hide the result
    if ctx.show_info:
        ctx.probe(ctx.report.info, "version", lambda: "1.0")


def test_run_json_shape(capsys, tmp_path):
    env = {"DEMO_HOST": "h", "SHOW_INFO": "1"}
    code = kc.run(
        "demo", _check_ok, argv=["--json", "--env", str(_empty_env(tmp_path))], environ=env
    )
    data = json.loads(capsys.readouterr().out)
    assert code == 0 and data["ok"] and data["info"][0]["value"] == "1.0"
    assert set(data) == JSON_KEYS


def test_run_settings_error_exit_2(capsys, tmp_path):
    code = kc.run("demo", _check_ok, argv=["--env", str(_empty_env(tmp_path))], environ={})
    assert code == 2
    assert "Missing settings: DEMO_HOST." in capsys.readouterr().err


def test_run_unexpected_exception_scrubbed(capsys, tmp_path):
    def check(ctx):
        ctx.env.secret("DEMO_PASSWORD")
        raise KeyError("oops hunter2")

    env = {"DEMO_PASSWORD": "hunter2"}
    code = kc.run("demo", check, argv=["--env", str(_empty_env(tmp_path))], environ=env)
    err = capsys.readouterr().err
    assert code == 1 and "hunter2" not in err and "KeyError" in err


def test_no_network_helper(monkeypatch):
    no_network(monkeypatch, kc)
    report = kc.Report()
    kc.check_tcp([("x", 1)], 1.0, report)
    assert report.steps


def test_require_driver_skips_the_script_folder(tmp_path, monkeypatch):
    (tmp_path / "json.py").write_text(
        "raise RuntimeError('imported the script itself')\n", encoding="utf-8"
    )
    monkeypatch.setattr(kc, "SCRIPT_DIR", tmp_path.resolve())
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(__import__("sys").modules, "json")
    assert kc.require_driver("json", "json.py").dumps(1) == "1"


def test_require_driver_missing_exit_4():
    with pytest.raises(kc.CheckError) as err:
        kc.require_driver("no_such_driver_xyz", "x.py")
    assert err.value.exit_code == 4 and "uv run x.py" in err.value.hint


@pytest.mark.parametrize(
    ("settings", "names"),
    [
        (("COSMOS_URL",), "COSMOS_URL"),
        (("PG_HOST", "PG_PORT"), "PG_HOST and PG_PORT"),
        (("A_HOST", "A_PORT", "A_PROXY"), "A_HOST, A_PORT and A_PROXY"),
    ],
)
def test_network_hint_names_the_settings(settings, names):
    assert kc.network_hint(*settings) == (
        f"Check {names}, and whether a firewall, proxy or VPN blocks the connection."
    )
    assert kc.network_hint("the host and port") == kc.NETWORK_HINT


# -- secrets inside other settings ----------------------------------------------------


@pytest.mark.parametrize(
    ("value", "secret"),
    [
        ("postgresql://u:SUPER%25SECRET@h/db", "SUPER%SECRET"),
        ("nats://u:hunter22@h:4222,nats://h2", "hunter22"),
        ("https://h/x?api_key=abc123&page=2", "abc123"),
        ("http://nn:9870/?delegation=tok999", "tok999"),
        ("host=h port=1 password=pw1234 dbname=x", "pw1234"),
        ("DefaultEndpointsProtocol=https;AccountName=a;AccountKey=k3y==;", "k3y=="),
        ("https://acct.blob.core.windows.net/c?sv=2022&sig=s1gn%2B", "s1gn+"),
        # A query string without a scheme, as in a MotherDuck path.
        ("md:shop?motherduck_token=eyJhbGci.TOKEN", "eyJhbGci.TOKEN"),
        # A + in a URL's user info is a space to drivers that decode it as a form value.
        ("mongodb://u:pa+ss%2Bword@h/", "pa ss+word"),
        # User info with no password is a token (NATS, Redis).
        ("nats://Zqtoken99@h:4222", "Zqtoken99"),
        ("nats://h1:4222,nats://tok%2Fen99@h2:4222", "tok/en99"),
        # A %-encoded key=value pair (an Azure SAS) is registered decoded too.
        ("sv=2022-11-02&sig=s1gn%2Fx%2By", "s1gn/x+y"),
        ("sv=2022-11-02&sig=s1gn%2Fx%2By", "s1gn%2Fx%2By"),
    ],
)
def test_embedded_secrets_found(value, secret):
    env = kc.Env({"X_URL": value})
    env.get("X_URL")
    assert any(secret == s for s in env.secrets)


@pytest.mark.parametrize("secret", ["pa ss+word", "s3cret#pw x", "a/b?c=d&e"])
def test_scrub_covers_every_url_encoding_of_a_secret(secret):
    text = f"{secret} | {quote(secret, safe='')} | {quote_plus(secret)}"
    assert kc.scrub(text, [secret]) == "*** | *** | ***"


def test_embedded_secrets_leave_ordinary_values():
    assert kc.embedded_secrets("mongodb://h/db?authSource=admin&replicaSet=rs0") == []
    assert kc.embedded_secrets("https://example.com/path") == []
    # A user name next to a password is not a secret.
    assert "alice" not in kc.embedded_secrets("postgresql://alice:pw1234@h/db")


def test_a_url_token_never_prints(capsys, tmp_path):
    def check(ctx):
        ctx.report.step("settings", ctx.env.get("X_URL"))

    env = {"X_URL": "nats://Zqtoken99@h:4222"}
    kc.run("demo", check, argv=["--env", str(_empty_env(tmp_path))], environ=env)
    out = capsys.readouterr().out
    assert "Zqtoken99" not in out and "nats://***@h:4222" in out


# -- headers and gRPC metadata ----------------------------------------------------------


def test_header_pairs_register_every_value_and_the_credential_after_a_scheme():
    env = kc.Env(
        {"X_HEADERS": "X-Api-Key: hdrSecret-1; Authorization: Bearer tok-2; Y: Basic dXM6cHc="}
    )
    pairs = kc.header_pairs(env, "X_HEADERS")
    assert pairs == [
        ("X-Api-Key", "hdrSecret-1"),
        ("Authorization", "Bearer tok-2"),
        ("Y", "Basic dXM6cHc="),
    ]
    for secret in ("hdrSecret-1", "tok-2", "dXM6cHc="):
        assert kc.scrub(f"said {secret}", env.secrets) == "said ***"
    assert "Bearer" not in env.secrets and "Authorization" not in env.secrets


def test_header_pairs_lower_case_names_and_refuse_a_bad_line():
    env = kc.Env({"X_METADATA": "X-Tenant: a1; ; x-key: v2"})
    assert kc.header_pairs(env, "X_METADATA", lower=True) == [("x-tenant", "a1"), ("x-key", "v2")]
    assert kc.header_pairs(kc.Env({}), "X_METADATA") == []
    with pytest.raises(kc.CheckError) as err:
        kc.header_pairs(kc.Env({"X_METADATA": "no colon here"}), "X_METADATA")
    assert err.value.code == "BAD_SETTING" and "X_METADATA" in err.value.message
    assert "no colon" not in err.value.message


# -- scrub first, then cut --------------------------------------------------------------

LONG_SECRET = "Zq-secret-value-123"


def test_clip_scrubs_before_it_cuts():
    text = "x" * 190 + LONG_SECRET + "\nsecond line"
    assert kc.clip(text, [LONG_SECRET]) == "x" * 190 + "***"
    assert kc.clip(text, [LONG_SECRET], limit=192) == "x" * 190 + "**"


def test_failure_reason_and_classify_scrub_before_they_cut():
    exc = RuntimeError("x" * 180 + LONG_SECRET)  # the cut at 200 falls inside the secret
    reason = kc.failure_reason(exc, [LONG_SECRET])
    assert reason == "RuntimeError: " + "x" * 180 + "***"
    message = kc.classify_error(RuntimeError("y" * 480 + LONG_SECRET), (), [LONG_SECRET]).message
    assert LONG_SECRET[:6] not in message and message.endswith("***")
    assert len(kc.classify_error(RuntimeError("z" * 900), (), []).message) == kc.MAX_DETAIL


def test_a_warning_reason_is_scrubbed_before_it_is_cut(capsys, tmp_path):
    def check(ctx):
        ctx.env.secret("X_PASSWORD")

        def refuse():
            raise PermissionError("y" * 175 + LONG_SECRET)

        ctx.report.step("write test", kc.write_then_delete(ctx.report, "t.tmp", list, refuse))

    env = {"X_PASSWORD": LONG_SECRET}
    kc.run("demo", check, argv=["--json", "--env", str(_empty_env(tmp_path))], environ=env)
    warning = json.loads(capsys.readouterr().out)["warnings"][0]
    assert LONG_SECRET[:6] not in warning and "***" in warning


def test_run_scrubs_steps_info_and_error(capsys, tmp_path):
    def check(ctx):
        url = ctx.env.get("X_URL")
        ctx.report.step("settings", url)
        ctx.report.info.append(kc.Item("echo", {"url": url, "list": [url]}))
        raise kc.CheckError("X", 1, f"failed for {url}", f"hint {url}")

    env = {"X_URL": "https://u:topsecret@h/?token=tok123", "SHOW_INFO": "1"}
    code = kc.run("demo", check, argv=["--json", "--env", str(_empty_env(tmp_path))], environ=env)
    out = capsys.readouterr()
    assert code == 1
    assert "topsecret" not in out.out + out.err and "tok123" not in out.out + out.err


# -- .env reading -----------------------------------------------------------------------


def test_load_env_bom_and_empty_comment_value(tmp_path):
    p = tmp_path / ".env"
    p.write_bytes("﻿A=1\nB= # just a note\n".encode())
    env: dict[str, str] = {}
    kc.load_env(p, env)
    assert env == {"A": "1", "B": ""}


def test_missing_env_file_given_explicitly_exits_2(capsys, tmp_path):
    code = kc.run("demo", _check_ok, argv=["--env", str(tmp_path / "typo.env")], environ={})
    assert code == 2 and "ENV_NOT_FOUND" in capsys.readouterr().err


def test_run_does_not_change_the_process_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("DEMO_HOST", raising=False)
    p = tmp_path / "x.env"
    p.write_text("DEMO_HOST=h\n", encoding="utf-8")
    assert kc.run("demo", _check_ok, argv=["--env", str(p)], environ=None) == 0
    import os

    assert "DEMO_HOST" not in os.environ


@pytest.mark.parametrize(
    ("raw", "expected"), [("1", True), ("Yes", True), ("off", False), ("", None)]
)
def test_boolean(raw, expected):
    assert kc.Env({"K": raw}).boolean("K", None) is expected


@pytest.mark.parametrize("raw", ["y", "maybe", "2"])
def test_boolean_unknown_exits_2(raw):
    with pytest.raises(kc.CheckError) as err:
        kc.Env({"K": raw}).flag("K")
    assert err.value.exit_code == 2


@pytest.mark.parametrize("raw", ["--5", "nan", "inf", "²"])
def test_numbers_reject_odd_values(raw):
    with pytest.raises(kc.CheckError):
        kc.Env({"K": raw}).integer("K", 1) if raw in ("--5", "²") else kc.Env({"K": raw}).seconds(
            "K", 1.0
        )


# -- flags ------------------------------------------------------------------------------


def test_timeout_flag_overrides_timeout_settings(tmp_path):
    seen = []

    def check(ctx):
        seen.append(ctx.env.seconds("DEMO_TIMEOUT", 10.0))

    argv = ["--timeout", "3", "--env", str(_empty_env(tmp_path))]
    assert kc.run("demo", check, argv=argv, environ={"DEMO_TIMEOUT": "99"}) == 0
    assert seen == [3.0]


def test_strict_fails_on_probe_errors(capsys, tmp_path):
    def check(ctx):
        ctx.probe(ctx.report.info, "boom", lambda: 1 / 0)

    argv = ["--all", "--env", str(_empty_env(tmp_path))]
    assert kc.run("demo", check, argv=argv, environ={}) == 0
    assert kc.run("demo", check, argv=[*argv, "--strict"], environ={}) == 1
    assert "PROBE_ERRORS" in capsys.readouterr().err


def test_deadline_stops_a_hanging_check(capsys, tmp_path):
    import time

    cleaned = []

    def check(ctx):
        ctx.stack.callback(lambda: cleaned.append(True))
        time.sleep(5)

    argv = ["--deadline", "0.2", "--env", str(_empty_env(tmp_path))]
    assert kc.run("demo", check, argv=argv, environ={}) == 1
    assert "DEADLINE" in capsys.readouterr().err and cleaned == [True]


def test_ctrl_c_is_reported_not_a_traceback(capsys, tmp_path):
    def check(ctx):
        raise KeyboardInterrupt

    code = kc.run("demo", check, argv=["--env", str(_empty_env(tmp_path))], environ={})
    assert code == 130 and "INTERRUPTED" in capsys.readouterr().err


def test_quiet_prints_one_line(capsys, tmp_path):
    argv = ["--quiet", "--env", str(_empty_env(tmp_path))]
    assert kc.run("demo", _check_ok, argv=argv, environ={"DEMO_HOST": "h"}) == 0
    assert capsys.readouterr().out.strip().startswith("ok:")


def test_failed_step_is_named(capsys, tmp_path):
    def check(ctx):
        ctx.report.step("network")
        raise kc.CheckError("AUTH", 3, "no")

    argv = ["--json", "--env", str(_empty_env(tmp_path))]
    assert kc.run("demo", check, argv=argv, environ={}) == 3
    data = json.loads(capsys.readouterr().out)
    assert data["failed_after"] == "network" and data["steps"][0]["ms"] >= 0


def test_ask_prompts_for_empty_password(monkeypatch, tmp_path):
    monkeypatch.setattr(kc.sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(kc.getpass, "getpass", lambda prompt: "typed-secret")
    seen = []

    def check(ctx):
        ctx.env.require("DEMO_PASSWORD")
        seen.append(ctx.env.secret("DEMO_PASSWORD"))
        raise RuntimeError("bad typed-secret")

    argv = ["--ask", "--env", str(_empty_env(tmp_path))]
    assert kc.run("demo", check, argv=argv, environ={}) == 1
    assert seen == ["typed-secret"]


def test_ask_needs_a_terminal(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(kc.sys.stdin, "isatty", lambda: False, raising=False)

    def check(ctx):
        ctx.env.secret("DEMO_PASSWORD")

    argv = ["--ask", "--env", str(_empty_env(tmp_path))]
    assert kc.run("demo", check, argv=argv, environ={}) == 2
    assert "NO_TERMINAL" in capsys.readouterr().err


def test_version_without_build(capsys):
    assert kc.run("demo", _check_ok, argv=["--version"], environ={}) == 0
    assert "not bundled with kit" in capsys.readouterr().out


# -- network ----------------------------------------------------------------------------


def test_check_tcp_goes_through_the_proxy(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.corp:3128")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    tried = []

    class Sock:
        def close(self):
            pass

    def connect(address, timeout):
        tried.append(address)
        return Sock()

    monkeypatch.setattr(socket, "create_connection", connect)
    report = kc.Report()
    kc.check_tcp([("api.example.com", 443)], 1.0, report, url="https://api.example.com/x")
    assert tried == [("proxy.corp", 3128)]
    assert "via proxy proxy.corp:3128" in report.steps[0]["detail"]


def test_check_tcp_proxy_bypass(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.corp:3128")
    monkeypatch.setenv("NO_PROXY", "internal.example")
    assert kc.proxy_for("https://db.internal.example/") is None
    assert kc.proxy_for("https://api.example.com/") == ("proxy.corp", 3128)


def test_check_tcp_unreachable_proxy(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.corp:3128")
    monkeypatch.delenv("NO_PROXY", raising=False)

    def connect(address, timeout):
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", connect)
    with pytest.raises(kc.CheckError) as err:
        kc.check_tcp([("h", 443)], 1.0, kc.Report(), url="https://h/")
    assert err.value.code == "PROXY_UNREACHABLE"


def test_require_driver_native_library_failure(monkeypatch):
    def broken(name):
        raise ImportError("DLL load failed while importing _native: The specified module")

    monkeypatch.setattr(kc.importlib, "import_module", broken)
    with pytest.raises(kc.CheckError) as err:
        kc.require_driver("somedriver", "x.py")
    assert err.value.code == "DRIVER_LOAD_FAILED" and "Visual C++" in err.value.hint


def _refuse():
    raise PermissionError("AccessDenied\nsecond line")


def test_write_then_delete_reports_a_leftover():
    report = kc.Report()
    result = kc.write_then_delete(report, "x.tmp", lambda: None, _refuse)
    assert result == "wrote x.tmp, could not delete it"
    assert report.warnings == [
        "The check left x.tmp behind: deleting it failed (PermissionError: AccessDenied). "
        "Remove it by hand."
    ]
    assert kc.write_then_delete(kc.Report(), "y", lambda: None, lambda: None).startswith(
        "wrote and"
    )


def test_write_then_delete_says_what_stays():
    report = kc.Report()
    kc.write_then_delete(report, "key k1", list, _refuse, stays="It expires within 60 s.")
    assert report.warnings[0].endswith("(PermissionError: AccessDenied). It expires within 60 s.")


def test_write_then_delete_names_what_a_failed_write_may_leave():
    report = kc.Report()
    deleted = []

    def fail():
        raise OSError("connection lost after 3 of 7 bytes")

    with pytest.raises(OSError):
        kc.write_then_delete(report, "x.tmp", fail, lambda: deleted.append(1))
    assert report.warnings == [
        "The write test stopped while writing x.tmp, so part of it may be left behind. "
        "Remove it by hand."
    ]
    assert deleted == []


def test_clean_up_names_the_reason_and_what_stays_without_a_secret():
    report = kc.Report(secrets=[LONG_SECRET])

    def refuse():
        raise RuntimeError(f"NOPERM for {LONG_SECRET}")

    assert kc.clean_up(report, "queue q1", refuse, "The broker drops it.") is False
    assert report.warnings == [
        "The check left queue q1 behind: deleting it failed (RuntimeError: NOPERM for ***). "
        "The broker drops it."
    ]
    assert kc.clean_up(report, "queue q2", lambda: None, "-") is True
    assert len(report.warnings) == 1


# -- added in toft: flags, exit codes, the TLS pre-check and the standard library -------


def test_info_perms_and_all_flags(tmp_path):
    seen = []

    def check(ctx):
        seen.append((ctx.show_info, ctx.show_perms))

    env_file = str(_empty_env(tmp_path))
    for flags in (["--info"], ["--perms"], ["--all"], []):
        assert kc.run("demo", check, argv=[*flags, "--env", env_file], environ={}) == 0
    assert seen == [(True, False), (False, True), (True, True), (False, False)]


def test_a_missing_driver_exits_4(capsys, tmp_path):
    def check(ctx):
        kc.require_driver("no_such_driver_xyz", "demo.py")

    assert kc.run("demo", check, argv=["--env", str(_empty_env(tmp_path))], environ={}) == 4
    assert "DRIVER_MISSING" in capsys.readouterr().err


class _FakeSocket:
    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeTls(_FakeSocket):
    def __init__(self, cert):
        self.cert = cert

    def getpeercert(self):
        return self.cert

    def version(self):
        return "TLSv1.3"


def _certificate_expiring_in(monkeypatch, days):
    from datetime import UTC, datetime, timedelta

    not_after = (datetime.now(UTC) + timedelta(days=days)).strftime("%b %d %H:%M:%S %Y GMT")
    cert = {"notAfter": not_after, "subject": ((("commonName", "h"),),), "issuer": ()}

    class Context:
        def wrap_socket(self, sock, server_hostname):
            return _FakeTls(cert)

    monkeypatch.setattr(kc.ssl, "create_default_context", lambda cafile=None: Context())
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: _FakeSocket())


def test_https_pre_check_warns_when_the_certificate_expires_soon(monkeypatch):
    _certificate_expiring_in(monkeypatch, 10)
    report = kc.Report(show_info=True)
    kc.check_tcp([("h", 443)], 1.0, report, url="https://h/")
    assert report.steps[0]["detail"] == "h:443 reachable"
    assert report.warnings and "expires in" in report.warnings[0]
    assert report.info[0].name == "tls certificate" and report.info[0].value["subject"] == (
        "commonName=h"
    )


def test_https_pre_check_is_quiet_for_a_certificate_with_time_left(monkeypatch):
    _certificate_expiring_in(monkeypatch, 90)
    report = kc.Report()
    kc.check_tcp([("h", 443)], 1.0, report, url="https://h/")
    assert report.warnings == [] and report.info == []


@pytest.mark.parametrize("name", ["kit_common.py", "kit_util.py"])
def test_the_shared_blocks_use_the_standard_library_only(name):
    import ast
    import sys
    from pathlib import Path

    tree = ast.parse((Path(kc.__file__).parent / name).read_text(encoding="utf-8"))
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    assert imported <= set(sys.stdlib_module_names) | {"__future__"}


# -- TLS and HTTP sessions shared by the tools ------------------------------------------


def test_tls_context_verifies_unless_told_not_to():
    strict = kc.tls_context()
    assert strict.verify_mode == ssl.CERT_REQUIRED and strict.check_hostname
    loose = kc.tls_context(None, verify=False)
    assert loose.verify_mode == ssl.CERT_NONE and not loose.check_hostname


def test_tls_context_trusts_the_ca_and_presents_a_client_certificate(monkeypatch):
    made = []

    class Context:
        check_hostname = True
        verify_mode = ssl.CERT_REQUIRED

        def load_cert_chain(self, cert, key):
            made.append(("chain", cert, key))

    def create(cafile=None):
        made.append(("ca", cafile))
        return Context()

    monkeypatch.setattr(kc.ssl, "create_default_context", create)
    kc.tls_context("ca.pem", cert="c.pem", key="k.pem")
    kc.tls_context("ca.pem")
    assert made == [("ca", "ca.pem"), ("chain", "c.pem", "k.pem"), ("ca", "ca.pem")]


class _Session:
    def __init__(self):
        self.headers = {}
        self.auth = None


SPNEGO = types.SimpleNamespace(
    HTTPSPNEGOAuth=lambda mutual_authentication: ("spnego", mutual_authentication), OPTIONAL=2
)


def test_http_session_logs_in_as_its_settings_say(monkeypatch):
    driver = types.SimpleNamespace(Session=_Session)
    basic = kc.http_session(driver, {"auth": "basic", "user": "u", "password": "p"})
    assert basic.auth == ("u", "p") and basic.headers == {"User-Agent": "toft-kit"}
    bearer = kc.http_session(driver, {"auth": "bearer", "token": "t1"})
    assert bearer.auth is None and bearer.headers["Authorization"] == "Bearer t1"
    assert kc.http_session(driver, {"auth": "none"}).auth is None
    monkeypatch.setattr(kc.importlib, "import_module", lambda name: SPNEGO)
    assert kc.http_session(driver, {"auth": "kerberos"}).auth == ("spnego", 2)


def test_kerberos_auth_says_how_to_add_requests_gssapi(monkeypatch):
    def missing(name):
        raise ModuleNotFoundError(f"No module named {name!r}", name=name)

    monkeypatch.setattr(kc.importlib, "import_module", missing)
    with pytest.raises(kc.CheckError) as err:
        kc.kerberos_auth()
    assert err.value.code == "DRIVER_MISSING" and err.value.exit_code == kc.EXIT_DRIVER
    assert "--with requests-gssapi" in err.value.hint


def test_kerberos_auth_keeps_a_native_library_failure(monkeypatch):
    def broken(name):
        raise ImportError("libgssapi_krb5.so.2: cannot open shared object file")

    monkeypatch.setattr(kc.importlib, "import_module", broken)
    with pytest.raises(kc.CheckError) as err:
        kc.kerberos_auth()
    assert err.value.code == "DRIVER_LOAD_FAILED" and "libgssapi" in err.value.message


def test_as_text_decodes_bytes_and_passes_the_rest_through_str():
    assert kc.as_text(b"ok\xff") == "ok\ufffd"
    assert kc.as_text(5) == "5" and kc.as_text("x") == "x"
