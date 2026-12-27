"""toft-lookups: small named reference values (code tables, mappings, shared defaults), kept
in the tenant's lookups catalog and read in main. A job reads one only through its ticket:
its plan asks `lookups.get`."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec, NameSource
from toft_lookups.catalog import LookupCatalog
from toft_lookups.handlers import HANDLERS
from toft_lookups.params import LOOKUP
from toft_lookups.tally import TALLIED, TallyLookups

MODULE = ModuleSpec(
    "lookups",
    ModuleConfig,
    (*HANDLERS, TallyLookups),
    catalog=LookupCatalog,
    tally=TALLIED,
    # a lookup field completes the names `list` gives: the tenant's, then personal:NAME
    names={LOOKUP: NameSource("lookups.list", key="lookups")},
)

__all__ = ["MODULE"]
