"""The vault's module config (the design, "Vault and connectors")."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from toft.core.classification import Classification
from toft.core.config import ModuleConfig
from toft.vault.clipboard import Clipboard
from toft.vault.store import SecretStore


def _by_environment() -> dict[str, Classification]:
    return {
        "prod": Classification.CONFIDENTIAL,
        "uat": Classification.INTERNAL,
        "dev": Classification.INTERNAL,
    }


@dataclass(frozen=True, kw_only=True)
class VaultConfig(ModuleConfig):
    classification_by_environment: Mapping[str, Classification] = field(
        default_factory=_by_environment,
        metadata={
            "help": "A new profile's classification when vault.add is given none, by its tag; "
            "a tag missing here, and an untagged profile, get internal."
        },
    )
    # Set from Python only (a test's memory store, toft.testing.MemorySecrets): the CLI can't
    # give an object. Never part of a ticket: no vault operation runs in a runtime.
    secret_store: SecretStore | None = field(
        default=None,
        compare=False,
        repr=False,
        metadata={"help": "Where secrets are kept; None is the OS keyring (main's extra)."},
    )
    # from Python only, as `secret_store` is (toft.testing.MemoryClipboard)
    clipboard: Clipboard | None = field(
        default=None,
        compare=False,
        repr=False,
        metadata={"help": "Where vault.copy puts a secret; None is this machine's clipboard."},
    )
