from __future__ import annotations

import json
import os

import pytest

from tool_harness import load_util, run_util

ea = load_util("envaudit")


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(ea, "DEFAULT_ENV", tmp_path / "none")


def command(folder, name):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (f"{name}.cmd" if os.name == "nt" else name)
    path.write_text("echo hi\n", encoding="utf-8")
    path.chmod(0o755)


def test_secrets_are_hidden(capsys):
    secret = "pw-" + "env1"
    env = {
        "DB_PASSWORD": secret,
        "APP_URL": f"postgresql://app:{secret}x@db/app",
        "MYAPP_CONN": "plain-but-private",
        "ENVAUDIT_HIDE": "conn",
        "HOME_DIR": "/home/me",
        "PATH": "",
    }
    code, data, err = run_util(ea, [], env, capsys)
    assert code == 0, data["error"]
    variables = data["result"]["variables"]
    assert variables["DB_PASSWORD"].startswith("<hidden")
    assert variables["MYAPP_CONN"].startswith("<hidden")
    assert variables["HOME_DIR"] == "/home/me"
    text = json.dumps(data) + err
    assert secret not in text and "plain-but-private" not in text


@pytest.mark.parametrize(
    "value",
    [
        "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8",
        "ghp_" + "LK7pat",
        "github_pat_" + "11ABCDEFG0123456789_abcdefghijklmnop",
        "glpat-" + "x1y2z3a4b5c6d7e8f9g0",
        "xoxb-" + "123456789012-1234567890123-AbCdEfGhIjKlMnOpQrStUvWx",
        "sk-" + "proj-AbCdEfGhIjKlMnOpQrStUvWxYz012345",
        "AKIA" + "ABCDEFGHIJKLMNOP",
        "https://hooks.slack.com/services/" + "T000/B000/XXXXXXXXXXXXXXXXXXXXXXXX",
        "https://contoso.webhook.office.com/webhookb2/" + "abc@def/IncomingWebhook/123/456",
        "https://discord.com/api/webhooks/" + "123456/abcdefABCDEF",
        "https://" + "user:pw1234@proxy.corp:8080",
        "eyJhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiJ4In0.c2lnbmF0dXJlc2lnbmF0dXJl",
    ],
)
def test_a_value_shaped_like_a_secret_is_hidden_whatever_its_name(capsys, value):
    code, data, err = run_util(ea, [], {"SOME_SETTING": value, "PATH": ""}, capsys)
    assert code == 0, data["error"]
    assert data["result"]["variables"]["SOME_SETTING"].startswith("<hidden")
    assert value not in json.dumps(data) + err


def test_ordinary_values_still_show(capsys):
    env = {"HOME_DIR": "/home/me", "SITE": "https://example.com/a@b", "SKIP": "sk-1",
           "REGION": "ASIA_PACIFIC_SOUTHEAST", "PATH": ""}  # fmt: skip
    code, data, _ = run_util(ea, [], env, capsys)
    shown = {k: data["result"]["variables"][k] for k in env if k != "PATH"}
    assert code == 0 and shown == {k: v for k, v in env.items() if k != "PATH"}


def test_human_output_hides_secrets(capsys):
    secret = "tok-" + "env2"
    assert ea.main([], {"API_TOKEN": secret, "PATH": ""}) == 0
    assert secret not in capsys.readouterr().out


def test_path_problems(tmp_path, capsys):
    first, second = tmp_path / "first", tmp_path / "second"
    command(first, "tool")
    command(second, "tool")
    path = os.pathsep.join([str(first), str(tmp_path / "missing"), str(second), str(first)])
    code, data, _ = run_util(ea, ["--path-only"], {"PATH": path}, capsys)
    assert code == 0
    report = data["result"]["path"]
    assert report["missing"] == [str(tmp_path / "missing")]
    assert report["duplicates"] == [str(first)]
    assert report["shadowed"]["tool"] == [str(first), str(second)]
    assert data["result"]["variables"] == {}
    assert len(data["warnings"]) == 2


def test_grep_filters_and_bad_pattern(capsys):
    code, data, _ = run_util(ea, ["--grep", "proxy"], {"HTTP_PROXY": "x", "OTHER": "y"}, capsys)
    assert code == 0 and list(data["result"]["variables"]) == ["HTTP_PROXY"]
    code, data, _ = run_util(ea, ["--grep", "("], {}, capsys)
    assert code == 2 and data["error"]["code"] == "BAD_INPUT"


def test_linked_folder_counts_as_duplicate(tmp_path, capsys):
    real = tmp_path / "real"
    command(real, "tool")
    link = tmp_path / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links need extra rights on this Windows machine")
    path = os.pathsep.join([str(real), str(link)])
    code, data, _ = run_util(ea, ["--path-only"], {"PATH": path}, capsys)
    assert code == 0
    assert data["result"]["path"]["duplicates"] == [str(link)]
    assert data["result"]["path"]["shadowed"] == {}


@pytest.mark.parametrize(
    "name", ["NOTIFY_SLACK_WEBHOOK", "GITHUB_PAT", "AZURE_DEVOPS_PAT", "PAT", "SENTRY_DSN"]
)
def test_a_webhook_pat_or_dsn_name_is_hidden(capsys, name):
    value = "plain-" + "named-secret"
    code, data, err = run_util(ea, [], {name: value, "SCRIPT_PATH": "/opt/x", "PATH": ""}, capsys)
    assert code == 0, data["error"]
    assert data["result"]["variables"][name].startswith("<hidden")
    assert data["result"]["variables"]["SCRIPT_PATH"] == "/opt/x"
    assert value not in json.dumps(data) + err


def test_a_url_with_a_token_in_its_query_is_hidden(capsys):
    value = "https://feeds.example/x?access_token=" + "QueryTok9&v=1"
    code, data, err = run_util(ea, [], {"FEED": value, "PATH": ""}, capsys)
    assert code == 0 and data["result"]["variables"]["FEED"].startswith("<hidden")
    assert "QueryTok9" not in json.dumps(data) + err
