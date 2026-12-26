"""`vault.tally`: what the global view shows of a level's profiles."""

from __future__ import annotations

from toft.dispatch import Held, Span, Tallied, Tally, TallyHandler
from toft.vault.catalog import VaultCatalog


class TallyProfiles(TallyHandler):
    """Count the level's profiles but for the archived ones (modules only)."""

    name = "vault.tally"
    module = "vault"

    def tally(self, span: Span, *, sizes: bool) -> Tally:
        catalog = VaultCatalog.existing(self.context.tenant)
        if catalog is None:
            return Tally({Held.PROFILES: 0})
        with catalog:
            found = catalog.one("SELECT count(*) AS n FROM profiles WHERE archived_at IS NULL")
        assert found is not None  # a count always has a row
        return Tally({Held.PROFILES: found["n"]})


TALLIED = Tallied(TallyProfiles.name, held=(Held.PROFILES,))
