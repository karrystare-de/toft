"""A process that exports a parcel, takes one in, takes that back or repairs, and dies at a step:
`python kill_at.py OPERATION PARAMS STEP TIME NOW`. PARAMS is JSON, and a password comes in
TEST_PASSWORD. A step is the return of the function that does it, TIME the how manieth: what it
wrote is on the disk, and nothing after it happened. Its clock stands at NOW."""

from __future__ import annotations

import inspect
import json
import os
import sys
from datetime import datetime
from typing import Any

import toft_parcel
from toft.artifacts import carried as artifacts
from toft.artifacts import owners
from toft.testing import StillClock, clock_at, inline_session
from toft_docs import library_trash, trash
from toft_docs.catalog import DocsCatalog
from toft_docs.library import Shelf
from toft_docs.parcel_library import LibraryCarrier
from toft_docs.parcels import Back, Take
from toft_parcel import undoing, zipped
from toft_parcel.catalog import ParcelCatalog
from toft_parcel.exporting import Export

DIED = 77
EXPORTS: dict[str, tuple[Any, str]] = {
    "written down": (ParcelCatalog, "begin_export"),
    "its head": (zipped.ParcelWriter, "__enter__"),
    "a thing": (zipped.ParcelWriter, "thing"),
    "its links": (zipped.ParcelWriter, "end"),
    "on the disk": (Export, "_written"),
    "in its place": (Export, "_placed"),
    "done": (ParcelCatalog, "end_export"),
}
TAKES: dict[str, tuple[Any, str]] = {
    "written down": (ParcelCatalog, "begin_take"),
    "an artifact": (artifacts.TakeIn, "run"),
    "a document": (DocsCatalog, "take_in"),
    "a library file": (DocsCatalog, "add_library_file"),
    "half out of the trash": (trash.Restore, "bring_back"),
    "out of the trash": (trash.Restore, "change"),
    "all things": (Take, "change"),
    "its links": (artifacts.TakeLinks, "run"),
    "done": (ParcelCatalog, "end_take"),
}
REPAIRS: dict[str, tuple[Any, str]] = {
    "half in the trash": (DocsCatalog, "set_trashed"),
    "into the trash": (trash.Delete, "change"),
    "a file of the library": (Shelf, "remove"),
    "a library file": (LibraryCarrier, "delete"),
    "a document": (DocsCatalog, "untake"),
    "an artifact": (owners.RemoveAll, "run"),
    "all things": (Back, "change"),
    "done": (ParcelCatalog, "forget_take"),
}
UNDOES: dict[str, tuple[Any, str]] = {
    "half a library file": (DocsCatalog, "set_library_trashed"),
    "half a document": (DocsCatalog, "set_trashed"),
    "a library file": (library_trash.LibraryDelete, "change"),
    "a document": (trash.Delete, "change"),
    "all things": (undoing, "back"),
    "done": (ParcelCatalog, "forget_take"),
}
STEPS = {
    "parcel.export": EXPORTS,
    "parcel.take": TAKES,
    "parcel.doctor": REPAIRS,
    "parcel.undo": UNDOES,
}


def die_after(holder: Any, name: str, time: int) -> None:
    real, left = getattr(holder, name), [time]

    def dies(*args: Any, **kwargs: Any) -> Any:
        said = real(*args, **kwargs)
        left[0] -= 1
        if not left[0]:
            os._exit(DIED)  # as a kill: nothing is closed, unlocked or cleaned up
        return said

    plain = isinstance(inspect.getattr_static(holder, name), staticmethod)
    setattr(holder, name, staticmethod(dies) if plain else dies)


if __name__ == "__main__":
    operation, given, step, time, now = sys.argv[1:]
    params = json.loads(given)
    if password := os.environ.get("TEST_PASSWORD"):
        params["password"] = password
    still = StillClock(datetime.fromisoformat(now))
    with clock_at(still), inline_session("crm", modules=(toft_parcel.MODULE,)) as s:
        die_after(*STEPS[operation][step], int(time))
        done = s.dispatch(operation, **params)
    sys.exit(f"it lived: {done.errors}")
