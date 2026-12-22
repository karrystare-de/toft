"""No password, private key, passphrase or word of the server's error reaches a report, an
error, run history, a log or a file (criterion 9). Markers sit in the profiles' secrets and in
what the server does; then every result, every run and log row, everything logged or written to
fd 1 and 2, and every byte under TOFT_HOME is searched for each one. `test_integration.py` does
the same through the real driver."""

from __future__ import annotations

import json
import logging

import pytest

import toft_transfer
from toft.contracts import ExecutionResult
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import inline_session
from toft_transfer.credentials import credential_of
from toft_transfer.server import Trouble

from .conftest import add_sftp
from .fakes import Node

WORD = "pw-7f3a+mark=er"  # a password, and a name a file can have
BODY = "a2V5LWJvZHktbWFya2VyLTc3YWE="
PASSPHRASE = "open sesame-91c4 'quoted' \u0111"
SAID = "said-20fe-by-the-server"
KEYED = f"-----BEGIN OPENSSH PRIVATE KEY-----\n{BODY}\n-----END OPENSSH PRIVATE KEY-----\n"
MARKERS = {
    form
    for m in (WORD, BODY, PASSPHRASE, SAID)
    for form in (m, json.dumps(m)[1:-1], json.dumps(m, ensure_ascii=False)[1:-1])
}
# each step that can fail, how, and a bug whose message holds everything there is
FAILS = {
    **{step: (step, Trouble.BROKEN) for step in ("connect", "login", "sftp", "look", "folder")},
    **{f"{step}-bug": (step, RuntimeError(f"{SAID} {WORD} {BODY} {PASSPHRASE}"))
       for step in ("load", "connect", "login", "sftp", "look", "folder", "open")},
}  # fmt: skip


def text_of(res: ExecutionResult) -> str:
    issues = " ".join(f"{i.message} {i.hint}" for i in (*res.errors, *res.warnings))
    return json.dumps(res.to_dict(), default=str) + repr(res) + issues


def found(text: str) -> list[str]:
    return [m for m in MARKERS if m in text]


def test_no_operation_writes_a_secret_anywhere(server, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    results: dict[str, ExecutionResult] = {}
    held = {
        "out/a.csv": b"id\n1\n",
        "out/short.csv": Node(b"id\n1\n", size=99),
    }
    with inline_session(modules=(toft_transfer.MODULE,)) as s:
        s.dispatch("storage.create", scope="pub").raise_for_error()
        for name, secret in (("word", WORD), ("key", KEYED + PASSPHRASE)):
            add_sftp(s, name, secret=secret)
            # a server that knows a secret can name a file by it, and a report tells names
            odd = {f"out/{WORD if name == 'word' else PASSPHRASE}.csv": b"id\n2\n"}
            server.files, server.password = {**held, **odd}, WORD
            where = {"profile": name, "dir": "out"}
            to = {"to_scope": "pub", "to_dir": name}
            results[f"{name}-test"] = s.dispatch("vault.test", name=name)
            results[f"{name}-list"] = s.dispatch("transfer.list", **where)
            results[f"{name}-all"] = s.dispatch("transfer.fetch_all", name="a.csv", **where)
            results[f"{name}-download"] = s.dispatch("transfer.download", name="*", **where, **to)
            assert "<redacted>.csv" in str(results[f"{name}-list"].report["files"])
            results[f"{name}-dry"] = s.dispatch(
                "transfer.download", name="b.csv", dry_run=True, **where, **to
            )
        worked = {w for w, res in results.items() if res.ok}
        for what, (step, how) in FAILS.items():
            server.fails = {step: how}
            for name in ("word", "key"):
                call = {"profile": name, "dir": "out"}
                call["name"] = "a.*" if step == "folder" else "a.csv"
                more = {"to_scope": "pub", "if_exists": "overwrite"}
                results[f"{what}-{name}"] = s.dispatch("transfer.download", **call, **more)
                results[f"{what}-{name}-all"] = s.dispatch("transfer.fetch_all", **call)
        server.fails, server.files = {}, held
        add_sftp(s, "changed", fingerprint="SHA256:" + "A" * 43)
        results["changed"] = s.dispatch("transfer.list", profile="changed")
        with RunCatalog.for_tenant(s.context) as cat:
            rows = cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs")
    # it was all used, so there was something to leak
    used = server.credentials
    assert credential_of("x", WORD) in used and credential_of("x", KEYED + PASSPHRASE) in used
    assert len(worked) >= 8 and all(not res.ok for w, res in results.items() if w not in worked)
    for what, res in results.items():
        assert found(text_of(res)) == [], what
    assert found(json.dumps(rows, default=str, ensure_ascii=False)) == []
    assert found(caplog.text) == []
    out, err = capfd.readouterr()
    assert found(out + err) == []
    written = b"".join(p.read_bytes() for p in sorted(toft_home().rglob("*")) if p.is_file())
    assert [m for m in MARKERS if m.encode() in written] == []


@pytest.mark.parametrize("secret", [WORD, KEYED + PASSPHRASE])
def test_a_credential_never_shows_itself(secret):
    credential = credential_of("bank", secret)
    assert found(repr(credential) + str(credential)) == []
