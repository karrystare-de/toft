from __future__ import annotations

import json
import socket
import zipfile

import pytest

from ports import closed_port
from tool_harness import load_util, run_util

sn = load_util("snapshot")


@pytest.fixture(autouse=True)
def _no_env(monkeypatch, tmp_path):
    monkeypatch.setattr(sn, "DEFAULT_ENV", tmp_path / "none")


def make_logs(tmp_path):
    logs = tmp_path / "logs"
    logs.mkdir()
    lines = [f"line {i}" for i in range(500)]
    lines += [
        "connect password=Hunter2-db ok",
        "auth header Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefghij",
        "using DB_PASSWORD value Env-S3cret-pw in url postgresql://app:Url-pw-9@db/x",
    ]
    (logs / "app.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return logs


def test_zip_contents_and_scrubbing(tmp_path, capsys):
    logs = make_logs(tmp_path)
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    env = {
        "SNAPSHOT_LOGS": str(logs / "*.log"),
        "SNAPSHOT_LOG_LINES": "50",
        "SNAPSHOT_PROBES": f"127.0.0.1:{server.getsockname()[1]}",
        "SNAPSHOT_OUT": str(tmp_path),
        "DB_PASSWORD": "Env-S3cret-pw",
        "APP_URL": "postgresql://app:Url-pw-9@db/x",
        "PATH": "/usr/bin",
    }
    code, data, _ = run_util(sn, [], env, capsys=capsys)
    server.close()
    assert code == 0, data
    archive = tmp_path / data["result"]["zip"].rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        assert {"README.txt", "facts.json", "env.txt", "probes.json"} <= names
        log_name = next(n for n in names if n.startswith("logs/"))
        everything = b"".join(z.read(n) for n in names).decode("utf-8")
        log_text = z.read(log_name).decode("utf-8")
        env_text = z.read("env.txt").decode("utf-8")
        facts = json.loads(z.read("facts.json"))
        probes = json.loads(z.read("probes.json"))
    for secret in ("Hunter2-db", "Env-S3cret-pw", "Url-pw-9", "eyJhbGciOiJIUzI1NiJ9"):
        assert secret not in everything
    assert log_text.startswith("# ") and len(log_text.splitlines()) == 51  # source + 50 lines
    assert log_text.splitlines()[-1].startswith("using DB_PASSWORD value ***")
    assert "DB_PASSWORD=***" in env_text and "PATH=/usr/bin" in env_text
    assert facts["hostname"] and "python" in facts
    assert probes[0]["status"] == "open"


def test_missing_log_is_a_warning(tmp_path, capsys):
    env = {"SNAPSHOT_LOGS": str(tmp_path / "nope" / "*.log"), "SNAPSHOT_OUT": str(tmp_path)}
    code, data, _ = run_util(sn, [], env, capsys=capsys)
    assert code == 0 and any("matches no file" in w for w in data["warnings"])


def test_out_folder_must_exist(tmp_path, capsys):
    code, data, _ = run_util(sn, [], {"SNAPSHOT_OUT": str(tmp_path / "missing")}, capsys=capsys)
    assert code == 2 and data["error"]["code"] == "FILE_NOT_FOUND"


def test_mask_line():
    masked = sn.mask_line('token: abc123 and api_key="xyz789" pwd=p@ss', [], ())
    assert "abc123" not in masked and "xyz789" not in masked and "p@ss" not in masked


def test_secrets_in_urls_and_queries_are_hidden(tmp_path, capsys):
    """A password holding @ (split at the last @), a token as the user, a signed query."""
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "app.log").write_text(
        "upload to sftp://kit:P@ss-w0rd!@files.example/in\n"
        "bus nats://Tok3n-only-value@nats.example:4222 up\n",
        encoding="utf-8",
    )
    env = {
        "SNAPSHOT_LOGS": str(logs / "*.log"),
        "SNAPSHOT_OUT": str(tmp_path),
        "HOOK_URL": "https://hooks.example/x?sig=Sig-Value-77&v=1",
    }
    code, data, _ = run_util(sn, [], env, capsys=capsys)
    assert code == 0, data
    archive = tmp_path / data["result"]["zip"].rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    with zipfile.ZipFile(archive) as z:
        everything = b"".join(z.read(n) for n in z.namelist()).decode("utf-8")
    for secret in ("P@ss-w0rd!", "ss-w0rd", "Tok3n-only-value", "Sig-Value-77"):
        assert secret not in everything
    assert "files.example/in" in everything and "nats.example:4222" in everything


def test_a_probe_target_that_is_not_host_port(tmp_path, capsys):
    env = {"SNAPSHOT_OUT": str(tmp_path)}
    code, data, _ = run_util(sn, ["--probes", "db01"], env, capsys=capsys)
    assert (code, data["error"]["code"]) == (2, "BAD_TARGET")


def read_zip(tmp_path, data):
    archive = tmp_path / data["result"]["zip"].rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    with zipfile.ZipFile(archive) as z:
        return {n: z.read(n).decode("utf-8") for n in z.namelist()}


def test_facts_say_what_they_leave_out_without_psutil(tmp_path, monkeypatch, capsys):
    def need(module):
        raise sn.UtilError("DRIVER_MISSING", 4, f"The {module} package is not installed.")

    monkeypatch.setattr(sn, "need", need)
    code, data, _ = run_util(sn, [], {"SNAPSHOT_OUT": str(tmp_path)}, capsys=capsys)
    assert code == 0
    assert any("psutil" in w and "memory" in w for w in data["warnings"])
    facts = json.loads(read_zip(tmp_path, data)["facts.json"])
    assert "psutil" in facts["left_out"] and "hostname" in facts


def test_a_variable_named_or_shaped_like_a_secret_is_hidden(tmp_path, capsys):
    """Webhooks, personal access tokens, DSNs, known token shapes under any name, and URLs
    with a login or a token in their query: the whole value shows ***."""
    hook = "https://hooks.slack.com/services/T0/B0/" + "Wh00kSecretPart"
    values = {
        "NOTIFY_SLACK_WEBHOOK": hook,
        "GITHUB_PAT": "ghp_" + "PatSecret1234567890",
        "AZURE_DEVOPS_PAT": "AdoPatSecret77",
        "SENTRY_DSN": "https://PublicDsnKey99@o1.ingest.example/1",
        "CI_THING": "glpat-" + "ShapeSecret0011",
        "TEAMS_URL": "https://contoso.webhook.office.com/webhookb2/" + "TeamsSecret5/x",
        "DATABASE_URL": "postgresql://app:DbUrlSecret3@db/x",
        "FEED_URL": "https://feeds.example/x?access_token=QueryTokenSecret4&v=1",
    }
    env = {"SNAPSHOT_OUT": str(tmp_path), "SCRIPT_PATH": "/opt/app", "PATH": "/usr/bin", **values}
    code, data, _ = run_util(sn, [], env, capsys=capsys)
    assert code == 0, data
    files = read_zip(tmp_path, data)
    lines = files["env.txt"].splitlines()
    for name in values:
        assert f"{name}=***" in lines
    for secret in (
        "Wh00kSecretPart",
        "PatSecret",
        "AdoPatSecret77",
        "PublicDsnKey99",
        "ShapeSecret0011",
        "TeamsSecret5",
        "DbUrlSecret3",
        "QueryTokenSecret4",
    ):
        assert secret not in "".join(files.values())
    assert "SCRIPT_PATH=/opt/app" in lines and "PATH=/usr/bin" in lines


def test_a_token_or_webhook_in_a_log_line_is_hidden(tmp_path, capsys):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "app.log").write_text(
        "pushing with ghp_" + "LogPatSecret12345 now\n"
        "posting to https://hooks.slack.com/services/T0/B0/" + "LogHookSecret ok\n",
        encoding="utf-8",
    )
    env = {"SNAPSHOT_LOGS": str(logs / "*.log"), "SNAPSHOT_OUT": str(tmp_path)}
    code, data, _ = run_util(sn, [], env, capsys=capsys)
    assert code == 0, data
    log_text = next(t for n, t in read_zip(tmp_path, data).items() if n.startswith("logs/"))
    assert "LogPatSecret" not in log_text and "LogHookSecret" not in log_text
    assert "pushing with ***" in log_text


def test_a_login_in_a_probe_target_is_dropped(tmp_path, capsys):
    with closed_port() as port:
        probes = f"tokZ9q@127.0.0.1:{port},hu:p@Z9q@127.0.0.1:{port}"
        code, data, err = run_util(
            sn, ["--probes", probes], {"SNAPSHOT_OUT": str(tmp_path)}, capsys
        )
    assert code == 0, data
    assert [(p["host"], p["port"]) for p in data["result"]["probes"]] == [("127.0.0.1", port)] * 2
    assert "Z9q" not in json.dumps(data) + err + "".join(read_zip(tmp_path, data).values())
