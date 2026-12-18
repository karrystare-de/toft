"""The owner's rule, for every vault operation: a secret never reaches output, run history, a
log, an error, a repr, a temp file or a catalog. Each operation runs with the marker secret
(and an export's passphrase); then every result, every run and log row, everything logged and
every byte under the test's folder (TOFT_HOME with its catalogs and temp scopes, and the
export file, which is encrypted) is searched for it."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from toft.contracts import ExecutionResult
from toft.core.tenant import toft_home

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
