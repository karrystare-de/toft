"""A process that restores a backup of tenant t and dies at a step: `python kill_at.py STEP NAME
STORE`. Without a TEST_PASSPHRASE it leaves the secrets out. It opens a session as a command does;
`STORE` is a file that stands in for the OS keyring, which outlives the process. Each step is the
return of the function that does it."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from toft.core import level_backup, level_swap
from toft.runtimes.configs import RuntimesConfig
from toft.session import Session
from toft.testing import MemorySecrets
from toft.vault import portable
from toft.vault.configs import VaultConfig
from toft_backup import restoring

DIED = 77
STEPS = {
    "staged": (level_backup.Level, "stage"),
    "closed": (level_swap.Restore, "close"),
    "set aside": (level_backup.Level, "set_aside"),
    "carried over": (restoring, "carry_over"),
    "swapped": (level_swap.Restore, "swap"),
    "settings back": (restoring.Restore, "put_settings_back"),
    "secrets back": (restoring.Restore, "put_secrets_back"),
    "read through": (restoring.Restore, "read_through"),
    "logins told": (restoring.Restore, "logins"),
}


class FileSecrets(MemorySecrets):
    """A keyring in a file, for the test's process and this one."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path
        if path.exists():
            pairs = json.loads(path.read_text("utf-8"))
            self.entries = {(service, key): value for service, key, value in pairs}

    def set(self, service: str, key: str, value: str) -> None:
        super().set(service, key, value)
        self.keep()

    def delete(self, service: str, key: str) -> None:
        super().delete(service, key)
        self.keep()

    def keep(self) -> None:
        self.path.write_text(json.dumps([[*k, v] for k, v in self.entries.items()]), "utf-8")


def open_session(store: Path) -> Session:
    configs = {
        "vault": VaultConfig(secret_store=FileSecrets(store)),
        "runtimes": RuntimesConfig(auto_create=False, auto_install=False),
    }
    return Session("t", configs=configs)


def die_after(step: str) -> None:
    holder, name = STEPS[step]
    real = getattr(holder, name)

    def dies(*args, **kwargs):
        real(*args, **kwargs)
        os._exit(DIED)  # as a kill: nothing is closed, unlocked or cleaned up

    setattr(holder, name, dies)


if __name__ == "__main__":
    step, backup, store = sys.argv[1:]
    portable.LOG2_N = min(portable.LOG2_N_ACCEPTED)
    with open_session(Path(store)) as session:
        die_after(step)
        given = os.environ.get("TEST_PASSPHRASE")
        how = {"passphrase": given} if given else {"without_secrets": True}
        found = session.dispatch("backup.restore", name=backup, **how)
    sys.exit(f"it lived: {found.errors}")
