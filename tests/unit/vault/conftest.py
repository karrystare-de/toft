"""What the vault's tests share: an inline session with echo (it owns the `echo` platform) and
the `asker` stand-in, whose `asker.call` child-dispatches any operation as the planner and
storage do, and the marker values that must never be written anywhere.

`ok(result)` gives a success's report; `failed(result, code)` a failure's only error, which
must have a hint; `ask(s, op, **args)` runs `op` as a child; `run_rows(s)` is every run and
log of the session's tenant as text; `three_profiles(s)` adds erp (a secret, settings,
connector values, tag dev), plain (no secret) and old (archived); `under_home()` is every
byte under TOFT_HOME. `RefusingSecrets("get", "set", "delete")` refuses what it names, as a
locked keyring does."""

from __future__ import annotations

import json
import sqlite3
import sys
from collections.abc import Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from typing import Any

import pytest

import toft_echo
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.runs.catalog import RunCatalog
from toft.session import Session
from toft.testing import MemoryClipboard, MemorySecrets, add_profile, inline_session
from toft.vault.configs import VaultConfig

SECRET = "S3CRET-VAULT-MARKER-91c4"
PASSPHRASE = "pass-PHRASE-marker-3a7"  # an export's


@dataclass(frozen=True, kw_only=True)
class AskParams(Params):
    op: str
    # secret: they can hold a passphrase, which a real caller (backup) keeps out of its runs too
    args: dict[str, Any] = field(default_factory=dict, metadata={"secret": True})


class Ask(Handler):
    """Child-dispatch an operation with this call's value, and give back its report and value
    (a caller for the child-only answers, as the planner and storage are, and for export's
    bytes, as backup is)."""

    name = "asker.call"
    module = "asker"
    params_cls = AskParams
    safety_tier = "S1"

    def on_handle(self, request: Request) -> Outcome:
        res = self.context.dispatch(request.params.op, request.value, **request.params.args)
        return Outcome(report=dict(res.report), value=res.value)


ASKER = ModuleSpec("asker", ModuleConfig, (Ask,))


def ask(s: Session, op: str, value: Any = None, **args: Any) -> ExecutionResult:
    return s.dispatch("asker.call", value, op=op, args=args)


def session(
    tenant: str = "t",
    *,
    environment: str | None = None,
    secrets: Any = None,
    clipboard: Any = None,
    modules: tuple[ModuleSpec, ...] = (),
    specs: Sequence[ModuleSpec] | None = None,
) -> Session:
    """An inline session with echo and the asker, its secrets in `secrets` (default a new
    MemorySecrets), what it copies on `clipboard` (default a new MemoryClipboard). `specs` take
    the place of toft's own modules."""
    return inline_session(
        tenant,
        modules=(toft_echo.MODULE, ASKER, *modules),
        specs=specs,
        environment=environment,
        vault=VaultConfig(
            secret_store=secrets if secrets is not None else MemorySecrets(),
            clipboard=clipboard if clipboard is not None else MemoryClipboard(),
        ),
    )


@pytest.fixture
def s() -> Iterator[Session]:
    with session() as opened:
        yield opened


def ok(res: ExecutionResult) -> dict[str, Any]:
    assert res.status is Status.SUCCESS, res.errors
    return dict(res.report)


def failed(res: ExecutionResult, code: str) -> Issue:
    assert res.status is Status.FAILED, res.report
    (e,) = res.errors
    assert e.code == code, (e.code, e.message, e.hint)
    assert e.hint  # every refusal says how to fix it
    return e


def taken_artifact_name(s: Session, name: str) -> str:
    """Leave an active `profile` artifact named `name` with no profile, as an earlier toft let
    `artifacts.set_status` do: the next register of that name is refused. Its id."""
    ok(s.dispatch("vault.add", name=name, platform="echo"))
    ok(s.dispatch("vault.archive", name=name))
    (art,) = ok(s.dispatch("artifacts.find", type="profile", status="archived"))["artifacts"]
    active = "UPDATE artifacts SET status = 'active', archived_because = NULL WHERE id = ?"
    with closing(sqlite3.connect(s.context.catalog_path("artifacts"))) as con, con:
        con.execute(active, (art["id"],))
    return str(art["id"])


def run_rows(s: Session) -> str:
    """Every run and log of the session's tenant, as JSON text (to look for a value in)."""
    with RunCatalog.for_tenant(s.context) as cat:
        rows = cat.query("SELECT * FROM runs") + cat.query("SELECT * FROM logs")
    return json.dumps(rows, default=str)


def under_home() -> bytes:
    """Every byte of every file under TOFT_HOME."""
    return b"".join(p.read_bytes() for p in sorted(toft_home().rglob("*")) if p.is_file())


def three_profiles(s: Session) -> None:
    """erp (a secret, settings, connector values, tag dev), plain (no secret) and old
    (archived)."""
    add_profile(
        s,
        "erp",
        "echo",
        secret=SECRET,
        settings={"host": "db1", "port": 1521},
        connector={"retries": 2},
        environment="dev",
    )
    add_profile(s, "plain", "echo")
    add_profile(s, "old", "echo", secret="old-secret")
    ok(s.dispatch("vault.archive", name="old"))


def no_leak(res: ExecutionResult, s: Session) -> None:
    """Neither the secret nor the passphrase is in the result (report, errors, hints, repr)
    or in any run of the session's tenant."""
    text = json.dumps(res.to_dict(), default=str) + repr(res) + run_rows(s)
    assert SECRET not in text and PASSPHRASE not in text


class RefusingSecrets(MemorySecrets):
    """A store that refuses the methods named in `refuse`, as a locked keyring does."""

    def __init__(self, *refuse: str) -> None:
        super().__init__()
        self.refuse = set(refuse)

    def _check(self, what: str) -> None:
        if what in self.refuse:
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "KEYRING_UNAVAILABLE",
                f"the store refused to {what} the secret",
                "Unlock the keyring and retry.",
            )

    def get(self, service: str, key: str) -> str | None:
        self._check("get")
        return super().get(service, key)

    def set(self, service: str, key: str, value: str) -> None:
        self._check("set")
        super().set(service, key, value)

    def delete(self, service: str, key: str) -> None:
        self._check("delete")
        super().delete(service, key)


# PYTHON_KEYRING_BACKEND values keyring can't load (its load_env catches only KeyError)
UNLOADABLE_BACKENDS = (
    "no_such_module.Keyring",  # ModuleNotFoundError
    "keyring.backends.fail.NoSuchClass",  # AttributeError
    "nodot",  # ValueError: an empty module name
    "keyring.backends.macOS.Keyring" if sys.platform != "darwin" else "nodot",  # RuntimeError
)


def backend_from_env(monkeypatch: pytest.MonkeyPatch, named: str) -> None:
    """Make keyring load its backend again, from PYTHON_KEYRING_BACKEND=`named` (monkeypatch
    puts the loaded one back)."""
    import keyring.core

    monkeypatch.setattr(keyring.core, "_keyring_backend", None)
    monkeypatch.setenv("PYTHON_KEYRING_BACKEND", named)


@pytest.fixture
def fast_kdf(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exports made with scrypt's smallest accepted cost (log2 N 14), not the default 17 (over
    a second on a slow machine): the format is the same, and `test_portable.py` checks the
    default once."""
    from toft.dispatch import sealing

    monkeypatch.setattr(sealing, "LOG2_N", min(sealing.LOG2_N_ACCEPTED))


@pytest.fixture
def os_keyring() -> Iterator[Any]:
    """The process's keyring backend, for this test: an in-memory one (never this machine's
    keychain), set through keyring's own API and put back after. Its `entries` map (service,
    user) to the secret."""
    import keyring

    before = keyring.get_keyring()  # the fail backend (root conftest), or one set before
    backend = _memory_keyring()
    keyring.set_keyring(backend)
    try:
        yield backend
    finally:
        keyring.set_keyring(before)


def _memory_keyring() -> Any:
    import keyring.backend
    import keyring.errors

    class MemoryKeyring(keyring.backend.KeyringBackend):
        """An OS keyring stand-in: the real KeyringStore talks to it through `keyring`."""

        priority = 1  # type: ignore[assignment]

        def __init__(self) -> None:
            super().__init__()
            self.entries: dict[tuple[str, str], str] = {}

        def get_password(self, service: str, username: str) -> str | None:
            return self.entries.get((service, username))

        def set_password(self, service: str, username: str, password: str) -> None:
            self.entries[(service, username)] = password

        def delete_password(self, service: str, username: str) -> None:
            if self.entries.pop((service, username), None) is None:
                raise keyring.errors.PasswordDeleteError("no such entry")

    return MemoryKeyring()
