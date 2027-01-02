"""toft-parcel: things of a level in one file, sealed with a password or as a zip, and taken in by
another toft. It knows no thing itself: each module says how its own are carried
(`toft.dispatch.carried`)."""

from __future__ import annotations

from toft.core.config import ModuleConfig
from toft.dispatch import ModuleSpec, to_undo
from toft_parcel.catalog import ParcelCatalog
from toft_parcel.doctor import HANDLERS as DOCTOR
from toft_parcel.exporting import HANDLERS as EXPORTING
from toft_parcel.looking import HANDLERS as LOOKING
from toft_parcel.planning import HANDLERS as PLANNING
from toft_parcel.taking import HANDLERS as TAKING
from toft_parcel.undoing import HANDLERS as UNDOING

MODULE = ModuleSpec(
    "parcel",
    ModuleConfig,
    (*PLANNING, *EXPORTING, *LOOKING, *TAKING, *UNDOING, *DOCTOR),
    catalog=ParcelCatalog,
    names={"parcel_change": to_undo("parcel")},
)

__all__ = ["MODULE"]
