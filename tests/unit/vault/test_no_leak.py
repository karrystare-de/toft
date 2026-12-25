"""The owner's rule, for every vault operation: a secret never reaches output, run history, a
log, an error, a repr, a temp file or a catalog. Each operation runs with the marker secret
(and an export's passphrase); then every result, every run and log row, everything logged and
every byte under the test's folder (TOFT_HOME with its catalogs and temp scopes, and the
export file, which is encrypted) is searched for it."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path

import pytest

from toft.contracts import ExecutionResult
from toft.core.tenant import toft_home
from toft.runs.catalog import RunCatalog
from toft.testing import add_profile

from .conftest import PASSPHRASE, SECRET, ask, run_rows, session

pytestmark = pytest.mark.usefixtures("fast_kdf")

MARKERS = (SECRET, SECRET + "-2", PASSPHRASE)


def every_byte(folder: Path) -> bytes:
    return b"".join(p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file())


def text_of(res: ExecutionResult) -> str:
    issues = " ".join(f"{i.message} {i.hint}" for i in (*res.errors, *res.warnings))
    return json.dumps(res.to_dict(), default=str) + repr(res) + issues


def test_no_vault_operation_writes_a_secret_anywhere(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    out = tmp_path / "v.tftvault"
    with session("t", environment="dev") as s:
        results = {
            "add": s.dispatch(
                "vault.add", name="erp", platform="echo", secret=SECRET, tag="dev",
                settings={"host": "db1"}, connector={"greeting": "yo"},
            ),
            "add-exists": s.dispatch("vault.add", name="erp", platform="echo", secret=SECRET),
            "add-unowned": s.dispatch("vault.add", name="x", platform="ecco", secret=SECRET),
            "add-in-settings": s.dispatch(
                "vault.add", name="y", platform="echo", settings={"password": SECRET}
            ),
            "show": s.dispatch("vault.show", name="erp"),
            "list": s.dispatch("vault.list"),
            "test": s.dispatch("vault.test", name="erp"),
            "copy": s.dispatch("vault.copy", profile="erp"),
            "copied": s.dispatch("vault.copied"),
            "platforms": s.dispatch("vault.platforms"),
            "doctor": s.dispatch("vault.doctor"),
            "resolve": ask(s, "vault.resolve", name="erp"),
            "export": s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(out)),
            "export-exists": s.dispatch("vault.export", passphrase=PASSPHRASE, path=str(out)),
            "export-child": ask(s, "vault.export", passphrase=PASSPHRASE),
            "import-dry": s.dispatch(
                "vault.import", path=str(out), passphrase=PASSPHRASE, dry_run=True
            ),
            "import-conflict": s.dispatch("vault.import", path=str(out), passphrase=PASSPHRASE),
            "import-wrong": s.dispatch("vault.import", path=str(out), passphrase="not it"),
            "import-rename": s.dispatch(
                "vault.import", path=str(out), passphrase=PASSPHRASE, on_conflict="rename"
            ),
            "edit": s.dispatch("vault.edit", name="erp", secret=SECRET + "-2"),
            "archive": s.dispatch("vault.archive", name="erp-2"),
        }  # fmt: skip
        # the answers give the secret to the module that asked, as they must: only their
        # runs, and the asker's, are searched (with everything else, below)
        secret = ask(s, "vault.secret", name="erp")
        env = ask(s, "vault.secret_env", names={"ERP": "erp"})
        assert secret.report["secret"] == SECRET + "-2" and env.value
        assert results["export-child"].value  # the encrypted bytes: never recorded
        refused = {w for w, res in results.items() if res.status.value == "failed"}
        assert refused == {
            "add-exists", "add-unowned", "add-in-settings", "export-exists",
            "import-conflict", "import-wrong",
        }  # fmt: skip
        for what, res in results.items():
            text = text_of(res)
            assert not [m for m in MARKERS if m in text], what
        rows = run_rows(s)
        assert not [m for m in MARKERS if m in rows]
        assert not [m for m in MARKERS if m in repr(s)]
    assert toft_home().is_relative_to(tmp_path)
    written = every_byte(tmp_path)  # catalogs, logs, temp scopes, the encrypted export
    assert not [m for m in MARKERS if m.encode() in written]
    assert not [m for m in MARKERS if m in caplog.text]


class BrokenClipboard:
    """One that breaks, by a bug, with the secret in its hand."""

    def hold(self, read: Callable[[], str], seconds: float) -> None:
        raise OSError(f"no room for {read()}")


def test_a_clipboard_that_breaks_half_way_writes_the_secret_nowhere(
    tmp_path, caplog, capsys, monkeypatch
):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("TOFT_DEBUG", "1")  # it prints where a bug is
    with session("t", clipboard=BrokenClipboard()) as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        res = s.dispatch("vault.copy", profile="erp")
        assert [e.code for e in res.errors] == ["UNEXPECTED_ERROR"]
        rows = run_rows(s)
    printed = "".join(capsys.readouterr())
    for text in (text_of(res), rows, printed, caplog.text, every_byte(tmp_path).decode("latin-1")):
        assert SECRET not in text


# a secret typed where it does not belong: refused, and kept nowhere
MISPLACED = [
    pytest.param({"connector": {"retries": SECRET}}, "INVALID_CONFIG", id="connector-value"),
    pytest.param({"connector": {SECRET: 1}}, "INVALID_CONFIG", id="connector-key"),
    pytest.param({"settings": {"bad-name": SECRET}}, "INVALID_PARAMS", id="setting-name"),
    pytest.param({"settings": {"opts": {"pw": SECRET}}}, "INVALID_PARAMS", id="nested-setting"),
]


@pytest.mark.parametrize(("given", "code"), MISPLACED)
def test_a_secret_in_a_refused_profile_is_kept_nowhere(tmp_path, given, code):
    with session() as s:
        res = s.dispatch("vault.add", name="bad4", platform="echo", **given)
        assert [e.code for e in res.errors] == [code]
        assert SECRET not in text_of(res)
        assert SECRET not in run_rows(s)
        if SECRET in given.get("connector", {}):  # a key: the hint lists the fields
            (e,) = res.errors
            assert "Valid fields: greeting, retries." in e.hint and "Did you mean" not in e.hint
    assert SECRET.encode() not in every_byte(tmp_path)


def test_run_history_keeps_the_names_of_settings_and_connector_values_only(s):
    for op, args in (
        ("vault.add", {"name": "erp", "platform": "echo"}),
        ("vault.edit", {"name": "erp"}),
    ):
        res = s.dispatch(
            op, **args, settings={"host": "db1-value"}, connector={"greeting": "yo-value"}
        )
        assert res.ok, res.errors
        with RunCatalog.for_tenant(s.context) as cat:
            (row,) = cat.query("SELECT params_json FROM runs WHERE operation = ?", (op,))
        kept = json.loads(row["params_json"])
        assert (kept["settings"], kept["connector"]) == (["host"], ["greeting"])
    assert "-value" not in run_rows(s)
