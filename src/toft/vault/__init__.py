"""The vault: profiles per tenant, their secrets in the OS keyring, and the answers
the planner and storage rely on (`vault.resolve`, `vault.secret`, `vault.secret_env`). See
README.md.

Its light part (everything outside `types/`) imports with only `toft` installed: every runtime
loads this module (its handlers become stand-ins there), and `keyring` loads only when a
handler starts in main."""

from __future__ import annotations

from toft.dispatch import ModuleSpec, NameSource
from toft.vault.catalog import VaultCatalog
from toft.vault.configs import VaultConfig
from toft.vault.doctor import HANDLERS as DOCTOR
from toft.vault.exports import HANDLERS as EXPORTS
from toft.vault.handlers import ARTIFACT_TYPE, HANDLERS
from toft.vault.holding import HANDLERS as HOLDING
from toft.vault.overview import HANDLERS as PAGES
from toft.vault.overview import WhereIs
from toft.vault.restoring import HANDLERS as RESTORING
from toft.vault.tally import TALLIED, TallyProfiles

# profile names come from the artifacts (a profile is an artifact of type `profile`), and
# platforms from the registered plugins' connector configs
NAMES = {
    "profile": NameSource(
        "artifacts.find", key="artifacts", params={"type": ARTIFACT_TYPE, "limit": 10_000}
    ),
    "platform": NameSource("vault.platforms", key="platforms", params={"brief": True}),
    "setting": NameSource("vault.platforms", key="settings", given=("platform",), suffix="="),
    "environment": NameSource("vault.list", key="profiles", field="environment"),
}

MODULE = ModuleSpec(
    "vault",
    VaultConfig,
    (*HANDLERS, *EXPORTS, *RESTORING, *HOLDING, *DOCTOR, *PAGES, TallyProfiles),
    catalog=VaultCatalog,
    tally=TALLIED,
    artifact_types=(ARTIFACT_TYPE,),
    whereabouts={ARTIFACT_TYPE: WhereIs.name},
    names=NAMES,
)

__all__ = ["MODULE"]
